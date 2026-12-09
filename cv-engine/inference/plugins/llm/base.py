from abc import abstractmethod
from typing import AsyncIterator

from inference.core.types import LLMResponseChunk
from inference.plugins.base import CyberVersePlugin


class LLMPlugin(CyberVersePlugin):
    supports_images = False

    @abstractmethod
    async def generate_stream(
        self, messages: list[dict], language: str = "", session_id: str = ""
    ) -> AsyncIterator[LLMResponseChunk]:
        """Stream an LLM completion.

        ``language`` is the session-pinned reply language ("zh"/"yue"/"en");
        plugins that proxy a language-aware backend forward it (Spec 17 BE-2).
        ``session_id`` is the engine session key; plugins that proxy the Minna
        Brain forward it so one conversation maps to one brain dialogue state
        (Spec 19). Empty means the caller has no session.
        """
