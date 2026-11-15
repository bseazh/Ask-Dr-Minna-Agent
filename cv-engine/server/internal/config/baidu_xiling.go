package config

import (
	"fmt"
	"os"
	"strings"
)

// BaiduXilingSettings holds Baidu Xiling (曦灵) digital human credentials and
// defaults. Values are read from environment variables so that no change to
// the shared Config struct is required.
//
// Required:
//
//	BAIDU_XILING_APP_ID    - Xiling open platform application id
//	BAIDU_XILING_APP_KEY   - Xiling open platform application key
//	BAIDU_XILING_FIGURE_ID - figure id (2D small-sample figure) to drive
//
// Optional:
//
//	BAIDU_XILING_API_BASE          - REST base, default https://open.xiling.baidu.com
//	BAIDU_XILING_WS_BASE           - WebSocket base, default wss://open.xiling.baidu.com
//	BAIDU_XILING_OUTPUT_MODE       - liveRooms output mode, BRTC (default) or RTMP
//	BAIDU_XILING_LIVE_ROOM         - live room name used by the smoke command
//	BAIDU_XILING_LIVE_BGI_URL      - background image url for liveRooms elements
//	BAIDU_XILING_SAMPLE_RATE       - input audio sample rate, default 16000
type BaiduXilingSettings struct {
	AppID              string
	AppKey             string
	FigureID           string
	APIBase            string
	WSBase             string
	OutputMode         string
	LiveRoom           string
	BackgroundImageURL string
	SampleRate         int
}

// BaiduXiling env variable names.
const (
	EnvBaiduXilingAppID    = "BAIDU_XILING_APP_ID"
	EnvBaiduXilingAppKey   = "BAIDU_XILING_APP_KEY"
	EnvBaiduXilingFigureID = "BAIDU_XILING_FIGURE_ID"
)

// Default bases for the Xiling open platform.
const (
	DefaultBaiduXilingAPIBase = "https://open.xiling.baidu.com"
	DefaultBaiduXilingWSBase  = "wss://open.xiling.baidu.com"
)

// LoadBaiduXilingSettings builds BaiduXilingSettings from the process
// environment. Missing credentials are reported by Validate, not here, so
// that callers can decide whether an optional feature degrades gracefully.
func LoadBaiduXilingSettings() BaiduXilingSettings {
	return BaiduXilingSettings{
		AppID:              strings.TrimSpace(os.Getenv(EnvBaiduXilingAppID)),
		AppKey:             strings.TrimSpace(os.Getenv(EnvBaiduXilingAppKey)),
		FigureID:           strings.TrimSpace(os.Getenv(EnvBaiduXilingFigureID)),
		APIBase:            strings.TrimSpace(os.Getenv("BAIDU_XILING_API_BASE")),
		WSBase:             strings.TrimSpace(os.Getenv("BAIDU_XILING_WS_BASE")),
		OutputMode:         strings.TrimSpace(os.Getenv("BAIDU_XILING_OUTPUT_MODE")),
		LiveRoom:           strings.TrimSpace(os.Getenv("BAIDU_XILING_LIVE_ROOM")),
		BackgroundImageURL: strings.TrimSpace(os.Getenv("BAIDU_XILING_LIVE_BGI_URL")),
		SampleRate:         positiveIntEnv("BAIDU_XILING_SAMPLE_RATE", 16000),
	}
}

// WithDefaults fills platform defaults for empty optional fields.
func (s BaiduXilingSettings) WithDefaults() BaiduXilingSettings {
	out := s
	if out.APIBase == "" {
		out.APIBase = DefaultBaiduXilingAPIBase
	}
	if out.WSBase == "" {
		out.WSBase = DefaultBaiduXilingWSBase
	}
	if out.OutputMode == "" {
		out.OutputMode = "BRTC"
	}
	if out.SampleRate <= 0 {
		out.SampleRate = 16000
	}
	return out
}

// Validate reports whether credentials required for live API calls exist.
func (s BaiduXilingSettings) Validate() error {
	var missing []string
	if s.AppID == "" {
		missing = append(missing, EnvBaiduXilingAppID)
	}
	if s.AppKey == "" {
		missing = append(missing, EnvBaiduXilingAppKey)
	}
	if s.FigureID == "" {
		missing = append(missing, EnvBaiduXilingFigureID)
	}
	if len(missing) > 0 {
		return fmt.Errorf("Baidu Xiling credentials are not configured: set %s", strings.Join(missing, ", "))
	}
	return nil
}

func positiveIntEnv(name string, fallback int) int {
	raw := strings.TrimSpace(os.Getenv(name))
	if raw == "" {
		return fallback
	}
	var value int
	_, err := fmt.Sscanf(raw, "%d", &value)
	if err != nil || value <= 0 {
		return fallback
	}
	return value
}
