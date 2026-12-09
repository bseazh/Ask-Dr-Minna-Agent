package orchestrator

import (
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"sync"
	"testing"
	"time"

	"github.com/cyberverse/server/internal/character"
	"github.com/cyberverse/server/internal/ws"
)

// fakeMinnaCore records the internal callbacks in arrival order.
type fakeMinnaCore struct {
	mu       sync.Mutex
	requests []fakeMinnaCoreRequest
	srv      *httptest.Server
}

type fakeMinnaCoreRequest struct {
	Path    string               `json:"path"`
	Token   string               `json:"token"`
	Payload minnaCoreHookPayload `json:"payload"`
	Order   int                  `json:"order"`
}

func newFakeMinnaCore(t *testing.T) *fakeMinnaCore {
	t.Helper()
	fake := &fakeMinnaCore{}
	mux := http.NewServeMux()
	mux.HandleFunc("/api/v1/internal/sessions/", func(w http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(r.Body)
		var payload minnaCoreHookPayload
		_ = json.Unmarshal(body, &payload)
		fake.mu.Lock()
		fake.requests = append(fake.requests, fakeMinnaCoreRequest{
			Path:    r.URL.Path,
			Token:   r.Header.Get("X-Internal-Token"),
			Payload: payload,
			Order:   len(fake.requests) + 1,
		})
		fake.mu.Unlock()
		w.Header().Set("Content-Type", "application/json")
		// Shape mirrors the minna-core internal surface: ready admission and
		// the state-machine replies the hooks ignore except for the status code.
		if r.URL.Path == "/api/v1/internal/sessions/admit" {
			_, _ = w.Write([]byte(`{"session_id":"x","status":"ready","remaining_seconds":1200,"timer_started":false}`))
			return
		}
		_, _ = w.Write([]byte(`{"session_id":"x","status":"active","timer_running":true}`))
	})
	fake.srv = httptest.NewServer(mux)
	t.Cleanup(fake.srv.Close)
	return fake
}

func (f *fakeMinnaCore) snapshot() []fakeMinnaCoreRequest {
	f.mu.Lock()
	defer f.mu.Unlock()
	return append([]fakeMinnaCoreRequest(nil), f.requests...)
}

func (f *fakeMinnaCore) waitFor(t *testing.T, n int) []fakeMinnaCoreRequest {
	t.Helper()
	deadline := time.Now().Add(3 * time.Second)
	for time.Now().Before(deadline) {
		if got := len(f.snapshot()); got >= n {
			return f.snapshot()
		}
		time.Sleep(10 * time.Millisecond)
	}
	t.Fatalf("expected %d hook calls, got %d: %+v", n, len(f.snapshot()), f.snapshot())
	return nil
}

func newHookTestRig(t *testing.T, backend string) (*Orchestrator, *SessionManager, *Session, *character.Store) {
	t.Helper()
	root := t.TempDir()
	charStore, err := character.NewStore(filepath.Join(root, "characters"))
	if err != nil {
		t.Fatal(err)
	}
	ch, err := charStore.Create(&character.Character{
		Name:          "Minna L3",
		AvatarBackend: backend,
	})
	if err != nil {
		t.Fatal(err)
	}
	if backend == character.AvatarBackendBaiduXiling {
		ch.BaiduXiling = &character.BaiduXiling{FigureID: "figure-1"}
	}
	sessionMgr := NewSessionManager(4)
	t.Cleanup(sessionMgr.Stop)
	inf := &baiduXilingInferenceStub{}
	orch := New(inf, ws.NewHub(), sessionMgr, nil, charStore)
	session, err := sessionMgr.Create("hook-session-1", ModeOmni, ch.ID)
	if err != nil {
		t.Fatal(err)
	}
	return orch, sessionMgr, session, charStore
}

func TestMinnaCoreHooksFireInOrderWithBillableSeconds(t *testing.T) {
	fake := newFakeMinnaCore(t)
	t.Setenv(minnaCoreTokenEnv, "wave3-test-token")
	t.Setenv(minnaCoreBaseURLEnv, fake.srv.URL)
	t.Setenv(minnaCoreParentUserEnv, "user-pilot")
	t.Setenv(minnaCoreParentSchoolEnv, "sz_pilot")

	orch, _, session, _ := newHookTestRig(t, character.AvatarBackendBaiduXiling)

	// Hook ① admission fires from SessionManager.Create -> OnSessionCreated.
	fake.waitFor(t, 1)

	// Hooks ②③④ driven synchronously for deterministic ordering.
	orch.minnaCoreHookFirstUtteranceSync(session)
	time.Sleep(120 * time.Millisecond)
	orch.minnaCoreTimerEventSync(session, false) // toolbox pause
	time.Sleep(80 * time.Millisecond)
	orch.minnaCoreTimerEventSync(session, true) // back from toolbox
	// Pin a deterministic multi-second clock so the pause subtraction is
	// observable at whole-second resolution (production calls are minutes long;
	// wall-clock sleeps alone would truncate to 0).
	st := session.minnaCoreState()
	st.mu.Lock()
	st.firstUtteranceAt = time.Now().Add(-10 * time.Second)
	st.pausedTotal = 2 * time.Second
	st.mu.Unlock()
	orch.minnaCoreHookFinishSync(session, minnaCoreEndReasonHangup)
	orch.minnaCoreHookFinishSync(session, minnaCoreEndReasonHangup) // idempotent

	requests := fake.waitFor(t, 5)
	if len(requests) != 5 {
		t.Fatalf("expected exactly 5 hook calls (double finish must not repost), got %d: %+v", len(requests), requests)
	}
	wantOrder := []string{"/admit", "/first-utterance", "/pause", "/resume", "/finish"}
	for i, want := range wantOrder {
		if requests[i].Path != "/api/v1/internal/sessions/hook-session-1"+want && !(i == 0 && requests[i].Path == "/api/v1/internal/sessions/admit") {
			t.Fatalf("hook %d: got path %s, want ...%s", i, requests[i].Path, want)
		}
		if requests[i].Token != "wave3-test-token" {
			t.Fatalf("hook %d: missing internal token header", i)
		}
	}

	finish := requests[4].Payload
	if finish.BillableSeconds <= 0 {
		t.Fatalf("finish must carry billable_seconds > 0, got %d", finish.BillableSeconds)
	}
	// 10s since first utterance minus the 2s pinned pause interval: pause
	// subtraction must land at ~8s (a 10s flat count means pauses are billed).
	if finish.BillableSeconds < 7 || finish.BillableSeconds > 9 {
		t.Fatalf("billable_seconds=%d, want ~8 (10s talk - 2s paused)", finish.BillableSeconds)
	}
	if finish.UserID != "user-pilot" || finish.SchoolID != "sz_pilot" {
		t.Fatalf("unexpected ledger owner: %+v", finish)
	}
	if finish.EndReason != minnaCoreEndReasonHangup {
		t.Fatalf("unexpected end reason: %s", finish.EndReason)
	}
}

func TestMinnaCoreHooksIdleEvictionFinishReason(t *testing.T) {
	fake := newFakeMinnaCore(t)
	t.Setenv(minnaCoreTokenEnv, "wave3-test-token")
	t.Setenv(minnaCoreBaseURLEnv, fake.srv.URL)
	t.Setenv(minnaCoreParentUserEnv, "user-pilot")

	orch, _, session, _ := newHookTestRig(t, character.AvatarBackendBaiduXiling)
	fake.waitFor(t, 1)
	orch.minnaCoreHookFirstUtteranceSync(session)
	// 300s idle close path: OnSessionEnd -> TeardownEndedSession.
	if err := orch.TeardownEndedSession(session); err != nil {
		t.Fatal(err)
	}
	requests := fake.waitFor(t, 3)
	finish := requests[len(requests)-1]
	if finish.Payload.EndReason != minnaCoreEndReasonIdle {
		t.Fatalf("idle eviction finish reason = %s, want %s", finish.Payload.EndReason, minnaCoreEndReasonIdle)
	}
}

func TestMinnaCoreHooksDisabledWithoutToken(t *testing.T) {
	fake := newFakeMinnaCore(t)
	t.Setenv(minnaCoreTokenEnv, "")
	t.Setenv(minnaCoreBaseURLEnv, fake.srv.URL)
	t.Setenv(minnaCoreParentUserEnv, "user-pilot")

	orch, _, session, _ := newHookTestRig(t, character.AvatarBackendBaiduXiling)

	orch.hookMinnaCoreSessionCreated(session)
	orch.minnaCoreHookFirstUtteranceSync(session)
	orch.minnaCoreTimerEventSync(session, false)
	orch.minnaCoreTimerEventSync(session, true)
	orch.minnaCoreHookFinishSync(session, minnaCoreEndReasonHangup)
	time.Sleep(150 * time.Millisecond)

	if got := len(fake.snapshot()); got != 0 {
		t.Fatalf("hooks must make zero calls without a token, got %d calls", got)
	}
}

func TestMinnaCoreHooksSkipNonAvatarCharacters(t *testing.T) {
	fake := newFakeMinnaCore(t)
	t.Setenv(minnaCoreTokenEnv, "wave3-test-token")
	t.Setenv(minnaCoreBaseURLEnv, fake.srv.URL)
	t.Setenv(minnaCoreParentUserEnv, "user-pilot")

	// L1 text / L2 web voice (and every other funnel) never report billing:
	// only the Baidu Xiling L3 character is ledger-eligible.
	rig, _, plainSession, _ := newHookTestRig(t, "")
	rig.minnaCoreHookAdmitSync(plainSession)
	rig.minnaCoreHookFirstUtteranceSync(plainSession)
	rig.minnaCoreTimerEventSync(plainSession, false)
	rig.minnaCoreHookFinishSync(plainSession, minnaCoreEndReasonHangup)
	time.Sleep(100 * time.Millisecond)

	if got := len(fake.snapshot()); got != 0 {
		t.Fatalf("non-avatar sessions must stay out of the ledger, got %d calls", got)
	}
}

// The voice pipeline must trigger hook ② exactly once, no matter how many
// transcript events arrive (welcome greeting + every later turn).
func TestMinnaCoreFirstUtteranceHookIsIdempotent(t *testing.T) {
	fake := newFakeMinnaCore(t)
	t.Setenv(minnaCoreTokenEnv, "wave3-test-token")
	t.Setenv(minnaCoreBaseURLEnv, fake.srv.URL)
	t.Setenv(minnaCoreParentUserEnv, "user-pilot")

	orch, _, session, _ := newHookTestRig(t, character.AvatarBackendBaiduXiling)
	fake.waitFor(t, 1)

	for i := 0; i < 4; i++ {
		orch.minnaCoreHookFirstUtteranceSync(session)
	}
	requests := fake.waitFor(t, 2)
	firstUtteranceCalls := 0
	for _, req := range requests {
		if req.Path == "/api/v1/internal/sessions/hook-session-1/first-utterance" {
			firstUtteranceCalls++
		}
	}
	if firstUtteranceCalls != 1 {
		t.Fatalf("first-utterance must fire once, got %d", firstUtteranceCalls)
	}
}

// Phase 6 (FR-026/FR-027): LiveKit funnels are served by the voice-agent,
// which reports the ledger lifecycle against the page-admitted session-center
// conversation. The engine must stay out entirely — no admit, no first
// utterance, no finish — or it would fork an orphaned duplicate row.
func TestMinnaCoreHooksSkipLivekitSessionsToVoiceAgent(t *testing.T) {
	fake := newFakeMinnaCore(t)
	t.Setenv(minnaCoreTokenEnv, "wave3-test-token")
	t.Setenv(minnaCoreBaseURLEnv, fake.srv.URL)
	t.Setenv(minnaCoreParentUserEnv, "user-pilot")
	t.Setenv(minnaCoreParentSchoolEnv, "sz_pilot")

	orch, _, session, _ := newHookTestRig(t, character.AvatarBackendBaiduXiling)
	session.StreamingMode = "livekit"

	orch.minnaCoreHookAdmitSync(session)
	orch.minnaCoreHookFirstUtteranceSync(session)
	orch.minnaCoreTimerEventSync(session, false)
	orch.minnaCoreTimerEventSync(session, true)
	orch.minnaCoreHookFinishSync(session, minnaCoreEndReasonHangup)
	time.Sleep(150 * time.Millisecond)

	if got := len(fake.snapshot()); got != 0 {
		t.Fatalf("livekit sessions must stay out of the engine ledger, got %d calls: %+v", got, fake.snapshot())
	}
}
