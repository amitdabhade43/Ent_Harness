"""HTTP inference adapters for local and hosted chat-completion providers."""

from typing import Any
from urllib.parse import quote, urlencode

import httpx

from harness.inference.credentials import CredentialResolutionError, CredentialResolver
from harness.inference.models import ChatMessage, ModelCompletion, ModelProviderConfig


class ModelProviderError(RuntimeError):
    """Sanitized model-provider failure; response bodies and credentials are not exposed."""


class HttpChatProvider:
    """Call one configured provider using a fixed endpoint and normalized response."""

    def __init__(
        self,
        credentials: CredentialResolver,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._credentials = credentials
        self._client = client or httpx.AsyncClient()
        self._owns_client = client is None

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def complete(
        self,
        *,
        tenant_id: str,
        config: ModelProviderConfig,
        messages: list[ChatMessage],
        json_mode: bool = False,
    ) -> ModelCompletion:
        if not messages:
            raise ValueError("At least one chat message is required.")
        if sum(len(message.content) for message in messages) > 48000:
            raise ValueError("The combined prompt exceeds the configured limit.")

        settings = config.settings_json
        timeout = _bounded_number(settings.get("timeout_seconds", 45), 1, 120, "timeout_seconds")
        temperature = _bounded_number(settings.get("temperature", 0.1), 0, 2, "temperature")
        max_tokens = _bounded_int(settings.get("max_tokens", 1200), 1, 8192, "max_tokens")

        try:
            credential = await self._credentials.resolve(config.credential_ref, tenant_id=tenant_id)
        except CredentialResolutionError as exc:
            raise ModelProviderError(str(exc)) from exc
        except Exception as exc:
            raise ModelProviderError("Model credential resolution failed.") from exc

        provider_type = config.provider_type
        if provider_type in {"openai", "azure_openai", "anthropic"} and not credential:
            raise ModelProviderError("The configured hosted model provider has no resolved credential.")

        if provider_type == "anthropic":
            url, headers, body = self._anthropic_request(
                config, messages, credential, temperature, max_tokens, json_mode
            )
        elif provider_type == "ollama":
            url, headers, body = self._ollama_request(
                config, messages, credential, temperature, json_mode
            )
        else:
            url, headers, body = self._openai_request(
                config, messages, credential, temperature, max_tokens, json_mode
            )

        try:
            response = await self._client.post(url, headers=headers, json=body, timeout=timeout)
        except httpx.TimeoutException as exc:
            raise ModelProviderError("Model provider request timed out.") from exc
        except httpx.HTTPError as exc:
            raise ModelProviderError("Model provider transport failed.") from exc

        if response.is_error:
            raise ModelProviderError(f"Model provider rejected the request (HTTP {response.status_code}).")
        try:
            payload = response.json()
        except ValueError as exc:
            raise ModelProviderError("Model provider returned a non-JSON response.") from exc
        if not isinstance(payload, dict):
            raise ModelProviderError("Model provider returned an unexpected response shape.")

        content, input_tokens, output_tokens = _extract_response(provider_type, payload)
        if not content.strip():
            raise ModelProviderError("Model provider returned an empty completion.")
        return ModelCompletion(
            provider_id=config.provider_id,
            model_name=config.model_name,
            content=content,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )

    @staticmethod
    def _openai_request(
        config: ModelProviderConfig,
        messages: list[ChatMessage],
        credential: str | None,
        temperature: float,
        max_tokens: int,
        json_mode: bool,
    ) -> tuple[str, dict[str, str], dict[str, Any]]:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if credential:
            headers["Authorization"] = f"Bearer {credential}"
        if config.provider_type == "azure_openai":
            api_version = config.settings_json.get("api_version")
            if not isinstance(api_version, str) or not api_version.strip():
                raise ModelProviderError("Azure OpenAI provider requires settings_json.api_version.")
            url = (
                f"{config.base_url}/openai/deployments/{quote(config.model_name, safe='')}"
                f"/chat/completions?{urlencode({'api-version': api_version})}"
            )
            headers.pop("Authorization", None)
            headers["api-key"] = credential or ""
        else:
            url = f"{config.base_url}/chat/completions"
        body: dict[str, Any] = {
            "model": config.model_name,
            "messages": [message.model_dump() for message in messages],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        return url, headers, body

    @staticmethod
    def _ollama_request(
        config: ModelProviderConfig,
        messages: list[ChatMessage],
        credential: str | None,
        temperature: float,
        json_mode: bool,
    ) -> tuple[str, dict[str, str], dict[str, Any]]:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if credential:
            headers["Authorization"] = f"Bearer {credential}"
        body: dict[str, Any] = {
            "model": config.model_name,
            "messages": [message.model_dump() for message in messages],
            "stream": False,
            "options": {"temperature": temperature},
        }
        if json_mode:
            body["format"] = "json"
        return f"{config.base_url}/api/chat", headers, body

    @staticmethod
    def _anthropic_request(
        config: ModelProviderConfig,
        messages: list[ChatMessage],
        credential: str | None,
        temperature: float,
        max_tokens: int,
        json_mode: bool,
    ) -> tuple[str, dict[str, str], dict[str, Any]]:
        system_messages = [item.content for item in messages if item.role == "system"]
        conversational = [
            {"role": item.role, "content": item.content}
            for item in messages
            if item.role != "system"
        ]
        if json_mode:
            system_messages.append("Return only one valid JSON object. Do not use Markdown fences.")
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "x-api-key": credential or "",
            "anthropic-version": str(config.settings_json.get("anthropic_version", "2023-06-01")),
        }
        body: dict[str, Any] = {
            "model": config.model_name,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": conversational,
        }
        if system_messages:
            body["system"] = "\n\n".join(system_messages)
        return f"{config.base_url}/v1/messages", headers, body


def _bounded_number(value: Any, minimum: float, maximum: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not minimum <= value <= maximum:
        raise ModelProviderError(f"Provider setting '{name}' is outside its allowed range.")
    return float(value)


def _bounded_int(value: Any, minimum: int, maximum: int, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise ModelProviderError(f"Provider setting '{name}' is outside its allowed range.")
    return value


def _extract_response(
    provider_type: str, payload: dict[str, Any]
) -> tuple[str, int | None, int | None]:
    if provider_type == "ollama":
        message = payload.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        return (
            content if isinstance(content, str) else "",
            _optional_int(payload.get("prompt_eval_count")),
            _optional_int(payload.get("eval_count")),
        )
    if provider_type == "anthropic":
        blocks = payload.get("content")
        text_blocks = [
            block.get("text")
            for block in blocks
            if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str)
        ] if isinstance(blocks, list) else []
        usage = payload.get("usage", {})
        usage = usage if isinstance(usage, dict) else {}
        return (
            "\n".join(text_blocks),
            _optional_int(usage.get("input_tokens")),
            _optional_int(usage.get("output_tokens")),
        )

    choices = payload.get("choices")
    message = choices[0].get("message") if isinstance(choices, list) and choices and isinstance(choices[0], dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    usage = payload.get("usage", {})
    usage = usage if isinstance(usage, dict) else {}
    return (
        content if isinstance(content, str) else "",
        _optional_int(usage.get("prompt_tokens")),
        _optional_int(usage.get("completion_tokens")),
    )


def _optional_int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None
