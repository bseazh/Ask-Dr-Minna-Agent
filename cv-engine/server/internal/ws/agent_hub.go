package ws

import (
	"encoding/json"
	"log"
	"net/http"
	"sync"

	"github.com/gorilla/websocket"
)

type agentConn struct {
	sessionID string
	conn      *websocket.Conn
	send      chan []byte
}

// AgentHub manages WebSocket connections from the Python livekit-agents
// voice-agent worker, relaying browser events to the agent and agent events
// (transcript, avatar_status, error) to the browser Hub.
type AgentHub struct {
	mu     sync.RWMutex
	agents map[string]*agentConn
}

func NewAgentHub() *AgentHub {
	return &AgentHub{
		agents: make(map[string]*agentConn),
	}
}

func (ah *AgentHub) HasAgent(sessionID string) bool {
	ah.mu.RLock()
	defer ah.mu.RUnlock()
	_, ok := ah.agents[sessionID]
	return ok
}

func (ah *AgentHub) SendJSON(sessionID string, payload any) bool {
	data, err := json.Marshal(payload)
	if err != nil {
		return false
	}
	ah.mu.RLock()
	ag, ok := ah.agents[sessionID]
	ah.mu.RUnlock()
	if !ok {
		return false
	}
	select {
	case ag.send <- data:
		return true
	default:
		log.Printf("agent_hub: dropping message for slow voice-agent session %s", sessionID)
		return false
	}
}

func (ah *AgentHub) register(ag *agentConn) {
	ah.mu.Lock()
	if old, ok := ah.agents[ag.sessionID]; ok {
		close(old.send)
		_ = old.conn.Close()
	}
	ah.agents[ag.sessionID] = ag
	ah.mu.Unlock()
}

func (ah *AgentHub) unregister(ag *agentConn) {
	ah.mu.Lock()
	if cur, ok := ah.agents[ag.sessionID]; ok && cur == ag {
		delete(ah.agents, ag.sessionID)
		close(ag.send)
	}
	ah.mu.Unlock()
}

// ServeAgentWS upgrades the voice-agent WS connection and relays messages
// bidirectionally between voice-agent and browser Hub.
func (ah *AgentHub) ServeAgentWS(browserHub *Hub, sessionID string, w http.ResponseWriter, r *http.Request) {
	conn, err := upgrader.Upgrade(w, r, nil)
	if err != nil {
		log.Printf("agent_hub: upgrade failed for session %s: %v", sessionID, err)
		return
	}
	ag := &agentConn{
		sessionID: sessionID,
		conn:      conn,
		send:      make(chan []byte, 64),
	}
	ah.register(ag)
	defer func() {
		ah.unregister(ag)
		_ = conn.Close()
	}()

	go func() {
		for msg := range ag.send {
			if err := conn.WriteMessage(websocket.TextMessage, msg); err != nil {
				return
			}
		}
	}()

	for {
		_, raw, err := conn.ReadMessage()
		if err != nil {
			return
		}
		if browserHub != nil && len(raw) > 0 {
			browserHub.Broadcast(sessionID, raw)
		}
	}
}
