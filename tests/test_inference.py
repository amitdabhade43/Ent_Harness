import json

import httpx
import pytest

from harness.inference.credentials import CredentialResolutionError, EnvironmentCredentialResolver
from harness.inference.models import ChatMessage, ModelProviderConfig
from harness.inference.providers import HttpChatProvider, ModelProviderError


class FakeCredentials:
    async def resolve(self, credential_ref, *, tenant_id):
        assert tenant_id == "tenant-a"
        return "test-secret" if credential_ref else None


def messages():
    return [
        ChatMessage(role="system", content="Return a concise answer."),
        ChatMessage(role="user", content="List managed devices."),
    ]


@pytest.mark.asyncio
async def test_foundry_local_uses_openai_compatible_chat_endpoint_without_cloud_credentials():
    seen = {}

    async def handler(request):
        seen["url"] = str(request.url)
        seen["headers"] = dict(request.headers)
        seen["body"] = json.loads(request.read().decode())
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "There are three devices."}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 7},
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = HttpChatProvider(FakeCredentials(), client=client)
    result = await provider.complete(
        tenant_id="tenant-a",
        config=ModelProviderConfig(
            provider_id="local-model",
            provider_type="foundry_local",
            base_url="http://localhost:5273/v1",
            model_name="qwen-local",
        ),
        messages=messages(),
    )

    assert seen["url"] == "http://localhost:5273/v1/chat/completions"
    assert "authorization" not in seen["headers"]
    assert seen["body"]["model"] == "qwen-local"
    assert result.content == "There are three devices."
    assert result.input_tokens == 12
    assert result.output_tokens == 7
    await client.aclose()


@pytest.mark.asyncio
async def test_ollama_uses_native_api_and_json_mode():
    seen = {}

    async def handler(request):
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.read().decode())
        return httpx.Response(
            200,
            json={
                "message": {"content": '{"intent":"list_devices"}'},
                "prompt_eval_count": 10,
                "eval_count": 5,
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = HttpChatProvider(FakeCredentials(), client=client)
    result = await provider.complete(
        tenant_id="tenant-a",
        config=ModelProviderConfig(
            provider_id="ollama",
            provider_type="ollama",
            base_url="http://127.0.0.1:11434",
            model_name="qwen3",
        ),
        messages=messages(),
        json_mode=True,
    )

    assert seen["url"] == "http://127.0.0.1:11434/api/chat"
    assert seen["body"]["format"] == "json"
    assert result.content == '{"intent":"list_devices"}'
    await client.aclose()


@pytest.mark.asyncio
async def test_anthropic_uses_api_key_header_and_normalizes_text_blocks():
    seen = {}

    async def handler(request):
        seen["url"] = str(request.url)
        seen["headers"] = dict(request.headers)
        seen["body"] = json.loads(request.read().decode())
        return httpx.Response(
            200,
            json={
                "content": [{"type": "text", "text": '{"intent":"inventory"}'}],
                "usage": {"input_tokens": 20, "output_tokens": 8},
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = HttpChatProvider(FakeCredentials(), client=client)
    result = await provider.complete(
        tenant_id="tenant-a",
        config=ModelProviderConfig(
            provider_id="anthropic",
            provider_type="anthropic",
            base_url="https://api.anthropic.com",
            model_name="claude-model",
            credential_ref="env://ANTHROPIC_API_KEY",
        ),
        messages=messages(),
        json_mode=True,
    )

    assert seen["url"] == "https://api.anthropic.com/v1/messages"
    assert seen["headers"]["x-api-key"] == "test-secret"
    assert "system" in seen["body"]
    assert result.content == '{"intent":"inventory"}'
    assert result.input_tokens == 20
    await client.aclose()


@pytest.mark.asyncio
async def test_provider_error_does_not_expose_response_body_or_credentials():
    secret = "sensitive-provider-token"
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(403, text=f"Denied for {secret}")
        )
    )
    provider = HttpChatProvider(FakeCredentials(), client=client)
    with pytest.raises(ModelProviderError) as error:
        await provider.complete(
            tenant_id="tenant-a",
            config=ModelProviderConfig(
                provider_id="hosted",
                provider_type="openai",
                base_url="https://api.openai.com/v1",
                model_name="model",
                credential_ref="env://MODEL_KEY",
            ),
            messages=messages(),
        )
    assert secret not in str(error.value)
    await client.aclose()


@pytest.mark.asyncio
async def test_environment_credential_resolver_only_accepts_explicit_env_references(monkeypatch):
    monkeypatch.setenv("ENT_HARNESS_TEST_MODEL_KEY", "local-test-value")
    resolver = EnvironmentCredentialResolver()
    assert await resolver.resolve("env://ENT_HARNESS_TEST_MODEL_KEY", tenant_id="tenant-a") == "local-test-value"
    with pytest.raises(CredentialResolutionError):
        await resolver.resolve("secret://tenant-a/openai", tenant_id="tenant-a")


def test_model_endpoint_rejects_nonlocal_plain_http_and_embedded_credentials():
    with pytest.raises(ValueError):
        ModelProviderConfig(
            provider_id="hosted",
            provider_type="openai",
            base_url="http://api.example.com/v1",
            model_name="model",
        )
    with pytest.raises(ValueError):
        ModelProviderConfig(
            provider_id="hosted",
            provider_type="openai",
            base_url="https://user:password@api.example.com/v1",
            model_name="model",
        )
