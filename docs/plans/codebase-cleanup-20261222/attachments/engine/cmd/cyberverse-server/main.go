package main

import (
	"flag"
	"fmt"
	"log"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"syscall"

	"github.com/cyberverse/server/internal/api"
	"github.com/cyberverse/server/internal/character"
	"github.com/cyberverse/server/internal/config"
	"github.com/cyberverse/server/internal/inference"
	"github.com/cyberverse/server/internal/livekit"
	"github.com/cyberverse/server/internal/orchestrator"
	"github.com/cyberverse/server/internal/ws"
)

func fileExists(path string) bool {
	_, err := os.Stat(path)
	return err == nil
}

func isDefaultStartupConfigPath(path string) bool {
	switch filepath.ToSlash(filepath.Clean(path)) {
	case "config/cyberverse.yaml", "../config/cyberverse.yaml", "../../config/cyberverse.yaml":
		return true
	default:
		return false
	}
}

func resolveStartupConfigPath(path string, allowFallback bool) string {
	if fileExists(path) {
		return path
	}
	if !allowFallback && !isDefaultStartupConfigPath(path) {
		return path
	}
	candidates := []string{
		"config/cyberverse.yaml",
		"../config/cyberverse.yaml",
		"../../config/cyberverse.yaml",
		"cyberverse_config.yaml",
		"../cyberverse_config.yaml",
		"../../cyberverse_config.yaml",
	}
	for _, candidate := range candidates {
		if fileExists(candidate) {
			return candidate
		}
	}
	return path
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
	}
}

func writableEnvPath(configPath string) string {
	dir := filepath.Dir(configPath)
	if filepath.Base(dir) == "config" {
		return filepath.Join(dir, "env")
	}
	return filepath.Join(dir, ".env")
}

func main() {
	configPathFlag := flag.String("config", "config/cyberverse.yaml", "path to config file")
	flag.Parse()
	explicitConfig := false
	flag.Visit(func(f *flag.Flag) {
		if f.Name == "config" {
			explicitConfig = true
		}
	})
	configPath := resolveStartupConfigPath(*configPathFlag, !explicitConfig)

	// Load .env before config so ${VAR} placeholders in YAML expand correctly.
	for _, candidate := range envPaths(configPath) {
		if _, err := os.Stat(candidate); err == nil {
			if err := config.LoadDotenv(candidate); err != nil {
				log.Printf("Warning: failed to load env file %s: %v", candidate, err)
			}
		}
	}
	envPath := writableEnvPath(configPath)

	if _, err := os.Stat(configPath); os.IsNotExist(err) {
		log.Fatalf("Config file %s not found. Copy infra/config to config, or keep using legacy cyberverse_config.yaml.", configPath)
	}

	cfg, err := config.Load(configPath)
	if err != nil {
		log.Fatalf("Failed to load config: %v", err)
	}

	// Create session manager
	sessionMgr := orchestrator.NewSessionManager(cfg.Session.MaxConcurrent)

	// Create WebSocket hub
	wsHub := ws.NewHub()

	// Create inference gRPC client
	inferenceClient, err := inference.NewClient(cfg.Inference.Addr)
	if err != nil {
		log.Printf("Warning: failed to connect to inference server at %s: %v", cfg.Inference.Addr, err)
		log.Printf("Server will start but inference features will be unavailable")
	}

	// Create LiveKit room manager
	roomMgr := livekit.NewRoomManager(cfg.LiveKit.URL, cfg.LiveKit.APIKey, cfg.LiveKit.APISecret)

	// Create character store (directory-based, one dir per character).
	// Inject the resolved pipeline defaults so cards omitting components
	// follow the deploy yaml (tts.default=minimax) instead of the compiled-in
	// qwen-era hardcode, and legacy qwen-hardcoded cards are migrated on load.
	dataDir := filepath.Join(configRoot(configPath), "data")
	os.MkdirAll(dataDir, 0755)
	charStore, err := character.NewStore(filepath.Join(dataDir, "characters"), character.Components{
		LLM: cfg.Pipeline.DefaultLLM,
		ASR: cfg.Pipeline.DefaultASR,
		TTS: cfg.Pipeline.DefaultTTS,
	})
	if err != nil {
		log.Fatalf("Failed to init character store: %v", err)
	}

	// Create orchestrator: the engine owns session lifecycle and WebSocket
	// relays only; the voice-agent owns every conversation turn.
	orch := orchestrator.New(inferenceClient, wsHub, sessionMgr, cfg.Pipeline)

	// Register session end callback to release engine-side resources
	sessionMgr.OnSessionEnd = func(s *orchestrator.Session) {
		if err := orch.TeardownEndedSession(s); err != nil {
			log.Printf("Failed to cleanup resources for ended session %s: %v", s.ID, err)
		}
	}

	// Create router with all dependencies
	router := api.NewRouter(sessionMgr, orch, wsHub, roomMgr, cfg, charStore, envPath, configPath)

	addr := fmt.Sprintf("%s:%d", cfg.Server.Host, cfg.Server.HTTPPort)
	srv := &http.Server{
		Addr:    addr,
		Handler: router.Handler(),
	}

	// Graceful shutdown
	go func() {
		sigCh := make(chan os.Signal, 1)
		signal.Notify(sigCh, syscall.SIGINT, syscall.SIGTERM)
		<-sigCh
		log.Println("Shutting down server...")

		// Close inference client
		if inferenceClient != nil {
			inferenceClient.Close()
		}

		// Stop session manager cleanup
		sessionMgr.Stop()

		srv.Close()
	}()

	log.Printf("CyberVerse Server starting on %s", addr)
	log.Printf("Inference server: %s", cfg.Inference.Addr)
	log.Printf("LiveKit URL: %s", cfg.LiveKit.URL)
	if err := srv.ListenAndServe(); err != http.ErrServerClosed {
		log.Fatalf("Server error: %v", err)
	}
}
