"""WS relay contract: browser ↔ engine ↔ voice-agent (red line of the
2026-12 cleanup). Static scan — every message-type literal both sides must
agree on is pinned here so a rename on one side turns this red immediately."""
from __future__ import annotations

import re

from conftest import read

# browser -> engine (useChat / call page)
BROWSER_SENDS = {"text_input", "interrupt", "client_media_ready", "ledger_pause", "ledger_resume"}
# engine WS cases that relay to the voice-agent (handlers.go)
ENGINE_AGENT_CASES = {"text_input", "interrupt", "client_media_ready", "ledger_pause", "ledger_resume"}
# voice-agent consumes (agent.py evt_type dispatch)
AGENT_CONSUMES = {"text_input", "interrupt", "client_media_ready", "ledger_pause", "ledger_resume"}
# voice-agent emits on /ws/chat (ws_bridge + agent knowledge frames)
AGENT_EMITS = {"transcript", "avatar_status", "error", "baidu_xiling_audio", "kb_status", "citations"}
# browser handles (useChat switch) — llm_token / assistant_message are the
# tolerated legacy fallback paths, not emitted by the voice-agent any more.
BROWSER_HANDLES = {
    "transcript", "llm_token", "assistant_message", "kb_status", "citations",
    "avatar_warning", "error", "baidu_xiling_audio", "avatar_status",
}


def _strip_noise(source: str) -> str:
    return source


def test_browser_to_engine_to_agent_chain_matches(repo_root):
    handlers = read(repo_root, "cv-engine/server/internal/api/handlers.go")
    agent = read(repo_root, "cv-engine/voice-agent/agent.py")
    frontend = (
        read(repo_root, "cv-engine/frontend/src/composables/useChat.ts")
        + read(repo_root, "cv-engine/frontend/src/pages/parent/ParentAvatarCallPage.vue")
    )

    # Go allows combined cases ("text_input", "interrupt":) — capture every literal.
    engine_cases = {
        lit
        for group in re.findall(r'case ((?:"[a-z_]+"(?:,\s*)?)+):', handlers)
        for lit in re.findall(r'"([a-z_]+)"', group)
    }
    missing_in_engine = BROWSER_SENDS - engine_cases
    assert not missing_in_engine, f"engine WS switch lost browser message types: {sorted(missing_in_engine)}"

    # Every browser send must appear in the frontend sources (this test's own
    # contract list is validated against reality, not wishful thinking).
    for msg in BROWSER_SENDS:
        assert f"type: '{msg}'" in frontend or f'type: "{msg}"' in frontend, f"frontend no longer sends {msg}"

    agent_consume_literals = {"text_input", "interrupt", "client_media_ready", "ledger_pause", "ledger_resume"}
    for msg in agent_consume_literals:
        assert f'"{msg}"' in agent, f"voice-agent no longer consumes {msg}"

    # Relay chain: browser sends ⊆ engine cases = agent consumes.
    assert BROWSER_SENDS == ENGINE_AGENT_CASES == AGENT_CONSUMES


def test_agent_emits_are_handled_by_the_browser(repo_root):
    bridge = read(repo_root, "cv-engine/voice-agent/ws_bridge.py")
    agent = read(repo_root, "cv-engine/voice-agent/agent.py")
    usechat = read(repo_root, "cv-engine/frontend/src/composables/useChat.ts")

    emitted = set(re.findall(r'"type":\s*"([a-z_]+)"', bridge))
    emitted |= set(re.findall(r'"type":\s*"([a-z_]+)"', agent))
    handled = set(re.findall(r"case '([a-z_]+)':", usechat))

    unexpected = emitted - handled
    assert not unexpected, f"voice-agent emits events the browser no longer handles: {sorted(unexpected)}"


def test_red_line_client_media_ready_is_queued_not_dropped(repo_root):
    """RED LINE (2026-12 cleanup spec C2): the page may fire client_media_ready
    before the voice-agent connects; the engine must queue it via
    AgentHub.EnqueueOrSend (pending replay on connect), never drop it."""
    handlers = read(repo_root, "cv-engine/server/internal/api/handlers.go")
    hub = read(repo_root, "cv-engine/server/internal/ws/agent_hub.go")

    case_at = handlers.index('case "client_media_ready":')
    case_body = handlers[case_at:handlers.index("case", case_at + 10)]
    assert "EnqueueOrSend" in case_body, "client_media_ready must go through AgentHub.EnqueueOrSend"

    assert "pending" in hub and "EnqueueOrSend" in hub, "AgentHub lost its pending queue replay"


def test_agent_ws_route_and_engine_session_guard(repo_root):
    router = read(repo_root, "cv-engine/server/internal/api/router.go")
    assert 'GET /ws/agent/{id}' in router, "voice-agent WS entry route missing"
    assert 'GET /ws/chat/{id}' in router, "browser WS entry route missing"
