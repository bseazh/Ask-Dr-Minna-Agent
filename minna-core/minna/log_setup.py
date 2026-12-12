"""Console logging for the minna services (OV-P4; P2 review handover item 3).

Every ``minna.*`` logger in the codebase is a bare ``logging.getLogger(...)``:
without a handler the records propagate to the root logger, which under
uvicorn has none either — so everything at INFO lands nowhere (Python's
lastResort handler only emits WARNING and above). The offline evaluation's
``stack_logs/{api,brain}.log`` therefore captured almost nothing, and the
reason-code evidence chains (``router_fallback``/``context fallback``/
``return_visit cold_start``) were effectively empty (P2 review handover).

One stderr handler on the ``minna`` parent logger fixes the whole namespace at
once: the brain, the business API and the workers all log under ``minna.*``,
the handler is idempotent (a process that already configured logging — or a
test harness that injected its own handler — is left untouched), and nothing
here changes WHAT is logged: the reason-code-only discipline stays in the
callers.
"""
from __future__ import annotations

import logging

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"
ROOT_LOGGER_NAME = "minna"


def configure_minna_logging(level: int = logging.INFO) -> bool:
    """Attach one stderr StreamHandler to the ``minna`` logger (idempotent).

    Returns True when a handler was added, False when the namespace already
    has one (second import, a test harness, or an explicit configuration).
    The logger LEVEL is also raised to ``level`` because a child logger with
    NOTSET inherits the ROOT logger's WARNING, which would filter the INFO
    reason codes before they ever reach the handler.
    """
    logger = logging.getLogger(ROOT_LOGGER_NAME)
    if logger.handlers:
        return False
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter(LOG_FORMAT))
    handler.setLevel(level)
    logger.addHandler(handler)
    logger.setLevel(level)
    return True
