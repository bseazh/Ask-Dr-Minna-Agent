"""Ledger contract: voice-agent billing hooks ↔ minna-core internal routes.
The voice-agent owns the ledger lifecycle; these literals are the money path."""
from __future__ import annotations

import re

from conftest import read

# voice-agent ledger_client._post(event) → /api/v1/internal/sessions/{id}/{event}
LEDGER_EVENTS = {"first-utterance", "pause", "resume", "tick", "finish"}


def test_ledger_events_have_matching_internal_routes(repo_root):
    agent_client = read(repo_root, "cv-engine/voice-agent/ledger_client.py")
    core_router = read(repo_root, "minna-core/minna/domains/sessions_ledger/router.py")

    # The client posts to /api/v1/internal/sessions/{id}/{event} ...
    path_template = "/api/v1/internal/sessions/{self.session_id}/{event}"
    assert path_template in agent_client, "ledger_client changed its URL template"

    # ... and every event literal it posts must exist as a route literal.
    posted = set(re.findall(r'_post\(\s*\n?\s*"([a-z-]+)"', agent_client))
    missing = posted - LEDGER_EVENTS
    assert not missing, f"ledger_client posts events this contract does not know: {sorted(missing)}"

    for event in LEDGER_EVENTS:
        assert f"/{event}" in core_router, f"minna-core lost the internal /{event} ledger route"


def test_internal_token_header_matches_on_both_sides(repo_root):
    client = read(repo_root, "cv-engine/voice-agent/ledger_client.py")
    core = read(repo_root, "minna-core/minna/domains/sessions_ledger/router.py")
    assert '"X-Internal-Token"' in client, "voice-agent ledger client changed its auth header"
    assert 'X-Internal-Token' in core, "minna-core internal ledger auth header changed"


def test_engine_agent_ws_entry_requires_the_internal_token_gate(repo_root):
    """The /ws/agent entry is service-only: the internal token gate (optional in
    dev, enforced when MINNA_INTERNAL_TOKEN is set) must stay in the handler."""
    handlers = read(repo_root, "cv-engine/server/internal/api/handlers.go")
    assert "MINNA_INTERNAL_TOKEN" in handlers, "engine agent WS entry lost its internal-token gate"
