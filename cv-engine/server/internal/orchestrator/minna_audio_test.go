package orchestrator

import (
	"context"
	"encoding/json"
	"github.com/cyberverse/server/internal/ws"
	"testing"
)

func TestMinnaAudioTapRequiresBothOptIns(t *testing.T) {
	for _, flags := range [][2]string{{"false", "true"}, {"true", "false"}, {"true", "true"}} {
		t.Setenv("MINNA_VOICE_TEST", flags[0])
		t.Setenv("MINNA_FLOWACT_TAP", flags[1])
		hub := ws.NewHub()
		client := &ws.Client{SessionID: "test", Send: make(chan []byte, 4)}
		hub.Register(client)
		orch := New(nil, hub, nil, nil, nil)
		ctx, cancel := context.WithCancel(context.Background())
		send, finish := orch.beginMinnaAudioTap(ctx, "test", 7)
		send([]byte{0, 1}, 16000)
		cancel()
		finish()
		if flags[0] != "true" || flags[1] != "true" {
			if len(client.Send) != 0 {
				t.Fatal("PCM exposed without explicit local opt-ins")
			}
			continue
		}
		var first, last map[string]any
		if err := json.Unmarshal(<-client.Send, &first); err != nil {
			t.Fatal(err)
		}
		if err := json.Unmarshal(<-client.Send, &last); err != nil {
			t.Fatal(err)
		}
		if first["chunk_seq"] != float64(0) || first["turn_seq"] != float64(7) || first["final"] != false || first["pcm"] != "AAE=" {
			t.Fatal("invalid ordered audio event")
		}
		if last["chunk_seq"] != float64(1) || last["final"] != true || last["cancelled"] != true {
			t.Fatal("cancellation not propagated")
		}
	}
}
