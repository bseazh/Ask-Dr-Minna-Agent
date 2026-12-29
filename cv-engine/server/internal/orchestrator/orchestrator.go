package orchestrator

import (
	"context"
	"encoding/json"
	"errors"
	"log"

	"github.com/cyberverse/server/internal/config"
	"github.com/cyberverse/server/internal/inference"
	"github.com/cyberverse/server/internal/livekit"
	"github.com/cyberverse/server/internal/ws"
)

// Orchestrator wires session lifecycle to the voice trunk. Since the
// 2026-12 cleanup every session rides LiveKit and the voice-agent owns every
// conversation turn; the engine only creates rooms, relays WebSocket
// messages and closes session resources. The realtime AV pipeline, direct
// WebRTC peers, silent avatar runtimes and the recorder are gone (git tag
// pre-cleanup-20261222 keeps the previous state).
type Orchestrator struct {
	inference   inference.InferenceService
	wsHub       *ws.Hub
	sessionMgr  *SessionManager
	pipelineCfg config.PipelineConfig
}

// New builds the orchestrator. inferenceClient may be nil: the engine then
// reports the inference service as unhealthy but still serves sessions.
func New(inferenceClient inference.InferenceService, hub *ws.Hub, sessionMgr *SessionManager, pipelineCfg ...config.PipelineConfig) *Orchestrator {
	o := &Orchestrator{
		inference:  inferenceClient,
		wsHub:      hub,
		sessionMgr: sessionMgr,
	}
	if len(pipelineCfg) > 0 {
		o.pipelineCfg = pipelineCfg[0]
	}
	return o
}

// AvatarIdleStrategy reports the configured idle behaviour for the response
// payload. The realtime avatar is retired, so the effective strategy is
// always the cached-video one unless the config says otherwise.
func (o *Orchestrator) AvatarIdleStrategy() string {
	if o == nil {
		return config.AvatarIdleStrategyCachedVideo
	}
	strategy, err := config.NormalizeAvatarIdleStrategy(o.pipelineCfg.AvatarIdleStrategy)
	if err != nil {
		return config.AvatarIdleStrategyCachedVideo
	}
	return strategy
}

// AvatarEnabled reports whether avatar features are on. Only the config
// decides; there is no runtime avatar model left to ask.
func (o *Orchestrator) AvatarEnabled() bool {
	if o == nil || o.pipelineCfg.AvatarEnabled == nil {
		return true
	}
	return *o.pipelineCfg.AvatarEnabled
}

// HealthCheck passes through to the inference gRPC service. The engine keeps
// the process up as a health-check shell; no plugin calls remain.
func (o *Orchestrator) HealthCheck(ctx context.Context) error {
	if o == nil || o.inference == nil {
		return errors.New("inference service is not configured")
	}
	return o.inference.HealthCheck(ctx)
}

// SetupSession creates the LiveKit room for a session. Session id + language
// ride in the room metadata so the voice-agent can pick them up. Returns any
// non-fatal warnings alongside the error.
func (o *Orchestrator) SetupSession(ctx context.Context, session *Session, roomMgr *livekit.RoomManager) ([]string, error) {
	warnings := []string{}
	roomName := livekit.RoomName(session.ID)
	roomMeta := map[string]string{
		"session_id": session.ID,
		"language":   session.Language,
	}
	if session.AvatarProvider != "" {
		roomMeta["avatar_provider"] = session.AvatarProvider
	}
	roomMetaBytes, _ := json.Marshal(roomMeta)
	if err := roomMgr.CreateRoomWithMetadata(ctx, roomName, string(roomMetaBytes)); err != nil {
		return warnings, err
	}
	log.Printf("SetupSession: livekit room %s created (language=%s)", session.ID, session.Language)
	session.SetState(StateConnected)
	return warnings, nil
}

// TeardownSession tears down a session by id.
func (o *Orchestrator) TeardownSession(sessionID string) error {
	session, err := o.sessionMgr.Get(sessionID)
	if err != nil {
		return err
	}
	return o.teardownSessionResources(sessionID, session)
}

// TeardownEndedSession tears down a session that the manager just ended.
// Reached from OnSessionEnd, i.e. the 300s engine idle close (Spec 05
// redline 7) or any late eviction. LiveKit rooms clean themselves up when
// they become empty; the engine only drops its own resources.
func (o *Orchestrator) TeardownEndedSession(session *Session) error {
	if session == nil {
		return ErrSessionNotFound
	}
	return o.teardownSessionResources(session.ID, session)
}

func (o *Orchestrator) teardownSessionResources(sessionID string, session *Session) error {
	// Close WebSocket connections (browser leg and voice-agent leg).
	if o.wsHub != nil {
		o.wsHub.CloseSession(sessionID)
	}
	session.SetState(StateClosed)
	return nil
}
