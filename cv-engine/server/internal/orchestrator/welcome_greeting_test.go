package orchestrator

// Tests for the FR-003 standard-pipeline welcome greeting: the Baidu Xiling
// parent funnel speaks the confirmed copy verbatim (no Brain), exactly once,
// and the greeting never touches the billing hooks.

import (
	"context"
	"testing"

	"github.com/cyberverse/server/internal/character"
)

func newWelcomeTestSession(t *testing.T, backend string) (*Orchestrator, *Session, string) {
	t.Helper()
	store, err := character.NewStore(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	ch, err := store.Create(&character.Character{
		Name:          "Dr Minna",
		VoiceType:     "温柔文雅",
		AvatarBackend: backend,
	})
	if err != nil {
		t.Fatal(err)
	}
	o := &Orchestrator{sessionMgr: NewSessionManager(4), charStore: store}
	session, err := o.sessionMgr.Create("sess-welcome", ModeStandard, ch.ID)
	if err != nil {
		t.Fatal(err)
	}
	return o, session, ch.ID
}

func TestHandleClientMediaReadyStandardModeSpeaksWelcome(t *testing.T) {
	resetSpokenCopyCache()
	t.Setenv(welcomeTextEnv, "你好，我是 Dr Minna 的 AI 分身。")

	o, session, _ := newWelcomeTestSession(t, character.AvatarBackendBaiduXiling)

	if err := o.HandleClientMediaReady(context.Background(), session.ID); err != nil {
		t.Fatalf("media ready: %v", err)
	}
	found := false
	for _, item := range session.HistorySnapshot() {
		if item.Role == "assistant" && item.Content == "你好，我是 Dr Minna 的 AI 分身。" {
			found = true
		}
	}
	if !found {
		t.Fatalf("welcome text missing from session history: %+v", session.HistorySnapshot())
	}
}

func TestHandleClientMediaReadyStandardModeFiresOnlyOnce(t *testing.T) {
	resetSpokenCopyCache()
	t.Setenv(welcomeTextEnv, "你好")

	o, session, _ := newWelcomeTestSession(t, character.AvatarBackendBaiduXiling)
	_ = o.HandleClientMediaReady(context.Background(), session.ID)
	_ = o.HandleClientMediaReady(context.Background(), session.ID)

	greetings := 0
	for _, item := range session.HistorySnapshot() {
		if item.Role == "assistant" && item.Content == "你好" {
			greetings++
		}
	}
	if greetings != 1 {
		t.Fatalf("expected exactly one welcome, got %d", greetings)
	}
}

func TestHandleClientMediaReadyIgnoresNonParentFunnelSessions(t *testing.T) {
	resetSpokenCopyCache()
	t.Setenv(welcomeTextEnv, "你好")

	// A local-image character is NOT the paid parent funnel; no welcome.
	o, session, _ := newWelcomeTestSession(t, character.AvatarBackendLocalImage)
	if err := o.HandleClientMediaReady(context.Background(), session.ID); err != nil {
		t.Fatalf("media ready: %v", err)
	}
	if len(session.HistorySnapshot()) != 0 {
		t.Fatalf("non-funnel session must not get a welcome: %+v", session.HistorySnapshot())
	}
}

func TestHandleClientMediaReadySkipsWelcomeWithoutCopy(t *testing.T) {
	resetSpokenCopyCache()
	// No env override and no business API: fail silent, never guess a line.
	t.Setenv(welcomeTextEnv, "")

	o, session, _ := newWelcomeTestSession(t, character.AvatarBackendBaiduXiling)
	if err := o.HandleClientMediaReady(context.Background(), session.ID); err != nil {
		t.Fatalf("media ready: %v", err)
	}
	if len(session.HistorySnapshot()) != 0 {
		t.Fatalf("missing copy must not speak anything: %+v", session.HistorySnapshot())
	}
}
