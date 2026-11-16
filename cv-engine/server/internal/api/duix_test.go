package api

import (
	"encoding/base64"
	"encoding/json"
	"strings"
	"testing"
	"time"

	"github.com/cyberverse/server/internal/character"
)

func TestDuixSignTokenShape(t *testing.T) {
	sign := duixSignToken("app-1", "key-1", time.Hour)
	parts := strings.Split(sign, ".")
	if len(parts) != 3 {
		t.Fatalf("expected 3 JWT segments, got %d", len(parts))
	}
	decode := func(seg string) map[string]any {
		raw, err := base64.RawURLEncoding.DecodeString(seg)
		if err != nil {
			t.Fatalf("decode segment: %v", err)
		}
		var payload map[string]any
		if err := json.Unmarshal(raw, &payload); err != nil {
			t.Fatalf("unmarshal segment: %v", err)
		}
		return payload
	}
	header := decode(parts[0])
	if header["alg"] != "HS256" || header["typ"] != "JWT" {
		t.Fatalf("unexpected header: %#v", header)
	}
	claims := decode(parts[1])
	if claims["appId"] != "app-1" {
		t.Fatalf("expected appId claim app-1, got %#v", claims["appId"])
	}
	iat, _ := claims["iat"].(float64)
	exp, _ := claims["exp"].(float64)
	if exp-iat != time.Hour.Seconds() {
		t.Fatalf("expected 1h validity, got %v", exp-iat)
	}
}

func TestBuildDuixSessionConfigValidation(t *testing.T) {
	t.Setenv("DUIX_APP_ID", "")
	t.Setenv("DUIX_APP_KEY", "")
	if _, err := buildDuixSessionConfig(nil); err == nil {
		t.Fatal("expected error for nil character")
	}
	missingConv := &character.Character{AvatarBackend: character.AvatarBackendDuix, Duix: &character.Duix{}}
	if _, err := buildDuixSessionConfig(missingConv); err == nil {
		t.Fatal("expected error for empty conversation id")
	}
	withConv := &character.Character{AvatarBackend: character.AvatarBackendDuix, Duix: &character.Duix{ConversationID: "conv-1"}}
	if _, err := buildDuixSessionConfig(withConv); err == nil {
		t.Fatal("expected credentials error without env")
	}
	t.Setenv("DUIX_APP_ID", "app-1")
	t.Setenv("DUIX_APP_KEY", "key-1")
	cfg, err := buildDuixSessionConfig(withConv)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if cfg.AppID != "app-1" || cfg.ConversationID != "conv-1" || cfg.Platform != "duix.com" {
		t.Fatalf("unexpected config: %#v", cfg)
	}
	if strings.Count(cfg.Sign, ".") != 2 {
		t.Fatalf("expected JWT sign, got %q", cfg.Sign)
	}
}
