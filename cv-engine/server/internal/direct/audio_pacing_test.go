package direct

import (
	"testing"
	"time"
)

func TestAudioDeadlineAccountsForSendTime(t *testing.T) {
	start := time.Unix(0, 0)
	deadline := start
	for i := 0; i < 100; i++ {
		deadline = nextAudioDeadline(deadline, deadline.Add(8*time.Millisecond), 20*time.Millisecond)
	}
	if got := deadline.Sub(start); got != 2*time.Second {
		t.Fatalf("pacing drift: %v", got)
	}
}

func TestAudioDeadlineResetsAfterStall(t *testing.T) {
	previous := time.Unix(0, 0)
	now := previous.Add(time.Second)
	if got := nextAudioDeadline(previous, now, 20*time.Millisecond); got.Sub(now) != 20*time.Millisecond {
		t.Fatal("catch-up burst possible")
	}
}
