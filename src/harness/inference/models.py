"""Validated model-provider configuration and normalized chat messages."""

from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

ProviderType = Literal[
    "openai_compatible",
    "ollama",
    "azure_openai",
    "openai",
    "anthropic",
    "foundry_local",
]


class ChatMessage(BaseModel):
    """A bounded plain-text chat message; tool-call payloads are intentionally absent."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    role: Literal["system", "user", "assistant"]
    content: str = Field(min_length=1, max_length=16000)


class ModelProviderConfig(BaseModel):
    """Tenant-owned provider metadata loaded from the administration database."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    provider_id: str = Field(min_length=3, max_length=128)
    provider_type: ProviderType
    base_url: str = Field(min_length=8, max_length=1024)
    model_name: str = Field(min_length=1, max_length=160)
    credential_ref: str | None = None
    settings_json: dict[str, Any] = Field(default_factory=dict)

    @field_validator("base_url")
    @classmethod
    def validate_base_url(cls, value: str) -> str:
        parsed = urlsplit(value)
        local_hosts = {"localhost", "127.0.0.1", "::1", "host.docker.internal"}
        secure = parsed.scheme == "https" and bool(parsed.netloc)
        local = (
            parsed.scheme == "http"
            and parsed.hostname in local_hosts
            and parsed.port is not None
        )
        if (
            not (secure or local)
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("Model endpoint must be an HTTPS URL or an explicit local HTTP endpoint.")
        return value.rstrip("/")


class ModelCompletion(BaseModel):
    """Provider-neutral inference result. Credential material is never included."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    provider_id: str
    model_name: str
    content: str
    input_tokens: int | None = None
    output_tokens: int | None = None
