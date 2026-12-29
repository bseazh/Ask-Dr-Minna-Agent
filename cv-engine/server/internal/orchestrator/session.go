package orchestrator

import (
	"sync"
	"time"
)

type SessionState int

const (
	StateInit SessionState = iota
	StateConnected
	StateListening
	StateProcessing
	StateSpeaking
	StateClosed
)

func (s SessionState) String() string {
	switch s {
	case StateInit:
		return "init"
	case StateConnected:
		return "connected"
	case StateListening:
		return "listening"
	case StateProcessing:
		return "processing"
	case StateSpeaking:
		return "speaking"
	case StateClosed:
		return "closed"
	default:
		return "unknown"
	}
}

type PipelineMode int

const (
	// ModeOmni is retired: the omni realtime pipeline was removed in the
	// 2026-12 cleanup and the API rejects every non-standard mode.
	ModeOmni PipelineMode = iota
	ModeStandard
	// ModeVoiceLLM is kept as a compatibility alias for older callers.
	ModeVoiceLLM = ModeOmni
)

type Session struct {
	ID          string `json:"id"`
	CharacterID string `json:"character_id"`
	// Language pins TTS synthesis language ("yue"/"en"); "" lets the TTS plugin auto-detect per sentence.
	Language string `json:"language,omitempty"`
	// StreamingMode pins the media transport; every session is "livekit"
	// (the retired direct/WebRTC transport is rejected at session creation).
	StreamingMode string `json:"streaming_mode,omitempty"`
	// TTSVoice pins the MiniMax clone voice for the whole session
	// (minna_cn_clone03 for zh-CN/en, minna_yue_clone01 for yue); "" lets the
	// character/config default win.
	TTSVoice string `json:"tts_voice,omitempty"`
	// SpeakingStyle pins the TTS emotion override ("happy:70"/"none"); "" uses the character default.
	SpeakingStyle string `json:"speaking_style,omitempty"`
	// SpeechRate pins the TTS speaking rate override (MiniMax 0.5-2.0); 0 uses the character default.
	SpeechRate float64 `json:"speech_rate,omitempty"`
	// AvatarProvider records which avatar renderer serves this session ("anam_sfu" or "baidu_xiling").
	AvatarProvider string `json:"avatar_provider,omitempty"`
	state          SessionState
	Mode       PipelineMode `json:"mode"`

	CreatedAt    time.Time `json:"created_at"`
	LastActiveAt time.Time `json:"last_active_at"`
	mu           sync.RWMutex
}

func NewSession(id string, mode PipelineMode, characterID string) *Session {
	now := time.Now()
	return &Session{
		ID:           id,
		CharacterID:  characterID,
		state:        StateInit,
		Mode:         mode,
		CreatedAt:    now,
		LastActiveAt: now,
	}
}

func (s *Session) SetState(state SessionState) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.state = state
	s.LastActiveAt = time.Now()
}

func (s *Session) Touch() {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.LastActiveAt = time.Now()
}

func (s *Session) GetState() SessionState {
	s.mu.RLock()
	defer s.mu.RUnlock()
	return s.state
}

// SessionManager manages active sessions.
type SessionManager struct {
	sessions    map[string]*Session
	mu          sync.RWMutex
	maxConc     int
	idleTimeout time.Duration
	stopCleanup chan struct{}
	// OnSessionEnd fires before a session is removed (idle close or explicit
	// delete); main.go installs TeardownEndedSession here. Keep it non-blocking.
	OnSessionEnd func(session *Session)
}

func NewSessionManager(maxConcurrent int) *SessionManager {
	return NewSessionManagerWithTimeout(maxConcurrent, 5*time.Minute)
}

func NewSessionManagerWithTimeout(maxConcurrent int, idleTimeout time.Duration) *SessionManager {
	m := &SessionManager{
		sessions:    make(map[string]*Session),
		maxConc:     maxConcurrent,
		idleTimeout: idleTimeout,
		stopCleanup: make(chan struct{}),
	}
	go m.cleanupLoop()
	return m
}

func (m *SessionManager) cleanupLoop() {
	ticker := time.NewTicker(30 * time.Second)
	defer ticker.Stop()
	for {
		select {
		case <-ticker.C:
			m.evictIdle()
		case <-m.stopCleanup:
			return
		}
	}
}

func (m *SessionManager) evictIdle() {
	var ended []*Session
	m.mu.Lock()
	now := time.Now()
	for id, s := range m.sessions {
		s.mu.RLock()
		idle := now.Sub(s.LastActiveAt) > m.idleTimeout
		s.mu.RUnlock()
		if idle {
			ended = append(ended, m.endSessionLocked(id))
		}
	}
	m.mu.Unlock()
	m.notifySessionEnd(ended...)
}

func (m *SessionManager) Stop() {
	close(m.stopCleanup)
}

func (m *SessionManager) Create(id string, mode PipelineMode, characterID string) (*Session, error) {
	m.mu.Lock()
	if len(m.sessions) >= m.maxConc {
		m.mu.Unlock()
		return nil, ErrMaxSessions
	}
	if _, exists := m.sessions[id]; exists {
		m.mu.Unlock()
		return nil, ErrSessionExists
	}

	session := NewSession(id, mode, characterID)
	m.sessions[id] = session
	m.mu.Unlock()

	// Fire outside the manager lock (Wave 3 hook ① admission callback).
	return session, nil
}

func (m *SessionManager) Get(id string) (*Session, error) {
	m.mu.RLock()
	defer m.mu.RUnlock()

	session, exists := m.sessions[id]
	if !exists {
		return nil, ErrSessionNotFound
	}
	return session, nil
}

func (m *SessionManager) Touch(id string) error {
	session, err := m.Get(id)
	if err != nil {
		return err
	}
	session.Touch()
	return nil
}

func (m *SessionManager) Delete(id string) {
	var ended *Session
	m.mu.Lock()
	ended = m.endSessionLocked(id)
	m.mu.Unlock()
	m.notifySessionEnd(ended)
}

func (m *SessionManager) endSessionLocked(id string) *Session {
	s, ok := m.sessions[id]
	if !ok {
		return nil
	}
	s.mu.Lock()
	s.state = StateClosed
	s.mu.Unlock()
	delete(m.sessions, id)
	return s
}

func (m *SessionManager) notifySessionEnd(sessions ...*Session) {
	if m.OnSessionEnd == nil {
		return
	}
	for _, s := range sessions {
		if s != nil {
			m.OnSessionEnd(s)
		}
	}
}

func (m *SessionManager) List() []*Session {
	m.mu.RLock()
	defer m.mu.RUnlock()
	result := make([]*Session, 0, len(m.sessions))
	for _, s := range m.sessions {
		result = append(result, s)
	}
	return result
}

func (m *SessionManager) Count() int {
	m.mu.RLock()
	defer m.mu.RUnlock()
	return len(m.sessions)
}
