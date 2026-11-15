package api

import (
	"context"
	"errors"

	"github.com/cyberverse/server/internal/character"
	"github.com/cyberverse/server/internal/viduavatar"
)

// viduS2SessionConfig is the managed RTC credential bundle returned to the
// browser for subscribing to the Vidu S2 avatar stream.
type viduS2SessionConfig = viduavatar.FrontendConfig

// startViduS2Session creates a Vidu S2-Avatar component live for the given
// character. The backend keeps the client_secret and pushes TTS audio over
// the stream WebSocket; the browser only needs the managed RTC credentials.
func (r *Router) startViduS2Session(ctx context.Context, c *character.Character) (*viduavatar.Session, *viduS2SessionConfig, error) {
	if c == nil || c.AvatarBackend != character.AvatarBackendViduS2 {
		return nil, nil, errors.New("Vidu S2 avatar character is required")
	}
	imageURI, err := r.viduImageURI(c)
	if err != nil {
		return nil, nil, err
	}
	client, err := viduavatar.NewClientFromEnv()
	if err != nil {
		return nil, nil, err
	}
	runtime, err := client.Start(ctx, viduPersona(c), imageURI)
	if err != nil {
		return nil, nil, err
	}
	config := runtime.FrontendConfig()
	return runtime, &config, nil
}
