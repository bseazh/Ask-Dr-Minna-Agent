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

const maxPendingAgentMessages = 16

// AgentHub manages WebSocket connections from the Python livekit-agents
// voice-agent worker, relaying browser events to the agent and agent events
// (transcript, avatar_status, error) to the browser Hub.
type AgentHub struct {
	mu      sync.RWMutex
	agents  map[string]*agentConn
	pending map[string][][]byte
}

func NewAgentHub() *AgentHub {
	return &AgentHub{
		agents:  make(map[string]*agentConn),
		pending: make(map[string][][]byte),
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

// EnqueueOrSend delivers payload immediately if the voice-agent for sessionID
// is already connected, or buffers it so it is replayed as soon as the agent
// connects via ServeAgentWS. Returns true when delivered immediately.
func (ah *AgentHub) EnqueueOrSend(sessionID string, payload any) bool {
	data, err := json.Marshal(payload)
	if err != nil {
		return false
	}
	ah.mu.Lock()
	if ag, ok := ah.agents[sessionID]; ok {
		ah.mu.Unlock()
		select {
		case ag.send <- data:
			return true
		default:
			log.Printf("agent_hub: dropping message for slow voice-agent session %s", sessionID)
			return false
		}
	}
	queue := ah.pending[sessionID]
	if len(queue) < maxPendingAgentMessages {
		ah.pending[sessionID] = append(queue, data)
	}
	ah.mu.Unlock()
	log.Printf("agent_hub: queued early event for session %s pending voice-agent ws_bridge", sessionID)
	return false
}

// ClearPending drops any buffered pre-connect events for a closed session.
func (ah *AgentHub) ClearPending(sessionID string) {
	ah.mu.Lock()
	delete(ah.pending, sessionID)
	ah.mu.Unlock()
}

func (ah *AgentHub) register(ag *agentConn) {
	ah.mu.Lock()
	if old, ok := ah.agents[ag.sessionID]; ok {
		close(old.send)
		_ = old.conn.Close()
	}
	ah.agents[ag.sessionID] = ag
	queued := ah.pending[ag.sessionID]
	delete(ah.pending, ag.sessionID)
	for _, data := range queued {
		select {
		case ag.send <- data:
		default:
			log.Printf("agent_hub: dropping queued message for session %s", ag.sessionID)
		}
	}
	ah.mu.Unlock()
	if len(queued) > 0 {
		log.Printf("agent_hub: replayed %d queued event(s) to voice-agent session %s", len(queued), ag.sessionID)
	}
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
