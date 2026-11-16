"""
Chat flow and approval tests. Ollama is replaced by a scripted fake, so these
run without a model. Real files are only touched inside pytest's tmp_path.
"""

import os
import shutil
import time

import httpx
import pytest

from backend import agent, tools
from fakes import text_reply, tool_reply


def send(client, conversation_id, text):
    return client.post(f"/conversations/{conversation_id}/messages", json={"content": text})


def history(client, conversation_id):
    return client.get(f"/conversations/{conversation_id}/messages").json()


# --------------------------------------------------
# Plain chat and the duplicate-message fix
# --------------------------------------------------

def test_reply_saves_one_user_and_one_assistant_message(client, conversation, ollama):
    ollama.queue(text_reply("Hi there"))

    response = send(client, conversation, "Hello")

    assert response.status_code == 200
    assert response.json()["content"] == "Hi there"
    assert response.json()["action"] is None
    assert [(m["role"], m["content"]) for m in history(client, conversation)] == [
        ("user", "Hello"),
        ("assistant", "Hi there"),
    ]


def test_failed_request_saves_nothing_and_retry_saves_once(client, conversation, ollama):
    ollama.queue(text_reply("First answer"))
    send(client, conversation, "First question")

    ollama.queue(httpx.ConnectError("Ollama is down"))
    failed = send(client, conversation, "Second question")
    assert failed.status_code == 502
    assert failed.json()["detail"].startswith("Could not connect to Ollama")
    assert len(history(client, conversation)) == 2  # earlier messages untouched

    ollama.queue(text_reply("Second answer"))
    assert send(client, conversation, "Second question").status_code == 200

    assert [m["content"] for m in history(client, conversation)] == [
        "First question",
        "First answer",
        "Second question",
        "Second answer",
    ]
    # The retry sent the question to the model once, not twice.
    sent = [m["content"] for m in ollama.requests[-1]["messages"] if m["role"] == "user"]
    assert sent == ["First question", "Second question"]


def test_timeout_returns_503_and_saves_nothing(client, conversation, ollama):
    ollama.queue(httpx.ReadTimeout("too slow"))

    response = send(client, conversation, "Hello")

    assert response.status_code == 503
    assert history(client, conversation) == []


def test_missing_model_tells_you_how_to_pull_it(client, conversation, ollama):
    ollama.queue(agent.ModelNotInstalledError("qwen3.5:9b"))

    response = send(client, conversation, "Hello")

    assert response.status_code == 502
    assert "ollama pull qwen3.5:9b" in response.json()["detail"]
    assert history(client, conversation) == []


# --------------------------------------------------
# Read-only tools run straight away
# --------------------------------------------------

def test_read_only_tool_runs_without_approval(client, conversation, ollama, tmp_path):
    payload = b"x" * 4096
    (tmp_path / "a.bin").write_bytes(payload)
    (tmp_path / "copy of a.bin").write_bytes(payload)
    ollama.queue(
        tool_reply("find_duplicate_files", directory=str(tmp_path)),
        text_reply("You have one duplicate."),
    )

    response = send(client, conversation, "Any duplicates?")

    assert response.status_code == 200
    assert response.json()["content"] == "You have one duplicate."
    assert response.json()["action"] is None
    tool_message = ollama.requests[1]["messages"][-1]
    assert tool_message["role"] == "tool"
    assert "1 duplicate group" in tool_message["content"]


# --------------------------------------------------
# Changes wait for approval
# --------------------------------------------------

def test_write_file_waits_for_approval_then_runs_once(client, conversation, ollama, tmp_path):
    target = tmp_path / "note.txt"
    ollama.queue(tool_reply("write_file", path=str(target), content="hello"))

    proposal = send(client, conversation, "Save a note").json()

    action = proposal["action"]
    assert action["status"] == "pending"
    assert action["tool_name"] == "write_file"
    assert str(target) in action["summary"]
    assert not target.exists()

    approved = client.post(f"/actions/{action['id']}/approve")
    assert approved.status_code == 200
    assert approved.json()["action"]["status"] == "done"
    assert approved.json()["message"]["content"].startswith("**Done.**")
    assert target.read_text(encoding="utf-8") == "hello"

    again = client.post(f"/actions/{action['id']}/approve")
    assert again.status_code == 409

    saved = history(client, conversation)
    assert [m["role"] for m in saved] == ["user", "assistant", "assistant"]
    assert saved[1]["action"]["status"] == "done"


def test_cancelled_command_never_runs(client, conversation, ollama, tmp_path):
    marker = tmp_path / "marker.txt"
    ollama.queue(tool_reply("run_command", command=f"Set-Content -Path '{marker}' -Value x"))

    action = send(client, conversation, "Make a marker file").json()["action"]
    assert action["status"] == "pending"
    assert "Set-Content" in action["summary"]

    cancelled = client.post(f"/actions/{action['id']}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["action"]["status"] == "cancelled"
    assert cancelled.json()["message"]["content"] == "Cancelled. Nothing was changed."

    assert client.post(f"/actions/{action['id']}/approve").status_code == 409
    assert not marker.exists()


@pytest.mark.skipif(shutil.which("powershell.exe") is None, reason="needs Windows PowerShell")
def test_approved_command_runs_and_returns_output(client, conversation, ollama):
    ollama.queue(tool_reply("run_command", command="Write-Output hello-from-test"))
    action = send(client, conversation, "Say hello").json()["action"]

    approved = client.post(f"/actions/{action['id']}/approve").json()

    assert approved["action"]["status"] == "done"
    assert "hello-from-test" in approved["action"]["result"]


def test_failing_action_is_marked_failed(client, conversation, ollama, tmp_path):
    missing = tmp_path / "missing.txt"
    ollama.queue(tool_reply("edit_file", path=str(missing), target="a", replacement="b"))
    action = send(client, conversation, "Edit it").json()["action"]
    assert "does not exist" in action["summary"]

    approved = client.post(f"/actions/{action['id']}/approve").json()

    assert approved["action"]["status"] == "failed"
    assert approved["message"]["content"].startswith("**That didn't work.**")
    assert not missing.exists()


def test_unknown_action_id_is_404(client):
    assert client.post("/actions/999/approve").status_code == 404


# --------------------------------------------------
# Policy and tool units
# --------------------------------------------------

@pytest.mark.parametrize(
    ("name", "arguments", "expected"),
    [
        ("read_file", {"path": "x"}, False),
        ("find_large_files", {}, False),
        ("find_duplicate_files", {}, False),
        ("get_downloads_status", {}, False),
        ("organize_downloads", {"mode": "preview"}, False),
        ("organize_downloads", {}, False),  # defaults to preview
        ("organize_downloads", {"mode": "execute"}, True),
        ("sort_photos", {"execute": False}, False),
        ("sort_photos", {"execute": "true"}, True),
        ("write_file", {"path": "x", "content": ""}, True),
        ("edit_file", {"path": "x", "target": "a", "replacement": "b"}, True),
        ("run_command", {"command": "dir"}, True),
        ("undo_organize", {}, True),
    ],
)
def test_approval_policy(name, arguments, expected):
    assert tools.needs_approval(name, arguments) is expected


def test_organize_preview_moves_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(tools, "DEFAULT_DOWNLOADS", tmp_path)
    report = tmp_path / "monthly report.pdf"
    report.write_bytes(b"%PDF")
    old = time.time() - 3600
    os.utime(report, (old, old))

    result = tools.execute_tool("organize_downloads", {"mode": "preview"})
    summary = tools.describe_action("organize_downloads", {"mode": "execute"})

    assert result.ok and "Preview: 1 files" in result.output
    assert "move 1 files" in summary and "Documents/Work_Reports: 1" in summary
    assert report.exists()


def test_unknown_tool_is_rejected():
    result = tools.execute_tool("format_disk", {})
    assert (result.ok, result.output) == (False, "Unknown tool: 'format_disk'")


def test_truncate_only_reports_text_it_hides():
    assert tools.truncate("Buy milk\nCall mom\n") == "Buy milk\nCall mom"
    clipped = tools.truncate("\n".join(f"line {n}" for n in range(50)), max_lines=2)
    assert clipped.startswith("line 0\nline 1\n[... ") and "more characters not shown" in clipped


def test_fence_survives_backticks_in_content():
    fenced = tools.fenced("before ``` after")
    assert fenced.startswith("````\n") and fenced.endswith("\n````")
