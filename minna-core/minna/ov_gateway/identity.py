"""Gateway identity rules (Phase 1, Spec D-8 / N-1).

Two identities exist:

- the **service identity** (tenant ``account`` + ``service_user``) used for all
  library operations — books, uploads, task polling;
- the **parent identity**, always re-derived from the conversation id via
  ``session_center.fetch_session_owner``. Callers never hand the gateway a
  parent user id: the conversation id is the only key, and the owner stored in
  ``chat_sessions`` is the only source of truth.
"""
from __future__ import annotations

from urllib.parse import unquote

from minna.ov_gateway import config

# URI schemes the gateway will ever touch. Anything else is refused with
# OV_URI_FORBIDDEN before a single byte leaves the process.
RESOURCES_PREFIX = "viking://resources/"
USER_PREFIX = "viking://user/"


class GatewayIdentityError(Exception):
    """Raised when a URI or conversation reference is out of scope."""

    def __init__(self, code: str = "OV_URI_FORBIDDEN", detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


def service_account() -> str:
    """Tenant (business line) the gateway acts for."""
    return config.account()


def service_user() -> str:
    """Service user used for library-level operations."""
    return config.service_user()


def resolve_parent_user_id(session_id: str) -> str:
    """Owner user id of ``session_id``; empty string when unknown.

    This is the only approved way to turn a conversation id into an OpenViking
    user namespace (Spec D-8: the client asserts nothing).
    """
    if not session_id:
        return ""
    from minna.domains.session_center import service as session_center

    owner = session_center.fetch_session_owner(session_id)
    if not owner:
        return ""
    return str(owner.get("user_id") or "")


def uri_allowed(uri: str, parent_user_id: str | None = None) -> bool:
    """URI allowlist (Spec D-5 / FC-16):

    - ``viking://resources/...`` — the shared library (preset books, uploads);
    - ``viking://user/{parent_id}/...`` — a parent's own namespace, only when
      ``parent_user_id`` matches and was itself resolved from a conversation
      id by :func:`resolve_parent_user_id`;
    - everything else (other tenants, ``viking://shared/``, filesystem-ish
      URIs) is out of scope.

    A prefix match alone is not enough: the WebDAV delete path is built by
    raw concatenation, so ``viking://resources/../../x`` (raw, percent-encoded
    or backslash-written) would escape the library namespace. Segments are
    therefore checked for traversal before anything is allowed through.
    """
    value = str(uri or "")
    if value.startswith(RESOURCES_PREFIX):
        return _segments_clean(value[len(RESOURCES_PREFIX):])
    if value.startswith(USER_PREFIX):
        if not parent_user_id:
            return False
        rest = value[len(USER_PREFIX):]
        if not _segments_clean(rest):
            return False
        return rest.split("/", 1)[0] == parent_user_id
    return False


def _segments_clean(rest: str) -> bool:
    """True when the namespace body has no traversal segments.

    A single trailing slash names the namespace root itself (the shelf lists
    ``viking://resources/``) and is not a segment. Raw ``.``/``..``/empty
    segments, backslashes and any percent-encoded form that decodes to one of
    those (``%2e``, ``%2E``, ``%5c``, ``%2f`` …) are refused, so neither the
    JSON API nor the WebDAV plane can be walked out of scope.
    """
    body = rest[:-1] if rest.endswith("/") else rest
    if not body:
        return True  # the namespace root
    for segment in body.split("/"):
        decoded = unquote(segment)
        if decoded in ("", ".", ".."):
            return False
        if "/" in decoded or "\\" in decoded:
            return False
    return True


def require_uri_allowed(uri: str, parent_user_id: str | None = None) -> None:
    """Raise :class:`GatewayIdentityError` when ``uri`` is out of scope."""
    if not uri_allowed(uri, parent_user_id):
        raise GatewayIdentityError(
            "OV_URI_FORBIDDEN",
            "uri outside gateway allowlist (viking://resources/ or own user namespace)",
        )


def ov_user_uri(parent_user_id: str, tail: str = "") -> str:
    """The ``viking://user/{parent_id}/...`` namespace of one parent."""
    tail = str(tail or "").lstrip("/")
    return f"{USER_PREFIX}{parent_user_id}/" + tail
