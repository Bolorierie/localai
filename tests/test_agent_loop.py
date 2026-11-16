"""
Multi-step tool use, streaming, and the raw Ollama client. The agent tests use
the scripted FakeOllama; the client tests feed real NDJSON through httpx's
MockTransport.
"""

import asyncio
import json

import httpx
import pytest

from backend import agent, tools
from fakes import text_reply, tool_reply


def send(client, conversation_id, text):
    return client.post(f"/conversations/{conversation_id}/messages", json={"content": text})


def stream(client, conversation_id, text):
    with client.stream(
        "POST", f"/conversations/{conversation_id}/messages/stream", json={"content": text}
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("application/x-ndjson")
        return [json.loads(line) for line in response.iter_lines() if line]


def history(client, conversation_id):
    return client.get(f"/conversations/{conversation_id}/messages").json()


@pytest.fixture
def files(tmp_path):
    """A folder with one 2 MB file and one pair of identical files."""
    (tmp_path / "video.mp4").write_bytes(b"v" * (2 * 1024 * 1024))
    (tmp_path / "a.jpg").write_bytes(b"x" * 5000)
    (tmp_path / "a copy.jpg").write_bytes(b"x" * 5000)
    return tmp_path


# --------------------------------------------------
# Several steps in one message
# --------------------------------------------------

def test_chains_read_only_tools_then_answers(client, conversation, ollama, files):
    ollama.queue(
        tool_reply("find_large_files", directory=str(files), min_size_mb=1),
        tool_reply("find_duplicate_files", directory=str(files)),
        text_reply("One big video and one duplicate photo."),
    )

    reply = send(client, conversation, "What is filling up this folder?").json()

    assert reply["content"] == "One big video and one duplicate photo."
    assert [s["tool_name"] for s in reply["steps"]] == ["find_large_files", "find_duplicate_files"]
    assert all(s["ok"] for s in reply["steps"])
    assert "video.mp4" in reply["steps"][0]["output"]

    # The model saw both results before it answered, and could still use tools.
    last_request = ollama.requests[2]
    assert [m["role"] for m in last_request["messages"][-4:]] == ["assistant", "tool", "assistant", "tool"]
    assert last_request["tools"] is not None

    # Steps are saved with the reply.
    saved = history(client, conversation)[-1]
    assert [s["tool_name"] for s in saved["steps"]] == ["find_large_files", "find_duplicate_files"]


def test_step_limit_makes_the_model_answer(client, conversation, ollama, files, monkeypatch):
    monkeypatch.setattr(agent, "MAX_TOOL_STEPS", 2)
    ollama.queue(
        tool_reply("find_duplicate_files", directory=str(files)),
        tool_reply("find_duplicate_files", directory=str(files)),
        text_reply("Done looking."),
    )

    reply = send(client, conversation, "Keep looking").json()

    assert reply["content"] == "Done looking."
    assert len(reply["steps"]) == 2
    assert ollama.requests[1]["tools"] is not None
    assert ollama.requests[2]["tools"] is None  # no more tools on the last call


def test_failed_step_is_reported_to_the_model(client, conversation, ollama, tmp_path):
    ollama.queue(
        tool_reply("read_file", path=str(tmp_path / "nope.txt")),
        text_reply("That file does not exist."),
    )

    reply = send(client, conversation, "Read nope.txt").json()

    assert reply["steps"][0]["ok"] is False
    assert "does not exist" in ollama.requests[1]["messages"][-1]["content"]


def test_read_only_steps_then_a_change_waits_for_approval(client, conversation, ollama, files):
    note = files / "summary.txt"
    ollama.queue(
        tool_reply("find_large_files", directory=str(files), min_size_mb=1),
        tool_reply("write_file", path=str(note), content="video.mp4 is 2 MB"),
    )

    reply = send(client, conversation, "Find big files and write them to a note").json()

    assert [s["tool_name"] for s in reply["steps"]] == ["find_large_files"]
    assert reply["action"]["status"] == "pending"
    assert reply["action"]["tool_name"] == "write_file"
    assert not note.exists()


def test_long_tool_output_is_shortened_for_the_model(client, conversation, ollama, tmp_path, monkeypatch):
    monkeypatch.setattr(agent, "TOOL_OUTPUT_FOR_MODEL_CHARS", 100)
    big = tmp_path / "big.txt"
    big.write_text("y" * 5000, encoding="utf-8")
    ollama.queue(tool_reply("read_file", path=str(big)), text_reply("It is all y."))

    send(client, conversation, "Read big.txt")

    sent = ollama.requests[1]["messages"][-1]["content"]
    assert len(sent) < 200 and sent.endswith("[... output shortened ...]")


def test_old_reasoning_is_not_sent_back_to_the_model(client, conversation, ollama):
    ollama.queue(text_reply("Answer", thinking="private plan"))
    first = send(client, conversation, "Question").json()
    assert first["content"] == "<think>private plan</think>\n\nAnswer"

    ollama.queue(text_reply("Second answer"))
    send(client, conversation, "Follow-up")

    assistant_turns = [m["content"] for m in ollama.requests[1]["messages"] if m["role"] == "assistant"]
    assert assistant_turns == ["Answer"]


@pytest.mark.parametrize(
    ("text", "reasoning", "answer"),
    [
        ("<think>plan it</think>\n\nThe answer", "plan it", "The answer"),
        ("  <think>\nplan it\n</think>The answer", "plan it", "The answer"),
        ("plan it\n</think>\n\nThe answer", "plan it", "The answer"),  # opening tag was in the prompt
        ("<think>still planning", "still planning", ""),  # never closed
        ("Just an answer", "", "Just an answer"),
        ("Use <think> tags like this", "", "Use <think> tags like this"),
    ],
)
def test_split_thinking(text, reasoning, answer):
    assert agent.split_thinking(text) == (reasoning, answer)


def test_reasoning_in_the_reply_text_is_folded_and_not_sent_back(client, conversation, ollama):
    ollama.queue(text_reply("Let me work this out step by step.\n</think>\n\nIt is 42."))
    first = send(client, conversation, "Question").json()
    assert first["content"] == "<think>Let me work this out step by step.</think>\n\nIt is 42."

    ollama.queue(text_reply("Sure."))
    send(client, conversation, "Thanks")
    assistant_turns = [m["content"] for m in ollama.requests[1]["messages"] if m["role"] == "assistant"]
    assert assistant_turns == ["It is 42."]


def test_reasoning_before_a_tool_call_is_not_sent_back(client, conversation, ollama, files):
    ollama.queue(
        {**tool_reply("find_duplicate_files", directory=str(files)), "content": "<think>which tool?</think>"},
        text_reply("One duplicate."),
    )

    send(client, conversation, "Duplicates?")

    tool_round = ollama.requests[1]["messages"][-2]
    assert tool_round["role"] == "assistant" and tool_round["content"] == ""


# --------------------------------------------------
# Streaming endpoint
# --------------------------------------------------

def test_stream_sends_text_steps_then_the_saved_message(client, conversation, ollama, files):
    ollama.queue(
        tool_reply("find_duplicate_files", directory=str(files)),
        text_reply("You have one duplicate photo."),
    )

    events = stream(client, conversation, "Duplicates?")

    types = [e["type"] for e in events]
    assert types[:2] == ["step_start", "step"]
    assert set(types[2:-1]) == {"delta"}
    assert types[-1] == "done"
    assert "".join(e["text"] for e in events if e["type"] == "delta") == "You have one duplicate photo."

    done = events[-1]["message"]
    assert done["content"] == "You have one duplicate photo."
    assert done["steps"][0]["tool_name"] == "find_duplicate_files"
    assert [m["role"] for m in history(client, conversation)] == ["user", "assistant"]


def test_stream_error_is_an_event_and_saves_nothing(client, conversation, ollama):
    ollama.queue(httpx.ConnectError("Ollama is down"))

    events = stream(client, conversation, "Hello")

    assert events == [{
        "type": "error",
        "status": 502,
        "detail": "Could not connect to Ollama. Check that Ollama is running.",
    }]
    assert history(client, conversation) == []


def test_stream_proposal_ends_with_pending_action(client, conversation, ollama, tmp_path):
    ollama.queue(tool_reply("run_command", command="Get-Date"))

    events = stream(client, conversation, "What time is it? Use a command.")

    assert events[-1]["type"] == "done"
    assert events[-1]["message"]["action"]["status"] == "pending"


def test_stream_unknown_conversation_is_404(client, ollama):
    response = client.post("/conversations/999/messages/stream", json={"content": "Hi"})
    assert response.status_code == 404


# --------------------------------------------------
# Raw Ollama client (NDJSON over HTTP)
# --------------------------------------------------

def ndjson(*chunks):
    return "".join(json.dumps(c) + "\n" for c in chunks).encode()


def collect(generator):
    async def run():
        return [item async for item in generator]
    return asyncio.run(run())


@pytest.fixture
def ollama_http(monkeypatch):
    """Route agent.ollama_stream through a handler; returns the list of request payloads."""
    requests = []
    handlers = []

    def handle(request):
        requests.append(json.loads(request.content))
        return handlers.pop(0)(request)

    monkeypatch.setattr(agent, "_transport", httpx.MockTransport(handle))
    monkeypatch.setattr(agent, "_send_think", True)
    return requests, handlers


def test_client_streams_text_and_collects_tool_calls(ollama_http):
    requests, handlers = ollama_http
    call = {"function": {"name": "get_downloads_status", "arguments": {}}}
    handlers.append(lambda r: httpx.Response(200, content=ndjson(
        {"message": {"role": "assistant", "content": "Let me "}, "done": False},
        {"message": {"role": "assistant", "content": "check."}, "done": False},
        {"message": {"role": "assistant", "content": "", "tool_calls": [call]}, "done": False},
        {"message": {"role": "assistant", "content": ""}, "done": True},
    )))

    items = collect(agent.ollama_stream([{"role": "user", "content": "hi"}], tools.TOOLS))

    assert items[:2] == [("content", "Let me "), ("content", "check.")]
    kind, message = items[-1]
    assert kind == "message"
    assert message["content"] == "Let me check."
    assert message["tool_calls"] == [call]
    assert requests[0]["stream"] is True
    assert requests[0]["think"] is agent.THINKING
    assert requests[0]["model"] == agent.MODEL


def test_client_retries_without_think_for_models_that_reject_it(ollama_http):
    requests, handlers = ollama_http
    handlers.append(lambda r: httpx.Response(400, json={"error": "\"qwen2.5\" does not support thinking"}))
    handlers.append(lambda r: httpx.Response(200, content=ndjson(
        {"message": {"role": "assistant", "content": "Hi"}, "done": True},
    )))

    items = collect(agent.ollama_stream([{"role": "user", "content": "hi"}]))

    assert items[-1][1]["content"] == "Hi"
    assert "think" in requests[0] and "think" not in requests[1]


def test_client_reports_missing_model(ollama_http):
    _, handlers = ollama_http
    handlers.append(lambda r: httpx.Response(404, json={"error": "model \"qwen3.5:9b\" not found, try pulling it first"}))

    with pytest.raises(agent.ModelNotInstalledError):
        collect(agent.ollama_stream([{"role": "user", "content": "hi"}]))


def test_client_raises_errors_sent_mid_stream(ollama_http):
    _, handlers = ollama_http
    handlers.append(lambda r: httpx.Response(200, content=ndjson(
        {"message": {"role": "assistant", "content": "Partial"}, "done": False},
        {"error": "out of memory"},
    )))

    with pytest.raises(agent.OllamaError, match="out of memory"):
        collect(agent.ollama_stream([{"role": "user", "content": "hi"}]))
