from abc import abstractmethod
from typing import AsyncIterator

from inference.core.types import LLMResponseChunk
from inference.plugins.base import CyberVersePlugin


class LLMPlugin(CyberVersePlugin):
    supports_images = False

    @abstractmethod
    async def generate_stream(
        self, messages: list[dict], language: str = ""
    ) -> AsyncIterator[LLMResponseChunk]:
        """Stream an LLM completion.

        ``language`` is the session-pinned reply language ("zh"/"yue"/"en");
        plugins that proxy a language-aware backend forward it (Spec 17 BE-2).
        """
