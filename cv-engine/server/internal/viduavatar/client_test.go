package viduavatar

import (
	"bytes"
	"encoding/json"
	"testing"
	"time"

	"github.com/gorilla/websocket"
)

func TestPackPCMFramesSplitsFixedFrames(t *testing.T) {
	pcm := make([]byte, 3*pcmFrameBytes+120)
	frames, rest := PackPCMFrames(pcm, nil, pcmFrameBytes)
	if len(frames) != 4 {
		t.Fatalf("expected 4 frames, got %d", len(frames))
	}
	if len(frames[0]) != pcmFrameBytes || len(frames[1]) != pcmFrameBytes || len(frames[2]) != pcmFrameBytes {
		t.Fatalf("full frames must be %d bytes", pcmFrameBytes)
	}
	if len(frames[3]) != 120 {
		t.Fatalf("tail frame expected 120 bytes, got %d", len(frames[3]))
	}
	if rest != nil {
		t.Fatalf("even-length input must not carry rest, got %d bytes", len(rest))
	}
	total := 0
	for _, frame := range frames {
		total += len(frame)
	}
	if total != len(pcm) {
		t.Fatalf("packed %d bytes, input %d bytes", total, len(pcm))
	}
}

func TestPackPCMFramesCarriesOddByte(t *testing.T) {
	first := []byte{0x01, 0x02, 0x03} // odd length
	frames, rest := PackPCMFrames(first, nil, pcmFrameBytes)
	// The even prefix is emitted immediately for low latency; the odd byte
	// is carried over.
	if len(frames) != 1 || len(frames[0]) != 2 || frames[0][0] != 0x01 || frames[0][1] != 0x02 {
		t.Fatalf("even prefix must be emitted: frames=%v", frames)
	}
	if len(rest) != 1 || rest[0] != 0x03 {
		t.Fatalf("odd tail must be carried: rest=%v", rest)
	}
	second := []byte{0x04}
	frames, rest = PackPCMFrames(second, rest, pcmFrameBytes)
	if len(frames) != 1 || len(frames[0]) != 2 {
		t.Fatalf("carry must complete the frame: frames=%v rest=%v", frames, rest)
	}
	if frames[0][0] != 0x03 || frames[0][1] != 0x04 {
		t.Fatalf("carry order wrong: %v", frames[0])
	}
	if rest != nil {
		t.Fatalf("no rest expected after even chunk: %v", rest)
	}
}

func TestPackPCMFramesCarryAcrossLargeChunks(t *testing.T) {
	var carry []byte
	var collected []byte
	chunkSizes := []int{7000, 3000, 1, 5000, 2}
	for _, size := range chunkSizes {
		chunk := bytes.Repeat([]byte{0x7f}, size)
		frames, rest := PackPCMFrames(chunk, carry, pcmFrameBytes)
		carry = rest
		for _, frame := range frames {
			if len(frame)%2 != 0 {
				t.Fatalf("frame with odd byte count: %d", len(frame))
			}
			collected = append(collected, frame...)
		}
	}
	expected := 0
	for _, size := range chunkSizes {
		expected += size
	}
	// Odd bytes remain in carry until an even chunk completes them.
	expected -= len(carry)
	if len(collected) != expected {
		t.Fatalf("collected %d bytes, expected %d, carry=%d", len(collected), expected, len(carry))
	}
}

func TestStreamSignalJSONShape(t *testing.T) {
	signal := streamSignal{
		Type:   signalAudioInterrupted,
		LiveID: "123",
		ConnID: "cv-1",
		SeqID:  7,
		Payload: mustJSON(map[string]any{
			"hangup": map[string]string{"hangup_reason": "user_end"},
		}),
	}
	buf, err := json.Marshal(signal)
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}
	var decoded map[string]any
	if err := json.Unmarshal(buf, &decoded); err != nil {
		t.Fatalf("unmarshal: %v", err)
	}
	if decoded["type"].(float64) != float64(signalAudioInterrupted) {
		t.Fatalf("signal type mismatch: %v", decoded["type"])
	}
	if decoded["live_id"] != "123" || decoded["conn_id"] != "cv-1" {
		t.Fatalf("live/conn ids must be strings: %v", decoded)
	}
	payload, ok := decoded["payload"].(map[string]any)
	if !ok {
		t.Fatalf("payload must be an object: %v", decoded["payload"])
	}
	hangup, ok := payload["hangup"].(map[string]any)
	if !ok || hangup["hangup_reason"] != "user_end" {
		t.Fatalf("hangup payload mismatch: %v", payload)
	}
}

func TestTextTranscriptionPayloadShape(t *testing.T) {
	payload := mustJSON(map[string]any{
		"text_msg": map[string]any{
			"msg_id":    "m-1",
			"content":   "你好",
			"timestamp": int64(1710000000000),
		},
	})
	var decoded map[string]any
	if err := json.Unmarshal(payload, &decoded); err != nil {
		t.Fatalf("unmarshal: %v", err)
	}
	textMsg, ok := decoded["text_msg"].(map[string]any)
	if !ok {
		t.Fatalf("text_msg missing: %v", decoded)
	}
	if textMsg["msg_id"] != "m-1" || textMsg["content"] != "你好" {
		t.Fatalf("transcription fields mismatch: %v", textMsg)
	}
}

func TestParseFlexibleInt(t *testing.T) {
	if got := parseFlexibleInt("1750003600"); got != 1750003600 {
		t.Fatalf("string parse: %d", got)
	}
	if got := parseFlexibleInt(float64(1750003601)); got != 1750003601 {
		t.Fatalf("float parse: %d", got)
	}
	if got := parseFlexibleInt(nil); got != 0 {
		t.Fatalf("nil parse: %d", got)
	}
}

func TestStopWithoutConnectionIsNoop(t *testing.T) {
	session := &Session{client: &Client{apiBase: "https://api.vidu.cn", apiKey: "token test"}}
	if err := session.Stop(t.Context()); err != nil {
		t.Fatalf("stop without connection must succeed: %v", err)
	}
	if session.Ready() {
		t.Fatal("session must not be ready")
	}
}

func TestInterruptAndSendRequireConnection(t *testing.T) {
	session := &Session{client: &Client{}}
	if err := session.Interrupt(t.Context()); err == nil {
		t.Fatal("interrupt without connection must fail")
	}
	if err := session.BaselineReset(t.Context()); err == nil {
		t.Fatal("baseline reset without connection must fail")
	}
	if err := session.SendTranscription(t.Context(), "m", "你好", true); err == nil {
		t.Fatal("transcription without connection must fail")
	}
}

func TestAudioFormatConstants(t *testing.T) {
	if AudioSampleRate != 24000 {
		t.Fatalf("component stream requires 24kHz PCM, got %d", AudioSampleRate)
	}
	if pcmFrameBytes != AudioSampleRate/10*2 {
		t.Fatalf("100ms frame at %dHz mono s16 must be %d bytes, got %d", AudioSampleRate, AudioSampleRate/10*2, pcmFrameBytes)
	}
	if pcmFrameInterval != 100*time.Millisecond {
		t.Fatalf("frame interval must be 100ms")
	}
	if got := pcmFrameDuration(pcmFrameBytes); got != pcmFrameInterval {
		t.Fatalf("full frame duration must equal %v, got %v", pcmFrameInterval, got)
	}
	if got := pcmFrameDuration(960); got != 20*time.Millisecond {
		t.Fatalf("960 bytes (20ms) must pace at 20ms, got %v", got)
	}
	if got := pcmFrameDuration(0); got != 0 {
		t.Fatalf("empty frame must not pace, got %v", got)
	}
	_ = websocket.TextMessage
}
