package ws

import (
	"encoding/json"
	"testing"
)

func TestAgentHubEnqueueOrSendReplaysOnRegister(t *testing.T) {
	hub := NewAgentHub()
	const sessionID = "sess-early-ready"

	delivered := hub.EnqueueOrSend(sessionID, WSMessage{Type: "client_media_ready"})
	if delivered {
		t.Fatalf("expected early event to be queued when no agent is connected")
	}

	ag := &agentConn{
		sessionID: sessionID,
		send:      make(chan []byte, 64),
	}
	hub.register(ag)

	select {
	case raw := <-ag.send:
		var got WSMessage
		if err := json.Unmarshal(raw, &got); err != nil {
			t.Fatalf("unmarshal replayed message: %v", err)
		}
		if got.Type != "client_media_ready" {
			t.Fatalf("expected client_media_ready, got %q", got.Type)
		}
	default:
		t.Fatalf("expected queued client_media_ready to be replayed on register")
	}

	// Second call after agent is connected delivers immediately.
	delivered = hub.EnqueueOrSend(sessionID, WSMessage{Type: "client_media_ready"})
	if !delivered {
		t.Fatalf("expected immediate delivery after agent registered")
	}
}

func TestAgentHubClearPendingDropsQueuedEvents(t *testing.T) {
	hub := NewAgentHub()
	const sessionID = "sess-closed"

	hub.EnqueueOrSend(sessionID, WSMessage{Type: "client_media_ready"})
	hub.ClearPending(sessionID)

	ag := &agentConn{
		sessionID: sessionID,
		send:      make(chan []byte, 64),
	}
	hub.register(ag)

	select {
	case raw := <-ag.send:
		t.Fatalf("expected no replayed event after ClearPending, got %s", string(raw))
	default:
	}
}
