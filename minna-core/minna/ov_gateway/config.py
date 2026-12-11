"""OpenViking gateway configuration (Phase 1, Spec D-5 / D-8).

This module is the single source of OpenViking endpoints, credentials and
retrieval limits for the whole repository. It is also the only file allowed to
mention the self-hosted OpenViking default address and the
``OPENVIKING_SELFHOST_API_BASE`` compatibility name — the
``test_ov_gateway_zero_direct_connect`` static scan enforces that every other
module under ``minna-core/minna/``, ``minna-core/scripts/`` and
``cv-engine/scripts/`` reaches OpenViking through this gateway.
"""
from __future__ import annotations

import os

# Default self-hosted OpenViking dev instance (root of the preset book tree).
# Only referenced here; everything else derives the base via ov_api_base().
DEFAULT_OV_API_BASE = "http://127.0.0.1:1933"

# Compatibility name kept for existing local stacks / launchers; the gateway
# reads the OpenViking base from it, callers never do.
_SELFHOST_BASE_ENV = "OPENVIKING_SELFHOST_API_BASE"

# Legacy alias kept so old env files keep working; not read anywhere else.
_SELFHOST_BASE_LEGACY_ENV = "OPENVIKING_SELFHOST_BASE"

# Root key of the self-hosted OpenViking instance (trusted mode). Never
# logged, never echoed, never written to the repository.
ROOT_API_KEY_ENV = "OPENVIKING_ROOT_API_KEY"

# Tenant (business line) and the service user the gateway acts as. Parent
# identity is resolved per call from the conversation id, see identity.py.
ACCOUNT_ENV = "MINNA_OV_ACCOUNT"
DEFAULT_ACCOUNT = "dr-minna"
SERVICE_USER_ENV = "MINNA_OV_SERVICE_USER"
DEFAULT_SERVICE_USER = "svc-minna"

# Retrieval thresholds for the ``find`` route (Spec FC-16 / Phase 1 step 1.3).
# Placeholder value, not a calibration: positive samples measured 0.73-0.79
# (2026-12-10, local 0.5.6 dev instance, preset parenting-books tree), but
# negative samples are unmeasured and the production 0.5.5 instance has not
# been re-probed. Re-run scripts/ov_tenant_probe.py before trusting 0.45 or
# moving it.
FIND_THRESHOLD_ENV = "MINNA_OV_FIND_THRESHOLD"
DEFAULT_FIND_THRESHOLD = 0.45
FIND_TOP_K_ENV = "MINNA_OV_FIND_TOP_K"
DEFAULT_FIND_TOP_K = 3

# Where callers reach this gateway: the business API process itself.
GATEWAY_BASE_ENV = "MINNA_OV_GATEWAY_BASE"
CORE_API_BASE_ENV = "MINNA_CORE_API_BASE"
DEFAULT_GATEWAY_BASE = "http://127.0.0.1:18110"

# Internal token required by every /api/v1/internal/* route (shared with
# minna.domains.sessions_ledger.router.INTERNAL_TOKEN_ENV).
INTERNAL_TOKEN_ENV = "MINNA_CORE_INTERNAL_TOKEN"

# Preset book tree: always retrievable without a published whitelist entry.
PRESET_BOOK_PREFIX = "viking://resources/parenting-books/"

# Outbound dial timeouts (seconds): the brain retrieval budget is 0.8s voice /
# 1.2s text, so the gateway itself must stay well under that.
SEARCH_TIMEOUT = 6.0
READ_TIMEOUT = 6.0
UPLOAD_TIMEOUT = 30.0
DELETE_TIMEOUT = 10.0
SHELF_TIMEOUT = 4.0


def ov_api_base() -> str:
    """Base URL of the self-hosted OpenViking instance."""
    base = os.environ.get(_SELFHOST_BASE_ENV) or os.environ.get(_SELFHOST_BASE_LEGACY_ENV) \
        or DEFAULT_OV_API_BASE
    return base.rstrip("/")


def root_api_key() -> str:
    """Root API key of the OpenViking instance; empty when unset (dev mode)."""
    return (os.environ.get(ROOT_API_KEY_ENV) or "").strip()


def account() -> str:
    """Tenant = business line account used for library operations."""
    return (os.environ.get(ACCOUNT_ENV) or DEFAULT_ACCOUNT).strip()


def service_user() -> str:
    """Service user the gateway acts as for library operations."""
    return (os.environ.get(SERVICE_USER_ENV) or DEFAULT_SERVICE_USER).strip()


def find_threshold() -> float:
    """Minimum ``find`` score that counts as a hit (0-1 normalized scale)."""
    raw = (os.environ.get(FIND_THRESHOLD_ENV) or "").strip()
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return DEFAULT_FIND_THRESHOLD
    return value


def find_top_k() -> int:
    """Maximum number of ``find`` hits returned to the brain."""
    raw = (os.environ.get(FIND_TOP_K_ENV) or "").strip()
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_FIND_TOP_K
    return max(1, value)


def gateway_base() -> str:
    """Base URL callers use to reach this gateway (the business API).

    ``MINNA_OV_GATEWAY_BASE`` set to an explicit empty string switches the
    self-hosted retrieval leg off entirely (tests / circuit breaker) — an
    unset variable falls back to ``MINNA_CORE_API_BASE``, then the default.
    """
    if GATEWAY_BASE_ENV in os.environ and not os.environ[GATEWAY_BASE_ENV].strip():
        return ""
    base = os.environ.get(GATEWAY_BASE_ENV) or os.environ.get(CORE_API_BASE_ENV) \
        or DEFAULT_GATEWAY_BASE
    return base.strip().rstrip("/")


def gateway_explicitly_configured() -> bool:
    """True only when an operator actually pointed the deployment at a gateway.

    :func:`gateway_base` always answers something (the 18110 fallback), so it
    cannot signal configuration. ``/health``'s ``knowledge_loaded`` uses this
    instead: an unset ``MINNA_OV_GATEWAY_BASE``/``MINNA_CORE_API_BASE`` means
    the self-hosted leg was never wired, and the explicit empty-string circuit
    breaker means it was deliberately switched off.
    """
    if GATEWAY_BASE_ENV in os.environ:
        return bool(os.environ[GATEWAY_BASE_ENV].strip())
    return bool(os.environ.get(CORE_API_BASE_ENV, "").strip())


def internal_token() -> str:
    """Internal token guarding /api/v1/internal/* routes; empty = disabled."""
    return (os.environ.get(INTERNAL_TOKEN_ENV) or "").strip()


# --- Phase 2: long-term-memory switches (Spec D-6 / D-7 / FC-15) ------------

# Deployment-wide master switch for the long-term memory read AND write path.
# Default OFF: with it unset, the brain makes zero extra calls, the worker
# never enqueues and existing behaviour is byte-for-byte what it was before.
LONGTERM_MEMORY_ENABLED_ENV = "MINNA_LONGTERM_MEMORY_ENABLED"

# A conversation idle this long is committed to long-term memory (trigger 3).
MEMORY_COMMIT_IDLE_SECONDS_ENV = "MINNA_MEMORY_COMMIT_IDLE_SECONDS"
DEFAULT_COMMIT_IDLE_SECONDS = 300

# Retention: committed memories older than this many days are deleted
# (FC-15). Unset = the whole retention mechanism stays disabled.
MEMORY_RETENTION_DAYS_ENV = "MINNA_MEMORY_RETENTION_DAYS"

_TRUTHY = {"1", "true", "yes", "on"}


def longterm_memory_enabled() -> bool:
    """True only when the deployment explicitly switched long-term memory on."""
    return (os.environ.get(LONGTERM_MEMORY_ENABLED_ENV) or "").strip().lower() in _TRUTHY


def commit_idle_seconds() -> int:
    """Idle window before a still-open conversation is committed."""
    raw = (os.environ.get(MEMORY_COMMIT_IDLE_SECONDS_ENV) or "").strip()
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_COMMIT_IDLE_SECONDS
    return max(30, value)


def memory_retention_days() -> int | None:
    """Configured retention window in days, or ``None`` when disabled."""
    raw = (os.environ.get(MEMORY_RETENTION_DAYS_ENV) or "").strip()
    if not raw:
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None
