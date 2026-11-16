package orchestrator

import (
	"context"
	"encoding/binary"
	"errors"
	"fmt"
	"log"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"

	"github.com/cyberverse/server/internal/character"
	"github.com/cyberverse/server/internal/pb"
)

// Duix (duix.com) avatar sessions are driven differently from Vidu/Baidu:
// the H5 SDK renders in the browser and only accepts complete audio file
// URLs via speak({audio}). So each assistant turn collects the full TTS
// output into one WAV file, then the frontend is told to speak it.

const (
	duixAudioDirName     = "duix-audio"
	duixAudioMaxAge      = 30 * time.Minute
	duixAudioSampleRate  = 16000
	duixAudioDirPerm     = 0o755
	duixAudioPrunePeriod = time.Minute
)

var (
	duixAudioMu       sync.Mutex
	duixAudioDir      string
	duixAudioLastPrune time.Time
)

func duixAudioDirectory() string {
	duixAudioMu.Lock()
	defer duixAudioMu.Unlock()
	if duixAudioDir == "" {
		duixAudioDir = filepath.Join(os.TempDir(), duixAudioDirName)
	}
	if err := os.MkdirAll(duixAudioDir, duixAudioDirPerm); err != nil {
		duixAudioDir = ""
		return ""
	}
	return duixAudioDir
}

// DuixAudioFilePath resolves a served filename to a safe absolute path.
func DuixAudioFilePath(filename string) (string, error) {
	dir := duixAudioDirectory()
	if dir == "" {
		return "", errors.New("duix audio dir unavailable")
	}
	if strings.Contains(filename, "/") || strings.Contains(filename, "\\") || strings.Contains(filename, "..") {
		return "", errors.New("invalid duix audio filename")
	}
	return filepath.Join(dir, filename), nil
}

// pruneDuixAudioFiles removes stale WAV files so the temp dir does not grow
// without bound. Best-effort; ran at most once per prune period.
func pruneDuixAudioFilesLocked(dir string) {
	if time.Since(duixAudioLastPrune) < duixAudioPrunePeriod {
		return
	}
	duixAudioLastPrune = time.Now()
	entries, err := os.ReadDir(dir)
	if err != nil {
		return
	}
	cutoff := time.Now().Add(-duixAudioMaxAge)
	for _, entry := range entries {
		if entry.IsDir() || !strings.HasSuffix(entry.Name(), ".wav") {
			continue
		}
		info, err := entry.Info()
		if err != nil || info.ModTime().After(cutoff) {
			continue
		}
		_ = os.Remove(filepath.Join(dir, entry.Name()))
	}
}

// duixAudioURLBase is the base for audio URLs handed to the frontend. By
// default a same-origin relative path (the browser SDK fetches it); set
// DUIX_AUDIO_PUBLIC_BASE when the vendor's servers must fetch the audio.
func duixAudioURLBase() string {
	base := strings.TrimRight(strings.TrimSpace(os.Getenv("DUIX_AUDIO_PUBLIC_BASE")), "/")
	return base
}

// writeDuixTurnAudio collects one assistant turn's PCM into a WAV file and
// returns the URL the frontend should pass to duix.speak({audio}).
func writeDuixTurnAudio(sessionID string, pcm []byte, sampleRate int) (string, error) {
	if len(pcm) == 0 {
		return "", errors.New("no duix audio to write")
	}
	dir := duixAudioDirectory()
	if dir == "" {
		return "", errors.New("duix audio dir unavailable")
	}
	duixAudioMu.Lock()
	pruneDuixAudioFilesLocked(dir)
	duixAudioMu.Unlock()

	filename := fmt.Sprintf("turn-%d.wav", time.Now().UnixNano())
	path := filepath.Join(dir, filename)
	if err := writeDuixWAV(path, pcm, sampleRate); err != nil {
		return "", err
	}
	urlPath := "/api/v1/sessions/" + sessionID + "/duix-audio/" + filename
	if base := duixAudioURLBase(); base != "" {
		return base + urlPath, nil
	}
	return urlPath, nil
}

// writeDuixWAV writes a standard 44-byte-header PCM WAV file (mono, 16-bit LE).
func writeDuixWAV(path string, pcm []byte, sampleRate int) error {
	if sampleRate <= 0 {
		sampleRate = duixAudioSampleRate
	}
	f, err := os.Create(path)
	if err != nil {
		return fmt.Errorf("create duix wav: %w", err)
	}
	defer f.Close()
	header := make([]byte, 44)
	copy(header[0:4], "RIFF")
	binary.LittleEndian.PutUint32(header[4:8], uint32(36+len(pcm)))
	copy(header[8:12], "WAVE")
	copy(header[12:16], "fmt ")
	binary.LittleEndian.PutUint32(header[16:20], 16)
	binary.LittleEndian.PutUint16(header[20:22], 1) // PCM
	binary.LittleEndian.PutUint16(header[22:24], 1) // mono
	binary.LittleEndian.PutUint32(header[24:28], uint32(sampleRate))
	binary.LittleEndian.PutUint32(header[28:32], uint32(sampleRate*2)) // byte rate
	binary.LittleEndian.PutUint16(header[32:34], 2)                    // block align
	binary.LittleEndian.PutUint16(header[34:36], 16)                   // bits per sample
	copy(header[36:40], "data")
	binary.LittleEndian.PutUint32(header[40:44], uint32(len(pcm)))
	if _, err := f.Write(header); err != nil {
		return err
	}
	_, err = f.Write(pcm)
	return err
}

func (o *Orchestrator) isDuixSession(session *Session) bool {
	if o == nil || o.charStore == nil || session == nil || session.CharacterID == "" {
		return false
	}
	c, err := o.charStore.Get(session.CharacterID)
	return err == nil && c.AvatarBackend == character.AvatarBackendDuix
}

// broadcastDuixSpeak tells the frontend player to drive the Duix SDK with a
// rendered audio file. speakEnd of the previous turn is implied by this
// event (speak replaces the current playback on the vendor side).
func (o *Orchestrator) broadcastDuixSpeak(sessionID string, turnSeq uint64, audioURL, content string) {
	o.broadcastJSON(sessionID, map[string]any{
		"type":      "duix_speak",
		"audio_url": audioURL,
		"content":   content,
		"turn_seq":  turnSeq,
	})
}

// runDuixSpeechAudio consumes the TTS stream for a Duix avatar turn,
// accumulates the complete audio, renders it to a WAV file and notifies the
// browser player. The Duix cloud SDK cannot ingest PCM streams, so the
// avatar starts speaking only once the whole turn's audio is ready — this is
// a vendor limitation, not a pipeline defect.
func (o *Orchestrator) runDuixSpeechAudio(
	ctx context.Context,
	session *Session,
	sessionID string,
	turnSeq uint64,
	ttsAudioCh <-chan *pb.AudioChunk,
	ttsErrCh <-chan error,
	appendRecAudio func([]byte, int),
	content string,
) error {
	var pending []byte
	sampleRate := 0
	for ttsAudioCh != nil || ttsErrCh != nil {
		select {
		case <-ctx.Done():
			return ctx.Err()
		case chunk, ok := <-ttsAudioCh:
			if !ok {
				ttsAudioCh = nil
				continue
			}
			pcm, rate := audioChunkToPCM16(chunk)
			if len(pcm) == 0 {
				continue
			}
			if appendRecAudio != nil {
				appendRecAudio(pcm, rate)
			}
			if rate > 0 && sampleRate == 0 {
				sampleRate = rate
			}
			pending = append(pending, pcm...)
		case err, ok := <-ttsErrCh:
			if !ok {
				ttsErrCh = nil
				continue
			}
			if err != nil {
				return err
			}
		}
	}
	if len(pending) == 0 {
		return nil
	}
	audioURL, err := writeDuixTurnAudio(sessionID, pending, sampleRate)
	if err != nil {
		return err
	}
	session.SetState(StateSpeaking)
	o.broadcastStatusTurn(sessionID, "speaking", turnSeq)
	o.broadcastDuixSpeak(sessionID, turnSeq, audioURL, content)
	log.Printf("Duix speak ready session=%s turn=%d bytes=%d rate=%d url=%s", sessionID, turnSeq, len(pending), sampleRate, audioURL)
	return nil
}
