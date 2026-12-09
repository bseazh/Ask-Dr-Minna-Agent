package orchestrator

// Spec 05 Step 3 (Wave 3): four fire-and-forget callbacks that mirror the L3
// digital-human session lifecycle onto the minna-core append-only minute
// ledger. Business data never lives in the engine: this file only reports
// lifecycle events to the sessions_ledger internal surface.
//
//	env MINNA_CORE_BASE_URL        minna-core base URL (default http://127.0.0.1:18110)
//	env MINNA_CORE_INTERNAL_TOKEN  shared secret in X-Internal-Token
//
// Redline: the token gates everything. When MINNA_CORE_INTERNAL_TOKEN is unset
// or empty the hooks are globally disabled and make ZERO HTTP calls, so plain
// engine deployments (tests, kanshan demo funnels, vendor smoke runs) keep
// behaving exactly as before.
//
// Timeout-timer separation (Spec 05 redline 7 — the three timers never mix):
//
//	120s business reconnect window (frontend)      -> drives NO hook. A parent
//	   re-opening the page within 120s resumes the same engine session; the
//	   ledger timer keeps running until a real teardown lands.
//	150s abnormal cleanup (frontend/avatar watchdog) -> drives NO hook either.
//	   It may drop the WebSocket/media, but the ledger is only settled by the
//	   teardown hooks below, so a reconnect cannot double-deduct.
//	300s engine idle close (SessionManager idleTimeout) -> drives hook ④ via
//	   evictIdle -> OnSessionEnd -> TeardownEndedSession with end_reason
//	   "idle_timeout", which releases the Baidu concurrency slot and settles
//	   the real billable seconds once.
//
// Hook map (all async, short-timeout, failure = log line only):
//
//	① admit           SessionManager.Create callback (session.go) after the
//	   engine session is registered. Response decides ready/queued/degraded.
//	② first utterance  the parent's first valid ASR final result — both the
//	   standard ASR loop (orchestrator.go runStandardASRLoop) and the omni
//	   voice pipeline user transcript branch (runVoiceLLMPipelineWithConfig).
//	   This is the ONLY billing-clock start; the welcome greeting is free.
//	③ pause / resume   toolbox demo / PDF moments. Triggered through the
//	   exported HandleMinnaCoreTimerPause / HandleMinnaCoreTimerResume API (the
//	   api/ layer or a WS business message can call them); the engine never
//	   auto-resumes the mic, the parent does it manually.
//	④ finish           teardownSessionResources — real billable seconds from
//	   the first-utterance timestamp minus accumulated pause intervals, capped
//	   at >= 0. Idempotent per session: the finished flag makes hangup +
//	   idle-eviction + shutdown racing each other post at most once, and the
//	   ledger's idempotency key is the last line of defence.

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"log"
	"math"
	"net/http"
	"os"
	"strings"
	"sync"
	"time"

	"github.com/cyberverse/server/internal/character"
)

const (
	// minnaCoreHookTimeout caps every callback so the audio pipeline is never
	// blocked: hooks run on their own goroutine and give up after 3s.
	minnaCoreHookTimeout = 3 * time.Second
	minnaCoreBaseURLEnv  = "MINNA_CORE_BASE_URL"
	minnaCoreTokenEnv    = "MINNA_CORE_INTERNAL_TOKEN"
	// Pilot fallback identity (single-parent deployments). Proper per-session
	// identity is registered via SetMinnaCoreIdentity by the api/ layer once
	// the parent JWT reaches the engine.
	minnaCoreParentUserEnv   = "MINNA_CORE_PARENT_USER_ID"
	minnaCoreParentSchoolEnv = "MINNA_CORE_PARENT_SCHOOL_ID"

	minnaCoreEndReasonHangup = "user_hangup"
	minnaCoreEndReasonIdle   = "idle_timeout"
)

// minnaCoreHookState is the per-session billing clock owned by the hooks.
// It lives on the Session struct (session.go, single field) so idle eviction,
// explicit hangup and shutdown all observe the same state.
type minnaCoreHookState struct {
	mu                 sync.Mutex
	admitted           bool
	admitSent          bool
	firstUtteranceSent bool
	firstUtteranceAt   time.Time
	timerRunning       bool
	pausedAt           time.Time
	pausedTotal        time.Duration
	finished           bool
}

func (s *Session) minnaCoreState() *minnaCoreHookState {
	if s.minnaCore == nil {
		s.mu.Lock()
		if s.minnaCore == nil {
			s.minnaCore = &minnaCoreHookState{}
		}
		s.mu.Unlock()
	}
	return s.minnaCore
}

// minnaCoreIdentity binds a ledger owner to an engine session.
type minnaCoreIdentity struct {
	userID   string
	schoolID string
}

var minnaCoreIdentityRegistry = struct {
	mu        sync.Mutex
	bySession map[string]minnaCoreIdentity
}{bySession: make(map[string]minnaCoreIdentity)}

// SetMinnaCoreIdentity registers which minna-core parent owns an engine
// session. Exported for the api/ layer: once the parent JWT reaches the engine
// (Wave 3+ wiring), call this right after session creation so the hooks settle
// the right ledger. ClearMinnaCoreIdentity frees the entry on teardown.
func SetMinnaCoreIdentity(sessionID, userID, schoolID string) {
	if strings.TrimSpace(sessionID) == "" || strings.TrimSpace(userID) == "" {
		return
	}
	minnaCoreIdentityRegistry.mu.Lock()
	defer minnaCoreIdentityRegistry.mu.Unlock()
	minnaCoreIdentityRegistry.bySession[sessionID] = minnaCoreIdentity{
		userID:   strings.TrimSpace(userID),
		schoolID: strings.TrimSpace(schoolID),
	}
}

// ClearMinnaCoreIdentity drops the per-session identity binding.
func ClearMinnaCoreIdentity(sessionID string) {
	minnaCoreIdentityRegistry.mu.Lock()
	defer minnaCoreIdentityRegistry.mu.Unlock()
	delete(minnaCoreIdentityRegistry.bySession, sessionID)
}

func minnaCoreIdentityFor(sessionID string) (minnaCoreIdentity, bool) {
	minnaCoreIdentityRegistry.mu.Lock()
	defer minnaCoreIdentityRegistry.mu.Unlock()
	identity, ok := minnaCoreIdentityRegistry.bySession[sessionID]
	if ok {
		return identity, true
	}
	userID := strings.TrimSpace(os.Getenv(minnaCoreParentUserEnv))
	if userID == "" {
		return minnaCoreIdentity{}, false
	}
	schoolID := strings.TrimSpace(os.Getenv(minnaCoreParentSchoolEnv))
	if schoolID == "" {
		schoolID = "sz_pilot"
	}
	return minnaCoreIdentity{userID: userID, schoolID: schoolID}, true
}

// minnaCoreHooksEnabled reports whether the callback surface is configured.
// Without a token the hooks stay silent (zero HTTP calls, redline above).
func minnaCoreHooksEnabled() bool {
	return strings.TrimSpace(os.Getenv(minnaCoreTokenEnv)) != ""
}

func minnaCoreBaseURL() string {
	base := strings.TrimSpace(os.Getenv(minnaCoreBaseURLEnv))
	if base == "" {
		return "http://127.0.0.1:18110"
	}
	return strings.TrimRight(base, "/")
}

// MinnaCoreBaseURL / MinnaCoreInternalToken are exported for the api package's
// parent-identity verification (FR-005): the engine forwards the bearer token
// to the business API and binds ONLY the identity the verification returns.
// Keeping the accessors here means one source of truth for the env names and
// the loopback default.
func MinnaCoreBaseURL() string { return minnaCoreBaseURL() }

func MinnaCoreInternalToken() string {
	return strings.TrimSpace(os.Getenv(minnaCoreTokenEnv))
}

// MinnaCoreIdentityFor exposes the ledger identity bound to an engine session
// so the api package's identity-verification tests (FR-005) can assert that
// the VERIFIED identity — not the request-body one — was bound.
func MinnaCoreIdentityFor(sessionID string) (userID, schoolID string, ok bool) {
	identity, found := minnaCoreIdentityFor(sessionID)
	if !found {
		return "", "", false
	}
	return identity.userID, identity.schoolID, true
}

// minnaCoreHookPayload is the single body shape shared by all five endpoints
// (mirrors minna-core /api/v1/internal/sessions/*).
type minnaCoreHookPayload struct {
	SessionID       string `json:"session_id"`
	UserID          string `json:"user_id"`
	SchoolID        string `json:"school_id"`
	BillableSeconds int    `json:"billable_seconds,omitempty"`
	EndReason       string `json:"end_reason,omitempty"`
}

// minnaCoreEligible keeps non-L3 funnels out of the paid ledger: only
// Baidu Xiling avatar characters (the L3 digital human) report billing hooks.
// L1 text and L2 web voice never create engine sessions at all, so they can
// never deduct here — their ledger rows stay free by construction.
func (o *Orchestrator) minnaCoreEligible(session *Session) bool {
	if o == nil || session == nil || o.charStore == nil || strings.TrimSpace(session.CharacterID) == "" {
		return false
	}
	// Phase 6 (FR-026/FR-027): LiveKit funnels are served by the voice-agent,
	// which owns the ledger lifecycle against the page-admitted session-center
	// conversation. An engine-side admit would fork a second, orphaned ledger
	// row (hook ②/③ never fire because the engine no longer runs the audio
	// pipeline), so stay out entirely.
	if strings.TrimSpace(session.StreamingMode) == "livekit" {
		return false
	}
	ch, err := o.charStore.Get(session.CharacterID)
	if err != nil || ch == nil {
		return false
	}
	return ch.AvatarBackend == character.AvatarBackendBaiduXiling
}

// postMinnaCoreHook performs one synchronous, short-timeout callback.
// Logs carry the event name and session id only — never user content.
func (o *Orchestrator) postMinnaCoreHook(event string, payload minnaCoreHookPayload) (int, error) {
	ctx, cancel := context.WithTimeout(context.Background(), minnaCoreHookTimeout)
	defer cancel()
	body, err := json.Marshal(payload)
	if err != nil {
		return 0, err
	}
	path := fmt.Sprintf("%s/api/v1/internal/sessions", minnaCoreBaseURL())
	if event == "admit" {
		path += "/admit"
	} else {
		path += "/" + payload.SessionID + "/" + event
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, path, bytes.NewReader(body))
	if err != nil {
		return 0, err
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("X-Internal-Token", strings.TrimSpace(os.Getenv(minnaCoreTokenEnv)))
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		return 0, err
	}
	defer resp.Body.Close()
	_, _ = io.Copy(io.Discard, resp.Body)
	return resp.StatusCode, nil
}

func (o *Orchestrator) logHookFailure(event, sessionID string, status int, err error) {
	if err != nil {
		log.Printf("[minna-core] hook %s failed session=%s: %v", event, sessionID, err)
		return
	}
	log.Printf("[minna-core] hook %s rejected session=%s status=%d", event, sessionID, status)
}

// ---------------------------------------------------------------------------
// Hook ① admission — engine session created
// ---------------------------------------------------------------------------

// hookMinnaCoreSessionCreated is installed as SessionManager.OnSessionCreated
// inside Orchestrator.New and fires the admit callback asynchronously.
func (o *Orchestrator) hookMinnaCoreSessionCreated(session *Session) {
	if !minnaCoreHooksEnabled() {
		return
	}
	go o.minnaCoreHookAdmitSync(session)
}

func (o *Orchestrator) minnaCoreHookAdmitSync(session *Session) {
	if !minnaCoreHooksEnabled() || !o.minnaCoreEligible(session) {
		return
	}
	identity, ok := minnaCoreIdentityFor(session.ID)
	if !ok {
		log.Printf("[minna-core] hook admit skipped session=%s: no parent identity", session.ID)
		return
	}
	st := session.minnaCoreState()
	st.mu.Lock()
	if st.admitSent {
		st.mu.Unlock()
		return
	}
	st.admitSent = true
	st.mu.Unlock()

	status, err := o.postMinnaCoreHook("admit", minnaCoreHookPayload{
		SessionID: session.ID,
		UserID:    identity.userID,
		SchoolID:  identity.schoolID,
	})
	if err != nil {
		o.logHookFailure("admit", session.ID, 0, err)
		return
	}
	if status != http.StatusOK {
		o.logHookFailure("admit", session.ID, status, nil)
		return
	}
	st.mu.Lock()
	// Only a ready admission opens the paid stage; queued/degraded sessions
	// have no billable engine room, so later hooks stay silent for them.
	st.admitted = true
	st.mu.Unlock()
	log.Printf("[minna-core] hook admit ok session=%s", session.ID)
}

// ---------------------------------------------------------------------------
// Hook ② first utterance — billing clock starts
// ---------------------------------------------------------------------------

// minnaCoreHookFirstUtteranceAsync fires hook ② off the audio path.
func (o *Orchestrator) minnaCoreHookFirstUtteranceAsync(session *Session) {
	if !minnaCoreHooksEnabled() {
		return
	}
	go o.minnaCoreHookFirstUtteranceSync(session)
}

func (o *Orchestrator) minnaCoreHookFirstUtteranceSync(session *Session) {
	if !minnaCoreHooksEnabled() || !o.minnaCoreEligible(session) {
		return
	}
	identity, ok := minnaCoreIdentityFor(session.ID)
	if !ok {
		return
	}
	st := session.minnaCoreState()
	st.mu.Lock()
	if !st.admitted || st.firstUtteranceSent {
		st.mu.Unlock()
		return
	}
	st.firstUtteranceSent = true
	st.firstUtteranceAt = time.Now()
	st.timerRunning = true
	st.mu.Unlock()

	if status, err := o.postMinnaCoreHook("first-utterance", minnaCoreHookPayload{
		SessionID: session.ID,
		UserID:    identity.userID,
		SchoolID:  identity.schoolID,
	}); err != nil || status != http.StatusOK {
		o.logHookFailure("first-utterance", session.ID, status, err)
	}
}

// ---------------------------------------------------------------------------
// Hook ③ pause / resume — toolbox demo / PDF
// ---------------------------------------------------------------------------

func (o *Orchestrator) minnaCoreTimerEventSync(session *Session, resume bool) {
	if !minnaCoreHooksEnabled() || !o.minnaCoreEligible(session) {
		return
	}
	identity, ok := minnaCoreIdentityFor(session.ID)
	if !ok {
		return
	}
	st := session.minnaCoreState()
	event := "pause"
	if resume {
		event = "resume"
	}
	st.mu.Lock()
	if !st.admitted || st.finished {
		st.mu.Unlock()
		return
	}
	if !resume {
		if st.timerRunning && st.pausedAt.IsZero() {
			st.pausedAt = time.Now()
		}
		st.timerRunning = false
	} else {
		if !st.pausedAt.IsZero() {
			st.pausedTotal += time.Since(st.pausedAt)
			st.pausedAt = time.Time{}
		}
		if !st.firstUtteranceAt.IsZero() {
			st.timerRunning = true
		}
	}
	st.mu.Unlock()

	if status, err := o.postMinnaCoreHook(event, minnaCoreHookPayload{
		SessionID: session.ID,
		UserID:    identity.userID,
		SchoolID:  identity.schoolID,
	}); err != nil || status != http.StatusOK {
		o.logHookFailure(event, session.ID, status, err)
	}
}

// HandleMinnaCoreTimerPause suspends the L3 billing clock while the parent is
// inside a toolbox demo video or PDF. Called by the api/ layer (HTTP route or
// WS business message). Never auto-resumes and never touches the mic state.
func (o *Orchestrator) HandleMinnaCoreTimerPause(sessionID string) error {
	session, err := o.sessionMgr.Get(sessionID)
	if err != nil {
		return err
	}
	go o.minnaCoreTimerEventSync(session, false)
	return nil
}

// HandleMinnaCoreTimerResume restarts the billing clock when the parent comes
// back from the toolbox. The parent resumes manually; nothing auto-opens the mic.
func (o *Orchestrator) HandleMinnaCoreTimerResume(sessionID string) error {
	session, err := o.sessionMgr.Get(sessionID)
	if err != nil {
		return err
	}
	go o.minnaCoreTimerEventSync(session, true)
	return nil
}

// ---------------------------------------------------------------------------
// Hook ④ finish — teardown settles the real billable seconds
// ---------------------------------------------------------------------------

// billableSeconds computes "first utterance -> end minus pause intervals".
// A started second counts (round up): the parent spoke into it.
func (st *minnaCoreHookState) billableSeconds(end time.Time) int {
	if st.firstUtteranceAt.IsZero() {
		return 0
	}
	paused := st.pausedTotal
	if !st.pausedAt.IsZero() {
		paused += end.Sub(st.pausedAt)
	}
	billable := int(math.Ceil((end.Sub(st.firstUtteranceAt) - paused).Seconds()))
	if billable < 0 {
		billable = 0
	}
	return billable
}

func (o *Orchestrator) minnaCoreHookFinishSync(session *Session, endReason string) {
	if !minnaCoreHooksEnabled() || !o.minnaCoreEligible(session) {
		return
	}
	identity, ok := minnaCoreIdentityFor(session.ID)
	if !ok {
		return
	}
	st := session.minnaCoreState()
	st.mu.Lock()
	if !st.admitted || st.finished {
		st.mu.Unlock()
		return
	}
	st.finished = true
	st.timerRunning = false
	billable := st.billableSeconds(time.Now())
	st.mu.Unlock()

	ClearMinnaCoreIdentity(session.ID)
	if status, err := o.postMinnaCoreHook("finish", minnaCoreHookPayload{
		SessionID:       session.ID,
		UserID:          identity.userID,
		SchoolID:        identity.schoolID,
		BillableSeconds: billable,
		EndReason:       endReason,
	}); err != nil || status != http.StatusOK {
		o.logHookFailure("finish", session.ID, status, err)
		return
	}
	log.Printf("[minna-core] hook finish ok session=%s billable_seconds=%d reason=%s", session.ID, billable, endReason)
}
