// Command baidu_xiling_smoke runs an end-to-end Baidu Xiling cloud-rendering
// push-stream session against the real open platform:
//
//	open liveRoom (output.mode=BRTC) -> WS /live/2d/ws READY ->
//	AUDIO_STREAM START -> binary PCM (paced) -> COMPLETE -> INTERRUPT ->
//	DELETE liveRoom
//
// Credentials come from environment variables (or a config-derived .env):
//
//	BAIDU_XILING_APP_ID, BAIDU_XILING_APP_KEY, BAIDU_XILING_FIGURE_ID
//
// Optional: BAIDU_XILING_API_BASE, BAIDU_XILING_WS_BASE,
// BAIDU_XILING_OUTPUT_MODE, BAIDU_XILING_LIVE_ROOM,
// BAIDU_XILING_LIVE_BGI_URL, BAIDU_XILING_SAMPLE_RATE.
package main

import (
	"context"
	"encoding/binary"
	"encoding/json"
	"flag"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/cyberverse/server/internal/api"
	"github.com/cyberverse/server/internal/config"
)

const (
	smokeSampleRate    = 16000
	smokeFrameBytes    = 3200 // 100 ms of 16kHz 16-bit mono PCM
	smokeToneFrequency = 440.0
	smokeToneAmplitude = 0.3
)

type smokeStep struct {
	Step      string `json:"step"`
	OK        bool   `json:"ok"`
	ElapsedMS int64  `json:"elapsed_ms,omitempty"`
	Detail    string `json:"detail,omitempty"`
	Error     string `json:"error,omitempty"`
}

type smokeResult struct {
	OK          bool        `json:"ok"`
	LiveRoom    string      `json:"live_room"`
	RoomStatus  string      `json:"room_status,omitempty"`
	ReadyStatus string      `json:"ready_status,omitempty"`
	HasBRTC     bool        `json:"has_brtc_info"`
	PreviewURL  string      `json:"preview_browse_url,omitempty"`
	StreamFeed  string      `json:"brtc_feed_id,omitempty"`
	PCMSeconds  int         `json:"pcm_seconds"`
	Steps       []smokeStep `json:"steps"`
	Error       string      `json:"error,omitempty"`
}

func configRoot(configPath string) string {
	dir := filepath.Dir(configPath)
	if filepath.Base(dir) == "config" {
		return filepath.Dir(dir)
	}
	return dir
}

func envPaths(configPath string) []string {
	dir := filepath.Dir(configPath)
	root := configRoot(configPath)
	return []string{
		filepath.Join(root, ".env"),
		filepath.Join(dir, ".env"),
		filepath.Join(dir, "env"),
		filepath.Join(root, "infra", "config", "env"),
	}
}

func main() {
	configPath := flag.String("config", "../config/cyberverse.yaml", "CyberVerse config path used to locate env files")
	seconds := flag.Int("seconds", 4, "PCM audio seconds to push (3-5 recommended)")
	liveRoom := flag.String("live-room", "", "Live room name; defaults to BAIDU_XILING_LIVE_ROOM or a generated unique name")
	width := flag.Int("width", 1080, "Render width (must match figure aspect ratio)")
	height := flag.Int("height", 1920, "Render height (must match figure aspect ratio)")
	background := flag.String("background", "", "Background image URL; defaults to BAIDU_XILING_LIVE_BGI_URL")
	outputMode := flag.String("output-mode", "", "Output mode BRTC (default) or RTMP; defaults to BAIDU_XILING_OUTPUT_MODE")
	flag.Parse()

	for _, envPath := range envPaths(*configPath) {
		if err := config.LoadDotenv(envPath); err != nil {
			writeResult(smokeResult{Error: "load env " + envPath + ": " + safeError(err)})
			os.Exit(1)
		}
	}

	settings := config.LoadBaiduXilingSettings().WithDefaults()
	if err := settings.Validate(); err != nil {
		writeResult(smokeResult{Error: err.Error() + " (get appId/appKey from the Xiling console application page after purchasing/binding the cloud-rendering live component; figureId from the public 2D figure library)"})
		os.Exit(1)
	}
	if *seconds <= 0 || *seconds > 20 {
		writeResult(smokeResult{Error: fmt.Sprintf("seconds must be 1..20, got %d", *seconds)})
		os.Exit(1)
	}
	roomName := strings.TrimSpace(*liveRoom)
	if roomName == "" {
		roomName = settings.LiveRoom
	}
	if roomName == "" {
		roomName = fmt.Sprintf("cv-smoke-%d", time.Now().UnixMilli())
	}

	client := api.NewBaiduXilingLiveClient(settings)
	ctx, cancel := context.WithTimeout(context.Background(), 110*time.Second)
	defer cancel()

	result := smokeResult{
		OK:         true,
		LiveRoom:   roomName,
		PCMSeconds: *seconds,
	}

	// Step 1: open live room.
	stepStart := time.Now()
	room, err := client.OpenLiveRoom(ctx, api.BaiduXilingLiveRoomInput{
		LiveRoom:           roomName,
		FigureID:           settings.FigureID,
		Width:              *width,
		Height:             *height,
		BackgroundImageURL: firstNonEmpty(*background, settings.BackgroundImageURL),
		OutputMode:         firstNonEmpty(*outputMode, settings.OutputMode),
		SampleRate:         smokeSampleRate,
	})
	if err != nil {
		result.OK = false
		result.Error = "open liveRoom: " + safeError(err)
		result.Steps = append(result.Steps, smokeStep{Step: "open_live_room", OK: false, ElapsedMS: elapsedMS(stepStart), Error: safeError(err)})
		closeRoomQuiet(client, roomName)
		writeResult(result)
		os.Exit(1)
	}
	result.RoomStatus = room.Status
	result.HasBRTC = room.BRTC != nil
	if room.BRTC != nil {
		result.PreviewURL = room.BRTC.PreviewBrowseURL
		result.StreamFeed = room.BRTC.FeedID
	}
	result.Steps = append(result.Steps, smokeStep{Step: "open_live_room", OK: true, ElapsedMS: elapsedMS(stepStart), Detail: "status=" + room.Status + " mode=" + firstNonEmpty(*outputMode, settings.OutputMode)})

	// Step 2: dial WS and wait for READY.
	stepStart = time.Now()
	session, dialErr := client.Dial(ctx, roomName)
	if dialErr != nil {
		result.OK = false
		result.Error = "ws ready: " + safeError(dialErr)
		result.Steps = append(result.Steps, smokeStep{Step: "ws_ready", OK: false, ElapsedMS: elapsedMS(stepStart), Error: safeError(dialErr)})
		closeRoomQuiet(client, roomName)
		writeResult(result)
		os.Exit(1)
	}
	result.ReadyStatus = session.ReadyStatus()
	result.Steps = append(result.Steps, smokeStep{Step: "ws_ready", OK: true, ElapsedMS: elapsedMS(stepStart), Detail: "status=" + session.ReadyStatus()})

	streamID := fmt.Sprintf("cv-smoke-%d", time.Now().UnixMilli())

	// Step 3: AUDIO_STREAM START -> wait stream READY (first-frame readiness reference).
	stepStart = time.Now()
	startErr := session.StartAudioStream(ctx, streamID)
	if startErr != nil {
		result.OK = false
		result.Error = "audio_stream start: " + safeError(startErr)
		result.Steps = append(result.Steps, smokeStep{Step: "audio_stream_ready", OK: false, ElapsedMS: elapsedMS(stepStart), Error: safeError(startErr)})
		session.Close()
		closeRoomQuiet(client, roomName)
		writeResult(result)
		os.Exit(1)
	}
	result.Steps = append(result.Steps, smokeStep{Step: "audio_stream_ready", OK: true, ElapsedMS: elapsedMS(stepStart), Detail: "streamId=" + streamID})

	// Step 4: push paced binary PCM (real-time rate, 16kHz 16-bit mono).
	stepStart = time.Now()
	pushErr := pushTone(ctx, session, *seconds)
	pushElapsed := elapsedMS(stepStart)
	if pushErr != nil {
		result.OK = false
		result.Error = "push pcm: " + safeError(pushErr)
		result.Steps = append(result.Steps, smokeStep{Step: "push_pcm", OK: false, ElapsedMS: pushElapsed, Error: safeError(pushErr)})
	} else {
		result.Steps = append(result.Steps, smokeStep{Step: "push_pcm", OK: true, ElapsedMS: pushElapsed, Detail: fmt.Sprintf("%d frames x %d bytes paced real-time", *seconds*10, smokeFrameBytes)})
	}

	// Step 5: COMPLETE.
	stepStart = time.Now()
	if completeErr := session.CompleteAudioStream(ctx, streamID); completeErr != nil {
		result.OK = false
		result.Error = "audio_stream complete: " + safeError(completeErr)
		result.Steps = append(result.Steps, smokeStep{Step: "audio_stream_complete", OK: false, ElapsedMS: elapsedMS(stepStart), Error: safeError(completeErr)})
	} else {
		result.Steps = append(result.Steps, smokeStep{Step: "audio_stream_complete", OK: true, ElapsedMS: elapsedMS(stepStart)})
	}

	// Step 6: INTERRUPT (clears buffered audio and verifies the echo).
	stepStart = time.Now()
	if interruptErr := session.Interrupt(ctx); interruptErr != nil {
		result.OK = false
		result.Error = "interrupt: " + safeError(interruptErr)
		result.Steps = append(result.Steps, smokeStep{Step: "interrupt", OK: false, ElapsedMS: elapsedMS(stepStart), Error: safeError(interruptErr)})
	} else {
		result.Steps = append(result.Steps, smokeStep{Step: "interrupt", OK: true, ElapsedMS: elapsedMS(stepStart)})
	}
	_ = session.Close()

	// Step 7: DELETE the room (always attempt, even after failures).
	stepStart = time.Now()
	closedRoom, closeErr := client.CloseLiveRoom(ctx, roomName)
	if closeErr != nil {
		result.OK = false
		result.Error = "close liveRoom: " + safeError(closeErr)
		result.Steps = append(result.Steps, smokeStep{Step: "close_live_room", OK: false, ElapsedMS: elapsedMS(stepStart), Error: safeError(closeErr)})
	} else {
		result.RoomStatus = closedRoom.Status
		result.Steps = append(result.Steps, smokeStep{Step: "close_live_room", OK: true, ElapsedMS: elapsedMS(stepStart), Detail: "status=" + closedRoom.Status})
	}

	writeResult(result)
	if !result.OK {
		os.Exit(1)
	}
}

// pushTone sends *seconds of a paced 440 Hz sine tone as 100ms binary frames.
func pushTone(ctx context.Context, session *api.BaiduXilingLiveSession, seconds int) error {
	frameInterval := time.Duration(smokeFrameBytes) * time.Second / (smokeSampleRate * 2)
	deadline := time.Now().Add(time.Duration(seconds) * time.Second)
	sample := 0
	for {
		if time.Now().After(deadline) {
			return nil
		}
		frame := make([]byte, smokeFrameBytes)
		for i := 0; i < smokeFrameBytes/2; i++ {
			value := int16(smokeToneAmplitude * math.MaxInt16 * math.Sin(2*math.Pi*smokeToneFrequency*float64(sample)/smokeSampleRate))
			binary.LittleEndian.PutUint16(frame[i*2:], uint16(value))
			sample++
		}
		if err := session.SendAudio(ctx, frame); err != nil {
			return err
		}
		time.Sleep(frameInterval)
	}
}

func closeRoomQuiet(client *api.BaiduXilingLiveClient, room string) {
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	_, _ = client.CloseLiveRoom(ctx, room)
}

func elapsedMS(start time.Time) int64 {
	return time.Since(start).Milliseconds()
}

func firstNonEmpty(values ...string) string {
	for _, value := range values {
		if strings.TrimSpace(value) != "" {
			return strings.TrimSpace(value)
		}
	}
	return ""
}

// safeError keeps credential values out of logs by stripping the Authorization
// header form (appId/signature/expire) if an error ever embeds it.
func safeError(err error) string {
	if err == nil {
		return ""
	}
	text := err.Error()
	if idx := strings.Index(text, "/eyJ"); idx > 0 {
		text = text[:idx]
	}
	return text
}

func writeResult(result smokeResult) {
	data, err := json.MarshalIndent(result, "", "  ")
	if err != nil {
		fmt.Printf("{\"ok\":false,\"error\":%q}\n", err.Error())
		return
	}
	fmt.Println(string(data))
}
