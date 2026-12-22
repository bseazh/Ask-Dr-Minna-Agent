package livekit

import (
	"strings"
	"testing"
)

func TestGenerateTokenWithMetadataProducesJWT(t *testing.T) {
	token, err := GenerateTokenWithMetadata("test-key", "test-secret-that-is-long-enough-for-jwt", "minna-voice-room-123", "user-1", false, "")
	if err != nil {
		t.Fatalf("GenerateTokenWithMetadata failed: %v", err)
	}
	if token == "" {
		t.Fatal("expected non-empty token")
	}
	parts := strings.Split(token, ".")
	if len(parts) != 3 {
		t.Fatalf("expected JWT with 3 parts, got %d", len(parts))
	}
}

func TestRoomName(t *testing.T) {
	name := RoomName("abc-123")
	if name != "minna-voice-abc-123" {
		t.Errorf("expected minna-voice-abc-123, got %s", name)
	}
}
