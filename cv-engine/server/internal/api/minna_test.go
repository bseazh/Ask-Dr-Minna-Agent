package api

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestMinnaCV10RejectsNonStandard(t *testing.T) {
	t.Setenv("MINNA_VOICE_TEST", "true")
	for _, mode := range []string{"omni", "voice_llm", "standard"} {
		r := newTestRouter()
		w := httptest.NewRecorder()
		req := httptest.NewRequest("POST", "/api/v1/sessions", strings.NewReader(`{"mode":"`+mode+`"}`))
		r.Handler().ServeHTTP(w, req)
		expected := http.StatusBadRequest
		if mode == "standard" {
			expected = http.StatusCreated
		}
		if w.Code != expected {
			t.Fatalf("mode %s: got %d, expected %d", mode, w.Code, expected)
		}
	}
}

// The test-workspace gate keys on MINNA_VOICE_TEST only. Production never sets
// it (no launcher/systemd unit does), so every mode stays admissible there and
// the Spec 17 LiveKit voice funnel keeps working unchanged.
func TestMinnaVoiceTestGateDoesNotAffectProduction(t *testing.T) {
	t.Setenv("MINNA_VOICE_TEST", "")
	for _, mode := range []string{"omni", "voice_llm", "standard"} {
		r := newTestRouter()
		w := httptest.NewRecorder()
		req := httptest.NewRequest("POST", "/api/v1/sessions", strings.NewReader(`{"mode":"`+mode+`"}`))
		r.Handler().ServeHTTP(w, req)
		if w.Code != http.StatusCreated {
			t.Fatalf("mode %s without MINNA_VOICE_TEST: got %d, expected %d (%s)",
				mode, w.Code, http.StatusCreated, w.Body.String())
		}
	}
}
