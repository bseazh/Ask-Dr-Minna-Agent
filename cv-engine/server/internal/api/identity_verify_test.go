package api

// FR-005: server-side parent identity verification at session creation.
// The engine forwards the bearer token to the business API and binds ONLY the
// verified identity; request-body identity fields and anonymous callers are
// rejected on the paid avatar funnel.

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/cyberverse/server/internal/character"
	"github.com/cyberverse/server/internal/orchestrator"
)

func newIdentityVerifyTestRouter(t *testing.T) (*Router, *character.Store, string) {
	t.Helper()
	r, charStore := newAvatarModelTestRouter(t, "flash_head")
	char, err := charStore.Create(&character.Character{
		Name:          "Baidu Character",
		AvatarBackend: character.AvatarBackendBaiduXiling,
		BaiduXiling: &character.BaiduXiling{
			FigureID: "figure-1",
			CameraID: "camera-1",
			Width:    1920,
			Height:   1080,
		},
		VoiceType: "温柔文雅",
	})
	if err != nil {
		t.Fatal(err)
	}
	return r, charStore, char.ID
}

func newFakeBusinessAPI(t *testing.T, status int, body string, seen *map[string]string) *httptest.Server {
	t.Helper()
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		if seen != nil && req.URL.Path == identityVerifyPath {
			// Only the verify call is recorded; the async admit hook races on
			// the same base URL and must not overwrite these.
			(*seen)["internal_token"] = req.Header.Get("X-Internal-Token")
			(*seen)["path"] = req.URL.Path
			var payload struct {
				Token string `json:"token"`
			}
			_ = json.NewDecoder(req.Body).Decode(&payload)
			(*seen)["forwarded_token"] = payload.Token
		}
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(status)
		_, _ = w.Write([]byte(body))
	}))
	t.Cleanup(srv.Close)
	return srv
}

func postCreateSession(r *Router, charID, authz, body string) *httptest.ResponseRecorder {
	req := httptest.NewRequest("POST", "/api/v1/sessions", strings.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	if authz != "" {
		req.Header.Set("Authorization", authz)
	}
	w := httptest.NewRecorder()
	r.Handler().ServeHTTP(w, req)
	return w
}

func TestCreateSessionAnonymousPaidAvatarCarriesNoIdentity(t *testing.T) {
	t.Setenv("BAIDU_XILING_APP_ID", "app-id")
	t.Setenv("BAIDU_XILING_APP_KEY", "app-key")
	r, _, charID := newIdentityVerifyTestRouter(t)

	// Transition-design residual (documented in FR-005): an anonymous direct
	// engine call with no parent fields and no token still creates the session,
	// but it must carry NO ledger identity — the billing hooks stay silent.
	// The public create-session entry disappears in Phase 6, closing this.
	w := postCreateSession(r, charID, "", `{"mode":"standard","character_id":"`+charID+`"}`)
	if w.Code != http.StatusCreated {
		t.Fatalf("expected 201 for a token-free legacy-shaped request, got %d: %s", w.Code, w.Body.String())
	}
	resp := struct {
		SessionID string `json:"session_id"`
	}{}
	if err := json.Unmarshal(w.Body.Bytes(), &resp); err != nil || resp.SessionID == "" {
		t.Fatalf("no session id in response: %s", w.Body.String())
	}
	if _, _, ok := orchestrator.MinnaCoreIdentityFor(resp.SessionID); ok {
		t.Fatalf("anonymous session must not carry a ledger identity")
	}
}

func TestCreateSessionForgedBodyIdentityNeverTrusted(t *testing.T) {
	r, _, charID := newIdentityVerifyTestRouter(t)
	// The body claims a parent identity but carries no bearer token: the
	// request is treated as a parent-funnel call and rejected — the forged
	// fields can no longer bill someone else's ledger.
	w := postCreateSession(r, charID, "", `{"mode":"standard","character_id":"`+charID+`","parent_user_id":"usr_victim"}`)
	if w.Code != http.StatusUnauthorized {
		t.Fatalf("expected 401 for forged body identity, got %d: %s", w.Code, w.Body.String())
	}
}

func TestCreateSessionVerifiedIdentityBoundToLedger(t *testing.T) {
	t.Setenv("BAIDU_XILING_APP_ID", "app-id")
	t.Setenv("BAIDU_XILING_APP_KEY", "app-key")
	t.Setenv("MINNA_CORE_INTERNAL_TOKEN", "test-internal-token")
	seen := map[string]string{}
	srv := newFakeBusinessAPI(t, http.StatusOK, `{"user_id":"usr_verified","school_id":"sz_pilot","role":"parent"}`, &seen)
	t.Setenv("MINNA_CORE_BASE_URL", srv.URL)
	r, _, charID := newIdentityVerifyTestRouter(t)

	// The body LIES about the identity; the verified one must win.
	w := postCreateSession(r, charID, "Bearer parent-jwt",
		`{"mode":"standard","character_id":"`+charID+`","parent_user_id":"usr_forged","parent_school_id":"other_school"}`)
	if w.Code != http.StatusCreated {
		t.Fatalf("expected 201 with verified token, got %d: %s", w.Code, w.Body.String())
	}
	if seen["path"] != identityVerifyPath {
		t.Fatalf("engine did not call the verify endpoint: %s", seen["path"])
	}
	if seen["internal_token"] != "test-internal-token" || seen["forwarded_token"] != "parent-jwt" {
		t.Fatalf("engine forwarded wrong credentials: %+v", seen)
	}
	resp := struct {
		SessionID string `json:"session_id"`
	}{}
	if err := json.Unmarshal(w.Body.Bytes(), &resp); err != nil || resp.SessionID == "" {
		t.Fatalf("no session id in response: %s", w.Body.String())
	}
	userID, schoolID, ok := orchestrator.MinnaCoreIdentityFor(resp.SessionID)
	if !ok {
		t.Fatalf("no ledger identity bound for session %s", resp.SessionID)
	}
	if userID != "usr_verified" || schoolID != "sz_pilot" {
		t.Fatalf("verified identity not bound, got user=%s school=%s", userID, schoolID)
	}
}

func TestCreateSessionBusinessAPIRejectTokenFailsClosed(t *testing.T) {
	t.Setenv("BAIDU_XILING_APP_ID", "app-id")
	t.Setenv("BAIDU_XILING_APP_KEY", "app-key")
	t.Setenv("MINNA_CORE_INTERNAL_TOKEN", "test-internal-token")
	srv := newFakeBusinessAPI(t, http.StatusUnauthorized, `{"detail":{"code":"INVALID_TOKEN"}}`, nil)
	t.Setenv("MINNA_CORE_BASE_URL", srv.URL)
	r, _, charID := newIdentityVerifyTestRouter(t)

	w := postCreateSession(r, charID, "Bearer expired-jwt", `{"mode":"standard","character_id":"`+charID+`"}`)
	if w.Code != http.StatusUnauthorized {
		t.Fatalf("expected 401 when business API rejects the token, got %d", w.Code)
	}
}

func TestCreateSessionBusinessAPIUnreachableFailsClosed(t *testing.T) {
	t.Setenv("BAIDU_XILING_APP_ID", "app-id")
	t.Setenv("BAIDU_XILING_APP_KEY", "app-key")
	t.Setenv("MINNA_CORE_INTERNAL_TOKEN", "test-internal-token")
	// Port 1 on loopback is closed: nothing listens there.
	t.Setenv("MINNA_CORE_BASE_URL", "http://127.0.0.1:1")
	r, _, charID := newIdentityVerifyTestRouter(t)

	w := postCreateSession(r, charID, "Bearer some-jwt", `{"mode":"standard","character_id":"`+charID+`"}`)
	if w.Code != http.StatusServiceUnavailable {
		t.Fatalf("expected 503 fail-closed, got %d", w.Code)
	}
}

func TestCreateSessionLegacyFunnelStaysTokenFree(t *testing.T) {
	// Non-avatar characters keep the legacy behaviour: no token, no verify
	// call, no ledger identity — exactly as before FR-005.
	r, charStore, _ := newIdentityVerifyTestRouter(t)
	ch, err := charStore.Create(&character.Character{Name: "Local", VoiceType: "温柔文雅"})
	if err != nil {
		t.Fatal(err)
	}
	w := postCreateSession(r, ch.ID, "", `{"mode":"standard","character_id":"`+ch.ID+`"}`)
	if w.Code != http.StatusCreated {
		t.Fatalf("legacy funnel must stay reachable, got %d: %s", w.Code, w.Body.String())
	}
}
