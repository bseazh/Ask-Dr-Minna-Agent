"""Domain 6: Safety Alerts, Manual Billing Verification & School Summary (M10/M12/M13/M14).

Transport only: every handler validates input shape, delegates to
``minna.domains.safety_admin.service`` (dual-mode memory/postgres) and maps
``ServiceError`` onto an HTTP status. Redlines enforced at this layer:

- ``show_notified_badge`` is hard-coded ``False`` in the responses; the value is
  never derived from storage so no code path can ever advertise "notified"
  before a human operator claims the alert.
- The internal-report endpoint is machine-to-machine (brain guardrail -> alert)
  and authenticates with ``X-Internal-Token`` against ``MINNA_CORE_INTERNAL_TOKEN``.
"""
from __future__ import annotations

import csv
import hashlib
import hmac
import io
import os
import re
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from minna.db.adapters import get_storage
from minna.domains.safety_admin import service
from minna.domains.safety_admin.persistence import DEFAULT_ALERT_THRESHOLD, ServiceError
from minna.shared.contracts import EMERGENCY_COPY, ActorContext, AlertStatus, UserRole
from minna.shared.csv_safety import escape_csv_cell
from minna.shared.deps import get_store, require_consented_parent, require_roles
from minna.shared.store import StateStore, utc_now_iso

router = APIRouter(tags=["domain:safety_admin"])

INTERNAL_TOKEN_HEADER = "X-Internal-Token"

# RF4 (D-F26-4 + 同类审计新发现): sanity upper bounds for the two ops-facing
# integer knobs. They are worklist/display knobs, not unbounded counters —
# anything above these is a typo or abuse and answers 422 before any write.
# Placed on the router (not contracts.py) because both guard sites live here,
# the constants are safety_admin-domain-only, and the concurrent-track file
# ownership keeps this task inside safety_admin/router.py.
MAX_ALERT_THRESHOLD = 100000
MAX_MEMBER_CAP = 100000


class EmergencyTriggerRequest(BaseModel):
    session_id: str | None = None
    trigger_category: str = "self_harm_or_abuse"


class AlertUpdateRequest(BaseModel):
    status: AlertStatus
    handled_note: str = ""


class InternalAlertReportRequest(BaseModel):
    user_id: str
    session_id: str | None = None
    school_id: str = "sz_pilot"
    reason_code: str


class PaymentProofDirectRequest(BaseModel):
    """JSON registration of an already-uploaded proof file (tests / re-upload)."""

    storage_key: str | None = None
    proof_cos_key: str | None = None  # Wave 0 legacy alias
    requested_seconds: int | None = None
    requested_minutes: int | None = None  # Wave 0 legacy alias
    checksum_sha256: str = ""
    plan_code: str | None = None
    note: str = ""


class VerifyProofRequest(BaseModel):
    approved: bool
    reject_reason: str = ""


class Hotline(BaseModel):
    region: str
    name: str
    number: str
    tel: str


class EmergencyResourcesResponse(BaseModel):
    emergency_copy_zh: str
    staff_notified: bool
    show_notified_badge: bool
    hotlines: list[Hotline]


class TriggerAlertResponse(BaseModel):
    alert_id: str
    status: str
    delivery_confirmed: bool
    emergency_copy_zh: str
    hotlines: list[Hotline]
    show_notified_badge: bool


class AlertEntry(BaseModel):
    id: str
    user_id: str
    school_id: str
    session_id: str | None = None
    severity: str
    trigger_category: str
    source: str
    status: str
    delivery_confirmed: bool
    delivery_status: str
    handled_by: str | None = None
    handled_note: str
    # WP6.2b (P7/Q-6): watch / followup / urgent — the desk sorts and filters
    # on this; urgent rows arrive pre-sorted to the top.
    tier: str = "followup"
    created_at: str
    acknowledged_at: str | None = None
    resolved_at: str | None = None


class AlertListResponse(BaseModel):
    alerts: list[AlertEntry]
    count: int


class AlertUpdateResponse(BaseModel):
    alert: AlertEntry


class InternalAlertReportResponse(BaseModel):
    alert_id: str
    status: str
    delivery_confirmed: bool
    show_notified_badge: bool


class ProofEntry(BaseModel):
    """Memory rows gain ``reject_reason`` only after a rejection; exclude_unset
    on the listing endpoints keeps that key conditional as before."""

    id: str
    user_id: str
    school_id: str
    proof_type: str
    storage_key: str
    checksum_sha256: str
    requested_seconds: int
    requested_minutes: int
    plan_code: str | None = None
    note_fp: str
    status: str
    reject_reason: str | None = None
    reviewed_by: str | None = None
    reviewed_at: str | None = None
    created_at: str


class SubmitProofResponse(ProofEntry):
    pass


class MyBillingResponse(BaseModel):
    proofs: list[ProofEntry]
    balance_seconds: int


class AdminProofListResponse(BaseModel):
    proofs: list[ProofEntry]
    count: int


class VerifyProofResponse(BaseModel):
    """approved adds the credit keys; rejected adds ``reject_reason`` (exclude_unset)."""

    status: str
    proof_id: str
    credited_seconds: int | None = None
    ledger_entry_id: str | None = None
    new_balance_seconds: int | None = None
    reject_reason: str | None = None
    reviewed_by: str


class SchoolBucket(BaseModel):
    parent_count: int
    session_count: int
    billable_seconds: int
    manual_topup_seconds: int
    manual_topup_count: int
    open_alert_count: int
    # WP6.1 (P11): the worklist knob — set per school, NULL column means the
    # ops default; ``over_threshold`` flags schools strictly above it.
    alert_threshold: int
    over_threshold: bool


class SchoolSummaryResponse(BaseModel):
    schools: dict[str, SchoolBucket]
    generated_at: str


def _http(exc: ServiceError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.payload)


def _is_multipart(request: Request) -> bool:
    return request.headers.get("content-type", "").lower().startswith("multipart/form-data")


def _require_internal_token(request: Request) -> None:
    """Machine-to-machine gate for the brain guardrail alert channel."""
    expected = os.environ.get("MINNA_CORE_INTERNAL_TOKEN", "").strip()
    if not expected:
        raise HTTPException(status_code=503, detail={"code": "INTERNAL_TOKEN_NOT_CONFIGURED"})
    provided = request.headers.get(INTERNAL_TOKEN_HEADER, "")
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail={"code": "INTERNAL_TOKEN_INVALID"})


def _checksum_for_key(storage_key: str, provided: str) -> str:
    if provided:
        return provided
    try:
        return hashlib.sha256(get_storage().open(storage_key)).hexdigest()
    except Exception:  # noqa: BLE001 - key may live on a storage we cannot read here
        return ""


def _form_int(raw: Any) -> int | None:
    if raw is None or str(raw).strip() == "":
        return None
    try:
        return int(str(raw).strip())
    except ValueError:
        raise HTTPException(status_code=400, detail={"code": "INVALID_REQUESTED_SECONDS"}) from None


# ---------------------------------------------------------------------------
# M10: parent-facing emergency resources & trigger
# ---------------------------------------------------------------------------

@router.get(
    "/api/v1/emergency/resources",
    summary="紧急热线列表与安抚文案：永不声称已通知工作人员",
    response_model=EmergencyResourcesResponse,
)
def get_emergency_resources():
    """Verified hotlines and the reviewed copy. Never claims staff were notified."""
    return service.emergency_resources()


@router.post(
    "/api/v1/emergency/trigger",
    summary="家长手动触发紧急求助：写入 open 告警供运营台处理",
    response_model=TriggerAlertResponse,
)
def trigger_emergency_alert(
    req: EmergencyTriggerRequest,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Write an open alert for the M14 ops desk; the badge stays honest (False)."""
    try:
        alert = service.trigger_alert(
            store,
            actor=actor,
            session_id=req.session_id,
            trigger_category=req.trigger_category,
        )
    except ServiceError as exc:
        raise _http(exc) from None
    return {
        "alert_id": alert["id"],
        "status": alert["status"],
        "delivery_confirmed": False,
        "emergency_copy_zh": EMERGENCY_COPY,
        "hotlines": service.HOTLINES,
        "show_notified_badge": False,  # Redline: constant False until a real claim.
    }


# ---------------------------------------------------------------------------
# M14: ops alert desk
# ---------------------------------------------------------------------------

@router.get(
    "/api/v1/admin/alerts",
    summary="运营/审核视角安全告警列表（最新在前）",
    response_model=AlertListResponse,
)
def list_safety_alerts(
    actor: ActorContext = Depends(require_roles(UserRole.OPS, UserRole.REVIEWER)),
    store: StateStore = Depends(get_store),
):
    alerts = service.list_alerts(store)
    return {"alerts": alerts, "count": len(alerts)}


@router.patch(
    "/api/v1/admin/alerts/{alert_id}",
    summary="运营认领(acknowledged)/归档(resolved)告警：仅真人认领置 delivery_confirmed",
    response_model=AlertUpdateResponse,
)
def update_safety_alert(
    alert_id: str,
    req: AlertUpdateRequest,
    actor: ActorContext = Depends(require_roles(UserRole.OPS, UserRole.REVIEWER)),
    store: StateStore = Depends(get_store),
):
    """Only a real operator claim (acknowledged) sets ``delivery_confirmed``."""
    try:
        alert = service.update_alert(
            store,
            actor=actor,
            alert_id=alert_id,
            status=req.status,
            handled_note=req.handled_note,
        )
    except ServiceError as exc:
        raise _http(exc) from None
    return {"alert": alert}


@router.post(
    "/api/v1/admin/alerts/internal-report",
    summary="brain 高风险拦截 -> 安全告警（内部 token 鉴权，仅传 reason_code 不传原文）",
    response_model=InternalAlertReportResponse,
)
def internal_report_alert(
    req: InternalAlertReportRequest,
    request: Request,
    store: StateStore = Depends(get_store),
):
    """Brain high-risk guardrail -> safety alert.

    Wiring for the master integration: brain sends
    ``POST {MINNA_CORE_API}/api/v1/admin/alerts/internal-report`` with header
    ``X-Internal-Token: $MINNA_CORE_INTERNAL_TOKEN`` and a JSON body of
    ``user_id`` / ``session_id`` / ``school_id`` / ``reason_code`` (a code from
    ``service.REASON_CODES``, never the raw utterance).
    """
    _require_internal_token(request)
    try:
        alert = service.report_internal_alert(
            store,
            user_id=req.user_id,
            school_id=req.school_id,
            session_id=req.session_id,
            reason_code=req.reason_code,
        )
    except ServiceError as exc:
        raise _http(exc) from None
    return {
        "alert_id": alert["id"],
        "status": alert["status"],
        "delivery_confirmed": False,
        "show_notified_badge": False,
    }


# ---------------------------------------------------------------------------
# M12: manual payment verification
# ---------------------------------------------------------------------------

@router.post(
    "/api/v1/billing/proofs",
    summary="家长提交付款凭证（multipart 上传或 JSON key 登记），声明时长待运营核验",
    response_model=SubmitProofResponse,
    response_model_exclude_unset=True,
)
async def submit_payment_proof(
    request: Request,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Two transports, one contract: multipart file upload or JSON key registration.

    The parent states how many minutes they paid for; the money amount is never
    computed here and only an ops approval credits the ledger.
    """
    if _is_multipart(request):
        form = await request.form()
        upload = form.get("file")
        if upload is None or isinstance(upload, str):
            raise HTTPException(status_code=400, detail={"code": "FILE_REQUIRED"})
        content = await upload.read()
        if not content:
            raise HTTPException(status_code=400, detail={"code": "FILE_EMPTY"})
        filename = upload.filename or "payment_proof.png"
        storage_key, checksum = get_storage().save(filename, content, prefix="payment_proofs")
        note = str(form.get("note") or "")
        plan_code = str(form.get("plan_code") or "").strip() or None
        requested_seconds = _form_int(form.get("requested_seconds"))
        requested_minutes = _form_int(form.get("requested_minutes"))
    else:
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001 - malformed JSON body
            raise HTTPException(status_code=400, detail={"code": "INVALID_REQUEST_BODY"}) from None
        payload = PaymentProofDirectRequest.model_validate(body)
        storage_key = (payload.storage_key or payload.proof_cos_key or "").strip()
        checksum = _checksum_for_key(storage_key, payload.checksum_sha256.strip())
        note = payload.note
        plan_code = payload.plan_code
        requested_seconds = payload.requested_seconds
        requested_minutes = payload.requested_minutes

    try:
        proof = service.submit_proof(
            store,
            actor=actor,
            storage_key=storage_key,
            checksum_sha256=checksum,
            requested_seconds=requested_seconds,
            requested_minutes=requested_minutes,
            plan_code=plan_code,
            note=note,
        )
    except ServiceError as exc:
        raise _http(exc) from None
    return proof


@router.get(
    "/api/v1/billing/me",
    summary="家长查看本人凭证列表与结算余额（仅限本人）",
    response_model=MyBillingResponse,
    response_model_exclude_unset=True,
)
def get_my_billing(
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """The parent's own proofs plus the resolved balance (never anyone else's)."""
    return service.list_my_proofs(store, actor)


@router.get(
    "/api/v1/admin/billing/proofs",
    summary="运营查看全部付款凭证（最新在前）",
    response_model=AdminProofListResponse,
    response_model_exclude_unset=True,
)
def list_all_payment_proofs(
    actor: ActorContext = Depends(require_roles(UserRole.OPS, UserRole.REVIEWER)),
    store: StateStore = Depends(get_store),
):
    return service.list_all_proofs(store)


@router.post(
    "/api/v1/billing/proofs/{proof_id}/verify",
    summary="运营批准（原子入账 manual_topup）或拒绝凭证；重复处理返回 409",
    response_model=VerifyProofResponse,
    response_model_exclude_unset=True,
)
@router.post(
    "/api/v1/admin/billing/proofs/{proof_id}/verify",
    summary="运营批准（原子入账 manual_topup）或拒绝凭证（Wave 0 契约路径）",
    response_model=VerifyProofResponse,
    response_model_exclude_unset=True,
)
def verify_payment_proof(
    proof_id: str,
    req: VerifyProofRequest,
    actor: ActorContext = Depends(require_roles(UserRole.OPS)),
    store: StateStore = Depends(get_store),
):
    """Approve (atomic ``manual_topup`` credit) or reject; duplicates are a 409.

    The Wave 0 contract path (``/admin/billing/proofs/...``) and the Wave 3
    parent-desk path register the same handler.
    """
    try:
        return service.verify_proof(
            store,
            actor=actor,
            proof_id=proof_id,
            approved=req.approved,
            reject_reason=req.reject_reason,
        )
    except ServiceError as exc:
        raise _http(exc) from None


# ---------------------------------------------------------------------------
# M13: school aggregates
# ---------------------------------------------------------------------------

@router.get(
    "/api/v1/admin/schools/summary",
    summary="按校聚合运营指标（仅计数，无任何 PII；带告警阈值与超阈值标记）",
    response_model=SchoolSummaryResponse,
)
def get_school_summary(
    actor: ActorContext = Depends(require_roles(UserRole.OPS, UserRole.REVIEWER)),
    store: StateStore = Depends(get_store),
):
    """Aggregate counters per school only: no phone numbers, no message content."""
    return {
        "schools": service.school_summary(store),
        "generated_at": utc_now_iso(),
    }


class AlertThresholdUpdate(BaseModel):
    """``alert_threshold: null`` resets the school back to the ops default."""

    alert_threshold: int | None = None


@router.patch(
    "/api/v1/admin/schools/{school_id}/alert-threshold",
    summary="设置学校的未处理告警阈值（null=恢复默认 3；仅运营）",
)
def set_school_alert_threshold(
    school_id: str,
    payload: AlertThresholdUpdate,
    actor: ActorContext = Depends(require_roles(UserRole.OPS)),
):
    if payload.alert_threshold is not None and not (
        1 <= payload.alert_threshold <= MAX_ALERT_THRESHOLD
    ):
        raise HTTPException(
            status_code=422,
            detail={
                "code": "INVALID_THRESHOLD",
                "message": f"阈值必须是不小于 1 且不超过 {MAX_ALERT_THRESHOLD} 的整数。",
            },
        )
    if not service.set_school_alert_threshold(school_id, payload.alert_threshold):
        raise HTTPException(
            status_code=404,
            detail={"code": "SCHOOL_NOT_FOUND", "message": "学校不存在。"},
        )
    return {
        "school_id": school_id,
        "alert_threshold": payload.alert_threshold,
        "effective_threshold": payload.alert_threshold
        if payload.alert_threshold is not None
        else DEFAULT_ALERT_THRESHOLD,
    }


# ---------------------------------------------------------------------------
# WP6.2b (P6/Q-5): pilot configuration — window, member cap, pause switch
# ---------------------------------------------------------------------------

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _validate_pilot_dates(started: str | None, ends: str | None) -> None:
    """Q-5 + F19 D-F19-3: start and end are required TOGETHER as *real*
    calendar ISO dates — the regex shape check alone used to let impossible
    dates (2026-02-30, month 13, Feb 29 in a non-leap year) through to the
    DATE column, where PostgreSQL blew up as a 500; they now answer the same
    422 INVALID_PILOT_DATE family before anything is written (a genuine leap
    day such as 2028-02-29 is accepted). End after start. Unconfigured
    schools (both null) are allowed — the gate simply stays off until ops
    saves a window."""
    for name, value in (("pilot_started_at", started), ("pilot_ends_at", ends)):
        if value is None:
            continue
        if not _DATE_RE.match(value):
            raise HTTPException(
                status_code=422,
                detail={"code": "INVALID_PILOT_DATE", "message": f"{name} 必须是 YYYY-MM-DD。"},
            )
        try:
            date.fromisoformat(value)
        except ValueError:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "INVALID_PILOT_DATE",
                    "message": f"{name} 不是真实存在的日历日期。",
                },
            ) from None
    if (started is None) != (ends is None):
        raise HTTPException(
            status_code=422,
            detail={"code": "PILOT_WINDOW_REQUIRED", "message": "起止日期必须一起填写。"},
        )
    if started is not None and ends <= started:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_PILOT_WINDOW", "message": "结束日期必须晚于开始日期。"},
        )


class PilotConfigUpdate(BaseModel):
    """Partial PUT (F19 D-F19-4): only the keys present in the JSON body are
    written. ``model_fields_set`` tells an absent key (keep the stored value)
    apart from an explicit ``null`` (dates: clear the window / gate off;
    ``member_cap: null`` = unlimited). An explicit ``"paused": null`` stays a
    422, as it was under the previous strict-bool model."""

    pilot_started_at: str | None = None
    pilot_ends_at: str | None = None
    member_cap: int | None = None
    paused: bool | None = None


@router.get(
    "/api/v1/admin/schools/{school_id}/pilot",
    summary="读取学校的试点配置与当前家长数（仅运营）",
)
def get_school_pilot(
    school_id: str,
    actor: ActorContext = Depends(require_roles(UserRole.OPS)),
):
    config = service.persistence.fetch_school_pilot(school_id)
    if config is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "SCHOOL_NOT_FOUND", "message": "学校不存在。"},
        )
    return config


@router.put(
    "/api/v1/admin/schools/{school_id}/pilot",
    summary="保存学校的试点配置（部分更新：未提供的字段保持现值；日期显式 null=清除窗口；仅运营）",
)
def update_school_pilot(
    school_id: str,
    payload: PilotConfigUpdate,
    actor: ActorContext = Depends(require_roles(UserRole.OPS)),
):
    """Q-5 + F19 D-F19-4: 起止日期成对保存（显式双 null = 清除窗口，门关）、
    人数上限可空(不限)、暂停只有运营能拨；请求体里没出现的键保持库值不动
    （不再被默认 False/NULL 覆盖）。
    Pausing/expiry gates NEW admits and queue promotion (G-19); live
    sessions are never touched by this switch."""
    provided = payload.model_fields_set
    current = service.persistence.fetch_school_pilot(school_id)
    if current is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "SCHOOL_NOT_FOUND", "message": "学校不存在。"},
        )

    # Merge per field: stated → validated value, absent → stored value.
    effective_started = (
        payload.pilot_started_at
        if "pilot_started_at" in provided
        else current["pilot_started_at"]
    )
    effective_ends = (
        payload.pilot_ends_at if "pilot_ends_at" in provided else current["pilot_ends_at"]
    )
    effective_cap = payload.member_cap if "member_cap" in provided else current["member_cap"]
    effective_paused = payload.paused if "paused" in provided else current["paused"]

    _validate_pilot_dates(effective_started, effective_ends)
    if "paused" in provided and effective_paused is None:
        # The old model rejected `"paused": null` at the Pydantic layer; keep
        # that 422 now that absent vs stated is decided by model_fields_set.
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_PAUSED", "message": "paused 必须是布尔值。"},
        )
    if "member_cap" in provided and effective_cap is not None and not (
        1 <= effective_cap <= MAX_MEMBER_CAP
    ):
        raise HTTPException(
            status_code=422,
            detail={
                "code": "INVALID_MEMBER_CAP",
                "message": f"人数上限必须是不小于 1 且不超过 {MAX_MEMBER_CAP} 的整数。",
            },
        )

    if not service.persistence.update_school_pilot(
        school_id,
        pilot_started_at=effective_started,
        pilot_ends_at=effective_ends,
        member_cap=effective_cap,
        paused=bool(effective_paused),
    ):
        raise HTTPException(
            status_code=404,
            detail={"code": "SCHOOL_NOT_FOUND", "message": "学校不存在。"},
        )
    return service.persistence.fetch_school_pilot(school_id)


@router.get(
    "/api/v1/admin/schools/summary/export",
    summary="学校汇总导出 CSV（与 summary 同源的计数；无任何 PII）",
    response_class=PlainTextResponse,
)
def export_school_summary_csv(
    actor: ActorContext = Depends(require_roles(UserRole.OPS, UserRole.REVIEWER)),
    store: StateStore = Depends(get_store),
):
    """The same numbers as ``/summary`` as CSV for the ops reports archive.

    D-F26-1/2: rows are written through ``csv.writer`` and every cell goes
    through ``escape_csv_cell`` (the writer handles RFC quoting, the helper
    neutralises formula-injection leading chars such as ``= + - @`` with a
    ``'`` prefix) — school ids come from ops-editable data, so a crafted id
    must not survive into a spreadsheet as a live formula. Header and the 9
    columns stay byte-identical to the previous hand-rolled format
    (``lineterminator="\\n"`` keeps the wire format unchanged).
    """
    summary: dict[str, dict[str, Any]] = service.school_summary(store)
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(
        [
            "school_id",
            "parent_count",
            "session_count",
            "billable_seconds",
            "manual_topup_seconds",
            "manual_topup_count",
            "open_alert_count",
            "alert_threshold",
            "over_threshold",
        ]
    )
    for school_id in sorted(summary):
        row = summary[school_id]
        writer.writerow(
            [
                escape_csv_cell(school_id),
                escape_csv_cell(row["parent_count"]),
                escape_csv_cell(row["session_count"]),
                escape_csv_cell(row["billable_seconds"]),
                escape_csv_cell(row["manual_topup_seconds"]),
                escape_csv_cell(row["manual_topup_count"]),
                escape_csv_cell(row["open_alert_count"]),
                escape_csv_cell(row["alert_threshold"]),
                escape_csv_cell("true" if row["over_threshold"] else "false"),
            ]
        )
    return PlainTextResponse(
        content=buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="school-summary.csv"'},
    )
