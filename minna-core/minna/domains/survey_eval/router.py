"""HTTP surface for survey entry + eval data (WP6.2c P5/P10).

Parent: ``GET /api/v1/survey/status`` (window + issue state, never a plaintext
code), ``POST /api/v1/survey/code`` (issue/regenerate — the one endpoint that
ever returns the plaintext code; 403 outside the pilot window; a repeat
inside the 30s cooldown is 429 REGEN_RATE_LIMITED).
Ops/reviewer (RF1, house dual-role rule): ``GET /api/v1/admin/eval-data``
(per-school aggregates, Q-12: counts only), ``GET
/api/v1/admin/eval-data/export`` (de-identified CSV + audit).
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from minna.domains.knowledge.service import record_audit
from minna.domains.survey_eval import service
from minna.shared.contracts import ActorContext, UserRole
from minna.shared.deps import require_consented_parent, require_roles

router = APIRouter(tags=["domain:survey_eval"])


class SurveyCodeRequest(BaseModel):
    kind: Literal["pre", "post"]


@router.get(
    "/api/v1/survey/status",
    summary="家长查看前后测窗口与自己两码的签发状态（不回明文参与码）",
)
def survey_status(
    actor: ActorContext = Depends(require_consented_parent),
) -> dict:
    """Q-4: status only — the code itself is shown once at generation time."""
    return service.code_status(actor.school_id, actor.user_id)


@router.post(
    "/api/v1/survey/code",
    summary="生成/重新生成前后测匿名参与码（明文仅此一次；窗外 403）",
)
def survey_code(
    payload: SurveyCodeRequest,
    actor: ActorContext = Depends(require_consented_parent),
) -> dict:
    """Regenerating replaces the stored hash, so the previous code stops working."""
    try:
        result = service.issue_code(actor.school_id, actor.user_id, payload.kind)
    except service.SurveyError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.payload) from exc
    record_audit(
        action="survey_code_issued",
        actor_id=actor.user_id,
        target_type="survey_participation",
        target_id=payload.kind,
        detail={"regenerated": result["regenerated"]},  # truthful RF5 signal; never the code
        school_id=actor.school_id,
    )
    return result


@router.get(
    "/api/v1/admin/eval-data",
    summary="各校评估汇总：家长数/会话数/计费秒数/告警数/问卷参与数（不含原话；运营/审核员）",
)
def eval_data(
    # RF1: eval surfaces follow the house OPS+REVIEWER dual-role rule.
    actor: ActorContext = Depends(require_roles(UserRole.OPS, UserRole.REVIEWER)),
) -> dict:
    rows = service.eval_summary()
    return {"schools": rows}


@router.get(
    "/api/v1/admin/eval-data/export",
    summary="评估汇总导出 CSV（去标识化：无 user_id 无原话；运营/审核员）",
    response_class=PlainTextResponse,
)
def export_eval_data(
    # RF1: same dual-role rule as the summary endpoint above.
    actor: ActorContext = Depends(require_roles(UserRole.OPS, UserRole.REVIEWER)),
):
    content, school_count = service.export_eval_csv()
    record_audit(
        action="eval_data_export",
        actor_id=actor.user_id,
        target_type="eval_data",
        target_id=None,
        detail={"school_count": school_count},  # counters only, no content
        school_id=None,
    )
    return PlainTextResponse(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="eval-data.csv"'},
    )
