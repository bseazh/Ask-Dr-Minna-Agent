package api

import (
	"context"
	"encoding/json"
	"fmt"
	"log"
	"net/http"
	"net/url"
	"strings"
	"sync"
	"time"

	"github.com/cyberverse/server/internal/config"
	"github.com/gorilla/websocket"
)

// Cloud rendering push-stream (云渲染推流) protocol implementation:
// https://cloud.baidu.com/doc/AI_DH/s/Sm1h9a4dh
//
// Flow: POST /api/digitalhuman/open/v1/liveRooms (output.mode=BRTC) ->
// wss://.../live/2d/ws?appId=&token=&expire=&liveRoom= -> server READY ->
// AUDIO_STREAM up START / binary PCM / up COMPLETE -> INTERRUPT ->
// DELETE /api/digitalhuman/open/v1/liveRooms.

const (
	baiduXilingLiveRoomsPath      = "/api/digitalhuman/open/v1/liveRooms"
	baiduXilingLiveWSPath         = "/live/2d/ws"
	baiduXilingLiveDefaultTimeout = 20 * time.Second
	// baiduXilingLiveBinaryMaxBytes is the documented per-frame binary limit.
	baiduXilingLiveBinaryMaxBytes = 256 * 1024
	// baiduXilingLiveSampleRate is the only supported input sample rate.
	baiduXilingLiveSampleRate = 16000
)

// Up-message types (client -> Baidu).
const (
	baiduXilingUpAudioStream = "AUDIO_STREAM"
	baiduXilingUpInterrupt   = "INTERRUPT"
)

// Down-message events for AUDIO_STREAM (Baidu -> client).
const (
	baiduXilingEventReady       = "READY"
	baiduXilingEventStart       = "START"
	baiduXilingEventComplete    = "COMPLETE"
	baiduXilingEventError       = "ERROR"
	baiduXilingEventInterrupted = "INTERRUPTED"
)

// BaiduXilingLiveClient talks to the Xiling cloud-rendering push-stream API.
type BaiduXilingLiveClient struct {
	APIBase    string
	WSBase     string
	AppID      string
	AppKey     string
	HTTPClient *http.Client
	Dialer     *websocket.Dialer
}

// NewBaiduXilingLiveClient builds a client from loaded settings.
func NewBaiduXilingLiveClient(settings config.BaiduXilingSettings) *BaiduXilingLiveClient {
	s := settings.WithDefaults()
	return &BaiduXilingLiveClient{
		APIBase: strings.TrimRight(s.APIBase, "/"),
		WSBase:  strings.TrimRight(s.WSBase, "/"),
		AppID:   s.AppID,
		AppKey:  s.AppKey,
	}
}

func (c *BaiduXilingLiveClient) httpClient() *http.Client {
	if c.HTTPClient != nil {
		return c.HTTPClient
	}
	return http.DefaultClient
}

func (c *BaiduXilingLiveClient) dialer() *websocket.Dialer {
	if c.Dialer != nil {
		return c.Dialer
	}
	return websocket.DefaultDialer
}

func (c *BaiduXilingLiveClient) apiBase() string {
	if base := strings.TrimRight(strings.TrimSpace(c.APIBase), "/"); base != "" {
		return base
	}
	return "https://open.xiling.baidu.com"
}

func (c *BaiduXilingLiveClient) wsBase() string {
	if base := strings.TrimRight(strings.TrimSpace(c.WSBase), "/"); base != "" {
		return base
	}
	return "wss://open.xiling.baidu.com"
}

func (c *BaiduXilingLiveClient) authParts() (string, string) {
	expireTime := time.Now().UTC().Add(10 * time.Minute).Format("2006-01-02T15:04:05.000Z")
	return baiduXilingSignature(c.AppID, c.AppKey, expireTime), expireTime
}

// BaiduXilingBRTCInfo is the BRTC join info returned for output.mode=BRTC.
type BaiduXilingBRTCInfo struct {
	AppID            string `json:"app_id"`
	RoomName         string `json:"room_name"`
	UserID           string `json:"user_id"`
	UserToken        string `json:"user_token"`
	FeedID           string `json:"feed_id"`
	PreviewBrowseURL string `json:"preview_browse_url"`
}

// BaiduXilingLiveRoom describes a live room returned by open/close/query.
type BaiduXilingLiveRoom struct {
	Name        string               `json:"name"`
	Status      string               `json:"status"`
	SessionID   string               `json:"session_id,omitempty"`
	BRTC        *BaiduXilingBRTCInfo `json:"brtc,omitempty"`
	RTMPPullURL string               `json:"rtmp_pull_url,omitempty"`
}

// BaiduXilingLiveRoomInput describes the open-liveRooms request.
type BaiduXilingLiveRoomInput struct {
	LiveRoom           string
	FigureID           string
	Width              int
	Height             int
	BackgroundImageURL string
	// OutputMode is "BRTC" (default, low latency) or "RTMP".
	OutputMode string
	// SampleRate must be 16000; the platform currently supports only 16000.
	SampleRate int
}

type baiduXilingLiveRoomResponse struct {
	Code    int             `json:"code"`
	Message json.RawMessage `json:"message"`
	Result  struct {
		LiveRoom  string `json:"liveRoom"`
		SessionID string `json:"sessionId"`
		Status    string `json:"status"`
		Output    struct {
			RTMP struct {
				PullURL string `json:"pullUrl"`
			} `json:"rtmp"`
			BRTC *struct {
				AppID            string `json:"appId"`
				RoomName         string `json:"roomName"`
				UserID           string `json:"userId"`
				UserToken        string `json:"userToken"`
				FeedID           string `json:"feedId"`
				PreviewBrowseURL string `json:"previewBrowseUrl"`
			} `json:"brtc"`
		} `json:"output"`
	} `json:"result"`
}

// OpenLiveRoom opens a live room that renders the figure and exposes a
// BRTC (or RTMP) stream. The room auto-closes if no WebSocket connects
// within one minute, so dial promptly after this call.
func (c *BaiduXilingLiveClient) OpenLiveRoom(ctx context.Context, in BaiduXilingLiveRoomInput) (*BaiduXilingLiveRoom, error) {
	if strings.TrimSpace(in.LiveRoom) == "" {
		return nil, fmt.Errorf("Baidu Xiling liveRoom name is required")
	}
	if strings.TrimSpace(in.FigureID) == "" {
		return nil, fmt.Errorf("Baidu Xiling figure_id is required")
	}
	sampleRate := in.SampleRate
	if sampleRate <= 0 {
		sampleRate = baiduXilingLiveSampleRate
	}
	if sampleRate != baiduXilingLiveSampleRate {
		return nil, fmt.Errorf("Baidu Xiling liveRooms only supports %d Hz input audio, got %d", baiduXilingLiveSampleRate, sampleRate)
	}
	outputMode := strings.ToUpper(strings.TrimSpace(in.OutputMode))
	if outputMode == "" {
		outputMode = "BRTC"
	}
	if outputMode != "BRTC" && outputMode != "RTMP" {
		return nil, fmt.Errorf("Baidu Xiling output mode must be BRTC or RTMP, got %q", outputMode)
	}
	width, height := in.Width, in.Height
	if width <= 0 || height <= 0 {
		width, height = 1080, 1920
	}

	// elements order is fixed: IMAGE first, DIGITAL_HUMAN second.
	elements := []map[string]any{}
	if bg := strings.TrimSpace(in.BackgroundImageURL); bg != "" {
		elements = append(elements, map[string]any{
			"type": "IMAGE",
			"image": map[string]any{
				"location": map[string]any{"top": 0, "left": 0, "width": width, "height": height},
				"url":      bg,
			},
		})
	}
	elements = append(elements, map[string]any{
		"type":         "DIGITAL_HUMAN",
		"digitalhuman": map[string]any{"figureId": strings.TrimSpace(in.FigureID)},
	})
	output := map[string]any{"mode": outputMode}

	payload := map[string]any{
		"liveRoom":    strings.TrimSpace(in.LiveRoom),
		"resolution":  map[string]any{"width": width, "height": height},
		"elements":    elements,
		"output":      output,
		"audioFormat": map[string]any{"sampleRate": sampleRate, "lan": "auto"},
	}

	var resp baiduXilingLiveRoomResponse
	if err := c.doJSON(ctx, http.MethodPost, baiduXilingLiveRoomsPath, nil, payload, &resp); err != nil {
		return nil, err
	}
	return resp.toLiveRoom(), nil
}

// CloseLiveRoom closes a live room and releases the render concurrency slot.
func (c *BaiduXilingLiveClient) CloseLiveRoom(ctx context.Context, liveRoom string) (*BaiduXilingLiveRoom, error) {
	liveRoom = strings.TrimSpace(liveRoom)
	if liveRoom == "" {
		return nil, fmt.Errorf("Baidu Xiling liveRoom name is required")
	}
	params := url.Values{"liveRoom": []string{liveRoom}}
	var resp baiduXilingLiveRoomResponse
	if err := c.doJSON(ctx, http.MethodDelete, baiduXilingLiveRoomsPath, params, nil, &resp); err != nil {
		return nil, err
	}
	return resp.toLiveRoom(), nil
}

// QueryLiveRoom reads current room status (OPENED/CLOSED) and sessionId.
func (c *BaiduXilingLiveClient) QueryLiveRoom(ctx context.Context, liveRoom string) (*BaiduXilingLiveRoom, error) {
	liveRoom = strings.TrimSpace(liveRoom)
	if liveRoom == "" {
		return nil, fmt.Errorf("Baidu Xiling liveRoom name is required")
	}
	params := url.Values{"liveRoom": []string{liveRoom}}
	var resp baiduXilingLiveRoomResponse
	if err := c.doJSON(ctx, http.MethodGet, baiduXilingLiveRoomsPath, params, nil, &resp); err != nil {
		return nil, err
	}
	return resp.toLiveRoom(), nil
}

func (c *BaiduXilingLiveClient) doJSON(ctx context.Context, method, path string, params url.Values, body any, out *baiduXilingLiveRoomResponse) error {
	endpoint := c.apiBase() + path
	if len(params) > 0 {
		endpoint += "?" + params.Encode()
	}
	var reader *strings.Reader
	if body != nil {
		data, err := json.Marshal(body)
		if err != nil {
			return err
		}
		reader = strings.NewReader(string(data))
	}
	var req *http.Request
	var err error
	if reader != nil {
		req, err = http.NewRequestWithContext(ctx, method, endpoint, reader)
	} else {
		req, err = http.NewRequestWithContext(ctx, method, endpoint, nil)
	}
	if err != nil {
		return err
	}
	expireTime := time.Now().UTC().Add(10 * time.Minute).Format("2006-01-02T15:04:05.000Z")
	req.Header.Set("Authorization", baiduXilingAuthorization(c.AppID, c.AppKey, expireTime))
	if body != nil {
		req.Header.Set("Content-Type", "application/json;charset=utf-8")
	}

	resp, err := c.httpClient().Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return fmt.Errorf("Baidu Xiling liveRooms %s failed: HTTP %d", method, resp.StatusCode)
	}
	if err := json.NewDecoder(resp.Body).Decode(out); err != nil {
		return err
	}
	if out.Code != 0 {
		return fmt.Errorf("Baidu Xiling liveRooms %s failed: code=%d message=%s", method, out.Code, baiduXilingMessage(out.Message))
	}
	return nil
}

func (r *baiduXilingLiveRoomResponse) toLiveRoom() *BaiduXilingLiveRoom {
	room := &BaiduXilingLiveRoom{
		Name:        strings.TrimSpace(r.Result.LiveRoom),
		Status:      strings.TrimSpace(r.Result.Status),
		SessionID:   strings.TrimSpace(r.Result.SessionID),
		RTMPPullURL: strings.TrimSpace(r.Result.Output.RTMP.PullURL),
	}
	if r.Result.Output.BRTC != nil {
		room.BRTC = &BaiduXilingBRTCInfo{
			AppID:            strings.TrimSpace(r.Result.Output.BRTC.AppID),
			RoomName:         strings.TrimSpace(r.Result.Output.BRTC.RoomName),
			UserID:           strings.TrimSpace(r.Result.Output.BRTC.UserID),
			UserToken:        strings.TrimSpace(r.Result.Output.BRTC.UserToken),
			FeedID:           strings.TrimSpace(r.Result.Output.BRTC.FeedID),
			PreviewBrowseURL: strings.TrimSpace(r.Result.Output.BRTC.PreviewBrowseURL),
		}
	}
	return room
}

// baiduXilingLiveBody tolerates the documented "body is a json string"
// format as well as a nested JSON object for robustness.
type baiduXilingLiveBody map[string]any

func (b *baiduXilingLiveBody) UnmarshalJSON(data []byte) error {
	trimmed := strings.TrimSpace(string(data))
	if trimmed == "" || trimmed == "null" {
		*b = baiduXilingLiveBody{}
		return nil
	}
	if strings.HasPrefix(trimmed, "\"") {
		var text string
		if err := json.Unmarshal(data, &text); err != nil {
			return err
		}
		text = strings.TrimSpace(text)
		if text == "" {
			*b = baiduXilingLiveBody{}
			return nil
		}
		var obj map[string]any
		if err := json.Unmarshal([]byte(text), &obj); err != nil {
			// Non-JSON string body: keep it under a synthetic key.
			*b = baiduXilingLiveBody{"raw": text}
			return nil
		}
		*b = obj
		return nil
	}
	var obj map[string]any
	if err := json.Unmarshal(data, &obj); err != nil {
		return err
	}
	*b = obj
	return nil
}

func (b baiduXilingLiveBody) string(key string) string {
	value, _ := b[key].(string)
	return value
}

type baiduXilingLiveDownMessage struct {
	ID      int                 `json:"id"`
	Type    string              `json:"type"`
	Code    int                 `json:"code"`
	Message string              `json:"message"`
	Body    baiduXilingLiveBody `json:"body"`
}

// BaiduXilingLiveSession is a live-room WebSocket session. The protocol
// allows one connection per room; the server sends a READY status message
// after the connection is established.
type BaiduXilingLiveSession struct {
	conn   *websocket.Conn
	client *BaiduXilingLiveClient

	writeMu sync.Mutex
	idMu    sync.Mutex
	nextID  int

	subsMu sync.Mutex
	subs   map[chan baiduXilingLiveDownMessage]struct{}

	done     chan struct{}
	doneOnce sync.Once
	errMu    sync.Mutex
	fatalErr error

	readyMu       sync.Mutex
	readyStatus   string
	readyRenderID int
}

// Dial connects to the room's WebSocket channel and blocks until the server
// READY message arrives (the full link is then usable for drive commands).
func (c *BaiduXilingLiveClient) Dial(ctx context.Context, liveRoom string) (*BaiduXilingLiveSession, error) {
	liveRoom = strings.TrimSpace(liveRoom)
	if liveRoom == "" {
		return nil, fmt.Errorf("Baidu Xiling liveRoom name is required")
	}
	token, expire := c.authParts()
	params := url.Values{}
	params.Set("appId", c.AppID)
	params.Set("token", token)
	params.Set("expire", expire)
	params.Set("liveRoom", liveRoom)
	wsURL := c.wsBase() + baiduXilingLiveWSPath + "?" + params.Encode()

	dialCtx, cancel := context.WithTimeout(ctx, baiduXilingLiveDefaultTimeout)
	defer cancel()
	conn, _, err := c.dialer().DialContext(dialCtx, wsURL, nil)
	if err != nil {
		return nil, fmt.Errorf("Baidu Xiling live WS dial failed: %w", err)
	}
	session := &BaiduXilingLiveSession{
		conn:   conn,
		client: c,
		nextID: 0,
		subs:   make(map[chan baiduXilingLiveDownMessage]struct{}),
		done:   make(chan struct{}),
	}
	go session.readPump()

	ready, err := session.waitEvent(ctx, baiduXilingLiveDefaultTimeout, func(m baiduXilingLiveDownMessage) bool {
		return m.Type == "READY"
	})
	if err != nil {
		_ = session.Close()
		return nil, fmt.Errorf("Baidu Xiling live WS did not reach READY: %w", err)
	}
	session.readyMu.Lock()
	session.readyStatus = ready.Body.string("status")
	if idValue, ok := ready.Body["id"].(float64); ok {
		session.readyRenderID = int(idValue)
	}
	session.readyMu.Unlock()
	return session, nil
}

// ReadyStatus returns the last READY status: "IDLE" or "SPEAKING".
func (s *BaiduXilingLiveSession) ReadyStatus() string {
	s.readyMu.Lock()
	defer s.readyMu.Unlock()
	return s.readyStatus
}

func (s *BaiduXilingLiveSession) allocateID() int {
	s.idMu.Lock()
	defer s.idMu.Unlock()
	s.nextID++
	return s.nextID
}

func (s *BaiduXilingLiveSession) sendUpMessage(ctx context.Context, msgType string, body map[string]any) (int, error) {
	if err := ctx.Err(); err != nil {
		return 0, err
	}
	id := s.allocateID()
	bodyJSON := "{}"
	if body != nil {
		data, err := json.Marshal(body)
		if err != nil {
			return 0, err
		}
		bodyJSON = string(data)
	}
	envelope := map[string]any{"id": id, "type": msgType, "body": bodyJSON}
	data, err := json.Marshal(envelope)
	if err != nil {
		return 0, err
	}
	s.writeMu.Lock()
	defer s.writeMu.Unlock()
	if err := s.conn.WriteMessage(websocket.TextMessage, data); err != nil {
		return 0, fmt.Errorf("Baidu Xiling live WS write %s failed: %w", msgType, err)
	}
	return id, nil
}

func (s *BaiduXilingLiveSession) readPump() {
	for {
		messageType, data, err := s.conn.ReadMessage()
		if err != nil {
			s.fail(fmt.Errorf("Baidu Xiling live WS closed: %w", normalizeBaiduXilingWSClose(err)))
			return
		}
		if messageType != websocket.TextMessage {
			continue
		}
		var down baiduXilingLiveDownMessage
		if err := json.Unmarshal(data, &down); err != nil {
			continue
		}
		if down.Type == "READY" {
			s.readyMu.Lock()
			s.readyStatus = down.Body.string("status")
			s.readyMu.Unlock()
		}
		s.dispatch(down)
	}
}

func normalizeBaiduXilingWSClose(err error) error {
	if closeErr, ok := err.(*websocket.CloseError); ok {
		reasons := map[int]string{
			4000: "live room does not exist",
			4001: "live room is not open",
			4100: "render stream open timeout",
			4101: "render stream open interrupted",
			4102: "render stream open error",
			4103: "render stream error",
			4104: "render stream closed",
			4105: "render stream duplicated",
			4200: "ping/pong timeout",
			4300: "user input error",
		}
		if reason, ok := reasons[closeErr.Code]; ok {
			return fmt.Errorf("code %d (%s)", closeErr.Code, reason)
		}
		return fmt.Errorf("code %d", closeErr.Code)
	}
	return err
}

func (s *BaiduXilingLiveSession) dispatch(down baiduXilingLiveDownMessage) {
	s.subsMu.Lock()
	defer s.subsMu.Unlock()
	for ch := range s.subs {
		select {
		case ch <- down:
		default:
			// Slow subscriber: drop rather than block the read pump.
		}
	}
}

func (s *BaiduXilingLiveSession) subscribe() (<-chan baiduXilingLiveDownMessage, func()) {
	ch := make(chan baiduXilingLiveDownMessage, 128)
	s.subsMu.Lock()
	s.subs[ch] = struct{}{}
	s.subsMu.Unlock()
	return ch, func() {
		s.subsMu.Lock()
		delete(s.subs, ch)
		s.subsMu.Unlock()
	}
}

func (s *BaiduXilingLiveSession) fail(err error) {
	s.errMu.Lock()
	if s.fatalErr == nil {
		s.fatalErr = err
	}
	s.errMu.Unlock()
	s.doneOnce.Do(func() { close(s.done) })
}

func (s *BaiduXilingLiveSession) checkFatal() error {
	s.errMu.Lock()
	defer s.errMu.Unlock()
	return s.fatalErr
}

func (s *BaiduXilingLiveSession) waitEvent(ctx context.Context, timeout time.Duration, match func(baiduXilingLiveDownMessage) bool) (baiduXilingLiveDownMessage, error) {
	events, unsubscribe := s.subscribe()
	defer unsubscribe()

	deadline := time.NewTimer(timeout)
	defer deadline.Stop()
	for {
		select {
		case <-ctx.Done():
			return baiduXilingLiveDownMessage{}, ctx.Err()
		case <-deadline.C:
			return baiduXilingLiveDownMessage{}, fmt.Errorf("timeout waiting for Baidu Xiling live event after %s", timeout)
		case <-s.done:
			return baiduXilingLiveDownMessage{}, s.checkFatal()
		case down := <-events:
			if !match(down) {
				continue
			}
			if down.Code != 0 {
				return down, fmt.Errorf("Baidu Xiling live %s failed: code=%d message=%s", down.Type, down.Code, down.Message)
			}
			if down.Body.string("event") == baiduXilingEventError {
				return down, fmt.Errorf("Baidu Xiling live stream returned ERROR event: %s", down.Message)
			}
			return down, nil
		}
	}
}

// StartAudioStream sends the AUDIO_STREAM START up-message and waits for the
// server READY event; binary PCM may then be sent with SendAudio.
func (s *BaiduXilingLiveSession) StartAudioStream(ctx context.Context, streamID string) error {
	events, unsubscribe := s.subscribe()
	defer unsubscribe()

	id, err := s.sendUpMessage(ctx, baiduXilingUpAudioStream, map[string]any{
		"streamId":   streamID,
		"event":      baiduXilingEventStart,
		"sampleRate": baiduXilingLiveSampleRate,
	})
	if err != nil {
		return err
	}
	deadline := time.NewTimer(baiduXilingLiveDefaultTimeout)
	defer deadline.Stop()
	for {
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-deadline.C:
			return fmt.Errorf("timeout waiting for Baidu Xiling AUDIO_STREAM READY after %s", baiduXilingLiveDefaultTimeout)
		case <-s.done:
			return s.checkFatal()
		case down := <-events:
			if down.ID != id || down.Type != baiduXilingUpAudioStream {
				continue
			}
			if down.Code != 0 {
				return fmt.Errorf("Baidu Xiling AUDIO_STREAM START rejected: code=%d message=%s", down.Code, down.Message)
			}
			switch down.Body.string("event") {
			case baiduXilingEventReady:
				return nil
			case baiduXilingEventError:
				return fmt.Errorf("Baidu Xiling AUDIO_STREAM START returned ERROR event: %s", down.Message)
			}
		}
	}
}

// SendAudio sends one binary PCM frame (16kHz 16-bit mono). The caller is
// responsible for pacing and for keeping each frame at or below 256KB.
func (s *BaiduXilingLiveSession) SendAudio(ctx context.Context, pcm []byte) error {
	if len(pcm) == 0 {
		return nil
	}
	if len(pcm) > baiduXilingLiveBinaryMaxBytes {
		return fmt.Errorf("Baidu Xiling live binary frame too large: %d bytes (max %d)", len(pcm), baiduXilingLiveBinaryMaxBytes)
	}
	if err := ctx.Err(); err != nil {
		return err
	}
	s.writeMu.Lock()
	defer s.writeMu.Unlock()
	return s.conn.WriteMessage(websocket.BinaryMessage, pcm)
}

// CompleteAudioStream closes the current audio stream and waits for the
// server COMPLETE event.
func (s *BaiduXilingLiveSession) CompleteAudioStream(ctx context.Context, streamID string) error {
	events, unsubscribe := s.subscribe()
	defer unsubscribe()

	if _, err := s.sendUpMessage(ctx, baiduXilingUpAudioStream, map[string]any{
		"streamId": streamID,
		"event":    baiduXilingEventComplete,
	}); err != nil {
		return err
	}
	deadline := time.NewTimer(baiduXilingLiveDefaultTimeout)
	defer deadline.Stop()
	for {
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-deadline.C:
			return fmt.Errorf("timeout waiting for Baidu Xiling AUDIO_STREAM COMPLETE after %s", baiduXilingLiveDefaultTimeout)
		case <-s.done:
			return s.checkFatal()
		case down := <-events:
			log.Printf("Baidu Xiling down event while awaiting COMPLETE: id=%d type=%s code=%d body=%v", down.ID, down.Type, down.Code, map[string]any(down.Body))
			if down.Type != baiduXilingUpAudioStream {
				continue
			}
			// Baidu echoes the COMPLETE with type=AUDIO_STREAM but does not
			// reliably echo the up-message id (observed id=1 regardless of
			// the up sequence), so match on type + event instead.
			if down.Code != 0 {
				return fmt.Errorf("Baidu Xiling AUDIO_STREAM COMPLETE rejected: code=%d message=%s", down.Code, down.Message)
			}
			switch down.Body.string("event") {
			case baiduXilingEventComplete:
				log.Printf("Baidu Xiling AUDIO_STREAM COMPLETE confirmed streamId=%s", streamID)
				return nil
			case baiduXilingEventError:
				return fmt.Errorf("Baidu Xiling AUDIO_STREAM COMPLETE returned ERROR event: %s", down.Message)
			}
		}
	}
}

// Interrupt stops current playback and clears the unspoken buffer. It waits
// for the down echo that confirms the interrupt was processed.
func (s *BaiduXilingLiveSession) Interrupt(ctx context.Context) error {
	events, unsubscribe := s.subscribe()
	defer unsubscribe()

	id, err := s.sendUpMessage(ctx, baiduXilingUpInterrupt, nil)
	if err != nil {
		return err
	}
	deadline := time.NewTimer(baiduXilingLiveDefaultTimeout)
	defer deadline.Stop()
	for {
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-deadline.C:
			return fmt.Errorf("timeout waiting for Baidu Xiling INTERRUPT echo after %s", baiduXilingLiveDefaultTimeout)
		case <-s.done:
			return s.checkFatal()
		case down := <-events:
			if down.ID != id || down.Type != baiduXilingUpInterrupt {
				continue
			}
			if down.Code != 0 {
				return fmt.Errorf("Baidu Xiling INTERRUPT rejected: code=%d message=%s", down.Code, down.Message)
			}
			return nil
		}
	}
}

// Close tears down the WebSocket connection. It is safe to call twice.
func (s *BaiduXilingLiveSession) Close() error {
	s.writeMu.Lock()
	closeErr := s.conn.WriteMessage(websocket.CloseMessage, websocket.FormatCloseMessage(websocket.CloseNormalClosure, ""))
	s.writeMu.Unlock()
	_ = s.conn.Close()
	s.fail(fmt.Errorf("Baidu Xiling live WS closed by client"))
	return closeErr
}
