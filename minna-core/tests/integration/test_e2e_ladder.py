"""Integrated E2E Assembly Test across all 6 domains following the L1 -> L2 -> L3 Ladder.

Stage L1: Pure text Q&A (knowledge published -> text session -> zero minute deduction).
Stage L2: Web voice chat (audio_only session -> zero face-to-face minute deduction).
Stage L3: Digital human video chat (avatar_video -> first-utterance billing -> 2-min reminder ->
          hangup ledger deduction -> opt-in action plan -> return greeting -> safety alert).
"""
from __future__ import annotations

from minna.worker import report_gen
from tests.conftest import login_and_consent


def test_full_l1_to_l2_to_l3_assembled_journey(client):
    # 0. Admin uploads & independent reviewer publishes official parenting guide (Domain 3).
    _, uploader_h = login_and_consent(client, phone="+8613500000001", role="uploader")
    _, reviewer_h = login_and_consent(client, phone="+8613500000002", role="reviewer")
    _, ops_h = login_and_consent(client, phone="+8613500000003", role="ops")
    up = client.post(
        "/api/v1/admin/knowledge/upload",
        json={
            "title": "Incredible Years Calm Wakeup",
            "asset_type": "pdf",
            "license_source": "Official Pilot Batch 1",
            "ov_resource_uri": "viking://user/default/resources/calm_wakeup.md",
        },
        headers=uploader_h,
    ).json()
    client.post(
        f"/api/v1/admin/knowledge/versions/{up['version_id']}/review",
        json={"decision": "approved"},
        headers=reviewer_h,
    )
    assert "viking://user/default/resources/calm_wakeup.md" in client.get(
        "/api/v1/internal/knowledge/whitelist"
    ).json()["published_uris"]

    # 1. Parent signs in, accepts disclaimer (Domain 1), views home catalog (Domain 2).
    _, parent_h = login_and_consent(client, phone="+8613511112222", school_id="sz_pilot")
    home = client.get("/api/v1/catalog/home", headers=parent_h).json()
    assert home["remaining_seconds"] == 1200

    # 2. L1 Pure Text Stage: admit text session, finish -> 0 seconds deducted from video balance.
    l1 = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=parent_h).json()
    l1_end = client.post(
        f"/api/v1/sessions/{l1['session_id']}/finish",
        json={"billable_seconds": 180},
        headers=parent_h,
    ).json()
    assert l1_end["deducted_seconds"] == 0
    assert l1_end["remaining_seconds"] == 1200

    # 3. L2 Web Voice Stage: admit audio_only session, finish -> 0 seconds deducted from video balance.
    l2 = client.post("/api/v1/sessions/admit", json={"mode": "audio_only"}, headers=parent_h).json()
    l2_end = client.post(
        f"/api/v1/sessions/{l2['session_id']}/finish",
        json={"billable_seconds": 240},
        headers=parent_h,
    ).json()
    assert l2_end["deducted_seconds"] == 0
    assert l2_end["remaining_seconds"] == 1200

    # 4. L3 Digital Human Stage: admit avatar_video -> first utterance -> 2-min reminder -> hangup deduct.
    l3 = client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=parent_h).json()
    sid = l3["session_id"]
    assert client.post(f"/api/v1/sessions/{sid}/first-utterance", headers=parent_h).json()["timer_running"] is True
    tick = client.post(f"/api/v1/sessions/{sid}/tick?elapsed_seconds=1100", headers=parent_h).json()
    assert tick["two_minute_reminder"] is not None
    l3_end = client.post(
        f"/api/v1/sessions/{sid}/finish",
        json={"billable_seconds": 1200},
        headers=parent_h,
    ).json()
    assert l3_end["deducted_seconds"] == 1200
    assert l3_end["remaining_seconds"] == 0

    # 5. Zero video balance -> next avatar request gracefully offers free audio chat.
    zero = client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=parent_h).json()
    assert zero["status"] == "degraded_audio"

    # 6. Opt-in action plan + session report + return greeting (Domain 5).
    client.post(
        "/api/v1/plans",
        json={"session_id": sid, "title": "猜动物叫声游戏", "detail": "明早起床玩5分钟", "opt_in_confirmed": True},
        headers=parent_h,
    )
    # Spec 06 red line: report generation must never block the hangup response —
    # the trigger only queues; the worker tick then finalizes it asynchronously.
    queued = client.post(f"/api/v1/sessions/{sid}/report", headers=parent_h).json()
    assert queued["queued"] is True and queued["report_status"] == "pending"
    assert report_gen.process_pending_report_once("ladder-test") is not None
    ready = client.get(f"/api/v1/sessions/{sid}/report", headers=parent_h).json()
    assert ready["status"] == "ready" and ready["style_check_passed"] is True
    assert "猜动物叫声游戏" in client.get("/api/v1/plans/return-greeting", headers=parent_h).json()["greeting_zh"]

    # 7. Safety alert closed loop & school aggregate summary (Domain 6).
    emg = client.post("/api/v1/emergency/trigger", json={"session_id": sid}, headers=parent_h).json()
    assert emg["show_notified_badge"] is False
    assert len(client.get("/api/v1/admin/alerts", headers=ops_h).json()["alerts"]) == 1
    summary = client.get("/api/v1/admin/schools/summary", headers=ops_h).json()["schools"]
    assert summary["sz_pilot"]["billable_seconds"] == 1200
