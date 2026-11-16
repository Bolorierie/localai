"""
Choosing the AI (local Ollama model or Gemini), saving the Google key safely, and the
Gemini connection (OpenAI-compatible streaming with tool calls). No real network is used.
"""

import asyncio
import json

import httpx
import pytest

from backend import agent, keys, providers
from fakes import text_reply

KEY = "AIzaSyTEST-not-a-real-key-123456789"


def sse(*chunks):
    return "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"


def collect(generator):
    async def run():
        return [item async for item in generator]
    return asyncio.run(run())


@pytest.fixture
def google(monkeypatch):
    """A fake Google endpoint: records requests and replays queued responses."""
    requests, responses = [], []

    def handle(request):
        requests.append(request)
        return responses.pop(0)(request) if responses else httpx.Response(500)

    monkeypatch.setattr(providers, "_transport", httpx.MockTransport(handle))
    providers._model_cache.clear()
    return requests, responses


# --------------------------------------------------
# API keys
# --------------------------------------------------

def test_key_is_saved_but_never_sent_back(client):
    response = client.put("/settings/keys/google", json={"key": KEY})

    assert response.status_code == 200
    body = response.text
    assert KEY not in body
    assert response.json()["keys"]["google"] == {"set": True, "source": "saved", "hint": "…6789"}
    assert keys.get("google") == KEY


def test_bad_keys_are_refused(client):
    assert client.put("/settings/keys/google", json={"key": "short"}).status_code == 400
    assert client.put("/settings/keys/google", json={"key": "has spaces in it which is wrong"}).status_code == 400
    assert client.put("/settings/keys/openai", json={"key": KEY}).status_code == 400


def test_gemini_needs_a_key_and_removing_it_goes_back_to_local(client):
    refused = client.put("/settings", json={"provider": "gemini", "model": "gemini-2.5-flash"})
    assert refused.status_code == 400 and "key" in refused.json()["detail"]

    client.put("/settings/keys/google", json={"key": KEY})
    chosen = client.put("/settings", json={"provider": "gemini", "model": "gemini-2.5-flash"}).json()
    assert (chosen["provider"], chosen["model"], chosen["label"], chosen["local"]) == (
        "gemini", "gemini-2.5-flash", "Gemini 2.5 Flash", False,
    )
    health = client.get("/health").json()
    assert health["label"] == "Gemini 2.5 Flash" and health["local"] is False

    after = client.delete("/settings/keys/google").json()
    assert after["provider"] == "ollama" and after["local"] is True
    assert after["keys"]["google"]["set"] is False


def test_switching_local_models(client):
    chosen = client.put("/settings", json={"provider": "ollama", "model": "qwen3:8b"}).json()
    assert (chosen["model"], chosen["label"]) == ("qwen3:8b", "Qwen3 8B")
    reset = client.put("/settings", json={"provider": "ollama"}).json()
    assert reset["model"] == agent.MODEL  # back to the .env default


# --------------------------------------------------
# Model list
# --------------------------------------------------

def test_model_list_combines_ollama_and_gemini(client, monkeypatch, google):
    async def installed():
        return [{"name": "qwen3.5:9b", "size": 6_600_000_000}, {"name": "qwen3:8b", "size": 5_200_000_000}]

    monkeypatch.setattr(agent, "list_ollama_models", installed)
    _, responses = google
    responses.append(lambda r: httpx.Response(200, json={"data": [
        {"id": "models/gemini-2.5-flash"}, {"id": "models/gemini-2.5-pro"},
        {"id": "models/text-embedding-004"}, {"id": "models/gemini-2.5-flash-preview-tts"},
    ]}))
    client.put("/settings/keys/google", json={"key": KEY})

    result = client.get("/models").json()

    listed = [(o["provider"], o["id"], o["label"], o["local"], o["detail"]) for o in result["options"]]
    assert ("ollama", "qwen3.5:9b", "Qwen3.5 9B", True, "6.6 GB") in listed
    assert ("gemini", "gemini-2.5-pro", "Gemini 2.5 Pro", False, None) in listed
    assert not any("embedding" in o[1] or "tts" in o[1] for o in listed)
    assert result["problems"] == []


def test_model_list_explains_problems(client, monkeypatch, google):
    async def down():
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(agent, "list_ollama_models", down)
    _, responses = google
    responses.append(lambda r: httpx.Response(400, json=[{"error": {"message": "API key not valid"}}]))
    responses.append(lambda r: httpx.Response(403, json={"error": {"message": "API key not valid"}}))
    client.put("/settings/keys/google", json={"key": KEY})

    result = client.get("/models").json()

    assert any("Ollama is not reachable" in p for p in result["problems"])
    assert any("Google rejected the API key" in p for p in result["problems"])  # Google answers 400 for a bad key
    assert len(result["problems"]) == 2
    assert result["current"]["provider"] == "ollama"  # still listed so the picker shows it


# --------------------------------------------------
# Gemini streaming and tool calls
# --------------------------------------------------

def test_gemini_streams_text_and_assembles_tool_calls(google):
    requests, responses = google
    responses.append(lambda r: httpx.Response(200, text=sse(
        {"choices": [{"delta": {"content": "Let me "}}]},
        {"choices": [{"delta": {"content": "check."}}]},
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "call_a", "function": {"name": "web_search", "arguments": '{"que'}}]}}]},
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": 'ry": "UB weather"}'}}]}}]},
    ), headers={"content-type": "text/event-stream"}))

    items = collect(providers.openai_stream(providers.GEMINI_BASE_URL, KEY, "gemini-2.5-flash",
                                            [{"role": "user", "content": "weather?"}], [{"type": "function"}]))

    assert items[:2] == [("content", "Let me "), ("content", "check.")]
    assert items[-1][1]["tool_calls"] == [{"id": "call_a", "function": {"name": "web_search", "arguments": {"query": "UB weather"}}}]
    sent = json.loads(requests[0].content)
    assert requests[0].headers["authorization"] == f"Bearer {KEY}"
    assert sent["model"] == "gemini-2.5-flash" and sent["stream"] is True


def test_messages_are_converted_with_matching_tool_call_ids():
    converted = providers.to_openai_messages([
        {"role": "system", "content": "rules"},
        {"role": "user", "content": "q"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "call_1", "function": {"name": "web_search", "arguments": {"query": "x"}}},
            {"function": {"name": "read_webpage", "arguments": {"url": "https://example.com"}}},
        ]},
        {"role": "tool", "tool_name": "web_search", "tool_call_id": "call_1", "content": "results"},
        # the second call never ran (step limit): it still needs an answer
        {"role": "user", "content": "next"},
    ])

    assistant = converted[2]
    assert assistant["tool_calls"][0]["function"]["arguments"] == '{"query": "x"}'
    second_id = assistant["tool_calls"][1]["id"]
    assert converted[3] == {"role": "tool", "tool_call_id": "call_1", "content": "results"}
    assert converted[4] == {"role": "tool", "tool_call_id": second_id, "content": "Not run."}
    assert converted[5]["role"] == "user"


def test_rejected_key_is_explained_in_the_chat(client, conversation, google):
    client.put("/settings/keys/google", json={"key": KEY})
    client.put("/settings", json={"provider": "gemini", "model": "gemini-2.5-flash"})
    _, responses = google
    responses.append(lambda r: httpx.Response(403, json=[{"error": {"message": "API key not valid"}}]))

    response = client.post(f"/conversations/{conversation}/messages", json={"content": "hi"})

    assert response.status_code == 502
    assert "rejected the API key" in response.json()["detail"]
    assert client.get(f"/conversations/{conversation}/messages").json() == []


def test_chat_uses_the_chosen_local_model(client, conversation, ollama):
    client.put("/settings", json={"provider": "ollama", "model": "qwen3:8b"})
    ollama.queue(text_reply("Hi"))

    client.post(f"/conversations/{conversation}/messages", json={"content": "hello"})

    assert ollama.requests[0]["model"] == "qwen3:8b"


def test_model_labels():
    assert providers.model_label("ollama", "qwen3.5:9b") == "Qwen3.5 9B"
    assert providers.model_label("gemini", "gemini-2.5-flash-lite") == "Gemini 2.5 Flash Lite"
    assert providers.model_label("gemini", "gemini-3-pro-preview") == "Gemini 3 Pro Preview"
