from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["development", "test", "production"] = "development"
    provider_mode: Literal["auto", "mock", "anam"] = "auto"
    public_origin: str = "http://localhost:8080"

    admin_password: str = "demo-access"
    admin_password_hash: str = ""
    admin_session_ttl_minutes: int = 120

    anam_api_key: str = ""
    anam_persona_id: str = ""
    anam_avatar_id: str = ""
    anam_voice_id: str = ""
    anam_llm_id: str = ""
    anam_api_base_url: str = "https://api.anam.ai"
    anam_custom_llm_shared_secret: str = ""
    anam_custom_llm_relay_only: bool = True

    llm_api_key: str = ""
    llm_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    llm_model: str = "qwen3.6-plus"

    doctor_name: str = "Dr. Minna"

    livekit_url: str = ""
    livekit_api_key: str = ""
    livekit_api_secret: str = ""
    voice_room_ttl_minutes: int = Field(default=15, ge=1, le=120)

    minimax_api_key: str = ""
    minimax_key_yue: str = ""
    minimax_voice_zh_en: str = "minna_cn_clone02"
    minimax_voice_yue: str = "minna_yue_clone01"
    minimax_tts_model: str = "speech-2.8-hd"
    dashscope_api_key: str = ""
    asr_silence_ms: int = Field(default=1000, ge=200, le=3000)

    database_url: str = "sqlite:///./data/app.db"
    placeholder_media_dir: str = "./data/placeholder-media"
    video_media_dir: str = "./data/video-media"
    log_path: str = "./logs/app.jsonl"
    dev_raw_turn_log_enabled: bool = False
    dev_raw_turn_log_path: str = "./logs/raw-turns.jsonl"
    dev_raw_turn_log_max_bytes: int = Field(default=1_048_576, ge=65_536)
    dev_raw_turn_log_backup_count: int = Field(default=2, ge=1, le=10)
    rag_top_k: int = Field(default=3, ge=1, le=10)
    rag_min_score: float = Field(default=0.42, ge=0, le=1)
    rag_min_margin: float = Field(default=0.03, ge=0, le=1)
    rag_semantic_weight: float = Field(default=0.72, ge=0, le=1)
    rag_embedding_mode: Literal["fastembed", "hash"] = "fastembed"
    rag_embedding_model: str = "BAAI/bge-small-en-v1.5"
    rag_embedding_cache_dir: str = "./data/fastembed-cache"
    intent_router_enabled: bool = True
    session_ttl_minutes: int = Field(default=10, ge=2, le=60)
    round_duration_seconds: int = Field(default=300, ge=60, le=900)

    @property
    def voice_ready(self) -> bool:
        """Live voice is carried by the LiveKit worker; only LiveKit config is
        needed on the backend side because worker keys stay worker-side."""
        return bool(
            self.livekit_url and self.livekit_api_key and self.livekit_api_secret
        )

    @property
    def llm_thinking_body(self) -> dict[str, object]:
        """Thinking-disable body key differs per OpenAI-compatible provider."""
        if "dashscope" in self.llm_base_url:
            return {"enable_thinking": False}
        return {"thinking": {"type": "disabled"}}

    @property
    def anam_missing(self) -> list[str]:
        missing: list[str] = []
        if not self.anam_api_key:
            missing.append("ANAM_API_KEY")
        if not self.anam_persona_id:
            for name, value in (
                ("ANAM_AVATAR_ID", self.anam_avatar_id),
                ("ANAM_VOICE_ID", self.anam_voice_id),
            ):
                if not value:
                    missing.append(name)
        return missing

    @property
    def anam_ready(self) -> bool:
        return not self.anam_missing

    @property
    def avatar_mode(self) -> Literal["mock", "anam"]:
        # Browser-direct variant: live voice means the backend can mint Anam
        # session tokens and synthesize MiniMax speech; no SFU involved.
        if self.provider_mode == "mock":
            return "mock"
        return "anam" if self.anam_ready else "mock"

    @property
    def secure_cookie(self) -> bool:
        return self.public_origin.startswith("https://")


@lru_cache
def get_settings() -> Settings:
    return Settings()
