"""HTTP surface for parent data requests (WP6.1 P4/G-13 — Spec REQ-1).

Parent: ``POST /api/v1/requests`` (submit delete/export), ``GET /api/v1/requests/me``.
Ops: ``GET /api/v1/admin/requests`` (worklist), ``POST /api/v1/admin/requests/{id}/accept``
(the ONLY transition into ``accepted``), ``POST /api/v1/admin/requests/{id}/execute``
(C-3: the ONLY transition from ``accepted`` to ``purged`` — a named ops human,
a server-enforced second confirmation, hard purge + tombstone; the purge
worker no longer consumes accepted parent requests),
``GET /api/v1/admin/requests/{id}/export`` (structured copy).
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool

from minna.domains.parent_requests import service
from minna.shared.contracts import ActorContext, UserRole
from minna.shared.deps import require_consented_parent, require_roles

router = APIRouter(tags=["domain:parent_requests"])


class RequestCreate(BaseModel):
    request_type: Literal["delete", "export"]


class RequestEntry(BaseModel):
    id: str
    school_id: str
    user_id: str
    request_type: str
    trigger: str
    status: str
    requested_at: datetime | None = None
    completed_at: datetime | None = None


class RequestListResponse(BaseModel):
    requests: list[RequestEntry]


class ExecuteRequest(BaseModel):
    # R3: the server-enforced second confirmation. StrictBool on purpose — a
    # loose bool would wave "false"/0/"off" through Pydantic's coercions and
    # one of them must never read as consent to hard-delete an account.
    confirm: StrictBool


class ExecuteResponse(BaseModel):
    request: RequestEntry
    purged_rows: dict[str, int]
    proof_files_removed: int


def _entry(data: dict[str, Any]) -> RequestEntry:
    return RequestEntry(
        id=data["id"],
        school_id=data["school_id"],
        user_id=data["user_id"],
        request_type=data["request_type"],
        trigger=data["trigger"],
        status=data["status"],
        requested_at=data["requested_at"],
        completed_at=data["completed_at"],
    )


@router.post(
    "/api/v1/requests",
    summary="家长提交删除/导出申请：落「已提交、待受理」，运营受理前不执行任何清理",
    response_model=RequestEntry,
    status_code=201,
)
def submit_request(
    payload: RequestCreate,
    actor: ActorContext = Depends(require_consented_parent),
) -> RequestEntry:
    created = service.submit_request(actor.user_id, actor.school_id, payload.request_type)
    if created is None:
        raise HTTPException(
            status_code=409,
            detail={"code": "REQUEST_ALREADY_OPEN",
                    "message": "已有同类型申请在处理中，请等待受理结果。"},
        )
    return _entry(created)


@router.get(
    "/api/v1/requests/me",
    summary="家长查看自己的申请与状态",
    response_model=RequestListResponse,
)
def list_my_requests(
    actor: ActorContext = Depends(require_consented_parent),
) -> RequestListResponse:
    return RequestListResponse(
        requests=[_entry(item) for item in service.list_my_requests(actor.user_id)]
    )


@router.get(
    "/api/v1/admin/requests",
    summary="运营申请工作台：submitted 优先排序，可按状态筛",
    response_model=RequestListResponse,
)
def list_requests(
    status: str | None = None,
    actor: ActorContext = Depends(require_roles(UserRole.OPS)),
) -> RequestListResponse:
    return RequestListResponse(
        requests=[_entry(item) for item in service.list_requests(status)]
    )


@router.post(
    "/api/v1/admin/requests/{request_id}/accept",
    summary="运营受理：唯一进入 accepted 的转移；受理后仍须运营二次确认执行删除（C-3）",
    response_model=RequestEntry,
)
def accept_request(
    request_id: str,
    actor: ActorContext = Depends(require_roles(UserRole.OPS)),
) -> RequestEntry:
    accepted = service.accept_request(request_id)
    if accepted is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "REQUEST_NOT_ACCEPTABLE",
                    "message": "申请不存在或不是「已提交待受理」状态。"},
        )
    return _entry(accepted)


@router.post(
    "/api/v1/admin/requests/{request_id}/execute",
    summary="运营执行删除（C-3）：二次确认后硬删对话数据并落墓碑，"
            "旧 token / 引擎校验 / 重新验证码登录一律被拒，上游长期记忆排队删除",
    response_model=ExecuteResponse,
)
def execute_request(
    request_id: str,
    payload: ExecuteRequest,
    actor: ActorContext = Depends(require_roles(UserRole.OPS)),
) -> ExecuteResponse:
    # R3: the second confirmation is enforced server-side, BEFORE anything is
    # touched — a refused execute must leave the data exactly as it was.
    if payload.confirm is False:
        raise HTTPException(
            status_code=409,
            detail={"code": "CONFIRM_REQUIRED",
                    "message": "缺少二次确认（confirm: true），未执行任何删除。"},
        )
    try:
        result = service.execute_delete_request(request_id, actor_id=actor.user_id)
    except LookupError:
        raise HTTPException(
            status_code=404,
            detail={"code": "REQUEST_NOT_FOUND",
                    "message": "申请不存在或不是家长的删除申请。"},
        ) from None
    except ValueError:
        raise HTTPException(
            status_code=409,
            detail={"code": "REQUEST_NOT_ACCEPTED",
                    "message": "只有「已受理」的删除申请可以执行。"},
        ) from None
    return ExecuteResponse(
        request=_entry(result["request"]),
        purged_rows=result["purged_rows"],
        proof_files_removed=result["proof_files_removed"],
    )


@router.get(
    "/api/v1/admin/requests/{request_id}/export",
    summary="导出家长结构化档案（账号/同意记录/计数；无对话正文）",
)
def download_export(
    request_id: str,
    actor: ActorContext = Depends(require_roles(UserRole.OPS)),
) -> JSONResponse:
    request = service.get_request(request_id)
    if not request or request["request_type"] != "export":
        raise HTTPException(
            status_code=404,
            detail={"code": "REQUEST_NOT_FOUND", "message": "导出申请不存在。"},
        )
    if request["status"] != "accepted":
        raise HTTPException(
            status_code=409,
            detail={"code": "REQUEST_NOT_ACCEPTED", "message": "运营受理后才可导出。"},
        )
    return JSONResponse(content=service.build_export_payload(request))
