package api

import (
	"bytes"
	"mime/multipart"
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/cyberverse/server/internal/character"
)

func TestBaiduXilingOfflineVideoOptionsUseBaiduTTSParams(t *testing.T) {
	t.Setenv("BAIDU_XILING_OFFLINE_TTS_PERSON", "")
	t.Setenv("BAIDU_XILING_OFFLINE_TTS_LAN", "")
	t.Setenv("BAIDU_XILING_OFFLINE_TTS_SPEED", "")
	t.Setenv("BAIDU_XILING_OFFLINE_TTS_VOLUME", "")
	t.Setenv("BAIDU_XILING_OFFLINE_TTS_PITCH", "")

	req := newOfflineVideoMultipartRequest(t, "character-id", map[string]string{
		"tts_provider": "qwen",
		"tts_voice":    "Momo",
		"tts_person":   "baidu-person-1",
		"tts_lan":      "English",
		"tts_speed":    "7",
		"tts_volume":   "8",
		"tts_pitch":    "9",
	})

	options := baiduXilingOfflineVideoOptionsFromRequest(req, &character.Character{
		BaiduXiling: &character.BaiduXiling{Width: 720, Height: 406},
		OfflineVideoTTS: &character.OfflineVideoTTS{
			Provider: "qwen",
			Voice:    "Momo",
		},
	})
	if options.TTSPerson != "baidu-person-1" ||
		options.TTSLan != "English" ||
		options.TTSSpeed != "7" ||
		options.TTSVolume != "8" ||
		options.TTSPitch != "9" {
		t.Fatalf("expected Baidu TTS params to be preserved, got %+v", options)
	}
}

func TestBaiduXilingOfflineVideoOptionsDefaults(t *testing.T) {
	t.Setenv("BAIDU_XILING_OFFLINE_TTS_PERSON", "")
	t.Setenv("BAIDU_XILING_OFFLINE_TTS_LAN", "")
	t.Setenv("BAIDU_XILING_OFFLINE_TTS_SPEED", "")
	t.Setenv("BAIDU_XILING_OFFLINE_TTS_VOLUME", "")
	t.Setenv("BAIDU_XILING_OFFLINE_TTS_PITCH", "")
	t.Setenv("BAIDU_XILING_OFFLINE_TRANSPARENT", "")
	t.Setenv("BAIDU_XILING_OFFLINE_BACKGROUND_IMAGE_URL", "")
	t.Setenv("BAIDU_XILING_OFFLINE_CALLBACK_URL", "")

	req := newOfflineVideoMultipartRequest(t, "character-id", map[string]string{
		"text": "hello",
	})
	options := baiduXilingOfflineVideoOptionsFromRequest(req, &character.Character{
		BaiduXiling: &character.BaiduXiling{FigureID: "4016640", Width: 1080, Height: 1920},
	})
	if options.Width != 1080 || options.Height != 1920 || !options.Transparent {
		t.Fatalf("unexpected video options defaults: %+v", options)
	}
	if options.TTSPerson != "LMV_10578" || options.TTSSpeed != "5" || options.TTSVolume != "5" || options.TTSPitch != "5" {
		t.Fatalf("unexpected TTS defaults: %+v", options)
	}
	if options.BackgroundImageURL != defaultBaiduXilingOfflineBackgroundImageURL {
		t.Fatalf("unexpected backgroundImageUrl default: %q", options.BackgroundImageURL)
	}
}

func newOfflineVideoMultipartRequest(t *testing.T, characterID string, fields map[string]string) *http.Request {
	t.Helper()
	var body bytes.Buffer
	writer := multipart.NewWriter(&body)
	for key, value := range fields {
		if err := writer.WriteField(key, value); err != nil {
			t.Fatal(err)
		}
	}
	if err := writer.Close(); err != nil {
		t.Fatal(err)
	}
	req := httptest.NewRequest(http.MethodPost, "/api/v1/characters/"+characterID+"/offline-videos", &body)
	req.Header.Set("Content-Type", writer.FormDataContentType())
	return req
}
