"""
Workshop: a scripted model edits a sandbox copy of a small throwaway git project;
then the task is committed, deployed, rolled back or discarded. The real checks and
screenshots are replaced; everything else (git worktrees, merges, reverts) is real.
"""

import io
import subprocess
import time

import pytest
from PIL import Image

from backend import workshop
from fakes import text_reply, tool_reply


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True).stdout


def png_bytes():
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), (40, 60, 90)).save(buffer, "PNG")
    return buffer.getvalue()


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "project"
    (root / "frontend" / "src").mkdir(parents=True)
    (root / "backend").mkdir()
    (root / "tests").mkdir()
    (root / "frontend/src/page.tsx").write_text('export const title = "Hello";\n', encoding="utf-8")
    (root / "backend/tools.py").write_text("SAFE = True\n", encoding="utf-8")
    (root / "tests/test_app.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    (root / ".gitignore").write_text("node_modules/\n.next/\n", encoding="utf-8")
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.name", "Test")
    git(root, "config", "user.email", "test@example.com")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "start")

    monkeypatch.setattr(workshop, "PROJECT_ROOT", root)
    monkeypatch.setattr(workshop, "SANDBOX_ROOT", tmp_path / "sandboxes")
    checks = {"result": {"ok": True, "typescript": {"ok": True, "output": "No type errors."},
                         "tests": {"ok": True, "output": "1 passed"}}}
    monkeypatch.setattr(workshop.Sandbox, "run_checks", lambda self: checks["result"])

    def fake_screenshot(self, view, name):
        self.shots_dir.mkdir(parents=True, exist_ok=True)
        path = self.shots_dir / f"{name}.png"
        path.write_bytes(png_bytes())
        return path

    monkeypatch.setattr(workshop.Sandbox, "screenshot", fake_screenshot)
    monkeypatch.setattr(workshop, "_model_sees_images", lambda provider, model: True)
    yield root, checks
    workshop.wait_until_idle()


EDIT_SCRIPT = [
    tool_reply("ws_read_file", path="frontend/src/page.tsx"),
    tool_reply("ws_edit_file", path="frontend/src/page.tsx", target='"Hello"', replacement='"Hi there"'),
    tool_reply("ws_check"),
    tool_reply("ws_screenshot", view="home"),
    text_reply("Changed the page title to Hi there."),
]


def run_task(client, ollama, script=EDIT_SCRIPT, request="Change the page title to Hi there"):
    ollama.queue(*script)
    response = client.post("/workshop/tasks", json={"request": request})
    assert response.status_code == 201, response.text
    assert workshop.wait_until_idle()
    return client.get(f"/workshop/tasks/{response.json()['id']}").json()


def test_a_task_edits_only_the_sandbox_and_commits_there(client, ollama, project):
    root, _ = project

    task = run_task(client, ollama)

    assert task["status"] == "ready", task
    assert task["summary"] == "Changed the page title to Hi there."
    assert [s["tool_name"] for s in task["steps"]] == ["ws_read_file", "ws_edit_file", "ws_check", "ws_screenshot"]
    assert [s["label"] for s in task["screenshots"]] == ["Before", "Step 1", "After"]
    # The real project is untouched until Deploy.
    assert '"Hello"' in (root / "frontend/src/page.tsx").read_text(encoding="utf-8")
    log = git(root, "log", "--format=%an|%s", task["branch"], "-1")
    assert log.strip() == "Local AI Workshop|Workshop: Change the page title to Hi there"

    diff = client.get(f"/workshop/tasks/{task['id']}/diff").json()
    assert diff["files"] == [{"path": "frontend/src/page.tsx", "added": 1, "removed": 1}]
    assert '+export const title = "Hi there";' in diff["patch"]

    # Long runs get a bigger context, and the model saw its screenshot.
    assert ollama.requests[0]["options"] == {"num_ctx": workshop.CONTEXT_TOKENS}
    assert any(m.get("images") for m in ollama.requests[4]["messages"])
    shot = client.get(f"/workshop/tasks/{task['id']}/screenshots/after-home")
    assert shot.status_code == 200 and shot.headers["content-type"] == "image/png"


def test_sandbox_rules(project):
    sandbox = workshop.create_sandbox(900, "rules")
    try:
        for path in ["backend/tools.py", "../outside.txt", ".env", "frontend/node_modules/x.js",
                     "tests/test_app.py", "C:/Windows/evil.txt", ".git/config"]:
            with pytest.raises(workshop.WorkshopError):
                sandbox.write_file(path, "x")
        with pytest.raises(workshop.WorkshopError):
            sandbox.read_file(".env")
        assert sandbox.write_file("tests/test_new_feature.py", "def test_new():\n    assert 1\n").startswith("Wrote")
        with pytest.raises(workshop.WorkshopError, match="appears 2 times"):
            sandbox.write_file("frontend/src/two.ts", "a\na\n")
            sandbox.edit_file("frontend/src/two.ts", "a", "b")
        assert "page.tsx:1:" in sandbox.search("title")
        assert "frontend/src/page.tsx" in sandbox.list_files("frontend")
    finally:
        workshop.remove_sandbox_dir(sandbox.path)


def test_failing_checks_are_not_committed(client, ollama, project):
    _, checks = project
    checks["result"] = {"ok": False, "typescript": {"ok": False, "output": "page.tsx(1,1): error TS1005"},
                        "tests": {"ok": True, "output": "1 passed"}}

    task = run_task(client, ollama)

    assert task["status"] == "failed"
    assert "checks did not pass" in task["error"]
    assert task["checks"]["typescript"]["ok"] is False
    assert client.get(f"/workshop/tasks/{task['id']}/diff").json()["files"]  # still reviewable
    assert client.post(f"/workshop/tasks/{task['id']}/deploy").status_code == 409


def test_no_change_is_not_a_success(client, ollama, project):
    task = run_task(client, ollama, script=[text_reply("Nothing to do.")])
    assert task["status"] == "failed" and "did not change any files" in task["error"]


def test_deploy_then_roll_back(client, ollama, project):
    root, _ = project
    task = run_task(client, ollama)

    deployed = client.post(f"/workshop/tasks/{task['id']}/deploy")

    assert deployed.status_code == 200, deployed.text
    assert deployed.json()["status"] == "deployed"
    assert '"Hi there"' in (root / "frontend/src/page.tsx").read_text(encoding="utf-8")
    assert "Deploy Workshop task" in git(root, "log", "-1", "--format=%s")
    assert not (workshop.SANDBOX_ROOT / "tasks" / str(task["id"])).exists()

    rolled = client.post(f"/workshop/tasks/{task['id']}/rollback")

    assert rolled.status_code == 200, rolled.text
    assert rolled.json()["status"] == "rolled_back"
    assert '"Hello"' in (root / "frontend/src/page.tsx").read_text(encoding="utf-8")


def test_deploy_never_overwrites_unsaved_work(client, ollama, project):
    root, _ = project
    task = run_task(client, ollama)
    page = root / "frontend/src/page.tsx"
    page.write_text('export const title = "My own edit";\n', encoding="utf-8")

    response = client.post(f"/workshop/tasks/{task['id']}/deploy")

    assert response.status_code == 409 and "Nothing was changed" in response.json()["detail"]
    assert page.read_text(encoding="utf-8") == 'export const title = "My own edit";\n'
    assert client.get(f"/workshop/tasks/{task['id']}").json()["status"] == "ready"


def test_discard_removes_the_sandbox_and_branch(client, ollama, project):
    root, _ = project
    task = run_task(client, ollama)

    response = client.post(f"/workshop/tasks/{task['id']}/discard")

    assert response.json()["status"] == "discarded"
    assert task["branch"] not in git(root, "branch", "--list")
    assert not (workshop.SANDBOX_ROOT / "tasks" / str(task["id"])).exists()


def test_stop_and_one_task_at_a_time(client, ollama, project, monkeypatch):
    original = workshop._execute

    def slow(*args):
        time.sleep(0.4)
        return original(*args)

    monkeypatch.setattr(workshop, "_execute", slow)
    ollama.queue(*[tool_reply("ws_list_files", dir="frontend")] * 5, text_reply("done"))
    first = client.post("/workshop/tasks", json={"request": "Look around the frontend"}).json()

    second = client.post("/workshop/tasks", json={"request": "Another change at the same time"})
    assert second.status_code == 409 and "still running" in second.json()["detail"]

    assert client.post(f"/workshop/tasks/{first['id']}/stop").status_code == 200
    assert workshop.wait_until_idle()
    assert client.get(f"/workshop/tasks/{first['id']}").json()["status"] == "stopped"


def test_overview(client, project):
    root, _ = project
    (root / "frontend/src/page.tsx").write_text("changed\n", encoding="utf-8")

    overview = client.get("/workshop").json()

    assert overview["dirty"] is True
    assert overview["running"] is None
    assert isinstance(overview["browser"], bool)
