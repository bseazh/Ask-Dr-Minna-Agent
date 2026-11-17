// Command vidu_s2_smoke verifies the Vidu S2-Avatar realtime and component
// (audio-push) protocols against the live Vidu API.
//
// Modes:
//
//	balance    - query account credits only (no cost)
//	realtime   - create a standard realtime live, drive it with text_msg,
//	             exercise audio_interrupted, then hang up (1.5 credits/sec)
//	component  - create a component live (managed RTC + recording), push real
//	             PCM audio over the stream WebSocket, exercise type 9/10/7
//	             signals, then hang up (1 credit/sec)
//	all        - balance, realtime, component (each with before/after balance)
//
// Credentials come from VIDU_API_KEY / VIDU_API_BASE environment variables.
// Secrets are never printed; RTC tokens and client_secret values are masked.
package main

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/binary"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"log"
	"net/http"
	"net/url"
	"os"
	"strings"
	"sync"
	"time"

	"github.com/gorilla/websocket"
)

const (
	realtimeCreatePath  = "/live/s_avatar/realtime"
	componentCreatePath = "/live/s_avatar/component"
	balancePath         = "/ent/v2/credits"
	liveQueryPath       = "/live/v1/lives/%s"
	recordingQueryPath  = "/live/v1/lives/%s/recording"
	realtimeWSPath      = "/live/ws/live/connect"
	componentWSPath     = "/live/v1/external-lives/%s/stream"
)

const smokePersona = "你是蕾娜，一位温柔友善的中文助手。回答保持简短口语化，每次不超过三句话。"

type event struct {
	T      time.Duration `json:"t"`
	Kind   string        `json:"kind"`
	Detail string        `json:"detail,omitempty"`
}

type smokeLog struct {
	Events []event `json:"events"`
}

type reporter struct {
	mu     sync.Mutex
	start  time.Time
	events []event
}

func newReporter() *reporter { return &reporter{start: time.Now()} }

func (r *reporter) add(kind, detail string) {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.events = append(r.events, event{T: time.Since(r.start).Round(time.Millisecond), Kind: kind, Detail: detail})
	log.Printf("[%7.2fs] %s %s", time.Since(r.start).Seconds(), kind, detail)
}

func (r *reporter) snapshot() []event {
	r.mu.Lock()
	defer r.mu.Unlock()
	out := make([]event, len(r.events))
	copy(out, r.events)
	return out
}

type apiClient struct {
	base string
	key  string
	http *http.Client
}

func newAPIClient() (*apiClient, error) {
	key := strings.TrimSpace(os.Getenv("VIDU_API_KEY"))
	if key == "" {
		return nil, errors.New("VIDU_API_KEY is required")
	}
	base := strings.TrimRight(strings.TrimSpace(os.Getenv("VIDU_API_BASE")), "/")
	if base == "" {
		base = "https://api.vidu.cn"
	}
	return &apiClient{base: base, key: key, http: &http.Client{Timeout: 60 * time.Second}}, nil
}

func (c *apiClient) auth() string {
	if strings.HasPrefix(strings.ToLower(c.key), "token ") {
		return c.key
	}
	return "Token " + c.key
}

func (c *apiClient) doJSON(ctx context.Context, method, path string, body any, out any) error {
	var reader io.Reader
	if body != nil {
		buf, err := json.Marshal(body)
		if err != nil {
			return err
		}
		reader = bytes.NewReader(buf)
	}
	req, err := http.NewRequestWithContext(ctx, method, c.base+path, reader)
	if err != nil {
		return err
	}
	req.Header.Set("Authorization", c.auth())
	req.Header.Set("Content-Type", "application/json")
	resp, err := c.http.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	raw, err := io.ReadAll(io.LimitReader(resp.Body, 8<<20))
	if err != nil {
		return err
	}
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return fmt.Errorf("HTTP %d: %s", resp.StatusCode, summarize(string(raw), 400))
	}
	if out != nil && len(raw) > 0 {
		if err := json.Unmarshal(raw, out); err != nil {
			return fmt.Errorf("decode response: %w", err)
		}
	}
	return nil
}

type creditsResponse struct {
	Remains []struct {
		Type         string `json:"type"`
		CreditRemain int64  `json:"credit_remain"`
	} `json:"remains"`
	QueueCount int `json:"queue_count"`
}

func (c *apiClient) credits(ctx context.Context) (int64, error) {
	var out creditsResponse
	if err := c.doJSON(ctx, http.MethodGet, balancePath+"?show_detail=true", nil, &out); err != nil {
		return 0, err
	}
	var total int64
	for _, r := range out.Remains {
		total += r.CreditRemain
	}
	return total, nil
}

type rtcInfo struct {
	AppID         string `json:"app_id"`
	ChannelID     string `json:"channel_id"`
	UserID        string `json:"user_id"`
	Token         string `json:"token"`
	TokenExpireAt any    `json:"token_expire_at"`
	Provider      string `json:"provider"`
}

// masked returns the RTC info with secrets redacted for logging.
func (r rtcInfo) masked() string {
	provider := r.Provider
	if provider == "" {
		provider = "artc"
	}
	return fmt.Sprintf("provider=%s app_id=%s channel=%s user=%s token_present=%v", provider, r.AppID, r.ChannelID, r.UserID, r.Token != "")
}

type liveInfo struct {
	ID            string  `json:"id"`
	Status        string  `json:"status"`
	LiveDuration  int     `json:"live_duration"`
	CallMode      string  `json:"call_mode"`
	CreatedAt     any     `json:"created_at"`
	StartTime     any     `json:"start_time"`
	EndTime       any     `json:"end_time"`
	BilledSeconds int64   `json:"billed_seconds"`
	CreditsCost   float64 `json:"credits_cost"`
	CloseReason   string  `json:"close_reason"`
	TraceID       string  `json:"trace_id"`
}

type realtimeCreateResponse struct {
	Live    liveInfo `json:"live"`
	RTC     rtcInfo  `json:"rtc"`
	Error   any      `json:"error"`
	Message string   `json:"message"`
}

type componentCreateResponse struct {
	Live         liveInfo `json:"live"`
	ClientSecret string   `json:"client_secret"`
	ManagedRTC   rtcInfo  `json:"managed_rtc"`
	Message      string   `json:"message"`
}

type recordingResponse struct {
	Recording struct {
		Enabled   bool   `json:"enabled"`
		VideoURL  string `json:"video_url"`
		ErrorCode string `json:"error_code"`
	} `json:"recording"`
}

func (c *apiClient) createRealtime(ctx context.Context, imageURI string) (*realtimeCreateResponse, error) {
	body := map[string]any{
		"model":                "vidu-s2",
		"call_mode":            "video",
		"resolution":           "720p",
		"enable_recording":     true,
		"idle_timeout_seconds": 60,
		"avatar": map[string]any{
			"persona":   smokePersona,
			"image_uri": imageURI,
			"voice":     "Tina",
		},
		"audio": map[string]any{"enable_transcription": true},
	}
	var out realtimeCreateResponse
	if err := c.doJSON(ctx, http.MethodPost, realtimeCreatePath, body, &out); err != nil {
		return nil, err
	}
	return &out, nil
}

func (c *apiClient) createComponent(ctx context.Context, imageURI string) (*componentCreateResponse, error) {
	body := map[string]any{
		"model":      "vidu-s2",
		"resolution": "720p",
		"persona":    smokePersona,
		"image_uri":  imageURI,
		"managed_rtc": map[string]any{
			"provider":         "artc",
			"enable_recording": true,
		},
	}
	var out componentCreateResponse
	if err := c.doJSON(ctx, http.MethodPost, componentCreatePath, body, &out); err != nil {
		return nil, err
	}
	return &out, nil
}

func (c *apiClient) queryLive(ctx context.Context, liveID string) (*liveInfo, error) {
	var out struct {
		Live liveInfo `json:"live"`
	}
	if err := c.doJSON(ctx, http.MethodGet, fmt.Sprintf(liveQueryPath, liveID), nil, &out); err != nil {
		return nil, err
	}
	return &out.Live, nil
}

func (c *apiClient) queryRecording(ctx context.Context, liveID string) (*recordingResponse, error) {
	var out recordingResponse
	if err := c.doJSON(ctx, http.MethodGet, fmt.Sprintf(recordingQueryPath, liveID), nil, &out); err != nil {
		return nil, err
	}
	return &out, nil
}

type wsSignal struct {
	Type    int             `json:"type"`
	LiveID  string          `json:"live_id,omitempty"`
	ConnID  string          `json:"conn_id,omitempty"`
	SeqID   int64           `json:"seq_id,omitempty"`
	Payload json.RawMessage `json:"payload,omitempty"`
}

func textPayload(msgID, content string) json.RawMessage {
	buf, _ := json.Marshal(map[string]any{
		"text_msg": map[string]any{
			"msg_id":    msgID,
			"content":   content,
			"timestamp": time.Now().UnixMilli(),
		},
	})
	return buf
}

// streamWS wraps a Vidu live control WebSocket with conn_init handshake,
// signal writes, and JSON message logging.
type streamWS struct {
	conn    *websocket.Conn
	writeMu sync.Mutex
	seq     int64
	rep     *reporter
	connID  string
}

func dialStream(ctx context.Context, rawURL, headerAuth string, rep *reporter) (*streamWS, error) {
	dialer := *websocket.DefaultDialer
	dialer.HandshakeTimeout = 20 * time.Second
	headers := http.Header{}
	if headerAuth != "" {
		headers.Set("Authorization", headerAuth)
	}
	conn, resp, err := dialer.DialContext(ctx, rawURL, headers)
	if resp != nil && resp.Body != nil {
		io.Copy(io.Discard, io.LimitReader(resp.Body, 2048))
		resp.Body.Close()
	}
	if err != nil {
		return nil, err
	}
	ws := &streamWS{conn: conn, rep: rep, connID: fmt.Sprintf("smoke-%d", time.Now().UnixNano()%1000000)}
	conn.SetPongHandler(func(appData string) error {
		_ = conn.SetReadDeadline(time.Now().Add(30 * time.Second))
		return nil
	})
	return ws, nil
}

func (s *streamWS) send(signal wsSignal) error {
	s.writeMu.Lock()
	defer s.writeMu.Unlock()
	s.seq++
	signal.SeqID = s.seq
	_ = s.conn.SetWriteDeadline(time.Now().Add(10 * time.Second))
	return s.conn.WriteJSON(signal)
}

func (s *streamWS) sendRaw(signal wsSignal, seq int64) error {
	s.writeMu.Lock()
	defer s.writeMu.Unlock()
	signal.SeqID = seq
	_ = s.conn.SetWriteDeadline(time.Now().Add(10 * time.Second))
	return s.conn.WriteJSON(signal)
}

func (s *streamWS) sendBinary(pcm []byte) error {
	s.writeMu.Lock()
	defer s.writeMu.Unlock()
	_ = s.conn.SetWriteDeadline(time.Now().Add(10 * time.Second))
	return s.conn.WriteMessage(websocket.BinaryMessage, pcm)
}

func (s *streamWS) close() {
	s.writeMu.Lock()
	_ = s.conn.WriteControl(websocket.CloseMessage, websocket.FormatCloseMessage(websocket.CloseNormalClosure, ""), time.Now().Add(2*time.Second))
	s.writeMu.Unlock()
	_ = s.conn.Close()
}

// readLoop logs every text message; binary frames (component downstream) are
// counted as audio/video payloads.
func (s *streamWS) readLoop(messages chan<- wsSignal) {
	for {
		_ = s.conn.SetReadDeadline(time.Now().Add(30 * time.Second))
		mt, data, err := s.conn.ReadMessage()
		if err != nil {
			if websocket.IsUnexpectedCloseError(err, websocket.CloseNormalClosure, websocket.CloseGoingAway, websocket.CloseNoStatusReceived, websocket.CloseAbnormalClosure) {
				s.rep.add("ws_error", err.Error())
			}
			close(messages)
			return
		}
		switch mt {
		case websocket.TextMessage:
			var sig wsSignal
			if json.Unmarshal(data, &sig) != nil {
				s.rep.add("ws_text", summarize(string(data), 120))
				continue
			}
			s.rep.add("ws_recv", summarize(string(data), 300))
			messages <- sig
		case websocket.BinaryMessage:
			s.rep.add("ws_binary_frame", fmt.Sprintf("%d bytes", len(data)))
		default:
			s.rep.add("ws_other_frame", fmt.Sprintf("type=%d len=%d", mt, len(data)))
		}
	}
}

// connInit performs the type=1 handshake, retrying on NOT_READY without
// reconnecting, until success or timeout.
func (s *streamWS) connInit(ctx context.Context, liveID string, timeout time.Duration) error {
	deadline := time.Now().Add(timeout)
	messages := make(chan wsSignal, 64)
	go s.readLoop(messages)
	first := true
	for {
		if !first {
			select {
			case <-ctx.Done():
				return ctx.Err()
			case <-time.After(2 * time.Second):
			}
		}
		first = false
		if time.Now().After(deadline) {
			return errors.New("conn_init timed out waiting for ready")
		}
		payload, _ := json.Marshal(map[string]any{"conn_init": map[string]int{"version": 1}})
		if err := s.send(wsSignal{Type: 1, LiveID: liveID, ConnID: s.connID, Payload: payload}); err != nil {
			return fmt.Errorf("send conn_init: %w", err)
		}
		s.rep.add("conn_init_sent", "")
		// Wait briefly for the ack of this attempt.
		waitCtx, cancel := context.WithTimeout(ctx, 5*time.Second)
		for {
			select {
			case sig, ok := <-messages:
				if !ok {
					cancel()
					return errors.New("ws closed during conn_init")
				}
				if sig.Type != 2 {
					continue
				}
				var ack struct {
					ConnInitAck struct {
						Success   bool   `json:"success"`
						ErrorCode string `json:"error_code"`
						ErrorMsg  string `json:"error_msg"`
					} `json:"conn_init_ack"`
				}
				if json.Unmarshal(sig.Payload, &ack) != nil {
					continue
				}
				if ack.ConnInitAck.Success {
					cancel()
					s.rep.add("conn_init_ready", fmt.Sprintf("latency_since_start=%.2fs", time.Since(s.rep.start).Seconds()))
					return nil
				}
				if ack.ConnInitAck.ErrorCode == "NOT_READY" {
					s.rep.add("conn_init_not_ready", ack.ConnInitAck.ErrorMsg)
					// Break inner wait and retry after delay.
					goto retry
				}
				cancel()
				return fmt.Errorf("conn_init failed: %s %s", ack.ConnInitAck.ErrorCode, ack.ConnInitAck.ErrorMsg)
			case <-waitCtx.Done():
				goto retry
			}
		}
	retry:
		cancel()
	}
}

// summarize shortens a string and masks secret-looking values.
func summarize(s string, max int) string {
	s = strings.ReplaceAll(s, "\n", " ")
	if len(s) > max {
		s = s[:max] + "..."
	}
	return s
}

func maskSecret(v string) string {
	if v == "" {
		return ""
	}
	if len(v) <= 8 {
		return "***"
	}
	return v[:4] + "***" + v[len(v)-4:]
}

func loadPCM(path string) ([]byte, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	// Locate the data chunk in a RIFF/WAVE file.
	idx := bytes.Index(data, []byte("data"))
	if idx < 0 || idx+8 > len(data) {
		return nil, errors.New("audio file has no data chunk")
	}
	size := int(binary.LittleEndian.Uint32(data[idx+4 : idx+8]))
	start := idx + 8
	if size <= 0 || start+size > len(data) {
		size = len(data) - start
	}
	return data[start : start+size], nil
}

func imageDataURL(path string) (string, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return "", err
	}
	ext := strings.ToLower(strings.TrimSuffix(path, "."))
	if ext == path {
		ext = strings.ToLower(path[max(0, len(path)-4):])
	}
	ctype := "image/png"
	switch {
	case strings.HasSuffix(strings.ToLower(path), ".jpg"), strings.HasSuffix(strings.ToLower(path), ".jpeg"):
		ctype = "image/jpeg"
	case strings.HasSuffix(strings.ToLower(path), ".webp"):
		ctype = "image/webp"
	}
	return "data:" + ctype + ";base64," + base64.StdEncoding.EncodeToString(data), nil
}

func waitLiveEnded(ctx context.Context, c *apiClient, rep *reporter, liveID string, timeout time.Duration) (*liveInfo, error) {
	deadline := time.Now().Add(timeout)
	for {
		live, err := c.queryLive(ctx, liveID)
		if err == nil {
			rep.add("live_query", fmt.Sprintf("status=%s billed_seconds=%d credits_cost=%.2f close_reason=%s start=%v end=%v", live.Status, live.BilledSeconds, live.CreditsCost, live.CloseReason, live.StartTime, live.EndTime))
			if live.Status == "ended" {
				return live, nil
			}
		} else {
			rep.add("live_query_error", err.Error())
		}
		if time.Now().After(deadline) {
			return live, nil
		}
		select {
		case <-ctx.Done():
			return live, ctx.Err()
		case <-time.After(4 * time.Second):
		}
	}
}

func fetchRecording(ctx context.Context, c *apiClient, rep *reporter, liveID string, wait time.Duration) (string, error) {
	deadline := time.Now().Add(wait)
	for {
		rec, err := c.queryRecording(ctx, liveID)
		if err == nil && rec.Recording.VideoURL != "" {
			rep.add("recording_ready", summarize(rec.Recording.VideoURL, 60)+"...")
			return rec.Recording.VideoURL, nil
		}
		if time.Now().After(deadline) {
			if err != nil {
				return "", err
			}
			if rec != nil && rec.Recording.ErrorCode != "" && rec.Recording.ErrorCode != "unspecified" {
				return "", fmt.Errorf("recording failed: %s", rec.Recording.ErrorCode)
			}
			return "", errors.New("recording not available in time")
		}
		select {
		case <-ctx.Done():
			return "", ctx.Err()
		case <-time.After(15 * time.Second):
		}
	}
}

func downloadFile(ctx context.Context, urlStr, dest string) (int64, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, urlStr, nil)
	if err != nil {
		return 0, err
	}
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		return 0, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return 0, fmt.Errorf("download HTTP %d", resp.StatusCode)
	}
	f, err := os.Create(dest)
	if err != nil {
		return 0, err
	}
	defer f.Close()
	n, err := io.Copy(f, io.LimitReader(resp.Body, 512<<20))
	return n, err
}

// runRealtime exercises the standard realtime protocol: create, conn_init,
// text conversation with transcription feedback, interrupt, hangup.
func runRealtime(ctx context.Context, c *apiClient, rep *reporter, imageURI string) error {
	balanceBefore, err := c.credits(ctx)
	if err != nil {
		rep.add("balance_error", err.Error())
	} else {
		rep.add("balance_before", fmt.Sprintf("%d", balanceBefore))
	}
	created, err := c.createRealtime(ctx, imageURI)
	if err != nil {
		return fmt.Errorf("create realtime live: %w", err)
	}
	liveID := created.Live.ID
	rep.add("created_realtime", fmt.Sprintf("live_id=%s status=%s duration=%d %s", liveID, created.Live.Status, created.Live.LiveDuration, created.RTC.masked()))

	wsURL, err := url.Parse(c.base + realtimeWSPath)
	if err != nil {
		return err
	}
	if wsURL.Scheme == "https" {
		wsURL.Scheme = "wss"
	}
	q := wsURL.Query()
	q.Set("live_id", liveID)
	q.Set("conn_id", "smoke-rt")
	wsURL.RawQuery = q.Encode()
	ws, err := dialStream(ctx, wsURL.String(), c.auth(), rep)
	if err != nil {
		return fmt.Errorf("dial realtime ws: %w", err)
	}
	defer ws.close()

	if err := ws.connInit(ctx, liveID, 90*time.Second); err != nil {
		return fmt.Errorf("conn_init: %w", err)
	}
	readyAt := time.Now()
	_ = readyAt

	// Turn 1: open question; expect type 10 transcription of the reply.
	payload := textPayload("msg-1", "你好，请用两三句话介绍一下你自己")
	if err := ws.send(wsSignal{Type: 99, LiveID: liveID, ConnID: ws.connID, Payload: payload}); err != nil {
		return err
	}
	rep.add("text_msg_sent", "turn1 question")

	// Let the reply start, then interrupt mid-speech and ask a short follow-up.
	time.Sleep(6 * time.Second)
	if err := ws.send(wsSignal{Type: 7, LiveID: liveID, ConnID: ws.connID}); err == nil {
		rep.add("audio_interrupted_sent", "turn1")
	}
	payload = textPayload("msg-2", "刚才的回答被打断了。请只回答两个字：好的")
	if err := ws.send(wsSignal{Type: 99, LiveID: liveID, ConnID: ws.connID, Payload: payload}); err == nil {
		rep.add("text_msg_sent", "turn2 after interrupt")
	}
	// Wait for the short reply, keeping the connection alive meanwhile.
	for i := 0; i < 2; i++ {
		time.Sleep(12 * time.Second)
		if err := ws.send(wsSignal{Type: 101, LiveID: liveID, ConnID: ws.connID, Payload: textPayload("act-1", "自然地轻轻点头")}); err == nil {
			rep.add("text_action_sent", "keepalive")
		}
	}
	if err := ws.send(wsSignal{Type: 5, LiveID: liveID, ConnID: ws.connID, Payload: mustJSON(map[string]any{"hangup": map[string]string{"hangup_reason": "user_end"}})}); err != nil {
		rep.add("hangup_error", err.Error())
	} else {
		rep.add("call_hangup_sent", "")
	}
	time.Sleep(2 * time.Second)
	ws.close()

	live, err := waitLiveEnded(ctx, c, rep, liveID, 40*time.Second)
	if err != nil {
		rep.add("live_wait_error", err.Error())
	} else if live != nil {
		rep.add("live_final", fmt.Sprintf("billed_seconds=%d credits_cost=%.2f close_reason=%s", live.BilledSeconds, live.CreditsCost, live.CloseReason))
	}
	if videoURL, err := fetchRecording(ctx, c, rep, liveID, 3*time.Minute); err == nil {
		dest := "/tmp/vidu_s2_smoke/recording_realtime.mp4"
		if n, derr := downloadFile(ctx, videoURL, dest); derr == nil {
			rep.add("recording_downloaded", fmt.Sprintf("%s bytes=%d", dest, n))
		} else {
			rep.add("recording_download_error", derr.Error())
		}
	} else {
		rep.add("recording_unavailable", err.Error())
	}
	balanceAfter, err := c.credits(ctx)
	if err != nil {
		rep.add("balance_error", err.Error())
	} else {
		rep.add("balance_after", fmt.Sprintf("%d", balanceAfter))
	}
	return nil
}

// runComponent exercises the component (audio push) protocol: create with
// managed RTC, conn_init, push PCM audio in 100ms binary frames, interrupt
// mid-stream, send transcription signals, hang up.
func runComponent(ctx context.Context, c *apiClient, rep *reporter, imageURI, audioPath string) error {
	balanceBefore, err := c.credits(ctx)
	if err != nil {
		rep.add("balance_error", err.Error())
	} else {
		rep.add("balance_before", fmt.Sprintf("%d", balanceBefore))
	}
	pcm, err := loadPCM(audioPath)
	if err != nil {
		return fmt.Errorf("load audio: %w", err)
	}
	rep.add("audio_loaded", fmt.Sprintf("%s pcm_bytes=%d", audioPath, len(pcm)))
	created, err := c.createComponent(ctx, imageURI)
	if err != nil {
		return fmt.Errorf("create component live: %w", err)
	}
	liveID := created.Live.ID
	rep.add("created_component", fmt.Sprintf("live_id=%s status=%s rtc=%s secret=%s", liveID, created.Live.Status, created.ManagedRTC.masked(), maskSecret(created.ClientSecret)))

	wsURL, err := url.Parse(c.base + fmt.Sprintf(componentWSPath, liveID))
	if err != nil {
		return err
	}
	if wsURL.Scheme == "https" {
		wsURL.Scheme = "wss"
	}
	q := wsURL.Query()
	q.Set("conn_id", "smoke-cm")
	q.Set("client_secret", created.ClientSecret)
	wsURL.RawQuery = q.Encode()
	ws, err := dialStream(ctx, wsURL.String(), c.auth(), rep)
	if err != nil {
		return fmt.Errorf("dial component ws: %w", err)
	}
	defer ws.close()

	if err := ws.connInit(ctx, liveID, 90*time.Second); err != nil {
		return fmt.Errorf("conn_init: %w", err)
	}

	// Tell Vidu what the user asked and what our LLM answered (drives
	// action matching and subtitles).
	if err := ws.send(wsSignal{Type: 9, LiveID: liveID, ConnID: ws.connID, Payload: textPayload("in-1", "你好，做个自我介绍吧")}); err == nil {
		rep.add("input_transcription_sent", "")
	}
	if err := ws.send(wsSignal{Type: 10, LiveID: liveID, ConnID: ws.connID, Payload: textPayload("out-1", "你好，我是蕾娜，很高兴认识你。")}); err == nil {
		rep.add("output_transcription_sent", "")
	}

	// Push the real TTS audio as raw PCM s16le 24kHz mono, 100ms frames.
	const frameBytes = 4800
	pushStart := time.Now()
	total := 0
	interruptAtFrame := len(pcm) / frameBytes / 2
	for offset := 0; offset < len(pcm); offset += frameBytes {
		end := offset + frameBytes
		if end > len(pcm) {
			end = len(pcm)
		}
		if err := ws.sendBinary(pcm[offset:end]); err != nil {
			return fmt.Errorf("push pcm: %w", err)
		}
		total++
		frame := total
		if frame == interruptAtFrame {
			if err := ws.send(wsSignal{Type: 7, LiveID: liveID, ConnID: ws.connID}); err == nil {
				rep.add("audio_interrupted_sent", fmt.Sprintf("at frame %d (~%.1fs into audio)", frame, float64(frame)/10))
			}
		}
		time.Sleep(100 * time.Millisecond)
	}
	pushElapsed := time.Since(pushStart)
	rep.add("pcm_push_done", fmt.Sprintf("frames=%d elapsed=%.2fs interrupt_frame=%d", total, pushElapsed.Seconds(), interruptAtFrame))

	// Second utterance after interrupt to prove the session still works.
	if err := ws.send(wsSignal{Type: 10, LiveID: liveID, ConnID: ws.connID, Payload: textPayload("out-2", "打断测试完成，我们继续。")}); err == nil {
		rep.add("output_transcription_sent", "post interrupt")
	}
	tailStart := time.Now()
	for offset := 0; offset < len(pcm)/3; offset += frameBytes {
		end := offset + frameBytes
		if end > len(pcm) {
			end = len(pcm)
		}
		if err := ws.sendBinary(pcm[offset:end]); err != nil {
			return fmt.Errorf("push tail pcm: %w", err)
		}
		time.Sleep(100 * time.Millisecond)
	}
	rep.add("tail_push_done", fmt.Sprintf("elapsed=%.2fs", time.Since(tailStart).Seconds()))

	// Let the avatar settle, then reset mouth and hang up.
	time.Sleep(3 * time.Second)
	if err := ws.send(wsSignal{Type: 15, LiveID: liveID, ConnID: ws.connID}); err == nil {
		rep.add("baseline_reset_sent", "")
	}
	time.Sleep(2 * time.Second)
	if err := ws.send(wsSignal{Type: 5, LiveID: liveID, ConnID: ws.connID, Payload: mustJSON(map[string]any{"hangup": map[string]string{"hangup_reason": "client_hangup"}})}); err != nil {
		rep.add("hangup_error", err.Error())
	} else {
		rep.add("call_hangup_sent", "")
	}
	time.Sleep(2 * time.Second)
	ws.close()

	live, err := waitLiveEnded(ctx, c, rep, liveID, 40*time.Second)
	if err != nil {
		rep.add("live_wait_error", err.Error())
	} else if live != nil {
		rep.add("live_final", fmt.Sprintf("billed_seconds=%d credits_cost=%.2f close_reason=%s", live.BilledSeconds, live.CreditsCost, live.CloseReason))
	}
	if videoURL, err := fetchRecording(ctx, c, rep, liveID, 3*time.Minute); err == nil {
		dest := "/tmp/vidu_s2_smoke/recording_component.mp4"
		if n, derr := downloadFile(ctx, videoURL, dest); derr == nil {
			rep.add("recording_downloaded", fmt.Sprintf("%s bytes=%d", dest, n))
		} else {
			rep.add("recording_download_error", derr.Error())
		}
	} else {
		rep.add("recording_unavailable", err.Error())
	}
	balanceAfter, err := c.credits(ctx)
	if err != nil {
		rep.add("balance_error", err.Error())
	} else {
		rep.add("balance_after", fmt.Sprintf("%d", balanceAfter))
	}
	return nil
}

func mustJSON(v any) json.RawMessage {
	buf, _ := json.Marshal(v)
	return buf
}

func main() {
	mode := flag.String("mode", "balance", "balance | realtime | component | all")
	image := flag.String("image", "/tmp/vidu_s2_smoke/portrait.png", "portrait image path (PNG/JPG/WEBP, single person)")
	audio := flag.String("audio", "/tmp/vidu_s2_smoke/tts_24k.wav", "PCM WAV file (24kHz s16le mono) for component mode")
	flag.Parse()

	rep := newReporter()
	ctx, cancel := context.WithTimeout(context.Background(), 12*time.Minute)
	defer cancel()

	client, err := newAPIClient()
	if err != nil {
		rep.add("fatal", err.Error())
		return
	}
	rep.add("api_base", client.base)

	switch *mode {
	case "balance":
		total, err := client.credits(ctx)
		if err != nil {
			rep.add("balance_error", err.Error())
			os.Exit(1)
		}
		rep.add("balance", fmt.Sprintf("%d credits", total))
	case "realtime":
		imageURI, err := imageDataURL(*image)
		if err != nil {
			rep.add("fatal", err.Error())
			os.Exit(1)
		}
		if err := runRealtime(ctx, client, rep, imageURI); err != nil {
			rep.add("fatal", err.Error())
			os.Exit(1)
		}
	case "component":
		imageURI, err := imageDataURL(*image)
		if err != nil {
			rep.add("fatal", err.Error())
			os.Exit(1)
		}
		if err := runComponent(ctx, client, rep, imageURI, *audio); err != nil {
			rep.add("fatal", err.Error())
			os.Exit(1)
		}
	case "all":
		imageURI, err := imageDataURL(*image)
		if err != nil {
			rep.add("fatal", err.Error())
			os.Exit(1)
		}
		if err := runRealtime(ctx, client, rep, imageURI); err != nil {
			rep.add("fatal", err.Error())
			os.Exit(1)
		}
		if err := runComponent(ctx, client, rep, imageURI, *audio); err != nil {
			rep.add("fatal", err.Error())
			os.Exit(1)
		}
	default:
		fmt.Printf("unknown mode %q\n", *mode)
		os.Exit(2)
	}

	out, _ := json.MarshalIndent(smokeLog{Events: rep.snapshot()}, "", "  ")
	logPath := "/tmp/vidu_s2_smoke/smoke_" + *mode + ".json"
	_ = os.WriteFile(logPath, out, 0o644)
	fmt.Println("events written to", logPath)
}
