"""Unit tests: language routing, metadata extraction, WS bridge event formats."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from minimax_tts import normalize_language, route_voice_id
from ws_bridge import (
    ServerWSBridge,
    format_avatar_status_event,
    format_transcript_event,
    map_agent_state_to_avatar_status,
)
from agent import extract_session_meta, needs_participant_metadata


class TestLanguageRouting:
    def test_yue_routes_to_cantonese_clone(self):
        assert route_voice_id("yue") == "minna_yue_clone01"

    def test_zh_cn_routes_to_mandarin_clone(self):
        assert route_voice_id("zh-CN") == "minna_cn_clone03"
        assert route_voice_id("zh-cn") == "minna_cn_clone03"
        assert route_voice_id(None) == "minna_cn_clone03"

    def test_en_routes_to_mandarin_clone(self):
        assert route_voice_id("en") == "minna_cn_clone03"
        assert route_voice_id("en-US") == "minna_cn_clone03"

    def test_normalize_language(self):
        assert normalize_language("YUE") == "yue"
        assert normalize_language("zh-HK") == "yue"
        assert normalize_language("en") == "en"
        assert normalize_language("zh-CN") == "zh-CN"
        assert normalize_language("") == "zh-CN"
        assert normalize_language(None) == "zh-CN"


class TestSessionMetaExtraction:
    def test_room_metadata_json_with_language(self):
        meta = extract_session_meta(
            "minna-voice-sess-123",
            room_metadata=json.dumps({"session_id": "sess-123", "language": "yue"}),
            participant_metadata=None,
        )
        assert meta["session_id"] == "sess-123"
        assert meta["language"] == "yue"
        assert meta["voice_id"] == "minna_yue_clone01"

    def test_room_name_fallback(self):
        meta = extract_session_meta(
            "minna-voice-sess-456",
            room_metadata=None,
            participant_metadata=json.dumps({"language": "en"}),
        )
        assert meta["session_id"] == "sess-456"
        assert meta["language"] == "en"
        assert meta["voice_id"] == "minna_cn_clone03"

    def test_invalid_json_metadata_falls_back(self):
        meta = extract_session_meta("minna-voice-sess-789", "not-json{", None)
        assert meta["session_id"] == "sess-789"
        assert meta["language"] == "zh-CN"

    def test_participant_metadata_wins_when_room_missing_language(self):
        meta = extract_session_meta(
            "minna-voice-sess-a",
            room_metadata=json.dumps({"session_id": "sess-a"}),
            participant_metadata=json.dumps({"language": "yue"}),
        )
        assert meta["language"] == "yue"
        assert meta["voice_id"] == "minna_yue_clone01"


class TestBridgeEventFormats:
    def test_transcript_event_format(self):
        evt = format_transcript_event("user", "  宝宝哭了  ", False)
        assert evt == {
            "type": "transcript",
            "speaker": "user",
            "text": "宝宝哭了",
            "is_final": False,
        }

    def test_assistant_speaker_kept(self):
        evt = format_transcript_event("assistant", "好的", True)
        assert evt["speaker"] == "assistant"
        assert evt["is_final"] is True

    def test_avatar_status_mapping(self):
        assert map_agent_state_to_avatar_status("thinking") == "processing"
        assert map_agent_state_to_avatar_status("speaking") == "speaking"
        assert map_agent_state_to_avatar_status("idle") == "idle"
        assert map_agent_state_to_avatar_status("listening") == "idle"

    def test_avatar_status_event_whitelist(self):
        assert format_avatar_status_event("bogus")["status"] == "idle"
        assert format_avatar_status_event("speaking")["status"] == "speaking"

    @pytest.mark.asyncio
    async def test_send_transcript_queues_payload(self):
        bridge = ServerWSBridge("sess-x", server_ws_url="ws://127.0.0.1:1")
        bridge.send_transcript("user", "你好", True)
        payload = bridge._send_queue.get_nowait()
        assert payload["type"] == "transcript"
        assert payload["speaker"] == "user"
        assert payload["is_final"] is True
        await bridge.aclose()


class TestConversationIdExtraction:
    """Phase 6 (FR-019): the page's session-center conversation id rides the
    LiveKit token metadata. HINT only — the ledger reporter verifies the
    owner server-side before any lifecycle event."""

    def test_conversation_id_from_room_metadata(self):
        meta = extract_session_meta(
            "minna-voice-engine-1",
            room_metadata=json.dumps(
                {"session_id": "engine-1", "conversation_id": "ses-biz-1", "language": "zh-CN"}
            ),
            participant_metadata=None,
        )
        assert meta["session_id"] == "engine-1"
        assert meta["conversation_id"] == "ses-biz-1"

    def test_conversation_id_from_participant_metadata(self):
        meta = extract_session_meta(
            "minna-voice-engine-2",
            room_metadata=None,
            participant_metadata=json.dumps({"language": "en", "conversation_id": "ses-biz-2"}),
        )
        assert meta["conversation_id"] == "ses-biz-2"

    def test_room_metadata_wins_over_participant_metadata(self):
        meta = extract_session_meta(
            "minna-voice-engine-3",
            room_metadata=json.dumps({"conversation_id": "ses-room"}),
            participant_metadata=json.dumps({"conversation_id": "ses-part"}),
        )
        assert meta["conversation_id"] == "ses-room"

    def test_no_conversation_id_means_empty_hint(self):
        meta = extract_session_meta(
            "minna-voice-engine-4",
            room_metadata=json.dumps({"session_id": "engine-4"}),
            participant_metadata=None,
        )
        assert meta["conversation_id"] == ""


class TestParticipantMetadataWaitCondition:
    """Phase 6 (FR-019): the engine room metadata always carries language but
    NEVER carries conversation_id (the hint rides the parent's token). The
    entry wait must therefore trigger whenever the conversation hint is
    missing — otherwise the parent's token metadata is never read and the
    ledger goes silent for every live room (probe regression 6.3)."""

    def test_room_language_without_conversation_id_waits_for_parent(self):
        # 房间元数据只有 language（引擎现状）→ 必须等家长取 conversation_id
        assert needs_participant_metadata({"session_id": "engine-1", "language": "zh-CN"}) is True

    def test_room_language_and_conversation_id_skip_wait(self):
        # 房间元数据已含 conversation_id（hint 齐全）→ 不必等
        assert (
            needs_participant_metadata(
                {"session_id": "engine-2", "language": "zh-CN", "conversation_id": "ses-biz-2"}
            )
            is False
        )

    def test_room_missing_language_waits_for_parent(self):
        # 旧路径：房间缺 language → 等（沿用 6.1 行为）
        assert needs_participant_metadata({"session_id": "engine-3"}) is True

    def test_empty_room_metadata_waits_for_parent(self):
        assert needs_participant_metadata({}) is True


class TestAnamSfuAvatarProvider:
    def test_avatar_provider_extracted_from_room_or_participant(self):
        from agent import should_start_anam_sfu

        meta_room = extract_session_meta(
            "minna-voice-anam-1",
            room_metadata=json.dumps({"session_id": "anam-1", "avatar_provider": "anam_sfu"}),
        )
        assert meta_room["avatar_provider"] == "anam_sfu"
        assert should_start_anam_sfu(meta_room["avatar_provider"]) is True

        meta_part = extract_session_meta(
            "minna-voice-anam-2",
            room_metadata=json.dumps({"session_id": "anam-2"}),
            participant_metadata=json.dumps({"avatar_provider": "ANAM_SFU"}),
        )
        assert meta_part["avatar_provider"] == "anam_sfu"
        assert should_start_anam_sfu(meta_part["avatar_provider"]) is True

    def test_pure_voice_and_baidu_rooms_do_not_start_anam(self):
        from agent import should_start_anam_sfu

        meta_voice = extract_session_meta(
            "minna-voice-l2",
            room_metadata=json.dumps({"session_id": "l2", "language": "zh-CN"}),
        )
        assert meta_voice["avatar_provider"] == ""
        assert should_start_anam_sfu(meta_voice["avatar_provider"]) is False
        assert should_start_anam_sfu("baidu_xiling") is False
