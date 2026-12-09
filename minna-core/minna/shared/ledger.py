"""Balance resolution shared by the catalog home, sessions ladder and /ledger.

Single source of truth for "how many avatar seconds does this parent have
left". Reads the append-only ``minute_ledger``: the last row's
``balance_after_seconds`` (the welcome grant is written idempotently at
registration by ``auth_consent.service``).
"""
from __future__ import annotations

from typing import Optional

from minna.shared.store import StateStore


def resolve_balance_seconds(user_id: str, store: Optional[StateStore] = None) -> int:
    """Return remaining face-to-face seconds for ``user_id``.

    ``store`` is accepted only for call-site compatibility with the routers that
    still thread the unused handle around; the ledger is the sole source now.
    """
    from sqlalchemy import select

    from minna.db.models import MinuteLedger
    from minna.db.session import get_session_factory

    with get_session_factory()() as session:
        row = session.execute(
            select(MinuteLedger)
            .where(MinuteLedger.user_id == user_id)
            .order_by(MinuteLedger.created_at.desc(), MinuteLedger.id.desc())
            .limit(1)
        ).scalar_one_or_none()
        return int(row.balance_after_seconds) if row is not None else 0
