package api

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"os"
	"strings"
	"time"
)

// anamAPIBaseURL is the default Anam API base. Override with ANAM_API_BASE.
const anamAPIBaseURL = "https://api.anam.ai"

// anamSessionTokenResponse mirrors the subset of the Anam session-token
// response the browser SDK needs.
type anamSessionTokenResponse struct {
	SessionToken string `json:"sessionToken"`
}

type anamSessionTokenRequest struct {
	PersonaConfig anamPersonaConfig `json:"personaConfig"`
}

type anamPersonaConfig struct {
	AvatarID               string `json:"avatarId"`
	AvatarModel            string `json:"avatarModel,omitempty"`
	EnableAudioPassthrough bool   `json:"enableAudioPassthrough"`
}

type anamAPIError struct {
	Error   string `json:"error"`
	Message string `json:"message,omitempty"`
}

// mintAnamSessionToken calls the Anam API to mint a browser session token
// bound to the audio-passthrough persona config. The ANAM_API_KEY must be
// present in the environment (injected server-side only, never shipped to
// the browser).
func mintAnamSessionToken(ctx context.Context, avatarID string, avatarModel string) (string, error) {
	apiKey := strings.TrimSpace(os.Getenv("ANAM_API_KEY"))
	if apiKey == "" {
		return "", errors.New("ANAM_API_KEY is not configured")
	}
	if avatarModel == "" {
		avatarModel = "cara-4"
	}
	base := strings.TrimRight(strings.TrimSpace(os.Getenv("ANAM_API_BASE")), "/")
	if base == "" {
		base = anamAPIBaseURL
	}

	payload, err := json.Marshal(anamSessionTokenRequest{
		PersonaConfig: anamPersonaConfig{
			AvatarID:               avatarID,
			AvatarModel:            avatarModel,
			EnableAudioPassthrough: true,
		},
	})
	if err != nil {
		return "", fmt.Errorf("marshal anam session request: %w", err)
	}

	req, err := http.NewRequestWithContext(ctx, http.MethodPost, base+"/v1/auth/session-token", strings.NewReader(string(payload)))
	if err != nil {
		return "", fmt.Errorf("build anam session request: %w", err)
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+apiKey)

	client := &http.Client{Timeout: 20 * time.Second}
	resp, err := client.Do(req)
	if err != nil {
		return "", fmt.Errorf("call anam session-token: %w", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		var apiErr anamAPIError
		if json.NewDecoder(resp.Body).Decode(&apiErr) == nil && apiErr.Error != "" {
			return "", fmt.Errorf("anam session-token failed (%d): %s", resp.StatusCode, apiErr.Error)
		}
		return "", fmt.Errorf("anam session-token failed with status %d", resp.StatusCode)
	}

	var token anamSessionTokenResponse
	if err := json.NewDecoder(resp.Body).Decode(&token); err != nil {
		return "", fmt.Errorf("decode anam session-token response: %w", err)
	}
	if strings.TrimSpace(token.SessionToken) == "" {
		return "", errors.New("anam session-token response missing sessionToken")
	}
	return token.SessionToken, nil
}

// handleCreateAnamSessionToken mints an Anam session token for an existing
// engine session. The session must already exist and reference an Anam
// character; the token is bound to that character's avatar config.
func (r *Router) handleCreateAnamSessionToken(w http.ResponseWriter, req *http.Request) {
	id := req.PathValue("id")
	session, err := r.sessionMgr.Get(id)
	if err != nil || session == nil {
		writeJSON(w, http.StatusNotFound, ErrorResponse{Error: "session not found"})
		return
	}
	if r.charStore == nil || session.CharacterID == "" {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "session has no character"})
		return
	}
	ch, err := r.charStore.Get(session.CharacterID)
	if err != nil {
		writeJSON(w, http.StatusNotFound, ErrorResponse{Error: "character not found"})
		return
	}
	if ch.AvatarBackend != "anam" || ch.Anam == nil || strings.TrimSpace(ch.Anam.AvatarID) == "" {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "character is not configured for Anam"})
		return
	}

	ctx, cancel := context.WithTimeout(req.Context(), 30*time.Second)
	defer cancel()
	token, err := mintAnamSessionToken(ctx, ch.Anam.AvatarID, ch.Anam.AvatarModel)
	if err != nil {
		writeJSON(w, http.StatusBadGateway, ErrorResponse{Error: err.Error()})
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"session_token": token})
}
