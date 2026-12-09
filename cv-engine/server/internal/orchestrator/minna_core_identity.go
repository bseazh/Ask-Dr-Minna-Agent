package orchestrator

// Phase 6 (6.5): the Wave 3 minute-ledger hooks (admit / first-utterance /
// pause-resume / finish) are retired — the voice-agent owns the ledger
// lifecycle for LiveKit funnels (FR-026/027) and no other funnel bills from
// the engine any more. What survives here is ONLY the parent-identity
// surface the FR-005 contract pins: the api layer verifies the parent's
// bearer token against the business API and binds the VERIFIED identity to
// the engine session (never the request-body one). The env names and the
// loopback default keep one source of truth.

import (
	"os"
	"strings"
	"sync"
)

const (
	minnaCoreBaseURLEnv = "MINNA_CORE_BASE_URL"
	minnaCoreTokenEnv   = "MINNA_CORE_INTERNAL_TOKEN"
)

// minnaCoreIdentity binds a verified parent identity to an engine session.
type minnaCoreIdentity struct {
	userID   string
	schoolID string
}

var minnaCoreIdentityRegistry = struct {
	mu        sync.Mutex
	bySession map[string]minnaCoreIdentity
}{bySession: make(map[string]minnaCoreIdentity)}

// SetMinnaCoreIdentity registers which minna-core parent owns an engine
// session. Exported for the api/ layer: once the parent JWT reaches the
// engine, call this right after session creation so the VERIFIED identity —
// not the request-body one — is the only bound one.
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

// MinnaCoreBaseURL / MinnaCoreInternalToken are exported for the api package's
// parent-identity verification (FR-005): the engine forwards the bearer token
// to the business API and binds ONLY the identity the verification returns.
func MinnaCoreBaseURL() string {
	base := strings.TrimSpace(os.Getenv(minnaCoreBaseURLEnv))
	if base == "" {
		return "http://127.0.0.1:18110"
	}
	return strings.TrimRight(base, "/")
}

func MinnaCoreInternalToken() string {
	return strings.TrimSpace(os.Getenv(minnaCoreTokenEnv))
}

// MinnaCoreIdentityFor exposes the verified identity bound to an engine
// session so the api package's identity-verification tests (FR-005) can
// assert that the VERIFIED identity — not the request-body one — was bound.
func MinnaCoreIdentityFor(sessionID string) (userID, schoolID string, ok bool) {
	minnaCoreIdentityRegistry.mu.Lock()
	defer minnaCoreIdentityRegistry.mu.Unlock()
	identity, found := minnaCoreIdentityRegistry.bySession[sessionID]
	if !found {
		return "", "", false
	}
	return identity.userID, identity.schoolID, true
}
