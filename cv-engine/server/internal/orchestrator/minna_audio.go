package orchestrator

import (
	"context"
	"os"
)

// beginMinnaAudioTap exposes only standard-pipeline TTS to the local avatar bridge.
// It never taps microphone input or bypasses the configured brain endpoint.
func (o *Orchestrator) beginMinnaAudioTap(ctx context.Context, sessionID string, turnSeq uint64) (func([]byte, int), func()) {
	if os.Getenv("MINNA_VOICE_TEST") != "true" || os.Getenv("MINNA_FLOWACT_TAP") != "true" {
		return func([]byte, int) {}, func() {}
	}
	seq := 0
	emit := func(pcm []byte, sampleRate int, final bool) {
		o.broadcastJSON(sessionID, map[string]any{"type": "minna_tts_audio", "turn_seq": turnSeq, "chunk_seq": seq, "pcm": pcm, "sample_rate": sampleRate, "final": final, "cancelled": ctx.Err() != nil})
		seq++
	}
	return func(pcm []byte, sampleRate int) { emit(pcm, sampleRate, false) }, func() { emit(nil, 16000, true) }
}
