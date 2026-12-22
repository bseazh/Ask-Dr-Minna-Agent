package api

import (
	"net/http"
	"net/url"

	"github.com/cyberverse/server/internal/character"
	"github.com/cyberverse/server/internal/config"
	"github.com/cyberverse/server/internal/livekit"
	"github.com/cyberverse/server/internal/orchestrator"
	"github.com/cyberverse/server/internal/ws"
)

type Router struct {
	sessionMgr *orchestrator.SessionManager
	orch       *orchestrator.Orchestrator
	wsHub      *ws.Hub
	agentHub   *ws.AgentHub
	roomMgr    *livekit.RoomManager
	cfg        *config.Config
	charStore  *character.Store
	envPath    string
	configPath string
	mux        *http.ServeMux
}

func NewRouter(
	sessionMgr *orchestrator.SessionManager,
	orch *orchestrator.Orchestrator,
	wsHub *ws.Hub,
	roomMgr *livekit.RoomManager,
	cfg *config.Config,
	charStore *character.Store,
	envPath string,
	configPath string,
) *Router {
	r := &Router{
		sessionMgr: sessionMgr,
		orch:       orch,
		wsHub:      wsHub,
		agentHub:   ws.NewAgentHub(),
		roomMgr:    roomMgr,
		cfg:        cfg,
		charStore:  charStore,
		envPath:    envPath,
		configPath: configPath,
		mux:        http.NewServeMux(),
	}
	// WebSocket upgrades share the CORS origin allowlist enforced by
	// corsMiddleware so both HTTP and WS reject cross-origin clients.
	// Non-browser clients without an Origin header are always allowed.
	ws.SetCheckOrigin(func(req *http.Request) bool {
		origin := req.Header.Get("Origin")
		if origin == "" {
			return true
		}
		return r.originAllowed(origin)
	})
	r.registerRoutes()
	return r
}

func (r *Router) registerRoutes() {
	r.mux.HandleFunc("GET /api/v1/health", r.handleHealth)
	r.mux.HandleFunc("GET /api/v1/baidu-xiling/figures/{figure_id}", r.handleGetBaiduXilingFigure)
	r.mux.HandleFunc("POST /api/v1/sessions", r.handleCreateSession)
	r.mux.HandleFunc("DELETE /api/v1/sessions/{id}", r.handleDeleteSession)
	r.mux.HandleFunc("POST /api/v1/sessions/{id}/message", r.handleSendMessage)
	r.mux.HandleFunc("GET /api/v1/sessions", r.handleListSessions)
	r.mux.HandleFunc("GET /ws/chat/{id}", r.handleWebSocket)
	r.mux.HandleFunc("GET /ws/agent/{id}", r.handleAgentWebSocket)

	// Character CRUD
	r.mux.HandleFunc("GET /api/v1/characters", r.handleListCharacters)
	r.mux.HandleFunc("POST /api/v1/characters", r.handleCreateCharacter)
	r.mux.HandleFunc("GET /api/v1/characters/{id}", r.handleGetCharacter)
	r.mux.HandleFunc("PUT /api/v1/characters/{id}", r.handleUpdateCharacter)
	r.mux.HandleFunc("PUT /api/v1/characters/{id}/offline-video-tts", r.handleUpdateCharacterOfflineVideoTTS)
	r.mux.HandleFunc("DELETE /api/v1/characters/{id}", r.handleDeleteCharacter)
	r.mux.HandleFunc("POST /api/v1/characters/{id}/avatar", r.handleUploadAvatar)
	r.mux.HandleFunc("GET /api/v1/characters/{id}/images", r.handleListImages)
	r.mux.HandleFunc("GET /api/v1/characters/{id}/images/{filename}", r.handleGetCharacterImage)
	r.mux.HandleFunc("GET /api/v1/characters/{id}/offline-videos", r.handleListOfflineVideos)
	r.mux.HandleFunc("POST /api/v1/characters/{id}/offline-videos", r.handleCreateOfflineVideo)
	r.mux.HandleFunc("GET /api/v1/characters/{id}/offline-videos/{job_id}", r.handleGetOfflineVideo)
	r.mux.HandleFunc("PATCH /api/v1/characters/{id}/offline-videos/{job_id}", r.handleUpdateOfflineVideo)
	r.mux.HandleFunc("GET /api/v1/characters/{id}/offline-videos/{job_id}/video", r.handleGetOfflineVideoFile)
	r.mux.HandleFunc("DELETE /api/v1/characters/{id}/offline-videos/{job_id}", r.handleDeleteOfflineVideo)
	r.mux.HandleFunc("DELETE /api/v1/characters/{id}/images/{filename}", r.handleDeleteImage)
	r.mux.HandleFunc("PUT /api/v1/characters/{id}/images/{filename}/activate", r.handleActivateImage)
	r.mux.HandleFunc("GET /api/v1/avatars/{filename}", r.handleGetAvatar)
}

func (r *Router) Handler() http.Handler {
	return r.corsMiddleware(r.mux)
}

// corsMiddleware enforces an origin allowlist on cross-origin requests.
// Requests without an Origin header (curl, tests, same-origin) are unaffected.
func (r *Router) corsMiddleware(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		origin := req.Header.Get("Origin")
		if origin == "" {
			// Non-browser client or same-origin request; keep the wildcard
			// behavior so plain HTTP clients are not affected.
			w.Header().Set("Access-Control-Allow-Origin", "*")
			w.Header().Set("Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, DELETE, OPTIONS")
			w.Header().Set("Access-Control-Allow-Headers", "Content-Type, Authorization")
		} else if r.originAllowed(origin) {
			// Echo the exact origin instead of "*" so credentials could be
			// used later and only allowlisted origins receive the header.
			w.Header().Set("Access-Control-Allow-Origin", origin)
			w.Header().Set("Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, DELETE, OPTIONS")
			w.Header().Set("Access-Control-Allow-Headers", "Content-Type, Authorization")
		}

		if req.Method == http.MethodOptions {
			// Preflight: reject explicitly when the origin is not allowed.
			if origin != "" && !r.originAllowed(origin) {
				writeJSON(w, http.StatusForbidden, ErrorResponse{Error: "origin not allowed"})
				return
			}
			w.WriteHeader(http.StatusOK)
			return
		}

		next.ServeHTTP(w, req)
	})
}

// originAllowed reports whether an Origin header value is trusted. Local
// development origins are always allowed; anything else must be listed in
// server.cors_origins (an explicit "*" entry keeps the legacy wildcard
// behavior for deployments that opt into it).
func (r *Router) originAllowed(origin string) bool {
	if isLocalhostOrigin(origin) {
		return true
	}
	for _, o := range r.cfg.Server.CORSOrigins {
		if o == "*" || o == origin {
			return true
		}
	}
	return false
}

// isLocalhostOrigin reports whether origin is a local development origin
// (Vite dev server, local preview, etc.) on any port.
func isLocalhostOrigin(origin string) bool {
	u, err := url.Parse(origin)
	if err != nil || u.Hostname() == "" {
		return false
	}
	switch u.Hostname() {
	case "localhost", "127.0.0.1", "::1":
		return true
	}
	return false
}
