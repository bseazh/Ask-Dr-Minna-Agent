// Package viduavatar implements the Vidu S2-Avatar "component" realtime
// protocol. The backend pushes TTS audio as raw PCM over a WebSocket stream
// while Vidu renders the talking avatar and pushes it into a managed RTC
// channel that browsers subscribe with the AliRTC Web SDK.
//
// Protocol summary (docs: platform.vidu.cn/vidu-stream/doc/s2-avatar):
//   - POST /live/s_avatar/component creates a live and returns live_id plus
//     managed RTC credentials and a short-lived client_secret.
//   - wss://{host}/live/v1/external-lives/{live_id}/stream carries JSON
//     control signals (text frames) and raw PCM audio (binary frames).
//   - The first frame must be conn_init (type 1); NOT_READY retries re-send
//     conn_init on the same connection instead of reconnecting.
//   - Audio: PCM 16-bit signed little-end, 24 kHz, mono; 48 bytes/ms.
//   - Signals: 5 call_hangup, 6 force_hangup, 7 audio_interrupted,
//     15 baseline_reset, 9 input_transcription, 10 output_transcription.
package viduavatar

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"net/url"
	"os"
	"strings"
	"sync"
	"time"

	"github.com/gorilla/websocket"
)

const (
	defaultAPIBase  = "https://api.vidu.cn"
	defaultProvider = "artc"
	defaultModel    = "vidu-s2"
	defaultReso     = "720p"
	// AudioSampleRate is the PCM sample rate required by the component
	// stream WebSocket (24 kHz, 16-bit signed little-end, mono).
	AudioSampleRate = 24000
	// pcmFrameBytes is 100ms of audio: 24000 samples/s * 2 bytes / 10.
	pcmFrameBytes    = 4800
	pcmFrameInterval = 100 * time.Millisecond
	createTimeout    = 60 * time.Second
	controlTimeout   = 15 * time.Second
	readyTimeout     = 90 * time.Second
	notReadyRetry    = 2 * time.Second
	hangupTimeout    = 5 * time.Second
)

// FrontendConfig contains the managed RTC credentials browsers need to
// subscribe to the avatar audio/video stream.
type FrontendConfig struct {
	LiveID        string `json:"live_id"`
	Provider      string `json:"provider"`
	AppID         string `json:"app_id"`
	ChannelID     string `json:"channel_id"`
	UserID        string `json:"user_id"`
	Token         string `json:"token"`
	TokenExpireAt int64  `json:"token_expire_at"`
	Resolution    string `json:"resolution"`
}

type Client struct {
	apiBase    string
	apiKey     string
	httpClient *http.Client
	dialer     *websocket.Dialer
}

type Session struct {
	client     *Client
	config     FrontendConfig
	mu         sync.RWMutex
	writeMu    sync.Mutex
	conn       *websocket.Conn
	ready      bool
	closed     bool
	connID     string
	seqCounter int64
	onLost     func(string)
	lostOnce   sync.Once
}

type liveInfo struct {
	ID     string `json:"id"`
	Status string `json:"status"`
	Model  string `json:"model"`
}

type createResponse struct {
	Live         liveInfo `json:"live"`
	ClientSecret string   `json:"client_secret"`
	ManagedRTC   struct {
		Provider      string `json:"provider"`
		AppID         string `json:"app_id"`
		ChannelID     string `json:"channel_id"`
		UserID        string `json:"user_id"`
		Token         string `json:"token"`
		TokenExpireAt any    `json:"token_expire_at"`
	} `json:"managed_rtc"`
	Code    string `json:"code"`
	Message string `json:"message"`
}

// Signal types exchanged on the stream WebSocket.
const (
	signalConnInit         = 1
	signalConnInitAck      = 2
	signalCallHangup       = 5
	signalForceHangup      = 6
	signalAudioInterrupted = 7
	signalInputTranscript  = 9
	signalOutputTranscript = 10
	signalBaselineReset    = 15
)

type streamSignal struct {
	Type    int             `json:"type"`
	LiveID  string          `json:"live_id,omitempty"`
	ConnID  string          `json:"conn_id,omitempty"`
	SeqID   int64           `json:"seq_id,omitempty"`
	UserID  string          `json:"user_id,omitempty"`
	Payload json.RawMessage `json:"payload,omitempty"`
}

type connInitAckPayload struct {
	ConnInitAck struct {
		Success   bool   `json:"success"`
		ErrorCode string `json:"error_code"`
		ErrorMsg  string `json:"error_msg"`
	} `json:"conn_init_ack"`
}

type hangupPayload struct {
	Hangup struct {
		Reason string `json:"hangup_reason"`
	} `json:"hangup"`
}

// NewClientFromEnv builds a client from VIDU_API_KEY / VIDU_API_BASE.
func NewClientFromEnv() (*Client, error) {
	apiKey := strings.TrimSpace(os.Getenv("VIDU_API_KEY"))
	if apiKey == "" {
		return nil, errors.New("VIDU_API_KEY is required for Vidu S2 avatar")
	}
	apiBase := strings.TrimRight(strings.TrimSpace(os.Getenv("VIDU_API_BASE")), "/")
	if apiBase == "" {
		apiBase = defaultAPIBase
	}
	parsed, err := url.Parse(apiBase)
	if err != nil || (parsed.Scheme != "http" && parsed.Scheme != "https") || parsed.Host == "" {
		return nil, fmt.Errorf("invalid VIDU_API_BASE %q", apiBase)
	}
	return &Client{
		apiBase:    apiBase,
		apiKey:     apiKey,
		httpClient: &http.Client{Timeout: createTimeout},
		dialer:     websocket.DefaultDialer,
	}, nil
}

func (c *Client) authorization() string {
	if strings.HasPrefix(strings.ToLower(c.apiKey), "token ") {
		return c.apiKey
	}
	return "Token " + c.apiKey
}

// Start creates a component live session. The persona guides avatar motions;
// imageURI must be an http(s) URL or a data:image/...;base64 URI of a single
// person photo (PNG/JPG/JPEG/WEBP).
func (c *Client) Start(ctx context.Context, persona, imageURI string) (*Session, error) {
	if strings.TrimSpace(imageURI) == "" {
		return nil, errors.New("Vidu S2 avatar requires an avatar image")
	}
	provider := strings.TrimSpace(os.Getenv("VIDU_AVATAR_RTC_PROVIDER"))
	if provider == "" {
		provider = defaultProvider
	}
	recording := strings.EqualFold(strings.TrimSpace(os.Getenv("VIDU_AVATAR_RECORDING")), "true")
	body := map[string]any{
		"model":      defaultModel,
		"resolution": defaultReso,
		"image_uri":  imageURI,
		"managed_rtc": map[string]any{
			"provider":         provider,
			"enable_recording": recording,
		},
	}
	if persona = strings.TrimSpace(persona); persona != "" {
		body["persona"] = persona
	}
	buf, err := json.Marshal(body)
	if err != nil {
		return nil, err
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, c.apiBase+"/live/s_avatar/component", bytes.NewReader(buf))
	if err != nil {
		return nil, err
	}
	req.Header.Set("Authorization", c.authorization())
	req.Header.Set("Content-Type", "application/json")
	resp, err := c.httpClient.Do(req)
	if err != nil {
		return nil, fmt.Errorf("Vidu S2 avatar create request failed: %w", err)
	}
	defer resp.Body.Close()
	raw, err := io.ReadAll(io.LimitReader(resp.Body, 8<<20))
	if err != nil {
		return nil, fmt.Errorf("read Vidu S2 avatar create response: %w", err)
	}
	var decoded createResponse
	if err := json.Unmarshal(raw, &decoded); err != nil {
		return nil, fmt.Errorf("Vidu S2 avatar create returned invalid JSON (HTTP %d)", resp.StatusCode)
	}
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		message := strings.TrimSpace(decoded.Message)
		if message == "" {
			message = http.StatusText(resp.StatusCode)
		}
		if decoded.Code != "" {
			return nil, fmt.Errorf("Vidu S2 avatar API failed (%s): %s", decoded.Code, message)
		}
		return nil, fmt.Errorf("Vidu S2 avatar API returned HTTP %d: %s", resp.StatusCode, message)
	}
	if strings.TrimSpace(decoded.Live.ID) == "" {
		return nil, errors.New("Vidu S2 avatar create returned no live id")
	}
	session := &Session{
		client: c,
		config: FrontendConfig{
			LiveID:     decoded.Live.ID,
			Provider:   decoded.ManagedRTC.Provider,
			AppID:      strings.TrimSpace(decoded.ManagedRTC.AppID),
			ChannelID:  strings.TrimSpace(decoded.ManagedRTC.ChannelID),
			UserID:     strings.TrimSpace(decoded.ManagedRTC.UserID),
			Token:      strings.TrimSpace(decoded.ManagedRTC.Token),
			Resolution: defaultReso,
		},
		connID: fmt.Sprintf("cv-%d", time.Now().UnixNano()%100000000),
	}
	session.config.TokenExpireAt = parseFlexibleInt(decoded.ManagedRTC.TokenExpireAt)
	return session, nil
}

func parseFlexibleInt(value any) int64 {
	switch typed := value.(type) {
	case float64:
		return int64(typed)
	case string:
		var out int64
		_, _ = fmt.Sscanf(strings.TrimSpace(typed), "%d", &out)
		return out
	default:
		return 0
	}
}

// FrontendConfig returns the managed RTC credentials for browser playback.
func (s *Session) FrontendConfig() FrontendConfig {
	return s.config
}

// SetOnLost registers a callback fired when the provider force-hangs up or
// the stream WebSocket drops unexpectedly.
func (s *Session) SetOnLost(fn func(string)) {
	s.mu.Lock()
	s.onLost = fn
	s.mu.Unlock()
}

// Ready reports whether the control stream is initialized.
func (s *Session) Ready() bool {
	s.mu.RLock()
	defer s.mu.RUnlock()
	return s.ready && !s.closed && s.conn != nil
}

// LiveID returns the Vidu live id for logging and billing queries.
func (s *Session) LiveID() string {
	return s.config.LiveID
}

func (s *Session) streamURL() (string, error) {
	u, err := url.Parse(s.client.apiBase + "/live/v1/external-lives/" + s.config.LiveID + "/stream")
	if err != nil {
		return "", err
	}
	if u.Scheme == "https" {
		u.Scheme = "wss"
	} else {
		u.Scheme = "ws"
	}
	query := u.Query()
	query.Set("conn_id", s.connID)
	u.RawQuery = query.Encode()
	return u.String(), nil
}

// Connect dials the stream WebSocket and completes the conn_init handshake,
// retrying on NOT_READY without reconnecting.
func (s *Session) Connect(ctx context.Context) error {
	s.mu.RLock()
	if s.closed {
		s.mu.RUnlock()
		return errors.New("Vidu S2 avatar session is closed")
	}
	alreadyReady := s.ready && s.conn != nil
	s.mu.RUnlock()
	if alreadyReady {
		return nil
	}
	wsURL, err := s.streamURL()
	if err != nil {
		return err
	}
	headers := http.Header{}
	headers.Set("Authorization", s.client.authorization())
	conn, resp, err := s.client.dialer.DialContext(ctx, wsURL, headers)
	if resp != nil && resp.Body != nil {
		io.Copy(io.Discard, io.LimitReader(resp.Body, 2048))
		resp.Body.Close()
	}
	if err != nil {
		return fmt.Errorf("Vidu S2 avatar stream dial failed: %w", err)
	}
	conn.SetPongHandler(func(string) error {
		_ = conn.SetReadDeadline(time.Now().Add(30 * time.Second))
		return nil
	})
	s.mu.Lock()
	if s.closed {
		s.mu.Unlock()
		conn.Close()
		return errors.New("Vidu S2 avatar session is closed")
	}
	s.conn = conn
	s.mu.Unlock()
	// NOTE: readLoop must not start until the conn_init handshake completes —
	// it would race waitConnInitAck for the ack frame and silently swallow it
	// (unknown signal types are discarded), making readiness time out at random.

	deadline := time.Now().Add(readyTimeout)
	if ctxDeadline, ok := ctx.Deadline(); ok && ctxDeadline.Before(deadline) {
		deadline = ctxDeadline
	}
	for {
		if time.Now().After(deadline) {
			s.mu.Lock()
			s.conn = nil
			s.mu.Unlock()
			conn.Close()
			return errors.New("Vidu S2 avatar conn_init timed out")
		}
		if err := s.writeSignal(conn, streamSignal{
			Type:   signalConnInit,
			LiveID: s.config.LiveID,
			ConnID: s.connID,
			Payload: mustJSON(map[string]any{
				"conn_init": map[string]int{"version": 1},
			}),
		}); err != nil {
			s.mu.Lock()
			s.conn = nil
			s.mu.Unlock()
			conn.Close()
			return fmt.Errorf("send Vidu S2 avatar conn_init: %w", err)
		}
		if ackErr := s.waitConnInitAck(ctx, conn, deadline); ackErr == nil {
			s.mu.Lock()
			s.ready = true
			s.mu.Unlock()
			// Handshake complete: this goroutine no longer reads the socket,
			// so hand reading over to readLoop.
			go s.readLoop(conn)
			return nil
		} else if !errors.Is(ackErr, errNotReady) && !errors.Is(ackErr, errAckWaitRetry) {
			s.mu.Lock()
			s.conn = nil
			s.mu.Unlock()
			conn.Close()
			return ackErr
		}
		select {
		case <-ctx.Done():
			s.mu.Lock()
			s.conn = nil
			s.mu.Unlock()
			conn.Close()
			return ctx.Err()
		case <-time.After(notReadyRetry):
		}
	}
}

var errNotReady = errors.New("vidu avatar not ready")

// errAckWaitRetry marks a recoverable wait: the conn_init ack simply has not
// arrived yet (read deadline or per-attempt timer), so the caller may re-send
// conn_init on the same connection until the overall deadline.
var errAckWaitRetry = errors.New("vidu avatar conn_init ack pending")

func (s *Session) waitConnInitAck(ctx context.Context, conn *websocket.Conn, deadline time.Time) error {
	timer := time.NewTimer(controlTimeout)
	defer timer.Stop()
	for {
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-timer.C:
			return errAckWaitRetry
		default:
		}
		if time.Now().After(deadline) {
			return errors.New("Vidu S2 avatar conn_init timed out")
		}
		_ = conn.SetReadDeadline(time.Now().Add(notReadyRetry + 3*time.Second))
		_, raw, err := conn.ReadMessage()
		if err != nil {
			var netErr net.Error
			if errors.As(err, &netErr) && netErr.Timeout() {
				return errAckWaitRetry
			}
			return fmt.Errorf("wait for Vidu S2 avatar readiness: %w", err)
		}
		var signal streamSignal
		if json.Unmarshal(raw, &signal) != nil {
			continue
		}
		if signal.Type != signalConnInitAck {
			continue
		}
		var payload connInitAckPayload
		if json.Unmarshal(signal.Payload, &payload) != nil {
			continue
		}
		if payload.ConnInitAck.Success {
			_ = conn.SetReadDeadline(time.Time{})
			return nil
		}
		if payload.ConnInitAck.ErrorCode == "NOT_READY" {
			return errNotReady
		}
		code := payload.ConnInitAck.ErrorCode
		if code == "" {
			code = "UNKNOWN"
		}
		return fmt.Errorf("Vidu S2 avatar conn_init failed: %s %s", code, payload.ConnInitAck.ErrorMsg)
	}
}

// readLoop consumes provider messages, watching for force hangups and
// unexpected connection loss.
func (s *Session) readLoop(conn *websocket.Conn) {
	for {
		_, raw, err := conn.ReadMessage()
		if err != nil {
			s.handleConnectionLoss(conn, "websocket_closed")
			return
		}
		var signal streamSignal
		if json.Unmarshal(raw, &signal) != nil {
			continue
		}
		switch signal.Type {
		case signalForceHangup:
			var payload hangupPayload
			_ = json.Unmarshal(signal.Payload, &payload)
			reason := strings.TrimSpace(payload.Hangup.Reason)
			if reason == "" {
				reason = "provider_hangup"
			}
			s.handleConnectionLoss(conn, reason)
			return
		case signalConnInitAck:
			// Late acks (e.g. after reconnect attempts) are ignored here.
		default:
			// Other downstream signals (103 error, 104 ack) are informational.
		}
	}
}

func (s *Session) handleConnectionLoss(conn *websocket.Conn, reason string) {
	s.mu.Lock()
	if s.closed || s.conn != conn {
		s.mu.Unlock()
		return
	}
	s.conn = nil
	s.ready = false
	onLost := s.onLost
	s.mu.Unlock()
	s.lostOnce.Do(func() {
		log.Printf("Vidu S2 avatar stream lost live_id=%s reason=%s", s.config.LiveID, reason)
		if onLost != nil {
			onLost(reason)
		}
	})
}

func (s *Session) writeSignal(conn *websocket.Conn, signal streamSignal) error {
	s.writeMu.Lock()
	defer s.writeMu.Unlock()
	// seq ids only need to be unique per connection; the counter is guarded
	// by writeMu so every outgoing signal gets a distinct increasing id.
	s.seqCounter++
	signal.SeqID = s.seqCounter
	buf, err := json.Marshal(signal)
	if err != nil {
		return err
	}
	_ = conn.SetWriteDeadline(time.Now().Add(controlTimeout))
	return conn.WriteMessage(websocket.TextMessage, buf)
}

// writeBinary sends one raw PCM frame.
func (s *Session) writeBinary(conn *websocket.Conn, pcm []byte) error {
	s.writeMu.Lock()
	defer s.writeMu.Unlock()
	_ = conn.SetWriteDeadline(time.Now().Add(controlTimeout))
	return conn.WriteMessage(websocket.BinaryMessage, pcm)
}

// PackPCMFrames splits arbitrary PCM16 chunks into stream frames capped at
// maxFrame bytes. Frame sizes are always even (whole 16-bit samples); odd
// trailing bytes are carried over to the next chunk.
func PackPCMFrames(pcm []byte, carry []byte, maxFrame int) (frames [][]byte, rest []byte) {
	buf := append(append([]byte{}, carry...), pcm...)
	if len(buf)%2 != 0 {
		rest = buf[len(buf)-1:]
		buf = buf[:len(buf)-1]
	} else {
		rest = nil
	}
	for offset := 0; offset < len(buf); offset += maxFrame {
		end := offset + maxFrame
		if end > len(buf) {
			end = len(buf)
		}
		frames = append(frames, buf[offset:end])
	}
	return frames, rest
}

// pcmFrameDuration converts a PCM16 mono frame to its real-time playback
// duration at the component stream sample rate.
func pcmFrameDuration(frameBytes int) time.Duration {
	if frameBytes <= 0 {
		return 0
	}
	samples := frameBytes / 2
	return time.Duration(float64(samples) / float64(AudioSampleRate) * float64(time.Second))
}

// SendPCMStream consumes PCM16 chunks and streams them as paced binary
// frames (100ms of audio per frame at 24kHz mono). When ctx is cancelled the
// avatar mouth is reset via baseline_reset, mirroring the Xunfei reset flow.
func (s *Session) SendPCMStream(ctx context.Context, chunks <-chan []byte) error {
	s.mu.RLock()
	conn := s.conn
	ready := s.ready && !s.closed
	s.mu.RUnlock()
	if !ready || conn == nil {
		return errors.New("Vidu S2 avatar stream is not connected")
	}

	var carry []byte
	for {
		select {
		case <-ctx.Done():
			resetCtx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
			resetErr := s.BaselineReset(resetCtx)
			cancel()
			if resetErr != nil {
				log.Printf("Vidu S2 avatar baseline reset after cancel failed live_id=%s: %v", s.config.LiveID, resetErr)
			}
			return ctx.Err()
		case chunk, ok := <-chunks:
			if !ok {
				return nil
			}
			if len(chunk) == 0 {
				continue
			}
			frames, rest := PackPCMFrames(chunk, carry, pcmFrameBytes)
			carry = rest
			for _, frame := range frames {
				if err := s.writeBinary(conn, frame); err != nil {
					return fmt.Errorf("send Vidu S2 avatar PCM frame: %w", err)
				}
				// Pace by the audio duration of the frame so partial frames
				// keep real-time speed and the render pipeline receives a
				// steady stream instead of a burst.
				select {
				case <-time.After(pcmFrameDuration(len(frame))):
				case <-ctx.Done():
					return ctx.Err()
				}
			}
		}
	}
}

// Interrupt sends audio_interrupted (type 7) to stop the current playback.
func (s *Session) Interrupt(ctx context.Context) error {
	s.mu.RLock()
	conn := s.conn
	ready := s.ready && !s.closed
	s.mu.RUnlock()
	if !ready || conn == nil {
		return errors.New("Vidu S2 avatar stream is not connected")
	}
	return s.writeSignal(conn, streamSignal{
		Type:   signalAudioInterrupted,
		LiveID: s.config.LiveID,
		ConnID: s.connID,
	})
}

// BaselineReset sends baseline_reset (type 15) to return the avatar to a
// closed-mouth idle pose.
func (s *Session) BaselineReset(ctx context.Context) error {
	s.mu.RLock()
	conn := s.conn
	ready := s.ready && !s.closed
	s.mu.RUnlock()
	if !ready || conn == nil {
		return errors.New("Vidu S2 avatar stream is not connected")
	}
	return s.writeSignal(conn, streamSignal{
		Type:   signalBaselineReset,
		LiveID: s.config.LiveID,
		ConnID: s.connID,
	})
}

// SendTranscription sends input (9) or output (10) transcript signals that
// drive avatar gestures and subtitles. output=true sends the model reply.
func (s *Session) SendTranscription(ctx context.Context, msgID, content string, output bool) error {
	s.mu.RLock()
	conn := s.conn
	ready := s.ready && !s.closed
	s.mu.RUnlock()
	if !ready || conn == nil {
		return errors.New("Vidu S2 avatar stream is not connected")
	}
	signalType := signalInputTranscript
	if output {
		signalType = signalOutputTranscript
	}
	return s.writeSignal(conn, streamSignal{
		Type:   signalType,
		LiveID: s.config.LiveID,
		ConnID: s.connID,
		Payload: mustJSON(map[string]any{
			"text_msg": map[string]any{
				"msg_id":    msgID,
				"content":   content,
				"timestamp": time.Now().UnixMilli(),
			},
		}),
	})
}

// Stop sends call_hangup (type 5) and closes the stream WebSocket. It is
// safe to call multiple times; billing stops once Vidu processes the hangup.
func (s *Session) Stop(ctx context.Context) error {
	s.mu.Lock()
	if s.closed {
		s.mu.Unlock()
		return nil
	}
	s.closed = true
	s.ready = false
	conn := s.conn
	s.conn = nil
	s.mu.Unlock()

	if conn == nil {
		return nil
	}
	s.writeMu.Lock()
	payload, _ := json.Marshal(map[string]any{
		"hangup": map[string]string{"hangup_reason": "user_end"},
	})
	_ = conn.SetWriteDeadline(time.Now().Add(hangupTimeout))
	hangupErr := conn.WriteMessage(websocket.TextMessage, mustJSONBytes(streamSignal{
		Type:    signalCallHangup,
		LiveID:  s.config.LiveID,
		ConnID:  s.connID,
		Payload: payload,
	}))
	s.writeMu.Unlock()
	_ = conn.WriteControl(websocket.CloseMessage, websocket.FormatCloseMessage(websocket.CloseNormalClosure, ""), time.Now().Add(time.Second))
	closeErr := conn.Close()
	if hangupErr != nil {
		return fmt.Errorf("send Vidu S2 avatar hangup: %w", hangupErr)
	}
	if closeErr != nil {
		log.Printf("Vidu S2 avatar stream close after hangup live_id=%s: %v", s.config.LiveID, closeErr)
	}
	return nil
}

func mustJSON(value any) json.RawMessage {
	buf, _ := json.Marshal(value)
	return buf
}

func mustJSONBytes(value any) []byte {
	buf, _ := json.Marshal(value)
	return buf
}
