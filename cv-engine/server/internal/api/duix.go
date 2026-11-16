package api

import (
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"net/http"
	"net/url"
	"os"
	"strings"
	"time"

	"github.com/cyberverse/server/internal/character"
	"github.com/cyberverse/server/internal/orchestrator"
)

// Duix (硅基智能国际版 duix.com) integration. The H5 SDK runs entirely in the
// browser; this server only mints the JWT sign (appKey never leaves the
// server), serves the per-turn TTS audio files the SDK is asked to speak, and
// best-effort closes remote sessions on hangup.

const (
	duixDefaultPlatform  = "duix.com"
	duixDefaultAPIBase   = "https://app.duix.ai/duix-openapi-v2/sdk/v2"
	duixSignTTL          = time.Hour
	duixSessionStopRetry = 1
)

type duixSessionConfig struct {
	Sign           string `json:"sign"`
	AppID          string `json:"app_id"`
	ConversationID string `json:"conversation_id"`
	Platform       string `json:"platform"`
	AvatarName     string `json:"avatar_name,omitempty"`
}

func duixAppCredentials() (string, string, bool) {
	appID := strings.TrimSpace(os.Getenv("DUIX_APP_ID"))
	appKey := strings.TrimSpace(os.Getenv("DUIX_APP_KEY"))
	return appID, appKey, appID != "" && appKey != ""
}

func duixAPIBase() string {
	base := strings.TrimRight(strings.TrimSpace(os.Getenv("DUIX_API_BASE")), "/")
	if base == "" {
		base = duixDefaultAPIBase
	}
	return base
}

// duixSignToken mints the JWT (HMAC256, claims appId/iat/exp) the H5 SDK
// expects as its init({sign}) parameter.
func duixSignToken(appID, appKey string, ttl time.Duration) string {
	now := time.Now()
	header := base64.RawURLEncoding.EncodeToString([]byte(`{"alg":"HS256","typ":"JWT"}`))
	claims, err := json.Marshal(map[string]any{
		"appId": appID,
		"iat":   now.Unix(),
		"exp":   now.Add(ttl).Unix(),
	})
	if err != nil {
		claims = []byte(fmt.Sprintf(`{"appId":%q,"iat":%d}`, appID, now.Unix()))
	}
	payload := base64.RawURLEncoding.EncodeToString(claims)
	mac := hmac.New(sha256.New, []byte(appKey))
	_, _ = mac.Write([]byte(header + "." + payload))
	signature := base64.RawURLEncoding.EncodeToString(mac.Sum(nil))
	return header + "." + payload + "." + signature
}

func buildDuixSessionConfig(c *character.Character) (*duixSessionConfig, error) {
	if c == nil || c.Duix == nil || strings.TrimSpace(c.Duix.ConversationID) == "" {
		return nil, fmt.Errorf("Duix conversation_id is required (copy it from the duix.com avatar card)")
	}
	appID, appKey, ok := duixAppCredentials()
	if !ok {
		return nil, fmt.Errorf("Duix credentials are not configured (DUIX_APP_ID / DUIX_APP_KEY)")
	}
	return &duixSessionConfig{
		Sign:           duixSignToken(appID, appKey, duixSignTTL),
		AppID:          appID,
		ConversationID: strings.TrimSpace(c.Duix.ConversationID),
		Platform:       duixDefaultPlatform,
		AvatarName:     strings.TrimSpace(c.Duix.AvatarName),
	}, nil
}

// handleGetDuixAudio serves the per-turn TTS WAV files the Duix SDK is asked
// to speak. Files live in a temp dir keyed by random filenames; stale files
// are pruned opportunistically.
func (r *Router) handleGetDuixAudio(w http.ResponseWriter, req *http.Request) {
	sessionID := strings.TrimSpace(req.PathValue("id"))
	filename := strings.TrimSpace(req.PathValue("filename"))
	if sessionID == "" || filename == "" {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "session id and filename are required"})
		return
	}
	if strings.Contains(filename, "/") || strings.Contains(filename, "\\") || strings.Contains(filename, "..") {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "invalid filename"})
		return
	}
	path, err := orchestrator.DuixAudioFilePath(filename)
	if err != nil {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: err.Error()})
		return
	}
	w.Header().Set("Content-Type", "audio/wav")
	w.Header().Set("Cache-Control", "no-store")
	http.ServeFile(w, req, path)
}

// duixStopRemoteSession best-effort closes the remote Duix session so the
// app's concurrency slot is released even if the browser vanished without
// calling SDK stop(). uuid is the sessionId reported by the SDK start-complete
// event; without it the remote session cannot be addressed, so this is a no-op.
func duixStopRemoteSession(ctx context.Context, uuid string) error {
	uuid = strings.TrimSpace(uuid)
	if uuid == "" {
		return nil
	}
	appID, appKey, ok := duixAppCredentials()
	if !ok {
		return fmt.Errorf("Duix credentials are not configured")
	}
	target := duixAPIBase() + "/sessionStop?uuid=" + url.QueryEscape(uuid)
	var lastErr error
	for attempt := 0; attempt <= duixSessionStopRetry; attempt++ {
		httpReq, err := http.NewRequestWithContext(ctx, http.MethodGet, target, nil)
		if err != nil {
			return err
		}
		httpReq.Header.Set("token", duixSignToken(appID, appKey, 5*time.Minute))
		resp, err := http.DefaultClient.Do(httpReq)
		if err != nil {
			lastErr = err
		} else {
			defer resp.Body.Close()
			if resp.StatusCode >= 200 && resp.StatusCode < 300 {
				return nil
			}
			lastErr = fmt.Errorf("Duix sessionStop failed: HTTP %d", resp.StatusCode)
		}
		if attempt < duixSessionStopRetry {
			select {
			case <-ctx.Done():
				return ctx.Err()
			case <-time.After(500 * time.Millisecond):
			}
		}
	}
	return lastErr
}
