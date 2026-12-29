package api

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"net/http"
	"os"
	"strconv"
	"strings"
	"time"

	"github.com/google/uuid"

	"github.com/cyberverse/server/internal/character"
	"github.com/cyberverse/server/internal/config"
	"github.com/cyberverse/server/internal/livekit"
	"github.com/cyberverse/server/internal/orchestrator"
	"github.com/cyberverse/server/internal/ws"
)

type CreateSessionRequest struct {
	Mode        string `json:"mode"`         // only "standard" is accepted (the omni pipeline is retired)
	CharacterID string `json:"character_id"` // which character this session is for
	// AvatarEnabled explicitly requests the pure-voice pipeline (Spec 15 T1.2).
	// nil = unset (server default); false = audio-only realtime voice chat:
	// never provisions an external avatar room (Baidu Xiling / Anam), skips
	// idle-video work and the avatar-model capability check, and reports
	// avatar_enabled=false back so the parent funnel stays free of avatar costs.
	AvatarEnabled *bool `json:"avatar_enabled,omitempty"`
	// Language pins TTS synthesis language for the whole session.
	// Accepted: "zh-CN" (default) | "yue" | "en" (plus legacy zh/en aliases).
	Language string `json:"language,omitempty"`
	// StreamingMode pins the media transport; only "livekit" is accepted
	// (Spec 17 L2 voice — the direct WebRTC transport is retired).
	StreamingMode string `json:"streaming_mode,omitempty"`
	// SpeakingStyle pins the TTS emotion for the whole session, e.g. "happy",
	// "happy:70" or "none" (clears). Empty falls back to the character default.
	SpeakingStyle string `json:"speaking_style,omitempty"`
	// SpeechRate pins the TTS speaking rate for the whole session, e.g. "1.1"
	// (MiniMax voice_setting.speed, 0.5-2.0). Empty falls back to the
	// character default.
	SpeechRate string `json:"speech_rate,omitempty"`
	// ConversationID (Phase 6 / FR-019): the parent funnel's session-center
	// conversation id, forwarded verbatim into the LiveKit participant
	// metadata so the Python voice-agent can report the ledger lifecycle
	// (first-utterance / tick / finish) against the SAME conversation row the
	// page admitted. It is a pointer, not an identity: the voice-agent
	// verifies ownership server-side (session center owner lookup) before any
	// ledger effect, so a spoofed value resolves to nothing.
	ConversationID string `json:"conversation_id,omitempty"`
	// Parent identity for the Wave 3 minna-core billing hooks (Spec 05-L3).
	// Set by the parent funnel (CallPrepPage -> startEngineL3Call); when empty
	// the hooks stay silent for this session (no ledger writes).
	ParentUserID   string `json:"parent_user_id,omitempty"`
	ParentSchoolID string `json:"parent_school_id,omitempty"`
}

type CreateSessionResponse struct {
	SessionID     string                    `json:"session_id"`
	Mode          string                    `json:"mode"`
	StreamingMode  string                    `json:"streaming_mode"`
	AvatarEnabled  bool                      `json:"avatar_enabled"`
	AvatarProvider string                    `json:"avatar_provider,omitempty"`
	IdleStrategy   string                    `json:"idle_strategy"`
	AudioInput    *AudioInputResponse       `json:"audio_input,omitempty"`
	BaiduXiling   *baiduXilingSessionConfig `json:"baidu_xiling,omitempty"`
	LiveKitURL    string                    `json:"livekit_url,omitempty"`
	Token         string                    `json:"livekit_token,omitempty"`
	// Language echoes the session-pinned language ("zh-CN"/"yue"/"en").
	Language string `json:"language,omitempty"`
	// TTSVoice is the MiniMax clone voice routed for this session's language
	// (minna_cn_clone03 for zh-CN/en, minna_yue_clone01 for yue).
	TTSVoice      string   `json:"tts_voice,omitempty"`
	IdleVideoURL  string   `json:"idle_video_url,omitempty"`
	IdleVideoURLs []string `json:"idle_video_urls,omitempty"`
	IdleImageURL  string   `json:"idle_image_url,omitempty"`
	Warnings      []string `json:"warnings,omitempty"`
}

type AudioInputResponse struct {
	Enabled bool `json:"enabled"`
}

type SendMessageRequest struct {
	Text string `json:"text"`
}

type ErrorResponse struct {
	Error string `json:"error"`
}

func modeString(mode orchestrator.PipelineMode) string {
	if mode == orchestrator.ModeStandard {
		return "standard"
	}
	return "omni"
}

// normalizeSessionLanguage maps UI language picks to TTS language tags.
// Accepts zh/mandarin, yue/cantonese, en/english; empty/unknown means auto-detect.
func normalizeSessionLanguage(lang string) string {
	switch strings.ToLower(strings.TrimSpace(lang)) {
	case "zh", "zh-cn", "mandarin", "chinese":
		return "zh"
	case "yue", "zh-yue", "cantonese":
		return "yue"
	case "en", "en-us", "english":
		return "en"
	default:
		return ""
	}
}

// Spec 17 BE-2: canonical trilingual picks for the parent funnel.
const (
	sessionLanguageDefault = "zh-CN"
	sessionLanguageYue     = "yue"
	sessionLanguageEn      = "en"

	voiceCloneCN = "minna_cn_clone03"
	voiceCloneYU = "minna_yue_clone01"

	streamingModeLiveKit = "livekit"
)

// normalizeStreamingMode validates the per-session media transport. Every
// session rides LiveKit: "" and "livekit" are accepted, anything else (the
// retired "direct" included) is rejected so typos fail loudly.
func normalizeStreamingMode(mode string) (string, error) {
	switch strings.ToLower(strings.TrimSpace(mode)) {
	case "", streamingModeLiveKit:
		return streamingModeLiveKit, nil
	default:
		return "", fmt.Errorf("streaming_mode must be \"livekit\", got %q", mode)
	}
}

// ttsVoiceForLanguage routes the session language to the product-final clone
// voice (Spec 17): Cantonese gets its own clone, Mandarin and English share
// the zh-CN clone.
func ttsVoiceForLanguage(language string) string {
	if normalizeSessionLanguage(language) == "yue" {
		return voiceCloneYU
	}
	return voiceCloneCN
}

// normalizeSpeakingStyle validates the per-session TTS emotion override.
// Accepted: "" (unset), "none" (clears), "<emotion>" or "<emotion>:<0-100>"
// with emotion in the MiniMax tag set; anything else is rejected so typos
// fail loudly instead of silently altering the voice.
func normalizeSpeakingStyle(style string) (string, error) {
	style = strings.ToLower(strings.TrimSpace(style))
	if style == "" || style == "none" {
		return style, nil
	}
	tag, level, _ := strings.Cut(style, ":")
	switch tag {
	case "happy", "sad", "angry", "fearful", "disgusted", "surprised", "neutral":
	default:
		return "", fmt.Errorf("unsupported speaking_style emotion: %q", tag)
	}
	if level == "" {
		return tag, nil
	}
	n, err := strconv.Atoi(level)
	if err != nil || n < 0 || n > 100 {
		return "", fmt.Errorf("speaking_style intensity must be 0-100, got %q", level)
	}
	return tag + ":" + level, nil
}

// normalizeSpeechRate validates the per-session TTS rate override.
// Accepted: "" (unset), "auto" (unset), or a number in [0.5, 2.0]; anything
// else is rejected so typos fail loudly instead of silently altering the voice.
func normalizeSpeechRate(rate string) (float64, error) {
	rate = strings.ToLower(strings.TrimSpace(rate))
	if rate == "" || rate == "auto" {
		return 0, nil
	}
	value, err := strconv.ParseFloat(rate, 64)
	if err != nil || value < 0.5 || value > 2.0 {
		return 0, fmt.Errorf("speech_rate must be a number between 0.5 and 2.0, got %q", rate)
	}
	return value, nil
}

func parsePipelineMode(modeName string) orchestrator.PipelineMode {
	if strings.TrimSpace(modeName) == "standard" {
		return orchestrator.ModeStandard
	}
	return orchestrator.ModeOmni
}

func (r *Router) audioInputResponseForSession(session *orchestrator.Session) *AudioInputResponse {
	if session == nil {
		return nil
	}
	return &AudioInputResponse{Enabled: r.orch != nil}
}

func (r *Router) handleHealth(w http.ResponseWriter, req *http.Request) {
	inferenceErr := r.inferenceHealthError(req.Context())
	connected := inferenceErr == nil
	status := "ok"
	errorMessage := ""
	if !connected {
		status = "error"
		errorMessage = inferenceErr.Error()
	}

	payload := map[string]any{
		"status":              status,
		"sessions":            r.sessionMgr.Count(),
		"inference_connected": connected,
		"error":               errorMessage,
	}
	if body, err := json.Marshal(payload); err == nil {
		log.Printf("[health] GET /api/v1/health response: %s", body)
	}

	writeJSON(w, http.StatusOK, payload)
}

func (r *Router) handleCreateSession(w http.ResponseWriter, req *http.Request) {
	var body CreateSessionRequest
	if err := json.NewDecoder(req.Body).Decode(&body); err != nil {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "invalid JSON: " + err.Error()})
		return
	}

	// The omni realtime pipeline was removed in the 2026-12 cleanup; only the
	// standard mode exists (the voice-agent owns every turn).
	modeName := body.Mode
	if modeName == "" && r.cfg != nil {
		modeName = r.cfg.Pipeline.DefaultMode
	}
	if modeName != "standard" {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "only the standard pipeline mode is supported"})
		return
	}
	mode := parsePipelineMode(modeName)

	// Validate the style override before any session is created so a bad
	// payload cannot leave an orphan session behind.
	sessionStyle, styleErr := normalizeSpeakingStyle(body.SpeakingStyle)
	if styleErr != nil {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: styleErr.Error()})
		return
	}
	sessionRate, rateErr := normalizeSpeechRate(body.SpeechRate)
	if rateErr != nil {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: rateErr.Error()})
		return
	}
	// Spec 17 BE-2: validate the transport override before any session is
	// created so a bad payload cannot leave an orphan session behind.
	audioOnly := body.AvatarEnabled != nil && !*body.AvatarEnabled
	sessionStreamingMode, streamErr := normalizeStreamingMode(body.StreamingMode)
	if streamErr != nil {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: streamErr.Error()})
		return
	}
	// The parent funnel always runs a pinned language: empty means zh-CN, and
	// unknown tags fall back to zh-CN instead of a silent auto-detect.
	sessionLanguage := strings.TrimSpace(body.Language)
	if normalizeSessionLanguage(sessionLanguage) == "" {
		sessionLanguage = sessionLanguageDefault
	}

	var sessionCharacter *character.Character
	if r.charStore != nil && body.CharacterID != "" {
		if ch, err := r.charStore.Get(body.CharacterID); err == nil {
			sessionCharacter = ch
		}
	}

	// FR-005 (decision D-18, transition design): the parent funnel proves WHO
	// it is server-side. The engine forwards the bearer token to the business
	// API and binds ONLY the identity the verification returns; parent identity
	// fields in the request body are never trusted. Gated on requests that
	// present themselves as the parent funnel (any parent identity field or an
	// Authorization header) — legacy/upstream funnels stay token-free so the
	// existing pages and tests keep working, and they carry no ledger identity
	// (hooks stay silent). The residual hole — an anonymous direct engine call
	// for the paid avatar character — closes when the engine stops offering a
	// public create-session entry in Phase 6 (voice unification).
	authzHeader := strings.TrimSpace(req.Header.Get("Authorization"))
	claimsParentFunnel := body.ParentUserID != "" || body.ParentSchoolID != "" || authzHeader != ""
	if claimsParentFunnel {
		userID, schoolID, idErr := r.verifyParentIdentity(authzHeader)
		if idErr != nil {
			var idErrHTTP *identityVerifyHTTPError
			status := http.StatusUnauthorized
			if errors.As(idErr, &idErrHTTP) {
				status = idErrHTTP.status
			}
			log.Printf("[identity] parent identity verification failed for character %s: %v", body.CharacterID, idErr)
			writeJSON(w, status, ErrorResponse{Error: "parent identity verification failed"})
			return
		}
		body.ParentUserID, body.ParentSchoolID = userID, schoolID
	}

	if sessionCharacter != nil && sessionCharacter.AvatarBackend == character.AvatarBackendBaiduXiling {
		if sessionCharacter.BaiduXiling == nil || strings.TrimSpace(sessionCharacter.BaiduXiling.FigureID) == "" {
			writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "Baidu Xiling figure_id is required"})
			return
		}
	}
	isBaiduXilingCharacter := sessionCharacter != nil && sessionCharacter.AvatarBackend == character.AvatarBackendBaiduXiling
	isExternalAvatarCharacter := isBaiduXilingCharacter

	sessionID := uuid.New().String()
	session, err := r.sessionMgr.Create(sessionID, mode, body.CharacterID)
	if err != nil {
		status := http.StatusInternalServerError
		if err == orchestrator.ErrMaxSessions {
			status = http.StatusServiceUnavailable
		}
		writeJSON(w, status, ErrorResponse{Error: err.Error()})
		return
	}
	if lang := normalizeSessionLanguage(sessionLanguage); lang != "" {
		session.Language = lang
	}
	if sessionStreamingMode != "" {
		session.StreamingMode = sessionStreamingMode
	}
	// Spec 17 BE-2: pin the clone voice per session language so every TTS
	// synthesis in this session (voice/text/avatar funnels) locks one voice.
	session.TTSVoice = ttsVoiceForLanguage(sessionLanguage)
	if sessionStyle != "" {
		session.SpeakingStyle = sessionStyle
	}
	if sessionRate > 0 {
		session.SpeechRate = sessionRate
	}
	// Wave 3 (Spec 05-L3): bind the minna-core ledger identity so the
	// admit/first-utterance/pause/resume/finish hooks bill the right parent.
	// No identity -> hooks stay silent for this session.
	if body.ParentUserID != "" {
		orchestrator.SetMinnaCoreIdentity(sessionID, body.ParentUserID, body.ParentSchoolID)
	}

	resp := CreateSessionResponse{
		SessionID:     sessionID,
		Mode:          modeString(mode),
		IdleStrategy:  config.AvatarIdleStrategyCachedVideo,
		Language:      sessionLanguage,
		TTSVoice:      session.TTSVoice,
		StreamingMode: sessionStreamingMode,
	}
	if r.orch != nil {
		resp.IdleStrategy = r.orch.AvatarIdleStrategy()
		if !r.orch.AvatarEnabled() {
			resp.IdleStrategy = config.AvatarIdleStrategyCachedVideo
		}
	} else if r.cfg != nil {
		resp.IdleStrategy = r.cfg.AvatarIdleStrategy()
		if !r.cfg.AvatarEnabled() {
			resp.IdleStrategy = config.AvatarIdleStrategyCachedVideo
		}
	}
	resp.AudioInput = r.audioInputResponseForSession(session)

	if audioOnly && isExternalAvatarCharacter {
		// Spec 15 T1.2: the caller asked for voice-only; a character
		// misconfigured to an external avatar backend must not silently
		// provision a paid avatar room. Suppress it and say so.
		resp.Warnings = append(resp.Warnings, "avatar_enabled=false: external avatar room suppressed (pure voice mode)")
		log.Printf("audio-only session %s suppresses external avatar room for character %s", sessionID, body.CharacterID)
	}
	if isBaiduXilingCharacter && !audioOnly {
		avatarProvider := strings.ToLower(strings.TrimSpace(os.Getenv("AVATAR_PROVIDER")))
		if avatarProvider == "anam_sfu" {
			// Server-side Anam over LiveKit SFU: voice-agent attaches
			// livekit.plugins.anam.AvatarSession and publishes 768x1152 video + audio.
			session.AvatarProvider = "anam_sfu"
			resp.AvatarProvider = "anam_sfu"
			resp.BaiduXiling = &baiduXilingSessionConfig{
				FigureID:         "anam-sfu",
				Width:            768,
				Height:           1152,
				AudioSampleRate:  16000,
				AudioMaxPCMBytes: 48000,
			}
		} else {
			baiduConfig, err := buildBaiduXilingSessionConfig(sessionCharacter)
			if err != nil {
				writeJSON(w, http.StatusServiceUnavailable, ErrorResponse{Error: err.Error()})
				return
			}
			session.AvatarProvider = "baidu_xiling"
			resp.AvatarProvider = "baidu_xiling"
			resp.BaiduXiling = baiduConfig
		}
		resp.IdleImageURL = characterStandbyImageURL(sessionCharacter)
		// The figure's own preview video doubles as the standby video.
		resp.IdleVideoURLs = baiduXilingPreviewVideoURLs(sessionCharacter)
		if len(resp.IdleVideoURLs) > 0 {
			resp.IdleVideoURL = resp.IdleVideoURLs[0]
		}
	} else if !audioOnly && body.CharacterID != "" && (sessionCharacter == nil || sessionCharacter.AvatarBackend == character.AvatarBackendLocalImage) {
		// Local-image characters keep their static standby image. The cached
		// idle videos came from the retired realtime avatar and are no longer
		// generated, so no idle_video_url is reported for them any more.
		if char, err := r.charStore.Get(body.CharacterID); err == nil {
			resp.IdleImageURL = characterStandbyImageURL(char)
		}
	}

	// Mint the LiveKit token and create the room if the orchestrator is available
	if r.orch != nil {
		resp.StreamingMode = sessionStreamingMode
		// Pure-voice sessions report the truth: no avatar runtime is attached.
		resp.AvatarEnabled = !audioOnly && r.orch.AvatarEnabled()
		setupMediaPeer := resp.AudioInput != nil && resp.AudioInput.Enabled
		if setupMediaPeer {
			// Browsers dial the public Caddy entry; the token carries the
			// session id + language (+ conversation id) for the voice-agent.
			if r.roomMgr != nil && r.cfg != nil {
				roomName := livekit.RoomName(sessionID)
				// Phase 6 (FR-019): forward the session-center conversation id
				// so the voice-agent reports the ledger lifecycle against the
				// SAME conversation row the page admitted (cross-channel
				// continuity). Pointer, not identity — the voice-agent
				// verifies the owner server-side before any ledger effect.
				metaMap := map[string]string{
					"session_id": sessionID,
					"language":   session.Language,
				}
				if conversationID := strings.TrimSpace(body.ConversationID); conversationID != "" {
					metaMap["conversation_id"] = conversationID
				}
				if session.AvatarProvider != "" {
					metaMap["avatar_provider"] = session.AvatarProvider
				}
				metaBytes, _ := json.Marshal(metaMap)
				token, err := livekit.GenerateTokenWithMetadata(
					r.cfg.LiveKit.APIKey,
					r.cfg.LiveKit.APISecret,
					roomName,
					"user-"+sessionID,
					true,
					string(metaBytes),
				)
				if err != nil {
					log.Printf("Failed to generate LiveKit token: %v", err)
				} else {
					resp.LiveKitURL = r.cfg.PublicWebRTCURL()
					resp.Token = token
				}
			}

			// Create the LiveKit room (session id + language ride in the room
			// metadata for the voice-agent). Don't tie this lifecycle to
			// req.Context(): the browser may abort the HTTP request while the
			// room must survive.
			setupCtx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
			defer cancel()

			if r.roomMgr != nil {
				warnings, err := r.orch.SetupSession(setupCtx, session, r.roomMgr)
				resp.Warnings = append(resp.Warnings, warnings...)
				if err != nil {
					log.Printf("Failed to setup session %s: %v", sessionID, err)
				}
			}
		}
	}

	writeJSON(w, http.StatusCreated, resp)
}

func baiduXilingPreviewVideoURLs(c *character.Character) []string {
	if c == nil || c.BaiduXiling == nil {
		return nil
	}
	url := strings.TrimSpace(c.BaiduXiling.PreviewVideoURL)
	if url == "" {
		return nil
	}
	return []string{url}
}

func baiduXilingPreviewImageURL(c *character.Character) string {
	if c == nil || c.BaiduXiling == nil {
		return ""
	}
	if url := strings.TrimSpace(c.BaiduXiling.ThumbnailURL); url != "" {
		return url
	}
	return strings.TrimSpace(c.BaiduXiling.SourceImageURL)
}

func characterStandbyImageURL(c *character.Character) string {
	if c == nil {
		return ""
	}
	if url := strings.TrimSpace(c.AvatarImage); url != "" {
		return url
	}
	switch c.AvatarBackend {
	case character.AvatarBackendBaiduXiling:
		return baiduXilingPreviewImageURL(c)
	default:
		return ""
	}
}

func (r *Router) handleDeleteSession(w http.ResponseWriter, req *http.Request) {
	id := req.PathValue("id")
	_, err := r.sessionMgr.Get(id)
	if err != nil {
		writeJSON(w, http.StatusNotFound, ErrorResponse{Error: err.Error()})
		return
	}
	// Teardown orchestrator resources
	if r.orch != nil {
		if err := r.orch.TeardownSession(id); err != nil {
			log.Printf("Failed to teardown session %s: %v", id, err)
		}
	}

	if r.agentHub != nil {
		r.agentHub.ClearPending(id)
	}
	r.sessionMgr.Delete(id)
	w.WriteHeader(http.StatusNoContent)
}

func (r *Router) handleSendMessage(w http.ResponseWriter, req *http.Request) {
	id := req.PathValue("id")
	_, err := r.sessionMgr.Get(id)
	if err != nil {
		writeJSON(w, http.StatusNotFound, ErrorResponse{Error: err.Error()})
		return
	}
	var body SendMessageRequest
	if err := json.NewDecoder(req.Body).Decode(&body); err != nil {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "invalid JSON: " + err.Error()})
		return
	}
	if body.Text == "" {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "text is required"})
		return
	}

	// The engine-side text pipeline is retired: the voice-agent owns every
	// turn, so without a connected agent there is nothing to answer.
	if r.agentHub == nil || !r.agentHub.HasAgent(id) {
		writeJSON(w, http.StatusServiceUnavailable, ErrorResponse{Error: "voice agent not connected"})
		return
	}
	r.agentHub.SendJSON(id, map[string]any{"type": "text_input", "text": body.Text})

	writeJSON(w, http.StatusAccepted, map[string]string{"status": "queued"})
}

func (r *Router) handleListSessions(w http.ResponseWriter, req *http.Request) {
	sessions := r.sessionMgr.List()
	type sessionInfo struct {
		ID    string `json:"id"`
		State string `json:"state"`
	}
	result := make([]sessionInfo, len(sessions))
	result = result[:0]
	for _, s := range sessions {
		result = append(result, sessionInfo{ID: s.ID, State: s.GetState().String()})
	}
	writeJSON(w, http.StatusOK, result)
}

func (r *Router) handleWebSocket(w http.ResponseWriter, req *http.Request) {
	id := req.PathValue("id")
	_, err := r.sessionMgr.Get(id)
	if err != nil {
		http.Error(w, "session not found", http.StatusNotFound)
		return
	}
	handler := ws.HandleWebSocketWithReadLimit(
		r.wsHub,
		id,
		0,
		func(sessionID string, msg ws.WSMessage) {
			switch msg.Type {
			case "text_input", "interrupt":
				// The voice-agent owns every turn; the engine only relays.
				if r.agentHub != nil && r.agentHub.HasAgent(sessionID) {
					r.agentHub.SendJSON(sessionID, msg)
				}
			case "client_media_ready":
				// Red line: the agent may connect after the page fires this;
				// queue it so the early signal is replayed on connect.
				if r.agentHub != nil {
					r.agentHub.EnqueueOrSend(sessionID, msg)
				}
			case "ledger_pause", "ledger_resume":
				// Phase 6 (FR-027 hook ③): toolbox pause/resume travels to the
				// voice-agent, which owns the ledger lifecycle for LiveKit
				// funnels. The engine never auto-resumes; the parent does.
				if r.agentHub != nil && r.agentHub.HasAgent(sessionID) {
					r.agentHub.SendJSON(sessionID, msg)
				}
			}
		},
		func(sessionID string) {
			_ = r.sessionMgr.Touch(sessionID)
		},
	)
	handler(w, req)
}

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	if err := json.NewEncoder(w).Encode(v); err != nil {
		log.Printf("writeJSON encode error: %v", err)
	}
}

var errInferenceUnavailable = errors.New("inference service is unavailable")

func (r *Router) inferenceHealthError(ctx context.Context) error {
	if r.orch == nil {
		return errInferenceUnavailable
	}
	return r.orch.HealthCheck(ctx)
}

func (r *Router) handleAgentWebSocket(w http.ResponseWriter, req *http.Request) {
	id := req.PathValue("id")
	if id == "" {
		http.Error(w, "missing session id", http.StatusBadRequest)
		return
	}
	if expected := strings.TrimSpace(os.Getenv("MINNA_INTERNAL_TOKEN")); expected != "" {
		if req.Header.Get("X-Minna-Internal-Token") != expected {
			http.Error(w, "unauthorized", http.StatusUnauthorized)
			return
		}
	}
	r.agentHub.ServeAgentWS(r.wsHub, id, w, req)
}
