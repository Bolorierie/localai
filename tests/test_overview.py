"""The home screen summary: Downloads, disk space and approvals."""

import os
import time

from backend import tools
from fakes import tool_reply


def test_overview_counts_downloads_and_lists_approvals(client, conversation, ollama, tmp_path, monkeypatch):
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    for name in ("report.pdf", "song.mp3"):
        (downloads / name).write_bytes(b"data")
    (downloads / "Documents").mkdir()  # folders are not counted
    old = time.time() - 3600
    for path in downloads.iterdir():
        os.utime(path, (old, old))
    monkeypatch.setattr(tools, "DEFAULT_DOWNLOADS", downloads)

    note = tmp_path / "note.txt"
    ollama.queue(tool_reply("write_file", path=str(note), content="hi"))
    pending = client.post(f"/conversations/{conversation}/messages", json={"content": "Save a note"}).json()["action"]

    overview = client.get("/overview").json()

    assert overview["downloads"] == {"path": str(downloads), "waiting": 2}
    assert overview["disk"]["total_bytes"] > overview["disk"]["free_bytes"] > 0
    assert [item["id"] for item in overview["waiting"]] == [pending["id"]]
    item = overview["recent"][0]
    assert item["conversation_id"] == conversation
    assert item["status"] == "pending"
    assert item["title"] == "Write note.txt"

    client.post(f"/actions/{pending['id']}/cancel")
    after = client.get("/overview").json()
    assert after["waiting"] == []
    assert after["recent"][0]["status"] == "cancelled"


def test_overview_without_downloads_folder(client, tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "DEFAULT_DOWNLOADS", tmp_path / "missing")

    overview = client.get("/overview").json()

    assert overview["downloads"] is None
    assert overview["recent"] == []
