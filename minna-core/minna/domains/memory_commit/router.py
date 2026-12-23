"""P3 (WP6.1): the parent-facing long-term-memory switch over HTTP.

The service functions existed since the memory wave (``memory_enabled_for_user``
/ ``set_memory_enabled``, including cancel-pending-work on switch-off); what was
missing was any HTTP surface and a parent entry point (Spec MEM-1). This router
is deliberately thin: no new persistence, no new state.

Semantics (G-18, agreed 2026-12-13):
- The deployment-wide master switch stays the gate for whether memory is ever
  *written or read*; the per-parent switch records the parent's choice either
  way. When the master switch is off the per-parent setting is still stored —
  it just has no observable effect until memory is enabled deployment-wide.
- Turning the switch off cancels queued memory jobs immediately, but memory
  already committed stays on disk and simply stops being read — the change
  takes effect from the NEXT conversation, not mid-session (memory docs are
  read once per session; Spec MEM-1 / G-18).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, StrictBool

from minna.domains.memory_commit import service
from minna.shared.contracts import ActorContext
from minna.shared.deps import require_consented_parent

router = APIRouter(tags=["domain:memory_commit"])


class MemorySettingResponse(BaseModel):
    """``deployment_enabled`` mirrors the master switch so the parent UI can
    explain why a flip has no effect yet; the per-parent flag is the choice."""

    memory_enabled: bool
    deployment_enabled: bool


class MemorySettingUpdate(BaseModel):
    memory_enabled: StrictBool


@router.get(
    "/api/v1/memory/setting",
    summary="家长记忆开关：读当前选择（缺行=开，Spec D-9）",
    response_model=MemorySettingResponse,
)
def get_memory_setting(
    actor: ActorContext = Depends(require_consented_parent),
) -> MemorySettingResponse:
    return MemorySettingResponse(
        memory_enabled=service.memory_enabled_for_user(actor.user_id),
        deployment_enabled=service.master_enabled(),
    )


@router.put(
    "/api/v1/memory/setting",
    summary="家长记忆开关：写入选择；关闭时立即作废排队任务，下次会话生效",
    response_model=MemorySettingResponse,
)
def put_memory_setting(
    payload: MemorySettingUpdate,
    actor: ActorContext = Depends(require_consented_parent),
) -> MemorySettingResponse:
    service.set_memory_enabled(actor.user_id, actor.school_id, payload.memory_enabled)
    return MemorySettingResponse(
        memory_enabled=payload.memory_enabled,
        deployment_enabled=service.master_enabled(),
    )
