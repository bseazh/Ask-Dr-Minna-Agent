package orchestrator

import (
	"errors"
	"testing"

	"github.com/cyberverse/server/internal/character"
	"github.com/cyberverse/server/internal/config"
	"github.com/cyberverse/server/internal/mediapeer"
	"github.com/cyberverse/server/internal/ws"
)

// deadPeer fails every PublishAudioFrame, like a disconnected LiveKit/DirectPeer.
type deadPeer struct {
	audioOnlyPeer
}

func (p *deadPeer) PublishAudioFrame([]byte, int) error { return errors.New("peer connection closed") }

func newBreakerTestOrchestrator(t *testing.T) *Orchestrator {
	t.Helper()
	root := t.TempDir()
	charStore, err := character.NewStore(root)
	if err != nil {
		t.Fatal(err)
	}
	disabled := false
	return New(
		newVoiceRecordingInferenceStub(),
		ws.NewHub(),
		NewSessionManager(4),
		nil,
		charStore,
		config.PipelineConfig{AvatarEnabled: &disabled},
	)
}

func TestAudioPublishBreakerTripsOnlyAtThreshold(t *testing.T) {
	orch := newBreakerTestOrchestrator(t)
	dead := &deadPeer{audioOnlyPeer: *newAudioOnlyPeer()}
	var b audioPublishBreaker

	for i := 1; i < audioPublishTripThreshold; i++ {
		if !b.publish(orch, "sess-breaker", "std", dead, []byte{1}, 16000) {
			t.Fatalf("breaker tripped early at failure %d of %d", i, audioPublishTripThreshold)
		}
	}
	if b.publish(orch, "sess-breaker", "std", dead, []byte{1}, 16000) {
		t.Fatal("breaker must trip exactly at the threshold")
	}
}

func TestAudioPublishBreakerResetOnSuccess(t *testing.T) {
	orch := newBreakerTestOrchestrator(t)
	dead := &deadPeer{audioOnlyPeer: *newAudioOnlyPeer()}
	healthy := newAudioOnlyPeer()
	var b audioPublishBreaker

	for i := 0; i < audioPublishTripThreshold-1; i++ {
		if !b.publish(orch, "sess-breaker", "voice", dead, []byte{1}, 16000) {
			t.Fatalf("unexpected trip at failure %d", i+1)
		}
	}
	// One healthy frame resets the streak, so the next failure must not trip.
	var okPeer mediapeer.MediaPeer = healthy
	if !b.publish(orch, "sess-breaker", "voice", okPeer, []byte{1}, 16000) {
		t.Fatal("healthy publish must pass")
	}
	if !b.publish(orch, "sess-breaker", "voice", dead, []byte{1}, 16000) {
		t.Fatal("streak should have been reset by the healthy publish")
	}
}
