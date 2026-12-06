package orchestrator

import (
	"context"
	"encoding/json"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/cyberverse/server/internal/character"
	"github.com/cyberverse/server/internal/config"
	"github.com/cyberverse/server/internal/inference"
	pb "github.com/cyberverse/server/internal/pb"
	"github.com/cyberverse/server/internal/ws"
)

// brainMetaInferenceStub feeds one brain-shaped LLM stream: two minna_meta
// chunks (searching + citations) interleaved with real tokens. It records
// every text handed to TTS so the test can prove metadata never reaches TTS.
type brainMetaInferenceStub struct {
	mu         sync.Mutex
	ttsTexts   []string
	avatarCalls int
}

func (f *brainMetaInferenceStub) HealthCheck(context.Context) error { return nil }

func (f *brainMetaInferenceStub) AvatarInfo(context.Context) (*pb.AvatarInfo, error) {
	return nil, nil
}

func (f *brainMetaInferenceStub) SetAvatar(context.Context, string, []byte, string) error {
	return nil
}

func (f *brainMetaInferenceStub) GenerateAvatarStream(ctx context.Context, audioCh <-chan *pb.AudioChunk) (<-chan *pb.VideoChunk, <-chan error) {
	f.mu.Lock()
	f.avatarCalls++
	f.mu.Unlock()
	videoCh := make(chan *pb.VideoChunk)
	errCh := make(chan error)
	go func() {
		for range audioCh { // drain
		}
		close(videoCh)
		close(errCh)
	}()
	return videoCh, errCh
}

func (f *brainMetaInferenceStub) GenerateAvatar(context.Context, []*pb.AudioChunk) (<-chan *pb.VideoChunk, <-chan error) {
	videoCh := make(chan *pb.VideoChunk)
	errCh := make(chan error)
	close(videoCh)
	close(errCh)
	return videoCh, errCh
}

func (f *brainMetaInferenceStub) GenerateLLMStream(context.Context, string, []inference.ChatMessage, inference.LLMConfig) (<-chan *pb.LLMChunk, <-chan error) {
	ch := make(chan *pb.LLMChunk, 6)
	errCh := make(chan error)
	ch <- &pb.LLMChunk{
		MetadataJson: `{"stage":"searching","label":"正在查阅周博士资料…"}`,
	}
	ch <- &pb.LLMChunk{
		MetadataJson: `{"stage":"citations","latency_ms":243,"rewritten_query":"孩子写作业发脾气 他还是不听怎么办","citations":[{"title":"先连心，再教路","section":"第三章","excerpt":"先处理情绪，再处理事情","depth":"L2","is_dr_minna":true}]}`,
	}
	ch <- &pb.LLMChunk{Token: "先", AccumulatedText: "先"}
	ch <- &pb.LLMChunk{Token: "连心", AccumulatedText: "先连心", IsFinal: true}
	close(ch)
	close(errCh)
	return ch, errCh
}

func (f *brainMetaInferenceStub) SynthesizeSpeechStream(ctx context.Context, textCh <-chan string, _ inference.TTSConfig) (<-chan *pb.AudioChunk, <-chan error) {
	ch := make(chan *pb.AudioChunk, 1)
	errCh := make(chan error)
	go func() {
		defer close(ch)
		defer close(errCh)
		for {
			select {
			case <-ctx.Done():
				return
			case text, ok := <-textCh:
				if !ok {
					return
				}
				f.mu.Lock()
				f.ttsTexts = append(f.ttsTexts, text)
				f.mu.Unlock()
				ch <- &pb.AudioChunk{Data: []byte{0, 0, 1, 0}, SampleRate: 16000, Channels: 1, Format: "pcm"}
			}
		}
	}()
	return ch, errCh
}

func (f *brainMetaInferenceStub) TranscribeStream(context.Context, <-chan []byte, inference.ASRConfig) (<-chan *pb.TranscriptEvent, <-chan error) {
	ch := make(chan *pb.TranscriptEvent)
	errCh := make(chan error)
	close(ch)
	close(errCh)
	return ch, errCh
}

func (f *brainMetaInferenceStub) CheckVoice(context.Context, inference.VoiceLLMSessionConfig) (string, error) {
	return "", nil
}

func (f *brainMetaInferenceStub) ConverseStream(context.Context, <-chan inference.VoiceLLMInputEvent, inference.VoiceLLMSessionConfig) (<-chan *pb.VoiceLLMOutput, <-chan error) {
	ch := make(chan *pb.VoiceLLMOutput)
	errCh := make(chan error)
	close(ch)
	close(errCh)
	return ch, errCh
}

func (f *brainMetaInferenceStub) Interrupt(context.Context, string) error { return nil }
func (f *brainMetaInferenceStub) Close() error                            { return nil }

func (f *brainMetaInferenceStub) ttsText() string {
	f.mu.Lock()
	defer f.mu.Unlock()
	return strings.Join(f.ttsTexts, "")
}

// collectWsEvents drains broadcast events until the channel stays quiet.
func collectWsEvents(t *testing.T, ch <-chan []byte) []map[string]any {
	t.Helper()
	var events []map[string]any
	for {
		select {
		case raw := <-ch:
			var payload map[string]any
			if err := json.Unmarshal(raw, &payload); err != nil {
				t.Fatalf("invalid websocket JSON: %v", err)
			}
			events = append(events, payload)
		case <-time.After(300 * time.Millisecond):
			return events
		}
	}
}

func newBrainMetaHarness(t *testing.T) (*Orchestrator, *ws.Client, *brainMetaInferenceStub) {
	t.Helper()
	root := t.TempDir()
	charStore, err := character.NewStore(filepath.Join(root, "characters"))
	if err != nil {
		t.Fatal(err)
	}
	char, err := charStore.Create(&character.Character{Name: "BrainMeta", VoiceType: "温柔文雅"})
	if err != nil {
		t.Fatal(err)
	}
	sessionMgr := NewSessionManager(4)
	t.Cleanup(sessionMgr.Stop)
	session, err := sessionMgr.Create("session-brain-meta", ModeStandard, char.ID)
	if err != nil {
		t.Fatal(err)
	}
	disabled := false
	inf := &brainMetaInferenceStub{}
	hub := ws.NewHub()
	client := &ws.Client{SessionID: session.ID, Send: make(chan []byte, 64)}
	hub.Register(client)
	orch := New(inf, hub, sessionMgr, nil, charStore, config.PipelineConfig{AvatarEnabled: &disabled})
	return orch, client, inf
}

func TestStandardPipelineBroadcastsBrainMetaWithoutTouchingTTS(t *testing.T) {
	orch, client, inf := newBrainMetaHarness(t)
	if err := orch.HandleTextInput(context.Background(), "session-brain-meta", "孩子写作业发脾气怎么办"); err != nil {
		t.Fatal(err)
	}
	session, err := orch.sessionMgr.Get("session-brain-meta")
	if err != nil {
		t.Fatal(err)
	}
	session.WaitPipelineDone(3 * time.Second)

	events := collectWsEvents(t, client.Send)

	// Ordering: kb_status(searching) → citations → first llm_token.
	firstKB, firstCitations, firstToken := -1, -1, -1
	for i, evt := range events {
		switch evt["type"] {
		case "kb_status":
			if evt["stage"] == "searching" && firstKB < 0 {
				firstKB = i
			}
		case "citations":
			if firstCitations < 0 {
				firstCitations = i
			}
		case "llm_token":
			if firstToken < 0 {
				firstToken = i
			}
		}
	}
	if firstKB < 0 || firstCitations < 0 || firstToken < 0 {
		t.Fatalf("missing events: kb_status@%d citations@%d llm_token@%d in %+v", firstKB, firstCitations, firstToken, events)
	}
	if !(firstKB < firstCitations && firstCitations < firstToken) {
		t.Fatalf("meta events out of order: kb_status@%d citations@%d llm_token@%d", firstKB, firstCitations, firstToken)
	}

	// kb_status payload carries the brain label.
	kb := events[firstKB]
	if kb["label"] != "正在查阅周博士资料…" {
		t.Fatalf("unexpected kb_status label: %+v", kb)
	}

	// citations payload carries the array and the rewrite hint.
	cit := events[firstCitations]
	citationList, ok := cit["citations"].([]any)
	if !ok || len(citationList) != 1 {
		t.Fatalf("expected one citation, got %+v", cit)
	}
	if cit["latency_ms"].(float64) != 243 {
		t.Fatalf("expected latency_ms 243, got %+v", cit)
	}
	entry := citationList[0].(map[string]any)
	if entry["title"] != "先连心，再教路" || entry["depth"] != "L2" || entry["is_dr_minna"] != true {
		t.Fatalf("unexpected citation entry: %+v", entry)
	}
	// Redline: no viking:// URIs or .md names may leak through the event.
	if raw, err := json.Marshal(cit); err != nil || strings.Contains(string(raw), "viking://") || strings.Contains(string(raw), ".md") {
		t.Fatalf("citations event leaks raw URIs: %s err=%v", raw, err)
	}

	// Metadata never reached TTS: spoken text is exactly the reply tokens.
	if got := inf.ttsText(); got != "先连心" {
		t.Fatalf("TTS text = %q, want %q", got, "先连心")
	}

	// Reply history contains only the reply text.
	history := session.HistorySnapshot()
	if len(history) != 2 {
		t.Fatalf("expected user+assistant history, got %+v", history)
	}
	if history[1].Role != "assistant" || history[1].Content != "先连心" {
		t.Fatalf("unexpected assistant history: %+v", history[1])
	}
}

func TestBroadcastBrainMetaMalformedPayloadDropped(t *testing.T) {
	orch, client, _ := newBrainMetaHarness(t)
	// Must not panic and must broadcast nothing.
	orch.broadcastBrainMeta("session-brain-meta", "{not-json", 1)
	select {
	case raw := <-client.Send:
		t.Fatalf("malformed meta should be dropped, got %s", raw)
	case <-time.After(150 * time.Millisecond):
	}
}

func TestBroadcastBrainMetaUnknownStageForwardedAsKBStatus(t *testing.T) {
	orch, client, _ := newBrainMetaHarness(t)
	orch.broadcastBrainMeta("session-brain-meta", `{"stage":"hint","label":"稍等"}`, 2)
	select {
	case raw := <-client.Send:
		var evt map[string]any
		if err := json.Unmarshal(raw, &evt); err != nil {
			t.Fatal(err)
		}
		if evt["type"] != "kb_status" || evt["stage"] != "hint" || evt["label"] != "稍等" {
			t.Fatalf("unexpected generic kb_status event: %+v", evt)
		}
	case <-time.After(time.Second):
		t.Fatal("no broadcast for unknown stage")
	}
}
