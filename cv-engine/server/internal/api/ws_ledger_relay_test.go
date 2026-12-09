package api

import (
	"encoding/json"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/cyberverse/server/internal/orchestrator"
	"github.com/gorilla/websocket"
)

// Phase 6 (FR-027 hook ③): the avatar page's toolbox pause/resume travels as
// ledger_pause / ledger_resume chat-WS messages and must reach the voice-agent
// bridge verbatim — the voice-agent owns the ledger lifecycle for LiveKit
// funnels, so the engine relays instead of acting.
func TestWebSocketRelaysLedgerPauseResumeToAgent(t *testing.T) {
	mgr := orchestrator.NewSessionManager(4)
	t.Cleanup(mgr.Stop)
	router := newTestRouterWithMgr(mgr)
	if _, err := mgr.Create("ws-ledger-fwd", orchestrator.ModeStandard, ""); err != nil {
		t.Fatal(err)
	}
	srv := httptest.NewServer(router.mux)
	t.Cleanup(srv.Close)
	wsURL := "ws://" + strings.TrimPrefix(srv.URL, "http://")

	agentWS, resp, err := websocket.DefaultDialer.Dial(wsURL+"/ws/agent/ws-ledger-fwd", nil)
	if err != nil {
		t.Fatalf("agent dial failed: %v (http %v)", err, resp)
	}
	t.Cleanup(func() { _ = agentWS.Close() })

	browserWS, resp2, err := websocket.DefaultDialer.Dial(wsURL+"/ws/chat/ws-ledger-fwd", nil)
	if err != nil {
		t.Fatalf("chat dial failed: %v (http %v)", err, resp2)
	}
	t.Cleanup(func() { _ = browserWS.Close() })

	for _, want := range []string{"ledger_pause", "ledger_resume"} {
		if err := browserWS.WriteJSON(map[string]any{"type": want}); err != nil {
			t.Fatalf("browser send %s: %v", want, err)
		}
		_ = agentWS.SetReadDeadline(time.Now().Add(3 * time.Second))
		_, raw, err := agentWS.ReadMessage()
		if err != nil {
			t.Fatalf("agent read %s: %v", want, err)
		}
		var got map[string]any
		if err := json.Unmarshal(raw, &got); err != nil {
			t.Fatalf("agent payload not JSON: %v (%s)", err, raw)
		}
		if got["type"] != want {
			t.Fatalf("agent got type %v, want %s", got["type"], want)
		}
	}
}
