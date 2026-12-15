import os
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, patch
import pytest

from services.ai.grok_client import GrokClient, DEFAULT_GROK_MODEL, DEFAULT_XAI_BASE_URL


@pytest.fixture(autouse=True)
def clean_grok_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GROK_API_KEY", raising=False)
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    monkeypatch.delenv("GROK_MODEL", raising=False)
    monkeypatch.delenv("XAI_MODEL", raising=False)
    monkeypatch.delenv("GROK_BASE_URL", raising=False)
    monkeypatch.delenv("XAI_BASE_URL", raising=False)


def test_grok_client_unconfigured_without_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    client = GrokClient()
    assert client.is_configured is False
    assert client.api_key == ""
    assert client.model == DEFAULT_GROK_MODEL
    assert client.base_url == DEFAULT_XAI_BASE_URL


def test_grok_client_configured_with_key() -> None:
    client = GrokClient(api_key="xai-test-key-123")
    assert client.is_configured is True
    assert client.api_key == "xai-test-key-123"
    assert client.model == DEFAULT_GROK_MODEL
    assert client.base_url == DEFAULT_XAI_BASE_URL


def test_grok_client_reads_env_vars(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROK_API_KEY", "env-key-456")
    monkeypatch.setenv("GROK_MODEL", "grok-beta")
    monkeypatch.setenv("GROK_BASE_URL", "https://custom.x.ai/v1")

    client = GrokClient()
    assert client.is_configured is True
    assert client.api_key == "env-key-456"
    assert client.model == "grok-beta"
    assert client.base_url == "https://custom.x.ai/v1"


@pytest.mark.asyncio
async def test_generate_chat_reply_returns_none_when_unconfigured() -> None:
    client = GrokClient(api_key="")
    reply = await client.generate_chat_reply([{"role": "user", "content": "Hi"}])
    assert reply is None


@pytest.mark.asyncio
async def test_generate_chat_reply_success() -> None:
    client = GrokClient(api_key="test-key")

    mock_choice = SimpleNamespace(message=SimpleNamespace(content="  Merhaba ben Grok!  "))
    mock_response = SimpleNamespace(choices=[mock_choice])
    mock_create = AsyncMock(return_value=mock_response)

    client._client = cast(Any, SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=mock_create))
    ))

    result = await client.generate_chat_reply(
        [{"role": "user", "content": "Selam"}],
        temperature=0.8,
        max_tokens=100,
    )

    assert result == "Merhaba ben Grok!"
    mock_create.assert_awaited_once_with(
        model=DEFAULT_GROK_MODEL,
        messages=[{"role": "user", "content": "Selam"}],
        temperature=0.8,
        max_tokens=100,
        stream=False,
    )


@pytest.mark.asyncio
async def test_generate_chat_reply_handles_api_exception() -> None:
    client = GrokClient(api_key="test-key")
    mock_create = AsyncMock(side_effect=RuntimeError("API Connection failed"))

    client._client = cast(Any, SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=mock_create))
    ))

    result = await client.generate_chat_reply([{"role": "user", "content": "Selam"}])
    assert result is None


@pytest.mark.asyncio
async def test_generate_reply_packages_system_and_context_messages() -> None:
    client = GrokClient(api_key="test-key")

    mock_choice = SimpleNamespace(message=SimpleNamespace(content="Grok yanıtı"))
    mock_create = AsyncMock(return_value=SimpleNamespace(choices=[mock_choice]))

    client._client = cast(Any, SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=mock_create))
    ))

    result = await client.generate_reply(
        system_prompt="Sen Asil Baron'sun.",
        user_text="Nasılsın?",
        context_messages=[{"role": "assistant", "content": "İyiyim."}],
    )

    assert result == "Grok yanıtı"
    assert mock_create.await_args is not None
    call_args = mock_create.await_args[1]
    expected_messages = [
        {"role": "system", "content": "Sen Asil Baron'sun."},
        {"role": "assistant", "content": "İyiyim."},
        {"role": "user", "content": "Nasılsın?"},
    ]
    assert call_args["messages"] == expected_messages


@pytest.mark.asyncio
async def test_generate_response_alias() -> None:
    client = GrokClient(api_key="test-key")

    mock_choice = SimpleNamespace(message=SimpleNamespace(content="Grok yanıtı"))
    mock_create = AsyncMock(return_value=SimpleNamespace(choices=[mock_choice]))

    client._client = cast(Any, SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=mock_create))
    ))

    result = await client.generate_response(
        prompt="Nasılsın?",
        system_prompt="Sen Asil Baron'sun.",
    )

    assert result == "Grok yanıtı"
    assert mock_create.await_args is not None
    call_args = mock_create.await_args[1]
    assert call_args["messages"] == [
        {"role": "system", "content": "Sen Asil Baron'sun."},
        {"role": "user", "content": "Nasılsın?"},
    ]


@pytest.mark.asyncio
async def test_generate_reply_with_user_message_alias() -> None:
    client = GrokClient(api_key="test-key")

    mock_choice = SimpleNamespace(message=SimpleNamespace(content="Grok yanıtı"))
    mock_create = AsyncMock(return_value=SimpleNamespace(choices=[mock_choice]))

    client._client = cast(Any, SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=mock_create))
    ))

    result = await client.generate_reply(
        system_prompt="Sen Business Asistanısın.",
        user_message="Merhaba",
    )

    assert result == "Grok yanıtı"
    assert mock_create.await_args is not None
    call_args = mock_create.await_args[1]
    assert call_args["messages"] == [
        {"role": "system", "content": "Sen Business Asistanısın."},
        {"role": "user", "content": "Merhaba"},
    ]

