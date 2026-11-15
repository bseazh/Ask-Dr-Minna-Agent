package api

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/cyberverse/server/internal/config"
	"github.com/gorilla/websocket"
)

// baiduXilingFakeLive is an in-memory Xiling live API: REST liveRooms plus a
// WebSocket channel that follows the cloud-rendering push-stream protocol.
type baiduXilingFakeLive struct {
	mu sync.Mutex

	// REST state
	openBody    map[string]any
	closeCalled bool
	queryCalled bool
	authHeader  string
	roomStatus  string

	// WS state
	upTexts     []string
	binaryBytes int
	startSeen   bool
	completeOK  bool
	interruptOK bool
	streamReady bool // answer AUDIO_STREAM START with READY (true) or ERROR (false)
	pongs       chan string

	srv *httptest.Server
}

func newBaiduXilingFakeLive(t *testing.T) *baiduXilingFakeLive {
	t.Helper()
	fake := &baiduXilingFakeLive{
		roomStatus:  "OPEN",
		streamReady: true,
		pongs:       make(chan string, 8),
	}
	mux := http.NewServeMux()
	mux.HandleFunc(baiduXilingLiveRoomsPath, fake.handleREST)
	mux.HandleFunc(baiduXilingLiveWSPath, func(w http.ResponseWriter, r *http.Request) {
		fake.handleWS(t, w, r)
	})
	fake.srv = httptest.NewServer(mux)
	t.Cleanup(fake.srv.Close)
	return fake
}

func (f *baiduXilingFakeLive) handleREST(w http.ResponseWriter, req *http.Request) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.authHeader = req.Header.Get("Authorization")
	switch req.Method {
	case http.MethodPost:
		data, err := io.ReadAll(req.Body)
		if err != nil {
			http.Error(w, "bad body", http.StatusBadRequest)
			return
		}
		var body map[string]any
		if err := json.Unmarshal(data, &body); err != nil {
			http.Error(w, "bad json", http.StatusBadRequest)
			return
		}
		f.openBody = body
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{
			"code": 0,
			"message": "success",
			"result": {
				"liveRoom": "room-1",
				"status": "OPEN",
				"output": {
					"brtc": {
						"appId": "brtc-app",
						"roomName": "brtc-room",
						"userId": "pull-user",
						"userToken": "pull-token",
						"feedId": "feed-1",
						"previewBrowseUrl": "https://preview.example.com/room"
					}
				},
				"createTime": "2026-11-15 00:00:00",
				"updateTime": "2026-11-15 00:00:00"
			}
		}`))
	case http.MethodDelete:
		f.closeCalled = true
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"code":0,"message":"success","result":{"liveRoom":"room-1","status":"CLOSE"}}`))
	case http.MethodGet:
		f.queryCalled = true
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"code":0,"message":null,"requestId":"req-1","result":{"liveRoom":"room-1","sessionId":"sl-demo","status":"OPENED"}}`))
	default:
		http.Error(w, "unexpected method", http.StatusMethodNotAllowed)
	}
}

func (f *baiduXilingFakeLive) handleWS(t *testing.T, w http.ResponseWriter, req *http.Request) {
	t.Helper()
	if req.URL.Query().Get("appId") == "" || req.URL.Query().Get("token") == "" ||
		req.URL.Query().Get("expire") == "" || req.URL.Query().Get("liveRoom") == "" {
		http.Error(w, "missing auth params", http.StatusUnauthorized)
		return
	}
	conn, err := (&websocket.Upgrader{}).Upgrade(w, req, nil)
	if err != nil {
		return
	}
	defer conn.Close()

	f.mu.Lock()
	readyStatus := "IDLE"
	f.mu.Unlock()

	// Server initiates a ping; the client must answer with the same payload.
	if err := conn.WriteControl(websocket.PingMessage, []byte("cv-ping"), time.Now().Add(time.Second)); err != nil {
		return
	}
	conn.SetPongHandler(func(payload string) error {
		select {
		case f.pongs <- payload:
		default:
		}
		return nil
	})

	// Initial READY down message (outer id is 0).
	readyEnvelope := map[string]any{
		"id":      0,
		"type":    "READY",
		"code":    0,
		"body":    mustJSONString(map[string]any{"status": readyStatus, "id": 0}),
		"message": "",
	}
	if err := conn.WriteJSON(readyEnvelope); err != nil {
		return
	}

	for {
		messageType, data, err := conn.ReadMessage()
		if err != nil {
			return
		}
		if messageType == websocket.BinaryMessage {
			f.mu.Lock()
			f.binaryBytes += len(data)
			f.mu.Unlock()
			continue
		}
		var envelope struct {
			ID   int    `json:"id"`
			Type string `json:"type"`
			Body string `json:"body"`
		}
		if err := json.Unmarshal(data, &envelope); err != nil {
			continue
		}
		f.mu.Lock()
		f.upTexts = append(f.upTexts, string(data))
		f.mu.Unlock()

		switch envelope.Type {
		case "AUDIO_STREAM":
			var body map[string]any
			_ = json.Unmarshal([]byte(envelope.Body), &body)
			event, _ := body["event"].(string)
			streamID, _ := body["streamId"].(string)
			var replyEvent string
			switch event {
			case "START":
				f.mu.Lock()
				f.startSeen = true
				ready := f.streamReady
				f.mu.Unlock()
				if ready {
					replyEvent = "READY"
				} else {
					replyEvent = "ERROR"
				}
			case "COMPLETE":
				f.mu.Lock()
				f.completeOK = true
				f.mu.Unlock()
				replyEvent = "COMPLETE"
			default:
				replyEvent = "ERROR"
			}
			_ = conn.WriteJSON(map[string]any{
				"id":      envelope.ID,
				"type":    "AUDIO_STREAM",
				"code":    0,
				"body":    mustJSONString(map[string]any{"streamId": streamID, "event": replyEvent}),
				"message": "",
			})
		case "INTERRUPT":
			f.mu.Lock()
			f.interruptOK = true
			f.mu.Unlock()
			_ = conn.WriteJSON(map[string]any{
				"id":      envelope.ID,
				"type":    "INTERRUPT",
				"code":    0,
				"body":    "{}",
				"message": "",
			})
		}
	}
}

func mustJSONString(body map[string]any) string {
	data, err := json.Marshal(body)
	if err != nil {
		return "{}"
	}
	return string(data)
}

func (f *baiduXilingFakeLive) client() *BaiduXilingLiveClient {
	wsBase := "ws://" + strings.TrimPrefix(f.srv.URL, "http://")
	return &BaiduXilingLiveClient{
		APIBase: f.srv.URL,
		WSBase:  wsBase,
		AppID:   "app-id",
		AppKey:  "app-key",
	}
}

func (f *baiduXilingFakeLive) binaryCount() int {
	f.mu.Lock()
	defer f.mu.Unlock()
	return f.binaryBytes
}

func TestBaiduXilingOpenLiveRoomBRTC(t *testing.T) {
	fake := newBaiduXilingFakeLive(t)
	client := fake.client()

	room, err := client.OpenLiveRoom(context.Background(), BaiduXilingLiveRoomInput{
		LiveRoom:           "room-1",
		FigureID:           "figure-1",
		Width:              720,
		Height:             1280,
		BackgroundImageURL: "https://cdn.example.com/bg.png",
		SampleRate:         baiduXilingLiveSampleRate,
	})
	if err != nil {
		t.Fatal(err)
	}
	if !strings.HasPrefix(fake.authHeader, "app-id/") {
		t.Fatalf("expected Authorization to start with app-id, got %q", fake.authHeader)
	}

	body := fake.openBody
	if body["liveRoom"] != "room-1" {
		t.Fatalf("expected liveRoom room-1, got %#v", body["liveRoom"])
	}
	output, ok := body["output"].(map[string]any)
	if !ok || output["mode"] != "BRTC" {
		t.Fatalf("expected output.mode=BRTC, got %#v", body["output"])
	}
	elements, ok := body["elements"].([]any)
	if !ok || len(elements) != 2 {
		t.Fatalf("expected two elements (IMAGE + DIGITAL_HUMAN), got %#v", body["elements"])
	}
	first, _ := elements[0].(map[string]any)
	if first["type"] != "IMAGE" {
		t.Fatalf("expected IMAGE element first, got %#v", elements[0])
	}
	second, _ := elements[1].(map[string]any)
	if second["type"] != "DIGITAL_HUMAN" {
		t.Fatalf("expected DIGITAL_HUMAN element second, got %#v", elements[1])
	}
	dh, _ := second["digitalhuman"].(map[string]any)
	if dh["figureId"] != "figure-1" {
		t.Fatalf("expected figureId figure-1, got %#v", dh)
	}
	audioFormat, _ := body["audioFormat"].(map[string]any)
	if audioFormat["sampleRate"] != float64(16000) {
		t.Fatalf("expected audioFormat.sampleRate 16000, got %#v", audioFormat)
	}

	if room.Status != "OPEN" || room.Name != "room-1" {
		t.Fatalf("unexpected room: %#v", room)
	}
	if room.BRTC == nil || room.BRTC.UserID != "pull-user" || room.BRTC.FeedID != "feed-1" ||
		room.BRTC.PreviewBrowseURL != "https://preview.example.com/room" || room.BRTC.UserToken != "pull-token" {
		t.Fatalf("unexpected BRTC info: %#v", room.BRTC)
	}
}

func TestBaiduXilingOpenLiveRoomRejectsNonStandardSampleRate(t *testing.T) {
	client := &BaiduXilingLiveClient{AppID: "app-id", AppKey: "app-key"}
	_, err := client.OpenLiveRoom(context.Background(), BaiduXilingLiveRoomInput{
		LiveRoom:   "room-1",
		FigureID:   "figure-1",
		SampleRate: 24000,
	})
	if err == nil || !strings.Contains(err.Error(), "16000") {
		t.Fatalf("expected 16000-only error, got %v", err)
	}
}

func TestBaiduXilingCloseAndQueryLiveRoom(t *testing.T) {
	fake := newBaiduXilingFakeLive(t)
	client := fake.client()

	room, err := client.CloseLiveRoom(context.Background(), "room-1")
	if err != nil {
		t.Fatal(err)
	}
	if room.Status != "CLOSE" || room.Name != "room-1" {
		t.Fatalf("unexpected close room: %#v", room)
	}
	fake.mu.Lock()
	closed := fake.closeCalled
	fake.mu.Unlock()
	if !closed {
		t.Fatal("expected DELETE to be sent")
	}

	room, err = client.QueryLiveRoom(context.Background(), "room-1")
	if err != nil {
		t.Fatal(err)
	}
	if room.Status != "OPENED" || room.SessionID != "sl-demo" {
		t.Fatalf("unexpected query room: %#v", room)
	}
}

func TestBaiduXilingLiveSessionReadyAndAudioStream(t *testing.T) {
	fake := newBaiduXilingFakeLive(t)
	client := fake.client()
	ctx := context.Background()

	session, err := client.Dial(ctx, "room-1")
	if err != nil {
		t.Fatal(err)
	}
	defer session.Close()
	if got := session.ReadyStatus(); got != "IDLE" {
		t.Fatalf("expected READY status IDLE, got %q", got)
	}

	streamID := "cv-smoke-1"
	if err := session.StartAudioStream(ctx, streamID); err != nil {
		t.Fatal(err)
	}

	// Three paced binary frames (well under the 256KB per-frame limit).
	for i := 0; i < 3; i++ {
		if err := session.SendAudio(ctx, make([]byte, 3200)); err != nil {
			t.Fatal(err)
		}
		time.Sleep(10 * time.Millisecond)
	}
	if got := fake.binaryCount(); got != 3*3200 {
		t.Fatalf("expected 9600 binary bytes at server, got %d", got)
	}

	if err := session.CompleteAudioStream(ctx, streamID); err != nil {
		t.Fatal(err)
	}

	if err := session.Interrupt(ctx); err != nil {
		t.Fatal(err)
	}

	fake.mu.Lock()
	defer fake.mu.Unlock()
	if !fake.startSeen || !fake.completeOK || !fake.interruptOK {
		t.Fatalf("expected START/COMPLETE/INTERRUPT at server: start=%v complete=%v interrupt=%v", fake.startSeen, fake.completeOK, fake.interruptOK)
	}
	// START body must declare the 16kHz sample rate.
	found := false
	for _, raw := range fake.upTexts {
		var envelope struct {
			Type string `json:"type"`
			Body string `json:"body"`
		}
		if err := json.Unmarshal([]byte(raw), &envelope); err != nil {
			continue
		}
		if envelope.Type == "AUDIO_STREAM" && strings.Contains(envelope.Body, "\"event\":\"START\"") {
			found = true
			if !strings.Contains(envelope.Body, "\"sampleRate\":16000") {
				t.Fatalf("expected sampleRate 16000 in START body, got %s", envelope.Body)
			}
		}
	}
	if !found {
		t.Fatalf("expected AUDIO_STREAM START up-message, got %#v", fake.upTexts)
	}
}

func TestBaiduXilingLiveSendAudioRejectsOversizedChunk(t *testing.T) {
	fake := newBaiduXilingFakeLive(t)
	client := fake.client()
	ctx := context.Background()

	session, err := client.Dial(ctx, "room-1")
	if err != nil {
		t.Fatal(err)
	}
	defer session.Close()

	if err := session.SendAudio(ctx, make([]byte, baiduXilingLiveBinaryMaxBytes+1)); err == nil {
		t.Fatal("expected oversized binary frame to be rejected")
	}
	if err := session.SendAudio(ctx, nil); err != nil {
		t.Fatalf("empty frame should be a no-op, got %v", err)
	}
}

func TestBaiduXilingLiveStartStreamErrorEvent(t *testing.T) {
	fake := newBaiduXilingFakeLive(t)
	fake.mu.Lock()
	fake.streamReady = false
	fake.mu.Unlock()
	client := fake.client()
	ctx := context.Background()

	session, err := client.Dial(ctx, "room-1")
	if err != nil {
		t.Fatal(err)
	}
	defer session.Close()

	err = session.StartAudioStream(ctx, "stream-x")
	if err == nil || !strings.Contains(err.Error(), "ERROR") {
		t.Fatalf("expected ERROR event from START, got %v", err)
	}
}

func TestBaiduXilingLivePingPong(t *testing.T) {
	fake := newBaiduXilingFakeLive(t)
	client := fake.client()

	session, err := client.Dial(context.Background(), "room-1")
	if err != nil {
		t.Fatal(err)
	}
	defer session.Close()

	select {
	case payload := <-fake.pongs:
		if payload != "cv-ping" {
			t.Fatalf("expected pong payload cv-ping, got %q", payload)
		}
	case <-time.After(3 * time.Second):
		t.Fatal("timed out waiting for pong reply from client")
	}
}

func TestBaiduXilingLiveClientFromSettings(t *testing.T) {
	t.Setenv("BAIDU_XILING_APP_ID", "env-app")
	t.Setenv("BAIDU_XILING_APP_KEY", "env-key")
	t.Setenv("BAIDU_XILING_FIGURE_ID", "3953682")
	settings := config.LoadBaiduXilingSettings().WithDefaults()
	client := NewBaiduXilingLiveClient(settings)
	if client.AppID != "env-app" || client.APIBase != "https://open.xiling.baidu.com" ||
		client.WSBase != "wss://open.xiling.baidu.com" {
		t.Fatalf("unexpected client defaults: %#v", client)
	}
}
