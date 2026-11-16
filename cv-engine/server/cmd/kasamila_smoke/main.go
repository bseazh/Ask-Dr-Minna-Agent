// Kasamila runtime API smoke test.
//
// Verifies a Kasamila (DeepScience) account end to end without a browser:
//  1. catalog  — GET /api/v1/runtime/catalog lists avatars/templates (validates the key)
//  2. session  — POST /api/v1/runtime/sessions creates a runtime lease and prints
//     the client_token for the Web SDK
//  3. end      — POST /api/v1/runtime/sessions/end releases the lease (billed
//     time is refunded per second for unused lease time)
//
// Credentials come from the environment:
//
//	KASAMILA_API_KEY  ks_live_… (production) or ks_test_… (test), required
//	KASAMILA_BASE     defaults to https://www.kasamila.com
//
// Usage:
//
//	go run ./cmd/kasamila_smoke -mode all
//	go run ./cmd/kasamila_smoke -mode session -avatar-id 999000000001 -template-code 001
package main

import (
	"bytes"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"net/http"
	"os"
	"strings"
	"time"
)

type step struct {
	Step      string `json:"step"`
	OK        bool   `json:"ok"`
	ElapsedMS int64  `json:"elapsed_ms"`
	Detail    string `json:"detail,omitempty"`
	Error     string `json:"error,omitempty"`
}

type result struct {
	OK          bool   `json:"ok"`
	Mode        string `json:"mode"`
	SessionID   string `json:"session_id,omitempty"`
	ClientToken string `json:"client_token,omitempty"`
	Steps       []step `json:"steps"`
	Error       string `json:"error,omitempty"`
}

var (
	smokeResult result
	started     time.Time
)

func mark(stepName string, ok bool, detail string, err error) {
	s := step{Step: stepName, OK: ok, Detail: detail, ElapsedMS: time.Since(started).Milliseconds()}
	if err != nil {
		s.Error = err.Error()
	}
	smokeResult.Steps = append(smokeResult.Steps, s)
	fmt.Printf("[%6.2fs] %-24s ok=%v %s %s\n", time.Since(started).Seconds(), stepName, ok, detail, errString(err))
}

func errString(err error) string {
	if err == nil {
		return ""
	}
	return "| " + err.Error()
}

func main() {
	mode := flag.String("mode", "all", "balance|catalog|session|all")
	avatarID := flag.String("avatar-id", "", "avatar_id for session mode (defaults to first catalog entry)")
	templateCode := flag.String("template-code", "", "template_code for session mode (defaults to first catalog template)")
	origin := flag.String("origin", "https://call-minna.hehaizhao.site", "page Origin configured for the API key")
	maxDur := flag.Int("max-duration", 120, "max_duration_seconds for the runtime session")
	flag.Parse()

	started = time.Now()
	apiKey := strings.TrimSpace(os.Getenv("KASAMILA_API_KEY"))
	base := strings.TrimRight(strings.TrimSpace(os.Getenv("KASAMILA_BASE")), "/")
	if base == "" {
		base = "https://www.kasamila.com"
	}
	smokeResult.Mode = *mode
	if apiKey == "" {
		fmt.Println("fatal KASAMILA_API_KEY is required (ks_live_… or ks_test_…)")
		finish(1)
		return
	}
	client := &http.Client{Timeout: 30 * time.Second}

	// ── catalog: validates the key and optionally resolves avatar/template ──
	var firstAvatar, firstTemplate string
	if *mode == "catalog" || *mode == "all" || *avatarID == "" {
		body, err := apiGet(client, base, apiKey, "/api/v1/runtime/catalog?visibility=all&limit=5")
		if err != nil {
			mark("catalog", false, "", err)
			finish(1)
			return
		}
		_ = body
		mark("catalog", true, fmt.Sprintf("%d bytes", len(body)), nil)
		var cat struct {
			Avatars []struct {
				AvatarID  string `json:"avatar_id"`
				Name      string `json:"name"`
				Templates []struct {
					TemplateCode string `json:"template_code"`
					TemplateID   string `json:"template_id"`
					Resolution   string `json:"resolution"`
				} `json:"templates"`
			} `json:"avatars"`
		}
		if err := json.Unmarshal([]byte(body), &cat); err == nil && len(cat.Avatars) > 0 {
			a := cat.Avatars[0]
			firstAvatar = a.AvatarID
			if len(a.Templates) > 0 {
				firstTemplate = a.Templates[0].TemplateCode
			}
			fmt.Printf("catalog: %d avatars, using avatar=%s template=%s\n", len(cat.Avatars), firstAvatar, firstTemplate)
		}
	}

	// ── session: create a runtime lease and end it ──
	if *mode == "session" || *mode == "all" {
		if *avatarID == "" {
			*avatarID = firstAvatar
		}
		if *avatarID == "" {
			fmt.Println("fatal: no avatar_id (pass -avatar-id or run catalog first)")
			finish(1)
			return
		}
		payload := map[string]any{
			"avatar_id":            *avatarID,
			"origin":               *origin,
			"input_modes":          []string{"pcm_stream", "tts_stream"},
			"output_mode":          "original",
			"max_duration_seconds": *maxDur,
		}
		if *templateCode != "" {
			payload["template_code"] = *templateCode
		}
		raw, _ := json.Marshal(payload)
		body, err := apiPost(client, base, apiKey, "/api/v1/runtime/sessions", string(raw))
		if err != nil {
			mark("create_session", false, "", err)
			finish(1)
			return
		}
		var created struct {
			SessionID   string `json:"session_id"`
			ClientToken string `json:"client_token"`
			ExpiresAt   string `json:"expires_at"`
		}
		if err := json.Unmarshal([]byte(body), &created); err != nil || created.SessionID == "" {
			mark("create_session", false, fmt.Sprintf("unexpected body: %.200s", body), nil)
			finish(1)
			return
		}
		mark("create_session", true, fmt.Sprintf("session=%s lease_until=%s", created.SessionID, created.ExpiresAt), nil)
		smokeResult.SessionID = created.SessionID
		smokeResult.ClientToken = created.ClientToken

		// Release the lease immediately: early end is refunded per second.
		endRaw, _ := json.Marshal(map[string]string{"session_id": created.SessionID})
		if _, err := apiPost(client, base, apiKey, "/api/v1/runtime/sessions/end", string(endRaw)); err != nil {
			mark("end_session", false, "", err)
			finish(1)
			return
		}
		mark("end_session", true, fmt.Sprintf("session=%s released", created.SessionID), nil)
	}

	fmt.Printf("balance_after: see portal billing; session_id=%s\n", smokeResult.SessionID)
	finish(0)
}

func finish(code int) {
	smokeResult.OK = code == 0
	writeResult()
	os.Exit(code)
}

func writeResult() {
	smokeResult.Error = ""
	data, _ := json.MarshalIndent(smokeResult, "", "  ")
	dir := "/tmp/kasamila_smoke"
	_ = os.MkdirAll(dir, 0o755)
	_ = os.WriteFile(dir+"/smoke_"+smokeResult.Mode+".json", data, 0o644)
	fmt.Println("result written to /tmp/kasamila_smoke/smoke_" + smokeResult.Mode + ".json")
}

func errNil(err error) string {
	if err == nil {
		return ""
	}
	return err.Error()
}

func apiGet(client *http.Client, base, apiKey, pathAndQuery string) (string, error) {
	req, err := http.NewRequest(http.MethodGet, base+pathAndQuery, nil)
	if err != nil {
		return "", err
	}
	req.Header.Set("Authorization", "Bearer "+apiKey)
	resp, err := client.Do(req)
	if err != nil {
		return "", err
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(resp.Body)
	if err != nil {
		return "", err
	}
	if resp.StatusCode != http.StatusOK {
		return "", fmt.Errorf("HTTP %d: %.300s", resp.StatusCode, string(body))
	}
	return string(body), nil
}

func apiPost(client *http.Client, base, apiKey, path string, jsonBody string) (string, error) {
	req, err := http.NewRequest(http.MethodPost, base+path, strings.NewReader(jsonBody))
	if err != nil {
		return "", err
	}
	req.Header.Set("Authorization", "Bearer "+apiKey)
	req.Header.Set("Content-Type", "application/json")
	resp, err := client.Do(req)
	if err != nil {
		return "", err
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(resp.Body)
	if err != nil {
		return "", err
	}
	if resp.StatusCode != http.StatusOK && resp.StatusCode != http.StatusCreated {
		return "", fmt.Errorf("HTTP %d: %.300s", resp.StatusCode, string(body))
	}
	return string(body), nil
}

var _ = bytes.MinRead
var _ = time.Second
var _ = errNil
