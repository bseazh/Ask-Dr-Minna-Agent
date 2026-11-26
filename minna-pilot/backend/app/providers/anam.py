from __future__ import annotations

from typing import Any

import httpx

from app.core.config import Settings

CLIENT_SIDE_LLM_ID = "CUSTOMER_CLIENT_V1"


class ProviderError(RuntimeError):
    pass


class AnamProvider:
    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self._transport = transport
        self._resolved_persona_config: dict[str, Any] | None = None

    @staticmethod
    def _require_resource_id(resource: object, label: str) -> str:
        if not isinstance(resource, dict):
            raise ProviderError(f"The Anam persona has no {label} configuration")
        resource_id = resource.get("id")
        if not isinstance(resource_id, str) or not resource_id:
            raise ProviderError(f"The Anam persona returned an invalid {label} ID")
        return resource_id

    async def _client_persona_config(self, client: httpx.AsyncClient) -> dict[str, Any]:
        if self.settings.anam_avatar_id and self.settings.anam_voice_id:
            return {
                "name": "Dr. Chau",
                "avatarId": self.settings.anam_avatar_id,
                "voiceId": self.settings.anam_voice_id,
                "llmId": CLIENT_SIDE_LLM_ID,
                "languageCode": "en",
                "skipGreeting": True,
            }

        if self._resolved_persona_config is not None:
            return dict(self._resolved_persona_config)

        if not self.settings.anam_persona_id:
            raise ProviderError("Anam avatar and voice configuration is incomplete")

        response = await client.get(
            (
                f"{self.settings.anam_api_base_url.rstrip('/')}/v1/personas/"
                f"{self.settings.anam_persona_id}"
            ),
            headers={"Authorization": f"Bearer {self.settings.anam_api_key}"},
        )
        response.raise_for_status()
        persona = response.json()
        if not isinstance(persona, dict):
            raise ProviderError("The Anam persona service returned invalid configuration")

        config: dict[str, Any] = {
            "name": persona.get("name") or "Dr. Chau",
            "avatarId": self._require_resource_id(persona.get("avatar"), "avatar"),
            "voiceId": self._require_resource_id(persona.get("voice"), "voice"),
            "llmId": CLIENT_SIDE_LLM_ID,
            "languageCode": persona.get("languageCode") or "en",
            "skipGreeting": True,
        }
        for key in ("avatarModel", "voiceDetectionOptions", "voiceGenerationOptions"):
            value = persona.get(key)
            if value not in (None, "", {}, []):
                config[key] = value

        self._resolved_persona_config = config
        return dict(config)

    async def create_session_token(self) -> str:
        if not self.settings.anam_ready:
            raise ProviderError("Anam configuration is incomplete")

        try:
            async with httpx.AsyncClient(timeout=15.0, transport=self._transport) as client:
                persona_config = await self._client_persona_config(client)
                response = await client.post(
                    f"{self.settings.anam_api_base_url.rstrip('/')}/v1/auth/session-token",
                    headers={
                        "Authorization": f"Bearer {self.settings.anam_api_key}",
                        "Content-Type": "application/json",
                    },
                    json={"personaConfig": persona_config},
                )
                response.raise_for_status()
                data = response.json()
        except ProviderError:
            raise
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            raise ProviderError("The realtime persona service could not create a session") from exc

        token = data.get("sessionToken")
        if not isinstance(token, str) or not token:
            raise ProviderError("The realtime persona service returned an invalid session token")
        return token
