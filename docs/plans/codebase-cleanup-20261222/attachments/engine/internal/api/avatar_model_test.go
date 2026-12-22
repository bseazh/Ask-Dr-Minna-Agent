package api

// Focused regression tests for the Baidu Xiling H5 session payload (a red
// line of the 2026-12 cleanup): mode/transport contract, the figure preview
// video doubling as the standby video, the thumbnail standby fallback, and
// the H5 credential gate. The realtime avatar runtime they used to exercise
// is retired; the tests that covered it are gone with it.

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/cyberverse/server/internal/character"
	"github.com/cyberverse/server/internal/config"
	"github.com/cyberverse/server/internal/inference"
	"github.com/cyberverse/server/internal/orchestrator"
	"github.com/cyberverse/server/internal/ws"
)

// fakeInferenceService satisfies the engine's inference port. Only the
// health check survives the cleanup, so the fake is one method.
type fakeInferenceService struct {
	err error
}

var _ inference.InferenceService = (*fakeInferenceService)(nil)

func (f *fakeInferenceService) HealthCheck(_ context.Context) error {
	return f.err
}

// newBaiduSessionTestRouter builds a router wired for Baidu session tests:
// a real config, an empty character store, and no room manager (the room
// setup guard keeps create-session working without LiveKit credentials).
func newBaiduSessionTestRouter(t *testing.T) (*Router, *character.Store) {
	t.Helper()

	root := t.TempDir()
	configPath := filepath.Join(root, "cyberverse_config.yaml")
	configYAML := `server:
  host: "0.0.0.0"
  http_port: 8080
  grpc_port: 50051
`
	if err := os.WriteFile(configPath, []byte(configYAML), 0644); err != nil {
		t.Fatal(err)
	}
	cfg, err := config.Load(configPath)
	if err != nil {
		t.Fatal(err)
	}
	charStore, err := character.NewStore(filepath.Join(root, "characters"))
	if err != nil {
		t.Fatal(err)
	}
	inf := &fakeInferenceService{}
	sessionMgr := orchestrator.NewSessionManager(4)
	orch := orchestrator.New(inf, ws.NewHub(), sessionMgr, cfg.Pipeline)
	return NewRouter(sessionMgr, orch, ws.NewHub(), nil, cfg, charStore, "", configPath), charStore
}

func postJSONSession(r *Router, body string) *httptest.ResponseRecorder {
	req := httptest.NewRequest("POST", "/api/v1/sessions", strings.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	r.Handler().ServeHTTP(w, req)
	return w
}

func TestCreateSessionBaiduCharacterReturnsH5AudioConfig(t *testing.T) {
	t.Setenv("BAIDU_XILING_APP_ID", "app-id")
	t.Setenv("BAIDU_XILING_APP_KEY", "app-key")
	r, charStore := newBaiduSessionTestRouter(t)
	char, err := charStore.Create(&character.Character{
		Name:          "Baidu Character",
		AvatarBackend: character.AvatarBackendBaiduXiling,
		BaiduXiling: &character.BaiduXiling{
			FigureID:        "figure-1",
			PreviewVideoURL: "https://example.com/baidu-preview.mp4",
			ThumbnailURL:    "https://example.com/baidu-thumb.png",
			Width:           1920,
			Height:          1080,
		},
		VoiceType: "温柔文雅",
	})
	if err != nil {
		t.Fatal(err)
	}

	w := postJSONSession(r, `{"mode":"standard","character_id":"`+char.ID+`"}`)
	if w.Code != http.StatusCreated {
		t.Fatalf("expected 201, got %d: %s", w.Code, w.Body.String())
	}
	var resp CreateSessionResponse
	if err := json.NewDecoder(w.Body).Decode(&resp); err != nil {
		t.Fatal(err)
	}
	if resp.Mode != "standard" {
		t.Fatalf("expected Baidu Xiling session to keep the standard mode, got %q", resp.Mode)
	}
	if resp.StreamingMode != "livekit" {
		t.Fatalf("expected every session to ride livekit, got %q", resp.StreamingMode)
	}
	if resp.BaiduXiling == nil {
		t.Fatal("expected Baidu H5 config")
	}
	if resp.AudioInput == nil || !resp.AudioInput.Enabled {
		t.Fatalf("expected audio_input.enabled for Baidu standard session, got %+v", resp.AudioInput)
	}
	// Red line: the figure preview video is the standby video.
	if resp.IdleVideoURL != "https://example.com/baidu-preview.mp4" {
		t.Fatalf("expected Baidu preview video as standby, got %q", resp.IdleVideoURL)
	}
	if len(resp.IdleVideoURLs) != 1 || resp.IdleVideoURLs[0] != resp.IdleVideoURL {
		t.Fatalf("expected Baidu preview video URLs, got %+v", resp.IdleVideoURLs)
	}
	if resp.IdleImageURL != "https://example.com/baidu-thumb.png" {
		t.Fatalf("expected Baidu thumbnail as standby image, got %q", resp.IdleImageURL)
	}
}

func TestCreateSessionBaiduCharacterFallsBackToThumbnailStandby(t *testing.T) {
	t.Setenv("BAIDU_XILING_APP_ID", "app-id")
	t.Setenv("BAIDU_XILING_APP_KEY", "app-key")
	r, charStore := newBaiduSessionTestRouter(t)
	char, err := charStore.Create(&character.Character{
		Name:          "Baidu Character",
		AvatarBackend: character.AvatarBackendBaiduXiling,
		BaiduXiling: &character.BaiduXiling{
			FigureID:     "figure-1",
			ThumbnailURL: "https://example.com/baidu-thumb.png",
			Width:        1920,
			Height:       1080,
		},
		VoiceType: "温柔文雅",
	})
	if err != nil {
		t.Fatal(err)
	}

	w := postJSONSession(r, `{"mode":"standard","character_id":"`+char.ID+`"}`)
	if w.Code != http.StatusCreated {
		t.Fatalf("expected 201, got %d: %s", w.Code, w.Body.String())
	}
	var resp CreateSessionResponse
	if err := json.NewDecoder(w.Body).Decode(&resp); err != nil {
		t.Fatal(err)
	}
	if resp.IdleVideoURL != "" || len(resp.IdleVideoURLs) != 0 {
		t.Fatalf("expected no Baidu standby video without preview URL, got %q %+v", resp.IdleVideoURL, resp.IdleVideoURLs)
	}
	if resp.IdleImageURL != "https://example.com/baidu-thumb.png" {
		t.Fatalf("expected Baidu thumbnail as standby image, got %q", resp.IdleImageURL)
	}
	if resp.BaiduXiling == nil {
		t.Fatal("expected Baidu Xiling session config")
	}
}

func TestCreateSessionBaiduCharacterRequiresH5Credentials(t *testing.T) {
	t.Setenv("BAIDU_XILING_APP_ID", "")
	t.Setenv("BAIDU_XILING_APP_KEY", "")
	charStore, err := character.NewStore(filepath.Join(t.TempDir(), "characters"))
	if err != nil {
		t.Fatal(err)
	}
	char, err := charStore.Create(&character.Character{
		Name:          "Baidu Runtime",
		AvatarBackend: character.AvatarBackendBaiduXiling,
		BaiduXiling:   &character.BaiduXiling{FigureID: "figure-1", ThumbnailURL: "https://example.com/thumb.png"},
		VoiceType:     "温柔文雅",
	})
	if err != nil {
		t.Fatal(err)
	}

	inf := &fakeInferenceService{}
	mgr := orchestrator.NewSessionManager(4)
	orch := orchestrator.New(inf, nil, mgr, config.PipelineConfig{})
	r := NewRouter(mgr, orch, nil, nil, nil, charStore, "", "")

	w := postJSONSession(r, `{"mode":"standard","character_id":"`+char.ID+`"}`)
	if w.Code != http.StatusServiceUnavailable {
		t.Fatalf("expected 503, got %d: %s", w.Code, w.Body.String())
	}
	if !strings.Contains(w.Body.String(), "Baidu Xiling credentials are not configured") {
		t.Fatalf("expected credential error, got %s", w.Body.String())
	}
}
