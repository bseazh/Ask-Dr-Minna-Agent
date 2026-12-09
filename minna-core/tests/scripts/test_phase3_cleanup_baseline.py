"""Phase 3 cleanup baseline: behaviour that must survive dead-code removal."""
from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
ROUTER = REPO_ROOT / "cv-engine" / "frontend" / "src" / "router" / "index.ts"
ENGINE_ROUTER = REPO_ROOT / "cv-engine" / "server" / "internal" / "api" / "router.go"
API_APP = REPO_ROOT / "minna-core" / "minna" / "api" / "app.py"
VOICE_YAML = REPO_ROOT / "deploy" / "tencent-voice.yaml"


def test_parent_frontend_routes_remain_reachable_after_cleanup():
    source = ROUTER.read_text(encoding="utf-8")

    for path in (
        "/parent",
        "/parent/chat",
        "/parent/voice",
        "/parent/call-prep",
        "/parent/queue",
        "/parent/avatar-call/:id",
        "/admin/login",
    ):
        assert f"path: '{path}'" in source


def test_engine_session_routes_remain_registered_after_cleanup():
    source = ENGINE_ROUTER.read_text(encoding="utf-8")

    for route in (
        "POST /api/v1/sessions",
        "DELETE /api/v1/sessions/{id}",
        "POST /api/v1/sessions/{id}/message",
        "GET /api/v1/sessions/{id}/tasks",
        "GET /api/v1/sessions",
    ):
        assert f'HandleFunc("{route}"' in source


def test_business_api_keeps_product_domain_routers():
    source = API_APP.read_text(encoding="utf-8")

    for router in (
        "auth_consent_router",
        "knowledge_router",
        "sessions_ledger_router",
        "plans_reports_router",
        "safety_admin_router",
    ):
        assert f"app.include_router({router})" in source


def test_deployed_voice_defaults_are_not_changed_by_config_cleanup():
    """Phase 6 (6.5) port: the deployed voice defaults moved off the engine.

    The guard's intent is unchanged — config cleanup must not silently drift
    the deployed voice behaviour — but its subject moved: the MiniMax bidi
    TTS (clone voices, speech-rate 1.0 baseline) now lives in the voice-agent,
    and deploy/tencent-voice.yaml must keep only the surviving providers and
    the retirement notes."""
    deploy = VOICE_YAML.read_text(encoding="utf-8")
    assert "inference.plugins.tts.minimax_tts_plugin" not in deploy
    assert "inference.plugins.asr.qwen_asr_plugin" not in deploy
    assert "default: whisper" in deploy  # legacy direct-pipeline ASR fallback
    assert "default: qwen" in deploy  # TTS default

    voice_agent = (
        REPO_ROOT / "cv-engine" / "voice-agent" / "minimax_tts.py"
    ).read_text(encoding="utf-8")
    assert 'VOICE_CN = "minna_cn_clone03"' in voice_agent
    assert 'VOICE_YUE = "minna_yue_clone01"' in voice_agent
    assert "t2a_v2_bidi" in voice_agent  # bidi transport unchanged
    assert 'os.getenv("MINIMAX_TTS_SPEED", "1.0")' in voice_agent  # 语速基线 1.0
