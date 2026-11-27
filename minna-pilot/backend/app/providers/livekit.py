from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass

from app.core.config import Settings


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _jwt(
    claims: dict[str, object],
    secret: str,
    key_id: str,
    expires_at: int,
) -> str:
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {"exp": expires_at, "iss": key_id, "nbf": 0, **claims}
    header_segment = _b64url(json.dumps(header, separators=(",", ":")).encode())
    payload_segment = _b64url(json.dumps(payload, separators=(",", ":")).encode())
    signing_input = f"{header_segment}.{payload_segment}".encode("ascii")
    signature = hmac.new(secret.encode(), signing_input, hashlib.sha256).digest()
    return f"{header_segment}.{payload_segment}.{_b64url(signature)}"


@dataclass(frozen=True, slots=True)
class VoiceRoomGrant:
    url: str
    token: str
    room_name: str


class LiveKitTokenProvider:
    """Mints short-lived LiveKit participant tokens.

    The parent browser and the avatar worker join the same room; the room name
    is derived from the application session id so the worker can find the
    session's turns without a second identifier.
    """

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def room_name_for(self, session_id: str) -> str:
        return f"pilot-{session_id}"

    def parent_token(self, session_id: str, language: str) -> VoiceRoomGrant:
        if not self.settings.voice_ready:
            raise RuntimeError("LiveKit configuration is incomplete")
        expires = int(time.time()) + self.settings.voice_room_ttl_minutes * 60
        token = _jwt(
            claims={
                "sub": f"parent-{session_id}",
                "name": "parent",
                "metadata": json.dumps({"language": language}),
                "video": {
                    "roomJoin": True,
                    "room": self.room_name_for(session_id),
                    "canPublish": True,
                    "canSubscribe": True,
                    "canPublishData": True,
                },
            },
            secret=self.settings.livekit_api_secret,
            key_id=self.settings.livekit_api_key,
            expires_at=expires,
        )
        return VoiceRoomGrant(
            url=self.settings.livekit_url,
            token=token,
            room_name=self.room_name_for(session_id),
        )

    def delete_room(self, session_id: str) -> bool:
        """Tear the LiveKit room down immediately so the Anam avatar session is
        released — Anam enforces a concurrent session limit and zombie rooms
        from reloads otherwise exhaust it. Best-effort: failures are ignored.
        """
        if not self.settings.voice_ready:
            return False
        import httpx

        expires = int(time.time()) + 120
        token = _jwt(
            claims={
                "sub": "room-cleaner",
                "video": {
                    "roomJoin": True,
                    "room": self.room_name_for(session_id),
                    "roomAdmin": True,
                    "canPublish": False,
                    "canSubscribe": False,
                    "canPublishData": False,
                },
            },
            secret=self.settings.livekit_api_secret,
            key_id=self.settings.livekit_api_key,
            expires_at=expires,
        )
        http_url = self.settings.livekit_url.replace("wss://", "https://").replace(
            "ws://", "http://"
        )
        try:
            response = httpx.post(
                f"{http_url}/twirp/livekit.RoomService/DeleteRoom",
                json={"room": self.room_name_for(session_id)},
                headers={"Authorization": f"Bearer {token}"},
                timeout=5.0,
            )
            return response.status_code == 200
        except Exception:
            return False
