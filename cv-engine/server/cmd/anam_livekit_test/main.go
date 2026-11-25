// anam_livekit_test is a standalone helper for the Anam LiveKit integration MVP.
//
// Subcommands:
//
//	token   -identity X [-publish bool]   mint a LiveKit JWT for a participant
//	publish -wav FILE [-room R] [-identity I] [-url U]
//	        join the room and stream the WAV (16k s16 mono) at realtime pace,
//	        publishing it as the "assistant-audio" track (MiniMax TTS PCM).
//
// The Anam engine is then started against the same room via
// POST /v1/engine/session with environment.type=livekit (see ops docs); it
// subscribes to the assistant-audio track and publishes lip-synced video.
package main

import (
	"encoding/binary"
	"flag"
	"fmt"
	"log"
	"os"
	"time"

	mediasdk "github.com/livekit/media-sdk"
	protoLogger "github.com/livekit/protocol/logger"
	lksdk "github.com/livekit/server-sdk-go/v2"
	lkmedia "github.com/livekit/server-sdk-go/v2/pkg/media"

	"github.com/cyberverse/server/internal/livekit"
)

func main() {
	if len(os.Args) < 2 {
		usage()
		os.Exit(2)
	}
	switch os.Args[1] {
	case "token":
		fs := flag.NewFlagSet("token", flag.ExitOnError)
		ident := fs.String("identity", "anam-avatar-bot", "participant identity")
		publish := fs.Bool("publish", true, "grant canPublish")
		fs.Parse(os.Args[2:])
		apiKey := os.Getenv("LK_API_KEY")
		secret := os.Getenv("LK_API_SECRET")
		room := os.Getenv("LK_ROOM")
		tok, err := livekit.GenerateToken(apiKey, secret, room, *ident, *publish)
		must(err, "generate token")
		fmt.Print(tok)
	case "publish":
		fs := flag.NewFlagSet("publish", flag.ExitOnError)
		wavPath := fs.String("wav", "", "path to 16k s16 mono wav")
		url := fs.String("url", "", "LiveKit signaling ws url")
		room := fs.String("room", "", "room name")
		ident := fs.String("identity", "minna-tts", "publisher identity")
		fs.Parse(os.Args[2:])
		apiKey := os.Getenv("LK_API_KEY")
		secret := os.Getenv("LK_API_SECRET")
		must(publishWav(*url, *room, *ident, apiKey, secret, *wavPath), "publish")
	default:
		usage()
		os.Exit(2)
	}
}

func usage() {
	fmt.Fprintln(os.Stderr, "usage: anam_livekit_test token|publish [flags] (env: LK_API_KEY LK_API_SECRET LK_ROOM)")
}

func publishWav(url, room, ident, apiKey, secret, wavPath string) error {
	pcm, rate, err := readWavPCM(wavPath)
	if err != nil {
		return err
	}
	log.Printf("wav loaded: %d bytes pcm, %d Hz (%.1fs)", len(pcm), rate, float64(len(pcm)/2)/float64(rate))

	cb := &lksdk.RoomCallback{}
	lkroom, err := lksdk.ConnectToRoom(url, lksdk.ConnectInfo{
		APIKey:              apiKey,
		APISecret:           secret,
		RoomName:            room,
		ParticipantIdentity: ident,
	}, cb)
	if err != nil {
		return fmt.Errorf("connect room: %w", err)
	}
	defer lkroom.Disconnect()
	log.Printf("connected to room %s as %s", room, ident)

	track, err := lkmedia.NewPCMLocalTrack(16000, 1, protoLogger.GetLogger())
	if err != nil {
		return fmt.Errorf("create PCMLocalTrack: %w", err)
	}
	pub, err := lkroom.LocalParticipant.PublishTrack(track, &lksdk.TrackPublicationOptions{
		Name:   "assistant-audio",
		Stream: "assistant",
	})
	if err != nil {
		return fmt.Errorf("publish track: %w", err)
	}
	log.Printf("audio track published: %s (sid=%s)", pub.Name(), pub.SID())

	// Stream at realtime pace: 20ms frames of 320 samples (16k s16 mono).
	frame := make(mediasdk.PCM16Sample, 320)
	frameBytes := len(frame) * 2
	total := len(pcm)
	start := time.Now()
	for off := 0; off < total; off += frameBytes {
		end := off + frameBytes
		if end > total {
			end = total
		}
		seg := pcm[off:end]
		for i := 0; i+1 < len(seg); i += 2 {
			frame[i/2] = int16(binary.LittleEndian.Uint16(seg[i : i+2]))
		}
		if err := track.WriteSample(frame[:len(seg)/2]); err != nil {
			return fmt.Errorf("write sample: %w", err)
		}
		if end == total {
			break
		}
		elapsed := time.Since(start)
		target := time.Duration(off/frameBytes) * 20 * time.Millisecond
		if target > elapsed {
			time.Sleep(target - elapsed)
		}
	}
	log.Printf("stream done in %.1fs (audio %.1fs)", time.Since(start).Seconds(), float64(total/2)/float64(rate))
	// Keep the room a moment so the tail is delivered cleanly.
	time.Sleep(2 * time.Second)
	return nil
}

func readWavPCM(path string) ([]byte, int, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return nil, 0, err
	}
	if len(data) < 44 || string(data[:4]) != "RIFF" || string(data[8:12]) != "WAVE" {
		return nil, 0, fmt.Errorf("not a wav file: %s", path)
	}
	// Find the data chunk (handles extra chunks before data).
	off := 12
	rate := 16000
	for off+8 <= len(data) {
		id := string(data[off : off+4])
		size := int(binary.LittleEndian.Uint32(data[off+4 : off+8]))
		if id == "fmt " && size >= 16 {
			rate = int(binary.LittleEndian.Uint32(data[off+12 : off+16]))
		}
		if id == "data" {
			end := off + 8 + size
			if end > len(data) {
				end = len(data)
			}
			return data[off+8 : end], rate, nil
		}
		off += 8 + size + (size & 1)
	}
	return nil, 0, fmt.Errorf("no data chunk in %s", path)
}

func must(err error, what string) {
	if err != nil {
		log.Fatalf("%s: %v", what, err)
	}
}
