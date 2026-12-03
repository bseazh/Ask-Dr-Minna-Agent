package api

// Spec 17 BE-2 unit tests: per-session streaming mode, trilingual language pin
// and the dual clone-voice routing, plus the public LiveKit URL preference.

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/cyberverse/server/internal/config"
	"github.com/cyberverse/server/internal/livekit"
	"github.com/cyberverse/server/internal/orchestrator"
	"github.com/cyberverse/server/internal/ws"
)

func TestNormalizeStreamingModeTable(t *testing.T) {
	cases := []struct {
		name      string
		mode      string
		audioOnly bool
		want      string
		wantErr   bool
	}{
		{"empty+audioOnly defaults to livekit", "", true, "livekit", false},
		{"empty+avatar stays orchestrator default", "", false, "", false},
		{"explicit livekit", "livekit", false, "livekit", false},
		{"explicit direct wins over audioOnly", "direct", true, "direct", false},
		{"bogus rejected", "bogus", true, "", true},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			got, err := normalizeStreamingMode(tc.mode, tc.audioOnly)
			if tc.wantErr {
				if err == nil {
					t.Fatalf("expected error for mode %q", tc.mode)
				}
				return
			}
			if err != nil {
				t.Fatalf("unexpected error: %v", err)
			}
			if got != tc.want {
				t.Fatalf("expected %q, got %q", tc.want, got)
			}
		})
	}
}

func TestTTSVoiceForLanguageTable(t *testing.T) {
	cases := []struct {
		language string
		want     string
	}{
		{"yue", "minna_yue_clone01"},
		{"zh-yue", "minna_yue_clone01"},
		{"Cantonese", "minna_yue_clone01"},
		{"zh-CN", "minna_cn_clone03"},
		{"zh", "minna_cn_clone03"},
		{"en", "minna_cn_clone03"},
		{"en-US", "minna_cn_clone03"},
		{"", "minna_cn_clone03"},
		{"klingon", "minna_cn_clone03"},
	}
	for _, tc := range cases {
		if got := ttsVoiceForLanguage(tc.language); got != tc.want {
			t.Errorf("ttsVoiceForLanguage(%q) = %q, want %q", tc.language, got, tc.want)
		}
	}
}

// newTrilingualRouter builds a router wired with a LiveKit config (public URL +
// working JWT credentials) and a real RoomManager pointed at a closed port: the
// token generation is local-only and must succeed, while the Bot dial-out
// fails fast without touching the network for real.
func newTrilingualRouter(t *testing.T, publicURL string) *Router {
	t.Helper()
	cfg := &config.Config{
		Server: config.ServerConfig{CORSOrigins: []string{"https://app.example.com"}},
	}
	cfg.LiveKit = config.LiveKitConfig{
		URL:       "ws://127.0.0.1:7880",
		PublicURL: publicURL,
		APIKey:    "devkey",
		APISecret: "devsecret-unsafe-for-tests",
	}
	inf := &fakeInferenceService{
		avatarInfo: nil, // pure-voice sessions carry no avatar runtime
	}
	hub := ws.NewHub()
	cs := newTestCharStore(t)
	mgr := orchestrator.NewSessionManager(4)
	orch := orchestrator.New(inf, hub, mgr, nil, cs)
	roomMgr := livekit.NewRoomManager("http://127.0.0.1:1", "devkey", "devsecret-unsafe-for-tests")
	return NewRouter(mgr, orch, hub, roomMgr, cfg, cs, "", "")
}

func postSession(r *Router, body string) *httptest.ResponseRecorder {
	req := httptest.NewRequest("POST", "/api/v1/sessions", strings.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	r.Handler().ServeHTTP(w, req)
	return w
}

func TestCreateSessionAudioOnlyDefaultsToLiveKit(t *testing.T) {
	r := newTrilingualRouter(t, "")
	w := postSession(r, `{"mode": "voice_llm", "avatar_enabled": false}`)
	if w.Code != http.StatusCreated {
		t.Fatalf("expected 201, got %d: %s", w.Code, w.Body.String())
	}
	var resp CreateSessionResponse
	json.NewDecoder(w.Body).Decode(&resp)
	if resp.StreamingMode != "livekit" {
		t.Fatalf("expected streaming_mode livekit for audio_only, got %q", resp.StreamingMode)
	}
	if resp.Language != "zh-CN" || resp.TTSVoice != "minna_cn_clone03" {
		t.Fatalf("expected default zh-CN voice, got language=%q voice=%q", resp.Language, resp.TTSVoice)
	}
}

func TestCreateSessionExplicitDirectStaysDirect(t *testing.T) {
	r := newTrilingualRouter(t, "")
	w := postSession(r, `{"mode": "voice_llm", "avatar_enabled": false, "streaming_mode": "direct"}`)
	if w.Code != http.StatusCreated {
		t.Fatalf("expected 201, got %d: %s", w.Code, w.Body.String())
	}
	var resp CreateSessionResponse
	json.NewDecoder(w.Body).Decode(&resp)
	if resp.StreamingMode != "direct" {
		t.Fatalf("expected explicit direct to win, got %q", resp.StreamingMode)
	}
	if resp.LiveKitURL != "" {
		t.Fatalf("direct mode must not emit a livekit_url, got %q", resp.LiveKitURL)
	}
}

func TestCreateSessionInvalidStreamingModeRejected(t *testing.T) {
	r := newTrilingualRouter(t, "")
	w := postSession(r, `{"mode": "voice_llm", "streaming_mode": "bogus"}`)
	if w.Code != http.StatusBadRequest {
		t.Fatalf("expected 400, got %d: %s", w.Code, w.Body.String())
	}
}

func TestCreateSessionTrilingualVoiceMatrix(t *testing.T) {
	cases := []struct {
		name      string
		body      string
		wantLang  string
		wantVoice string
	}{
		{"yue pins yue clone", `{"mode": "voice_llm", "language": "yue"}`, "yue", "minna_yue_clone01"},
		{"zh-CN pins cn clone", `{"mode": "voice_llm", "language": "zh-CN"}`, "zh-CN", "minna_cn_clone03"},
		{"en pins cn clone", `{"mode": "voice_llm", "language": "en"}`, "en", "minna_cn_clone03"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			r := newTrilingualRouter(t, "")
			w := postSession(r, tc.body)
			if w.Code != http.StatusCreated {
				t.Fatalf("expected 201, got %d: %s", w.Code, w.Body.String())
			}
			var resp CreateSessionResponse
			json.NewDecoder(w.Body).Decode(&resp)
			if resp.Language != tc.wantLang {
				t.Fatalf("expected language %q, got %q", tc.wantLang, resp.Language)
			}
			if resp.TTSVoice != tc.wantVoice {
				t.Fatalf("expected tts_voice %q, got %q", tc.wantVoice, resp.TTSVoice)
			}
		})
	}
}

func TestCreateSessionLiveKitURLPrefersPublicURL(t *testing.T) {
	const publicURL = "wss://call-minna.example.com/livekit"
	r := newTrilingualRouter(t, publicURL)
	w := postSession(r, `{"mode": "voice_llm", "avatar_enabled": false}`)
	if w.Code != http.StatusCreated {
		t.Fatalf("expected 201, got %d: %s", w.Code, w.Body.String())
	}
	var resp CreateSessionResponse
	json.NewDecoder(w.Body).Decode(&resp)
	if resp.LiveKitURL != publicURL {
		t.Fatalf("expected public livekit_url %q, got %q", publicURL, resp.LiveKitURL)
	}
	if resp.Token == "" {
		t.Fatal("expected a non-empty livekit token")
	}
}

func TestCreateSessionLiveKitURLFallsBackToIntranet(t *testing.T) {
	r := newTrilingualRouter(t, "")
	w := postSession(r, `{"mode": "voice_llm", "avatar_enabled": false}`)
	if w.Code != http.StatusCreated {
		t.Fatalf("expected 201, got %d: %s", w.Code, w.Body.String())
	}
	var resp CreateSessionResponse
	json.NewDecoder(w.Body).Decode(&resp)
	if resp.LiveKitURL != "ws://127.0.0.1:7880" {
		t.Fatalf("expected intra-host fallback, got %q", resp.LiveKitURL)
	}
}
