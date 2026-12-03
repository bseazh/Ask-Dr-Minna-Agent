package orchestrator

// Spec 17 BE-2: SetupSession must honour the session-level streaming mode —
// "livekit" dispatches to the LiveKit Bot, "direct" (and the orchestrator-wide
// default) keeps the P2P DirectPeer, so L2 voice can move to LiveKit without
// disturbing the L3 external-avatar path.

import (
	"context"
	"strings"
	"testing"

	"github.com/cyberverse/server/internal/character"
	"github.com/cyberverse/server/internal/config"
	"github.com/cyberverse/server/internal/livekit"
	"github.com/cyberverse/server/internal/ws"
)

func newStreamingRouteOrchestrator(t *testing.T) (*Orchestrator, *SessionManager) {
	t.Helper()
	charStore, err := character.NewStore(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	disabled := false
	inf := newVoiceRecordingInferenceStub()
	mgr := NewSessionManager(4)
	orch := New(inf, ws.NewHub(), mgr, nil, charStore,
		config.PipelineConfig{AvatarEnabled: &disabled, StreamingMode: "direct"})
	return orch, mgr
}

func TestSetupSessionSessionModeWinsOverOrchestratorDefault(t *testing.T) {
	orch, mgr := newStreamingRouteOrchestrator(t)
	// RoomManager points at a closed port: CreateRoom fails fast, which proves
	// the livekit branch was taken without needing a real LiveKit server.
	roomMgr := livekit.NewRoomManager("http://127.0.0.1:1", "devkey", "devsecret-unsafe-for-tests")

	session, err := mgr.Create("sess-livekit-route", ModeOmni, "")
	if err != nil {
		t.Fatal(err)
	}
	session.StreamingMode = "livekit" // L2 voice pins livekit at session creation
	_, _, err = orch.SetupSession(context.Background(), session, roomMgr)
	if err == nil {
		t.Fatal("expected the livekit branch to attempt CreateRoom against the closed port")
	}
	if !strings.Contains(err.Error(), "connection refused") {
		t.Fatalf("expected a dial failure from the livekit branch, got: %v", err)
	}
}

func TestSetupSessionEmptySessionModeFallsBackToDirect(t *testing.T) {
	orch, mgr := newStreamingRouteOrchestrator(t)
	roomMgr := livekit.NewRoomManager("http://127.0.0.1:1", "devkey", "devsecret-unsafe-for-tests")

	session, err := mgr.Create("sess-default-route", ModeOmni, "")
	if err != nil {
		t.Fatal(err)
	}
	peer, _, err := orch.SetupSession(context.Background(), session, roomMgr)
	if err != nil {
		t.Fatalf("legacy sessions must keep the direct path, got: %v", err)
	}
	if peer == nil {
		t.Fatal("expected a direct media peer for the orchestrator-default mode")
	}
}

func TestSetupSessionExplicitDirectStaysDirect(t *testing.T) {
	orch, mgr := newStreamingRouteOrchestrator(t)
	roomMgr := livekit.NewRoomManager("http://127.0.0.1:1", "devkey", "devsecret-unsafe-for-tests")

	session, err := mgr.Create("sess-direct-route", ModeOmni, "")
	if err != nil {
		t.Fatal(err)
	}
	session.StreamingMode = "direct"
	peer, _, err := orch.SetupSession(context.Background(), session, roomMgr)
	if err != nil {
		t.Fatalf("explicit direct must not touch LiveKit, got: %v", err)
	}
	if peer == nil {
		t.Fatal("expected a direct media peer")
	}
}
