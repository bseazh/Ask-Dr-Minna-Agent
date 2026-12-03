package livekit

import (
	"time"

	"github.com/livekit/protocol/auth"
)

// GenerateToken creates a LiveKit JWT token for a participant to join a room.
func GenerateToken(apiKey, apiSecret, roomName, identity string, canPublish bool) (string, error) {
	return GenerateTokenWithMetadata(apiKey, apiSecret, roomName, identity, canPublish, "")
}

// GenerateTokenWithMetadata creates a LiveKit JWT token carrying participant metadata
// (e.g. {"session_id":"...","language":"yue"}) for the Python voice-agent worker.
func GenerateTokenWithMetadata(apiKey, apiSecret, roomName, identity string, canPublish bool, metadata string) (string, error) {
	at := auth.NewAccessToken(apiKey, apiSecret)
	canPublishPtr := new(bool)
	*canPublishPtr = canPublish
	canSubscribePtr := new(bool)
	*canSubscribePtr = true

	grant := &auth.VideoGrant{
		RoomJoin:     true,
		Room:         roomName,
		CanPublish:   canPublishPtr,
		CanSubscribe: canSubscribePtr,
	}

	at.SetVideoGrant(grant).
		SetIdentity(identity).
		SetValidFor(24 * time.Hour)
	if metadata != "" {
		at.SetMetadata(metadata)
	}

	return at.ToJWT()
}
