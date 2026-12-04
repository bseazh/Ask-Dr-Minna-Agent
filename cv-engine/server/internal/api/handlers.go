package api

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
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
	Mode        string `json:"mode"`         // "omni" or "standard" ("voice_llm" accepted as a legacy alias)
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
	// StreamingMode pins the media transport: "livekit" (Spec 17 L2 voice) or
	// "direct" (legacy P2P WebRTC / avatar pipelines). When audio_only=true and
	// this is unset the session defaults to "livekit".
	StreamingMode string `json:"streaming_mode,omitempty"`
	// SpeakingStyle pins the TTS emotion for the whole session, e.g. "happy",
	// "happy:70" or "none" (clears). Empty falls back to the character default.
	SpeakingStyle string `json:"speaking_style,omitempty"`
	// SpeechRate pins the TTS speaking rate for the whole session, e.g. "1.1"
	// (MiniMax voice_setting.speed, 0.5-2.0). Empty falls back to the
	// character default.
	SpeechRate string `json:"speech_rate,omitempty"`
	// Parent identity for the Wave 3 minna-core billing hooks (Spec 05-L3).
	// Set by the parent funnel (CallPrepPage -> startEngineL3Call); when empty
	// the hooks stay silent for this session (no ledger writes).
	ParentUserID   string `json:"parent_user_id,omitempty"`
	ParentSchoolID string `json:"parent_school_id,omitempty"`
}

type CreateSessionResponse struct {
	SessionID     string                    `json:"session_id"`
	Mode          string                    `json:"mode"`
	StreamingMode string                    `json:"streaming_mode"`
	AvatarEnabled bool                      `json:"avatar_enabled"`
	IdleStrategy  string                    `json:"idle_strategy"`
	AudioInput    *AudioInputResponse       `json:"audio_input,omitempty"`
	BaiduXiling   *baiduXilingSessionConfig `json:"baidu_xiling,omitempty"`
	Anam          *anamSessionConfig        `json:"anam,omitempty"`
	LiveKitURL    string                    `json:"livekit_url,omitempty"`
	Token         string                    `json:"livekit_token,omitempty"`
	// Language echoes the session-pinned language ("zh-CN"/"yue"/"en").
	Language string `json:"language,omitempty"`
	// TTSVoice is the MiniMax clone voice routed for this session's language
	// (minna_cn_clone03 for zh-CN/en, minna_yue_clone01 for yue).
	TTSVoice      string               `json:"tts_voice,omitempty"`
	IdleVideoURL  string               `json:"idle_video_url,omitempty"`
	IdleVideoURLs []string             `json:"idle_video_urls,omitempty"`
	IdleImageURL  string               `json:"idle_image_url,omitempty"`
	Warnings      []string             `json:"warnings,omitempty"`
	VisualInput   *VisualInputResponse `json:"visual_input,omitempty"`
}

// anamSessionConfig tells the browser this session renders via the Anam
// audio-passthrough SDK; the session token itself is minted per-session via
// POST /api/v1/sessions/{id}/anam/session-token.
type anamSessionConfig struct {
	AvatarID    string `json:"avatar_id"`
	AvatarModel string `json:"avatar_model,omitempty"`
}

type AudioInputResponse struct {
	Enabled bool `json:"enabled"`
}

type VisualInputResponse struct {
	Enabled           bool    `json:"enabled"`
	FrameIntervalMS   int     `json:"frame_interval_ms"`
	MaxWidth          int     `json:"max_width"`
	MaxHeight         int     `json:"max_height"`
	JPEGQuality       float64 `json:"jpeg_quality"`
	MaxFrameBytes     int     `json:"max_frame_bytes"`
	WSMaxMessageBytes int64   `json:"ws_max_message_bytes"`
	MaxRecentFrames   int     `json:"max_recent_frames"`
	FrameTTLMS        int     `json:"frame_ttl_ms"`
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
	streamingModeDirect  = "direct"
)

// normalizeStreamingMode validates the per-session media transport override.
// Accepted: "" (unset -> pipeline default; audio_only pins livekit), "livekit",
// "direct". Anything else is rejected so typos fail loudly.
func normalizeStreamingMode(mode string, audioOnly bool) (string, error) {
	mode = strings.ToLower(strings.TrimSpace(mode))
	switch mode {
	case "":
		if audioOnly {
			return streamingModeLiveKit, nil
		}
		return "", nil
	case streamingModeLiveKit, streamingModeDirect:
		return mode, nil
	default:
		return "", fmt.Errorf("streaming_mode must be \"livekit\" or \"direct\", got %q", mode)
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
	switch strings.TrimSpace(modeName) {
	case "omni", "voice_llm":
		return orchestrator.ModeOmni
	case "standard":
		return orchestrator.ModeStandard
	default:
		return orchestrator.ModeStandard
	}
}

func normalizedVisualInputResponse(cfg config.VisualInputConfig) VisualInputResponse {
	if cfg.FrameIntervalMS == 0 {
		cfg.FrameIntervalMS = 1000
	}
	if cfg.MaxWidth == 0 {
		cfg.MaxWidth = 1280
	}
	if cfg.MaxHeight == 0 {
		cfg.MaxHeight = 720
	}
	if cfg.JPEGQuality == 0 {
		cfg.JPEGQuality = 0.78
	}
	if cfg.MaxFrameBytes == 0 {
		cfg.MaxFrameBytes = 512 * 1024
	}
	if cfg.WSMaxMessageBytes == 0 {
		cfg.WSMaxMessageBytes = 1024 * 1024
	}
	if cfg.MaxRecentFrames == 0 {
		cfg.MaxRecentFrames = 2
	}
	if cfg.FrameTTLMS == 0 {
		cfg.FrameTTLMS = 10000
	}
	return VisualInputResponse{
		Enabled:           cfg.IsEnabled(),
		FrameIntervalMS:   cfg.FrameIntervalMS,
		MaxWidth:          cfg.MaxWidth,
		MaxHeight:         cfg.MaxHeight,
		JPEGQuality:       cfg.JPEGQuality,
		MaxFrameBytes:     cfg.MaxFrameBytes,
		WSMaxMessageBytes: cfg.WSMaxMessageBytes,
		MaxRecentFrames:   cfg.MaxRecentFrames,
		FrameTTLMS:        cfg.FrameTTLMS,
	}
}

func (r *Router) audioInputResponseForSession(session *orchestrator.Session) *AudioInputResponse {
	if session == nil {
		return nil
	}
	return &AudioInputResponse{Enabled: r.orch != nil}
}

func (r *Router) visualInputResponseForSession(session *orchestrator.Session) *VisualInputResponse {
	if session == nil {
		return nil
	}
	if r.orch != nil {
		cfg, supported := r.orch.VisualInputConfigForSession(session)
		if !supported {
			return nil
		}
		resp := normalizedVisualInputResponse(cfg)
		return &resp
	}
	if session.Mode == orchestrator.ModeStandard {
		visualCfg := config.VisualInputConfig{}
		if r.cfg != nil {
			visualCfg = r.cfg.Pipeline.VisualInput
		}
		resp := normalizedVisualInputResponse(visualCfg)
		return &resp
	}
	return nil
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

	modeName := body.Mode
	if modeName == "" && r.cfg != nil {
		modeName = r.cfg.Pipeline.DefaultMode
	}
	if os.Getenv("MINNA_VOICE_TEST") == "true" && modeName != "standard" {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "Only standard mode is enabled in this test workspace"})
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
	sessionStreamingMode, streamErr := normalizeStreamingMode(body.StreamingMode, audioOnly)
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

	ownerID := ""
	if isKanshanCharacter(body.CharacterID) {
		var ownerErr error
		ownerID, ownerErr = r.ensureAnonymousOwner(w, req)
		if ownerErr != nil {
			writeJSON(w, http.StatusInternalServerError, ErrorResponse{Error: ownerErr.Error()})
			return
		}
	}

	var sessionCharacter *character.Character
	if r.charStore != nil && body.CharacterID != "" {
		if ch, err := r.charStore.Get(body.CharacterID); err == nil {
			sessionCharacter = ch
		}
	}

	if sessionCharacter != nil && sessionCharacter.AvatarBackend == character.AvatarBackendBaiduXiling {
		if sessionCharacter.BaiduXiling == nil || strings.TrimSpace(sessionCharacter.BaiduXiling.FigureID) == "" {
			writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "Baidu Xiling figure_id is required"})
			return
		}
	}
	if sessionCharacter != nil && sessionCharacter.AvatarBackend == character.AvatarBackendAnam {
		if sessionCharacter.Anam == nil || strings.TrimSpace(sessionCharacter.Anam.AvatarID) == "" {
			writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "Anam avatar_id is required"})
			return
		}
	}

	isBaiduXilingCharacter := sessionCharacter != nil && sessionCharacter.AvatarBackend == character.AvatarBackendBaiduXiling
	isAnamCharacter := sessionCharacter != nil && sessionCharacter.AvatarBackend == character.AvatarBackendAnam
	isExternalAvatarCharacter := isBaiduXilingCharacter || isAnamCharacter

	// Spec 15 T1.2: the pure-voice funnel (avatar_enabled=false + local_image)
	// must always be admissible — it never touches avatar runtimes, so the
	// avatar-model capability check does not apply.
	if r.orch != nil && body.CharacterID != "" && r.orch.AvatarEnabled() && !isExternalAvatarCharacter && !audioOnly {
		activeModel, err := r.activeAvatarModel(req.Context())
		if err != nil {
			writeJSON(w, http.StatusServiceUnavailable, ErrorResponse{Error: err.Error()})
			return
		}
		if sessionCharacter != nil && sessionCharacter.AvatarBackend == character.AvatarBackendLocalImage && activeModel == character.AvatarBackendBaiduXiling {
			writeJSON(w, http.StatusServiceUnavailable, ErrorResponse{Error: "Local image characters require the active avatar model to be flash_head or live_act"})
			return
		}
	}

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
	if ownerID != "" {
		session.SetOwnerID(ownerID)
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
	if r.orch != nil {
		if err := r.orch.HydrateVoiceDialogContext(session); err != nil {
			log.Printf("Failed to load dialog context for session %s character %s: %v", sessionID, body.CharacterID, err)
		}
	}

	// If character uses random image mode, pick a random image
	if body.CharacterID != "" {
		if ch := sessionCharacter; ch != nil {
			if ch.AvatarBackend == character.AvatarBackendLocalImage && ch.ImageMode == "random" && len(ch.Images) > 1 {
				if rErr := r.charStore.RandomizeImage(body.CharacterID); rErr != nil {
					log.Printf("Failed to randomize image for character %s: %v", body.CharacterID, rErr)
				}
			}
		}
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
	resp.VisualInput = r.visualInputResponseForSession(session)
	resp.AudioInput = r.audioInputResponseForSession(session)

	useCachedIdleVideo := resp.IdleStrategy != config.AvatarIdleStrategySilentInference && !audioOnly
	if audioOnly && isExternalAvatarCharacter {
		// Spec 15 T1.2: the caller asked for voice-only; a character
		// misconfigured to an external avatar backend must not silently
		// provision a paid avatar room. Suppress it and say so.
		resp.Warnings = append(resp.Warnings, "avatar_enabled=false: external avatar room suppressed (pure voice mode)")
		log.Printf("audio-only session %s suppresses external avatar room for character %s", sessionID, body.CharacterID)
	}
	if isAnamCharacter && !audioOnly {
		resp.Anam = &anamSessionConfig{
			AvatarID:    strings.TrimSpace(sessionCharacter.Anam.AvatarID),
			AvatarModel: strings.TrimSpace(sessionCharacter.Anam.AvatarModel),
		}
		resp.IdleImageURL = characterStandbyImageURL(sessionCharacter)
	} else if isBaiduXilingCharacter && !audioOnly {
		baiduConfig, err := buildBaiduXilingSessionConfig(sessionCharacter)
		if err != nil {
			writeJSON(w, http.StatusServiceUnavailable, ErrorResponse{Error: err.Error()})
			return
		}
		resp.BaiduXiling = baiduConfig
		resp.IdleImageURL = characterStandbyImageURL(sessionCharacter)
		if useCachedIdleVideo {
			resp.IdleVideoURLs = baiduXilingPreviewVideoURLs(sessionCharacter)
			if len(resp.IdleVideoURLs) > 0 {
				resp.IdleVideoURL = resp.IdleVideoURLs[0]
			}
		}
	} else if !audioOnly && r.orch != nil && body.CharacterID != "" && useCachedIdleVideo && (sessionCharacter == nil || sessionCharacter.AvatarBackend == character.AvatarBackendLocalImage) {
		target := r.currentIdleVideoTarget(req.Context())
		// Return any already-cached idle video URLs immediately; generation happens in background.
		if char, err := r.charStore.Get(body.CharacterID); err == nil {
			resp.IdleImageURL = characterStandbyImageURL(char)
			resp.IdleVideoURLs = r.idleVideoURLs(char.ID, char.ActiveImage, target)
			if len(resp.IdleVideoURLs) > 0 {
				resp.IdleVideoURL = resp.IdleVideoURLs[0]
			}
		}
		// Trigger background generation only if the current-resolution idle video does not exist yet.
		// Once ready, push the URLs to the frontend via WebSocket so the idle
		// videos can start playing without a page reload.
		if len(resp.IdleVideoURLs) == 0 && r.orch.AvatarEnabled() {
			char, _ := r.charStore.Get(body.CharacterID)
			activeImage := ""
			if char != nil {
				activeImage = char.ActiveImage
			}
			go func(charID, sessID, img string) {
				bgCtx, cancel := context.WithTimeout(context.Background(), 3*time.Minute)
				defer cancel()
				if _, err := r.orch.EnsureIdleVideo(bgCtx, charID); err != nil {
					if warning, ok := orchestrator.AvatarImageTooLargeWarning(err); ok {
						log.Printf("Idle video background generation failed for character %s: %s details=%v", charID, warning, err)
						if r.wsHub != nil {
							r.wsHub.BroadcastJSON(sessID, map[string]any{
								"type":    "avatar_warning",
								"message": warning,
							})
						}
					} else {
						log.Printf("Idle video background generation failed for character %s: %v", charID, err)
					}
					return
				}
				urls := r.idleVideoURLs(charID, img, r.currentIdleVideoTarget(bgCtx))
				if len(urls) > 0 {
					r.wsHub.BroadcastJSON(sessID, map[string]any{
						"type": "idle_video_ready",
						"url":  urls[0],
						"urls": urls,
					})
				}
			}(body.CharacterID, sessionID, activeImage)
		}
	}

	// Set up media peer (DirectPeer or LiveKit Bot) if orchestrator is available
	if r.orch != nil {
		streamingMode := sessionStreamingMode
		if streamingMode == "" {
			streamingMode = r.orch.StreamingMode()
		}
		resp.StreamingMode = streamingMode
		// Pure-voice sessions report the truth: no avatar runtime is attached.
		resp.AvatarEnabled = !audioOnly && r.orch.AvatarEnabled()
		setupMediaPeer := resp.AudioInput != nil && resp.AudioInput.Enabled
		if setupMediaPeer {
			// Generate LiveKit token only in livekit mode.
			if streamingMode == "livekit" && r.roomMgr != nil && r.cfg != nil {
				roomName := livekit.RoomName(sessionID)
				metaBytes, _ := json.Marshal(map[string]string{
					"session_id": sessionID,
					"language":   session.Language,
				})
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
					// Browsers dial the public Caddy entry; the RoomManager and
					// Bot stay on the intra-host URL.
					resp.LiveKitURL = r.cfg.PublicWebRTCURL()
					resp.Token = token
				}
			}

			// Setup session with media peer.
			// Important: don't tie this lifecycle to req.Context(), because the browser client
			// may abort/cancel the HTTP request (navigation, rapid reconnect, etc.).
			setupCtx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
			defer cancel()

			peer, warnings, err := r.orch.SetupSession(setupCtx, session, r.roomMgr)
			resp.Warnings = append(resp.Warnings, warnings...)
			if err != nil {
				log.Printf("Failed to setup session %s: %v", sessionID, err)
			} else if peer != nil {
				// Both omni and standard sessions consume mic audio. The
				// orchestrator dispatches to the correct pipeline by session mode.
				go func() {
					if err := r.orch.HandleAudioStream(context.Background(), sessionID, peer.SubscribeUserAudio()); err != nil {
						log.Printf("Failed to start audio stream for session %s: %v", sessionID, err)
					}
				}()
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
	session, err := r.sessionMgr.Get(id)
	if err != nil {
		// The session may already have been removed by an avatar OnLost
		// cleanup (e.g. an avatar live session that auto-ended after its RTC client
		// timed out). Still stop any orchestrator-side avatar runtime so
		// nothing keeps consuming provider concurrency.
		stopped := false
		if r.orch != nil {
			stopped = r.orch.TeardownSessionRuntimes(id)
		}
		if !stopped {
			writeJSON(w, http.StatusNotFound, ErrorResponse{Error: err.Error()})
			return
		}
		log.Printf("Session %s already removed from manager; stopped leftover avatar runtime", id)
		w.WriteHeader(http.StatusNoContent)
		return
	}
	if !r.authorizeKanshanSessionAccess(w, req, session) {
		return
	}

	// Teardown orchestrator resources
	if r.orch != nil {
		if err := r.orch.TeardownSession(id); err != nil {
			log.Printf("Failed to teardown session %s: %v", id, err)
		}
	}

	r.sessionMgr.Delete(id)
	w.WriteHeader(http.StatusNoContent)
}

func (r *Router) handleSendMessage(w http.ResponseWriter, req *http.Request) {
	id := req.PathValue("id")
	session, err := r.sessionMgr.Get(id)
	if err != nil {
		writeJSON(w, http.StatusNotFound, ErrorResponse{Error: err.Error()})
		return
	}
	if !r.authorizeKanshanSessionAccess(w, req, session) {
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

	// Note: HandleTextInput already calls session.AddMessage for user role,
	// so we do NOT add it here to avoid duplicate messages.

	// Trigger the standard pipeline via orchestrator
	if r.orch != nil {
		if err := r.orch.HandleTextInput(context.Background(), id, body.Text); err != nil {
			log.Printf("Failed to handle text input for session %s: %v", id, err)
			writeJSON(w, http.StatusInternalServerError, ErrorResponse{Error: "failed to process message"})
			return
		}
	}

	writeJSON(w, http.StatusAccepted, map[string]string{"status": "queued"})
}

// SessionReportTurn is one transcript line the client accumulated in memory
// during the voice call (parent = the human, doctor/assistant = Dr Minna).
type SessionReportTurn struct {
	Role string `json:"role"`
	Text string `json:"text"`
}

// SessionReportRequest carries the in-memory transcript so the report can be
// generated without any server-side message storage (refresh-safe by design:
// the parent keeps their own transcript, nothing persists).
type SessionReportRequest struct {
	Language        string              `json:"language,omitempty"`
	DurationSeconds int                 `json:"duration_seconds,omitempty"`
	Transcript      []SessionReportTurn `json:"transcript"`
}

// SessionReportResponse returns the Dr-Zhou styled summary text.
type SessionReportResponse struct {
	Report string `json:"report"`
}

// handleSessionReport POSTs the client transcript to the Minna Brain
// (/v1/chat/completions) and returns a short structured summary card:
// core concern + 2-3 actionable suggestions + one communication line.
// The Brain keeps the Dr-Zhou persona, de-AI phrasing, and language pinning
// (X-Minna-Language) — none of that is duplicated here.
func (r *Router) handleSessionReport(w http.ResponseWriter, req *http.Request) {
	id := req.PathValue("id")
	session, err := r.sessionMgr.Get(id)
	if err != nil {
		writeJSON(w, http.StatusNotFound, ErrorResponse{Error: err.Error()})
		return
	}
	if !r.authorizeKanshanSessionAccess(w, req, session) {
		return
	}

	var body SessionReportRequest
	if err := json.NewDecoder(req.Body).Decode(&body); err != nil {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "invalid JSON: " + err.Error()})
		return
	}
	if len(body.Transcript) < 2 {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "transcript needs at least 2 turns"})
		return
	}

	brainBase := strings.TrimSpace(os.Getenv("MINNA_BRAIN_BASE_URL"))
	if brainBase == "" {
		brainBase = "http://127.0.0.1:18100"
	}
	brainBase = strings.TrimSuffix(brainBase, "/")
	if !strings.HasSuffix(brainBase, "/v1") {
		brainBase += "/v1"
	}

	// Transcript JSON goes in as one user message; the report prompt lives in
	// the system message. Text length is capped client-side too, but the
	// server cap keeps a runaway client from pushing 10MB into the Brain.
	var sb strings.Builder
	for i, turn := range body.Transcript {
		if i >= 200 {
			break
		}
		text := strings.TrimSpace(turn.Text)
		if text == "" {
			continue
		}
		if len(text) > 2000 {
			text = text[:2000]
		}
		role := "assistant"
		if turn.Role == "parent" || turn.Role == "user" {
			role = "parent"
		}
		sb.WriteString(role)
		sb.WriteString(": ")
		sb.WriteString(text)
		sb.WriteString("\n")
	}
	if strings.Count(sb.String(), "\n") < 2 {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "transcript needs at least 2 non-empty turns"})
		return
	}

	language := strings.TrimSpace(body.Language)
	if language == "" {
		language = strings.TrimSpace(session.Language)
	}

	systemPrompt := "你叫周博士。基于下面这次与家长的语音通话记录，输出一份给家长本人阅读的简短小结。" +
		"严格按以下三段输出，不要 Markdown 标题，不要引用知识库出处，不要表情，不要复述对话原文：" +
		"第一行以「核心困扰：」开头，用一句话概括家长本次最担心的问题；" +
		"然后 2-3 条具体可执行的建议，每条一行，以「- 」开头；" +
		"最后一行以「沟通话术：」开头，给家长一句下次可以直接对孩子说的口语化、温柔的话（15 字以内）。"

	chatReq := map[string]any{
		"model": os.Getenv("MINNA_BRAIN_MODEL"),
		"messages": []map[string]string{
			{"role": "system", "content": systemPrompt},
			{"role": "user", "content": "通话时长（秒）：" + strconv.Itoa(body.DurationSeconds) + "\n\n通话记录：\n" + sb.String()},
		},
		"stream": false,
	}
	if chatReq["model"] == "" {
		chatReq["model"] = "minna-brain"
	}
	payload, err := json.Marshal(chatReq)
	if err != nil {
		writeJSON(w, http.StatusInternalServerError, ErrorResponse{Error: "failed to build report request"})
		return
	}

	apiReq, err := http.NewRequestWithContext(req.Context(), http.MethodPost, brainBase+"/chat/completions", bytes.NewReader(payload))
	if err != nil {
		writeJSON(w, http.StatusInternalServerError, ErrorResponse{Error: "failed to build report request"})
		return
	}
	apiReq.Header.Set("Content-Type", "application/json")
	apiReq.Header.Set("X-Minna-Language", language)
	if token := strings.TrimSpace(os.Getenv("BRAIN_INTERNAL_TOKEN")); token != "" {
		apiReq.Header.Set("Authorization", "Bearer "+token)
	}

	client := &http.Client{Timeout: 60 * time.Second}
	resp, err := client.Do(apiReq)
	if err != nil {
		log.Printf("report: brain request failed for session %s: %v", id, err)
		writeJSON(w, http.StatusBadGateway, ErrorResponse{Error: "brain_unavailable"})
		return
	}
	defer resp.Body.Close()
	respBody, err := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	if err != nil || resp.StatusCode != http.StatusOK {
		log.Printf("report: brain returned %d for session %s (err=%v)", resp.StatusCode, id, err)
		writeJSON(w, http.StatusBadGateway, ErrorResponse{Error: "brain_unavailable"})
		return
	}

	var chatResp struct {
		Choices []struct {
			Message struct {
				Content string `json:"content"`
			} `json:"message"`
		} `json:"choices"`
	}
	if err := json.Unmarshal(respBody, &chatResp); err != nil || len(chatResp.Choices) == 0 {
		log.Printf("report: unexpected brain response for session %s: %v", id, err)
		writeJSON(w, http.StatusBadGateway, ErrorResponse{Error: "brain_bad_response"})
		return
	}

	writeJSON(w, http.StatusOK, SessionReportResponse{Report: strings.TrimSpace(chatResp.Choices[0].Message.Content)})
}

func (r *Router) handleListSessions(w http.ResponseWriter, req *http.Request) {
	sessions := r.sessionMgr.List()
	type sessionInfo struct {
		ID    string `json:"id"`
		State string `json:"state"`
	}
	result := make([]sessionInfo, len(sessions))
	ownerID, hasOwner := anonymousOwnerFromRequest(req)
	result = result[:0]
	for _, s := range sessions {
		if isKanshanCharacter(s.CharacterID) {
			if !hasOwner || s.OwnerIDSnapshot() != ownerID {
				continue
			}
		}
		result = append(result, sessionInfo{ID: s.ID, State: s.GetState().String()})
	}
	writeJSON(w, http.StatusOK, result)
}

func (r *Router) handleWebSocket(w http.ResponseWriter, req *http.Request) {
	id := req.PathValue("id")
	session, err := r.sessionMgr.Get(id)
	if err != nil {
		http.Error(w, "session not found", http.StatusNotFound)
		return
	}
	if isKanshanCharacter(session.CharacterID) {
		ownerID, ownerErr := r.ensureAnonymousOwner(w, req)
		if ownerErr != nil {
			http.Error(w, ownerErr.Error(), http.StatusInternalServerError)
			return
		}
		if session.OwnerIDSnapshot() != ownerID {
			http.Error(w, "session not found", http.StatusNotFound)
			return
		}
	}

	maxMessageSize := int64(0)
	if r.cfg != nil {
		visualCfg := normalizedVisualInputResponse(r.cfg.Pipeline.VisualInput)
		maxMessageSize = visualCfg.WSMaxMessageBytes
	}

	handler := ws.HandleWebSocketWithReadLimit(
		r.wsHub,
		id,
		maxMessageSize,
		func(sessionID string, msg ws.WSMessage) {
			switch msg.Type {
			case "text_input":
				if r.agentHub != nil && r.agentHub.HasAgent(sessionID) && msg.Text != "" {
					r.agentHub.SendJSON(sessionID, msg)
				} else if r.orch != nil && msg.Text != "" {
					go func() {
						// Detach from request context to avoid cancelling an in-flight text turn.
						if err := r.orch.HandleTextInput(context.Background(), sessionID, msg.Text); err != nil {
							log.Printf("Failed to handle WS text input for session %s: %v", sessionID, err)
						}
					}()
				}
			case "interrupt":
				if r.agentHub != nil && r.agentHub.HasAgent(sessionID) {
					r.agentHub.SendJSON(sessionID, msg)
				} else if r.orch != nil {
					if err := r.orch.Interrupt(sessionID); err != nil {
						log.Printf("Failed to interrupt session %s: %v", sessionID, err)
					}
				}
			case "client_media_ready":
				if r.agentHub != nil && r.agentHub.HasAgent(sessionID) {
					r.agentHub.SendJSON(sessionID, msg)
				} else if r.orch != nil {
					go func() {
						log.Printf("client_media_ready received for session %s", sessionID)
						if err := r.orch.HandleClientMediaReady(context.Background(), sessionID); err != nil {
							log.Printf("Failed to start proactive greeting for session %s: %v", sessionID, err)
						}
					}()
				}
			case "webrtc_ready", "webrtc_answer", "ice_candidate", "av_calibration_config", "av_sync_feedback", "direct_media_reset_request":
				if r.orch != nil {
					r.orch.HandleSignaling(sessionID, msg)
				}
			case "visual_input_start":
				r.handleVisualInputMessage(sessionID, msg, func() error {
					return r.orch.HandleVisualInputStart(sessionID, msg.Source)
				})
			case "visual_frame":
				r.handleVisualInputMessage(sessionID, msg, func() error {
					return r.orch.HandleVisualFrame(sessionID, msg)
				})
			case "visual_input_stop":
				r.handleVisualInputMessage(sessionID, msg, func() error {
					return r.orch.HandleVisualInputStop(sessionID, msg.Source)
				})
			}
		},
		func(sessionID string) {
			_ = r.sessionMgr.Touch(sessionID)
		},
	)
	handler(w, req)
}

func (r *Router) handleVisualInputMessage(sessionID string, _ ws.WSMessage, fn func() error) {
	if r.orch == nil {
		return
	}
	if err := fn(); err != nil {
		msgType := "visual_input_error"
		if errors.Is(err, orchestrator.ErrVisualInputUnsupported) || errors.Is(err, orchestrator.ErrVisualInputDisabled) {
			msgType = "visual_input_unsupported"
		}
		log.Printf("visual input message failed for session %s: %v", sessionID, err)
		if r.wsHub != nil {
			r.wsHub.BroadcastJSON(sessionID, map[string]any{
				"type":    msgType,
				"message": err.Error(),
			})
		}
	}
}

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	if err := json.NewEncoder(w).Encode(v); err != nil {
		log.Printf("writeJSON encode error: %v", err)
	}
}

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
