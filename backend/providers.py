"""
Cloud AI models, through the OpenAI-compatible chat API that Google AI Studio offers for
Gemini. The stream yields the same pieces as agent.ollama_stream, so the agent loop, tools
and approvals work the same whichever model is chosen.

Privacy: with a cloud model, every message in the conversation and every tool result the
assistant reads (file text, search results, photo names) is sent to that provider.
"""

import json
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
TIMEOUT_SECONDS = 120.0

# Tests replace this with httpx.MockTransport.
_transport: httpx.AsyncBaseTransport | None = None

PROVIDERS = {
    "ollama": {"name": "On this PC (Ollama)", "local": True, "key": None},
    "gemini": {"name": "Google Gemini (cloud)", "local": False, "key": "google"},
}


class ProviderError(Exception):
    """A problem with the cloud model the user should see, e.g. a rejected key."""


def model_label(provider: str, model: str) -> str:
    """'qwen3.5:9b' -> 'Qwen3.5 9B', 'gemini-2.5-flash' -> 'Gemini 2.5 Flash'."""
    if provider == "gemini":
        words = model.replace("models/", "").split("-")
        return " ".join(w if any(c.isdigit() for c in w) and "." in w else w.capitalize() for w in words)
    name, _, tag = model.partition(":")
    title = name[:1].upper() + name[1:]
    return f"{title} {tag.upper()}" if tag else title


def _error_message(status: int, body: str) -> str:
    detail = ""
    try:
        data = json.loads(body)
        if isinstance(data, list) and data:
            data = data[0]
        detail = (data.get("error") or {}).get("message", "") if isinstance(data, dict) else ""
    except (ValueError, AttributeError):
        detail = ""
    if status in (401, 403) or (status == 400 and "api key" in detail.lower()):
        return "Google rejected the API key. Check it in Settings → API keys."
    if status == 404:
        return "That Gemini model is not available for this key. Pick another model in Settings."
    if status == 429:
        return "Gemini's rate limit or free quota was reached. Wait a minute or pick another model."
    return f"Gemini returned an error (HTTP {status}){': ' + detail[:200] if detail else ''}."


def to_openai_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert the agent's Ollama-style messages to the OpenAI chat format (tool call ids, JSON arguments)."""
    converted: list[dict[str, Any]] = []
    pending: list[str] = []  # tool call ids still waiting for a tool message

    def close_pending() -> None:
        # Every tool call needs an answer, e.g. when the step limit stopped the rest.
        while pending:
            converted.append({"role": "tool", "tool_call_id": pending.pop(0), "content": "Not run."})

    for index, message in enumerate(messages):
        role = message.get("role")
        if role == "tool":
            call_id = message.get("tool_call_id")
            if call_id in pending:
                pending.remove(call_id)
            elif pending:
                call_id = pending.pop(0)
            else:
                continue  # a tool answer with no call: drop it
            converted.append({"role": "tool", "tool_call_id": call_id, "content": str(message.get("content", ""))})
            continue

        close_pending()
        if role == "assistant" and message.get("tool_calls"):
            calls = []
            for number, call in enumerate(message["tool_calls"]):
                function = call.get("function", {})
                arguments = function.get("arguments", {})
                call_id = call.get("id") or f"call_{index}_{number}"
                calls.append({
                    "id": call_id,
                    "type": "function",
                    "function": {
                        "name": function.get("name", ""),
                        "arguments": arguments if isinstance(arguments, str) else json.dumps(arguments),
                    },
                })
                pending.append(call_id)
            converted.append({"role": "assistant", "content": message.get("content") or None, "tool_calls": calls})
        elif message.get("images"):  # screenshots for the model to look at
            parts: list[dict[str, Any]] = [{"type": "text", "text": str(message.get("content", ""))}]
            parts += [
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image}"}}
                for image in message["images"]
            ]
            converted.append({"role": role, "content": parts})
        else:
            converted.append({"role": role, "content": str(message.get("content", ""))})
    close_pending()
    return converted


async def openai_stream(
    base_url: str, api_key: str, model: str, messages: list[dict[str, Any]], tools: list[dict] | None = None
) -> AsyncIterator[tuple[str, Any]]:
    """Yields ("content", text) pieces, then ("message", full_message) in the agent's format."""
    payload: dict[str, Any] = {"model": model, "messages": to_openai_messages(messages), "stream": True}
    if tools:
        payload["tools"] = tools

    async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, transport=_transport) as client:
        async with client.stream(
            "POST",
            f"{base_url}/chat/completions",
            json=payload,
            headers={"Authorization": f"Bearer {api_key}"},
        ) as response:
            if response.status_code >= 400:
                body = (await response.aread()).decode("utf-8", "replace")
                raise ProviderError(_error_message(response.status_code, body))

            content: list[str] = []
            calls: dict[int, dict[str, Any]] = {}
            async for line in response.aiter_lines():
                line = line.strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                chunk = json.loads(data)
                if chunk.get("error"):
                    raise ProviderError(f"Gemini reported an error: {chunk['error'].get('message', '')[:200]}")
                for choice in chunk.get("choices", []):
                    delta = choice.get("delta") or {}
                    if delta.get("content"):
                        content.append(delta["content"])
                        yield ("content", delta["content"])
                    for position, call in enumerate(delta.get("tool_calls") or []):
                        slot = calls.setdefault(call.get("index", position), {"id": None, "name": "", "arguments": ""})
                        slot["id"] = call.get("id") or slot["id"]
                        function = call.get("function") or {}
                        slot["name"] += function.get("name") or ""
                        slot["arguments"] += function.get("arguments") or ""

    tool_calls = []
    for slot in (calls[i] for i in sorted(calls)):
        try:
            arguments = json.loads(slot["arguments"]) if slot["arguments"] else {}
        except json.JSONDecodeError:
            arguments = {}
        tool_calls.append({"id": slot["id"], "function": {"name": slot["name"], "arguments": arguments}})
    yield ("message", {"role": "assistant", "content": "".join(content), "tool_calls": tool_calls})


_model_cache: dict[str, tuple[float, list[str]]] = {}


async def list_gemini_models(api_key: str) -> list[str]:
    """Chat models this key can use, e.g. ['gemini-2.5-pro', 'gemini-2.5-flash']. Cached for 10 minutes."""
    cached = _model_cache.get(api_key)
    if cached and time.time() - cached[0] < 600:
        return cached[1]
    async with httpx.AsyncClient(timeout=20.0, transport=_transport) as client:
        response = await client.get(f"{GEMINI_BASE_URL}/models", headers={"Authorization": f"Bearer {api_key}"})
    if response.status_code >= 400:
        raise ProviderError(_error_message(response.status_code, response.text))
    skip = ("embedding", "tts", "image", "audio", "live", "aqa", "learnlm", "robotics", "computer-use")
    ids = sorted(
        {
            item.get("id", "").replace("models/", "")
            for item in response.json().get("data", [])
            if item.get("id", "").replace("models/", "").startswith("gemini")
        },
        reverse=True,
    )
    models = [m for m in ids if m and not any(word in m for word in skip)]
    _model_cache[api_key] = (time.time(), models)
    return models
