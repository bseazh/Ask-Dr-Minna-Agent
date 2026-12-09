package api

// FR-005 (decision D-18, transition design): server-side parent identity
// verification for the session-creation funnel.
//
// Before this, the engine trusted whatever parent_user_id the browser put in
// the request body, so an anonymous or forged caller could use the paid
// digital human and bill someone else's ledger. Now the engine forwards the
// bearer token to the business API (/api/v1/internal/identity/verify) and
// binds ONLY the identity the verification returns. Fail-closed: business API
// unreachable -> 503, missing/invalid token -> 401.
//
// When the voice unification lands (Phase 6), the engine stops offering a
// public create-session entry at all and this check collapses into the
// business API admit flow.

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"strings"
	"time"

	"github.com/cyberverse/server/internal/orchestrator"
)

const (
	identityVerifyPath    = "/api/v1/internal/identity/verify"
	identityVerifyTimeout = 3 * time.Second
)

// identityVerifyHTTPError carries the HTTP status the handler must answer with.
type identityVerifyHTTPError struct {
	status int
	msg    string
}

func (e *identityVerifyHTTPError) Error() string { return e.msg }

type identityVerifyResponse struct {
	UserID   string `json:"user_id"`
	SchoolID string `json:"school_id"`
	Role     string `json:"role"`
}

// verifyParentIdentity forwards the bearer token to the business API.
// Returns (user_id, school_id) on success; the error carries the HTTP status
// to answer with (401 token problems, 503 business API unavailable).
func (r *Router) verifyParentIdentity(authzHeader string) (string, string, error) {
	token := ""
	if rest, ok := strings.CutPrefix(authzHeader, "Bearer "); ok {
		token = strings.TrimSpace(rest)
	}
	if token == "" {
		return "", "", &identityVerifyHTTPError{status: http.StatusUnauthorized, msg: "missing parent token"}
	}

	ctx, cancel := context.WithTimeout(context.Background(), identityVerifyTimeout)
	defer cancel()
	payload, err := json.Marshal(map[string]string{"token": token})
	if err != nil {
		return "", "", &identityVerifyHTTPError{status: http.StatusInternalServerError, msg: err.Error()}
	}
	url := orchestrator.MinnaCoreBaseURL() + identityVerifyPath
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, url, bytes.NewReader(payload))
	if err != nil {
		return "", "", &identityVerifyHTTPError{status: http.StatusInternalServerError, msg: err.Error()}
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("X-Internal-Token", orchestrator.MinnaCoreInternalToken())

	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		// Fail closed: an unreachable business API must not open the paid funnel.
		return "", "", &identityVerifyHTTPError{
			status: http.StatusServiceUnavailable,
			msg:    fmt.Sprintf("business API unreachable: %v", err),
		}
	}
	defer resp.Body.Close()

	switch {
	case resp.StatusCode == http.StatusOK:
		var verified identityVerifyResponse
		if err := json.NewDecoder(resp.Body).Decode(&verified); err != nil || verified.UserID == "" {
			return "", "", &identityVerifyHTTPError{
				status: http.StatusBadGateway,
				msg:    fmt.Sprintf("identity verification returned no identity (err=%v)", err),
			}
		}
		return verified.UserID, verified.SchoolID, nil
	case resp.StatusCode == http.StatusUnauthorized, resp.StatusCode == http.StatusForbidden:
		return "", "", &identityVerifyHTTPError{status: http.StatusUnauthorized, msg: "parent token rejected by business API"}
	default:
		return "", "", &identityVerifyHTTPError{
			status: http.StatusServiceUnavailable,
			msg:    fmt.Sprintf("identity verification failed with status %d", resp.StatusCode),
		}
	}
}
