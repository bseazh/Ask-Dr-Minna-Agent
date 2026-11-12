package direct

import "time"

// nextAudioDeadline includes encoding/write time in the frame budget. A stall
// resets the schedule instead of producing a burst of catch-up packets.
func nextAudioDeadline(previous, now time.Time, interval time.Duration) time.Time {
	next := previous.Add(interval)
	if next.Before(now) {
		return now.Add(interval)
	}
	return next
}
