package api

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestMinnaCV10RejectsNonStandard(t *testing.T) {
	// The MINNA_VOICE_TEST gate is gone; retired modes are rejected
	// unconditionally and only "standard" creates a session.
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
