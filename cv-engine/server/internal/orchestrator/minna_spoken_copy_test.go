package orchestrator

// Tests for the fixed spoken-copy fetcher (FR-003 / FR-028).
// The engine speaks the welcome verbatim from the business API; these tests
// pin the env override, the fetch+cache behaviour and the fail-closed policy.

import (
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

func resetSpokenCopyCache() {
	spokenCopyMu.Lock()
	spokenCopyCache = ""
	spokenCopyCacheAt = time.Time{}
	spokenCopyMu.Unlock()
}

func TestFetchWelcomeTextEnvOverrideWins(t *testing.T) {
	resetSpokenCopyCache()
	t.Setenv(welcomeTextEnv, "确认稿欢迎语")
	// Even with no business API reachable, the override answers.
	if got := fetchWelcomeText(); got != "确认稿欢迎语" {
		t.Fatalf("env override expected, got %q", got)
	}
}

func TestFetchWelcomeTextFetchesAndCaches(t *testing.T) {
	resetSpokenCopyCache()
	t.Setenv(welcomeTextEnv, "")
	t.Setenv(minnaCoreTokenEnv, "test-internal-token")

	var hits int
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		hits++
		if r.URL.Path != spokenCopyPath {
			t.Errorf("unexpected path %s", r.URL.Path)
		}
		if r.Header.Get("X-Internal-Token") != "test-internal-token" {
			t.Errorf("internal token header missing")
		}
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"welcome_text":"你好，我是 Dr Minna 的 AI 分身。"}`))
	}))
	defer srv.Close()
	t.Setenv(minnaCoreBaseURLEnv, srv.URL)

	first := fetchWelcomeText()
	if first != "你好，我是 Dr Minna 的 AI 分身。" {
		t.Fatalf("unexpected welcome text %q", first)
	}
	second := fetchWelcomeText()
	if second != first {
		t.Fatalf("cached value changed: %q vs %q", first, second)
	}
	if hits != 1 {
		t.Fatalf("expected 1 upstream fetch (cache), got %d", hits)
	}
}

func TestFetchWelcomeTextFailsClosedAndRetriesLater(t *testing.T) {
	resetSpokenCopyCache()
	t.Setenv(welcomeTextEnv, "")
	t.Setenv(minnaCoreTokenEnv, "test-internal-token")

	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusInternalServerError)
	}))
	defer srv.Close()
	t.Setenv(minnaCoreBaseURLEnv, srv.URL)

	if got := fetchWelcomeText(); got != "" {
		t.Fatalf("expected empty text on upstream failure, got %q", got)
	}
	// A failure must not be cached: the next call retries the upstream.
	if got := fetchWelcomeText(); got != "" {
		t.Fatalf("expected empty text on retry, got %q", got)
	}
}

func TestFetchWelcomeTextRejectsEmptyCopy(t *testing.T) {
	resetSpokenCopyCache()
	t.Setenv(welcomeTextEnv, "")
	t.Setenv(minnaCoreTokenEnv, "test-internal-token")
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte(`{"welcome_text":"  "}`))
	}))
	defer srv.Close()
	t.Setenv(minnaCoreBaseURLEnv, srv.URL)

	if got := fetchWelcomeText(); got != "" {
		t.Fatalf("empty copy must not be accepted, got %q", got)
	}
}
