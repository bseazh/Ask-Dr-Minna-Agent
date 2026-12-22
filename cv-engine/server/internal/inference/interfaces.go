package inference

import "context"

// InferenceService is the engine's view of the Python inference gRPC service.
// Since the 2026-12 cleanup only the health check survives: the engine drives
// no inference plugin itself (every voice turn runs on the voice-agent).
type InferenceService interface {
	HealthCheck(ctx context.Context) error
}
