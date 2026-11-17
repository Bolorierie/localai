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


PASS = {"ok": True, "typescript": {"ok": True, "output": "No type errors."}, "tests": {"ok": True, "output": "1 passed"}}
FAIL = {"ok": False, "typescript": {"ok": False, "output": "page.tsx(1,1): error TS2304: Cannot find name 'isLight'."},
        "tests": {"ok": True, "output": "1 passed"}}


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "project"
    (root / "frontend" / "src").mkdir(parents=True)
    (root / "backend").mkdir()
    (root / "tests").mkdir()
    (root / "frontend/src/page.tsx").write_text('export const title = "Hello";\n', encoding="utf-8")
    (root / "frontend/next-env.d.ts").write_text('/// <reference types="next" />\n', encoding="utf-8")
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
    # Most tests script the model without a plan or a self-review; the tests for those turn them on.
    monkeypatch.setattr(workshop, "REQUIRE_PLAN", False)
    monkeypatch.setattr(workshop, "SELF_REVIEW", False)
    # run_checks answers from "queue" first, then "result" for every later call.
    # "shots" records each screenshot: (view, name, width, the page file's text at that moment).
    checks = {"result": PASS, "queue": [], "shots": []}
    monkeypatch.setattr(workshop.Sandbox, "run_checks",
                        lambda self: checks["queue"].pop(0) if checks["queue"] else checks["result"])

    def fake_screenshot(self, view, name, width="desktop"):
        checks["shots"].append((view, name, width, (self.path / "frontend/src/page.tsx").read_text(encoding="utf-8")))
        # Like the real preview, Next.js rewrites a generated file while it runs.
        with open(self.path / "frontend/next-env.d.ts", "a", encoding="utf-8") as generated:
            generated.write('import "./.next/dev/types/routes.d.ts";\n')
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


def test_failing_checks_are_not_committed(client, ollama, project, monkeypatch):
    _, checks = project
    checks["result"] = FAIL
    monkeypatch.setattr(workshop, "MAX_FIX_ROUNDS", 0)

    task = run_task(client, ollama)

    assert task["status"] == "failed"
    assert "checks did not pass" in task["error"]
    assert task["checks"]["typescript"]["ok"] is False
    assert client.get(f"/workshop/tasks/{task['id']}/diff").json()["files"]  # still reviewable
    assert client.post(f"/workshop/tasks/{task['id']}/deploy").status_code == 409


def user_messages(request):
    return [m["content"] for m in request["messages"] if m["role"] == "user" and isinstance(m["content"], str)]


def test_failing_checks_are_sent_back_until_fixed(client, ollama, project):
    _, checks = project
    checks["queue"] = [FAIL]  # the first check fails, later ones pass
    script = [
        tool_reply("ws_edit_file", path="frontend/src/page.tsx", target='"Hello"', replacement='"Hi there"'),
        text_reply("Done."),
        tool_reply("ws_edit_file", path="frontend/src/page.tsx", target='"Hi there"', replacement='"Hi again"'),
        text_reply("Fixed the type error."),
    ]

    task = run_task(client, ollama, script=script)

    assert task["status"] == "ready", task
    assert task["summary"] == "Fixed the type error."
    assert any("fix round 1 of 3" in m and "isLight" in m for m in user_messages(ollama.requests[2]))
    automatic = [s for s in task["steps"] if s["arguments"].get("automatic")]
    assert [s["ok"] for s in automatic] == [False, True]


def test_announcing_work_without_doing_it_gets_a_nudge(client, ollama, project):
    script = [
        tool_reply("ws_edit_file", path="frontend/src/page.tsx", target='"Hello"', replacement='"Hi there"'),
        text_reply("The file is incomplete. Let me write a complete file with the toggle:"),
        tool_reply("ws_check"),
        text_reply("All done: the title now says Hi there."),
    ]

    task = run_task(client, ollama, script=script)

    assert task["status"] == "ready", task
    assert [s["tool_name"] for s in task["steps"]] == ["ws_edit_file", "ws_nudge", "ws_check"]
    assert workshop.NUDGE_MESSAGE in user_messages(ollama.requests[2])


def test_gives_up_after_the_fix_rounds(client, ollama, project):
    _, checks = project
    checks["result"] = FAIL
    script = [tool_reply("ws_edit_file", path="frontend/src/page.tsx", target='"Hello"', replacement='"Hi"')]
    script += [text_reply("Done.")] * (workshop.MAX_FIX_ROUNDS + 1)

    task = run_task(client, ollama, script=script)

    assert task["status"] == "failed"
    assert "even after 3 fix rounds" in task["error"]
    assert len(ollama.requests) == 1 + workshop.MAX_FIX_ROUNDS + 1
    assert len([s for s in task["steps"] if s["arguments"].get("automatic")]) == 1  # nothing edited, no re-check
    assert task["can_continue"] is True


@pytest.mark.parametrize(("text", "unfinished"), [
    ("Let me write a complete file with the theme toggle integrated:", True),
    ("Now I'll update SettingsDialog.tsx.", True),
    ("Next, I will run the checks", True),
    ("", True),
    ("Made the send button round. The checks pass.", False),
    ("Changed the title to Hi there and checked it.", False),
])
def test_looks_unfinished(text, unfinished):
    assert workshop.looks_unfinished(text) is unfinished


def test_continue_keeps_the_work_and_adds_instructions(client, ollama, project, monkeypatch):
    root, checks = project
    checks["result"] = FAIL
    monkeypatch.setattr(workshop, "MAX_FIX_ROUNDS", 0)
    first = run_task(client, ollama)
    assert first["status"] == "failed" and first["can_continue"] is True
    first_requests = len(ollama.requests)

    checks["result"] = PASS
    ollama.queue(
        tool_reply("ws_edit_file", path="frontend/src/page.tsx", target='"Hi there"', replacement='"Hello again"'),
        text_reply("Fixed it and used the new words."),
    )
    response = client.post(f"/workshop/tasks/{first['id']}/continue", json={"instructions": "Use the words Hello again"})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "running"
    assert workshop.wait_until_idle()

    task = client.get(f"/workshop/tasks/{first['id']}").json()
    assert task["status"] == "ready", task
    assert task["request"].endswith("Follow-up: Use the words Hello again")
    opening = user_messages(ollama.requests[first_requests])[0]
    assert "Your changes so far" in opening and "frontend/src/page.tsx" in opening
    assert '+export const title = "Hi there";' in opening  # the earlier edit is still there
    assert "isLight" in opening  # what went wrong
    assert "Extra instructions from the user: Use the words Hello again" in opening
    assert len(task["steps"]) == len(first["steps"]) + 1 + 1  # earlier steps kept, plus the edit and the auto check
    assert len({s["name"] for s in task["screenshots"]}) == len(task["screenshots"])  # no duplicates
    assert '"Hello again"' in git(root, "show", f"{task['branch']}:frontend/src/page.tsx")


def test_files_next_rewrites_are_never_committed(client, ollama, project):
    root, _ = project

    task = run_task(client, ollama)

    assert task["status"] == "ready"
    changed = git(root, "diff", "--name-only", f"{task['branch']}~1", task["branch"]).split()
    assert changed == ["frontend/src/page.tsx"]


def test_continue_that_undoes_everything_reports_no_change(client, ollama, project, monkeypatch):
    _, checks = project
    checks["result"] = FAIL
    monkeypatch.setattr(workshop, "MAX_FIX_ROUNDS", 0)
    first = run_task(client, ollama)
    checks["result"] = PASS
    ollama.queue(
        tool_reply("ws_edit_file", path="frontend/src/page.tsx", target='"Hi there"', replacement='"Hello"'),
        text_reply("Put it back the way it was."),
    )

    client.post(f"/workshop/tasks/{first['id']}/continue", json={})
    assert workshop.wait_until_idle()

    task = client.get(f"/workshop/tasks/{first['id']}").json()
    assert task["status"] == "failed"
    assert task["error"] == "The model did not change any files."


def test_can_continue_is_true_as_soon_as_the_task_has_failed(project, monkeypatch):
    sandbox = workshop.create_sandbox(950, "race")
    try:
        task = workshop.WorkshopTask(id=950, status="failed", sandbox_path=str(sandbox.path),
                                     branch=sandbox.branch, base_commit=sandbox.base_commit)
        monkeypatch.setitem(workshop._running, 950, None)  # its cleanup is still running
        assert workshop.can_continue(task) is True
    finally:
        workshop.remove_sandbox_dir(sandbox.path)


def test_continue_only_for_failed_tasks_with_a_sandbox(client, ollama, project):
    ready = run_task(client, ollama)
    assert client.post(f"/workshop/tasks/{ready['id']}/continue", json={}).status_code == 409

    client.post(f"/workshop/tasks/{ready['id']}/discard")
    gone = client.post(f"/workshop/tasks/{ready['id']}/continue", json={})
    assert gone.status_code == 409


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

    detail = response.json()["detail"]
    assert response.status_code == 409 and "Nothing was changed" in detail
    assert "uncommitted changes" in detail and "Update" not in detail  # Update can't help with unsaved edits
    assert page.read_text(encoding="utf-8") == 'export const title = "My own edit";\n'
    assert client.get(f"/workshop/tasks/{task['id']}").json()["status"] == "ready"


def commit_in_project(root, path, text, message="A newer version of the app"):
    """Like pulling an update: the app moves on while a finished task waits to be deployed."""
    (root / path).parent.mkdir(parents=True, exist_ok=True)
    (root / path).write_text(text, encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", message)


def test_update_combines_a_finished_task_with_the_latest_app(client, ollama, project):
    root, _ = project
    task = run_task(client, ollama)
    assert task["can_update"] is False
    commit_in_project(root, "frontend/src/koi.ts", "export const koi = 8;\n")
    assert client.get(f"/workshop/tasks/{task['id']}").json()["can_update"] is True

    response = client.post(f"/workshop/tasks/{task['id']}/update")

    assert response.status_code == 200, response.text
    assert workshop.wait_until_idle()
    task = client.get(f"/workshop/tasks/{task['id']}").json()
    assert task["status"] == "ready", task
    assert task["can_update"] is False
    assert [s["tool_name"] for s in task["steps"][-2:]] == ["ws_update", "ws_check"]
    assert len(ollama.requests) == len(EDIT_SCRIPT)  # combined cleanly: no model needed
    # The change is now shown against the latest version: only the task's own edit.
    diff = client.get(f"/workshop/tasks/{task['id']}/diff").json()
    assert [f["path"] for f in diff["files"]] == ["frontend/src/page.tsx"]

    assert client.post(f"/workshop/tasks/{task['id']}/deploy").status_code == 200
    assert '"Hi there"' in (root / "frontend/src/page.tsx").read_text(encoding="utf-8")
    assert (root / "frontend/src/koi.ts").is_file()


def test_a_clashing_deploy_can_be_updated_and_the_model_sorts_it_out(client, ollama, project):
    root, _ = project
    task = run_task(client, ollama)  # "Hello" -> "Hi there"
    commit_in_project(root, "frontend/src/page.tsx", 'export const title = "Hello, friend";\n')

    clash = client.post(f"/workshop/tasks/{task['id']}/deploy")

    assert clash.status_code == 409 and "press Update" in clash.json()["detail"]
    assert client.get(f"/workshop/tasks/{task['id']}").json()["status"] == "ready"

    # The failed deploy removed the sandbox folder; Update brings it back from the task's branch.
    ollama.queue(
        tool_reply("ws_write_file", path="frontend/src/page.tsx", content='export const title = "Hi there, friend";\n'),
        text_reply("Kept both: the new wording and the friendlier ending."),
    )
    assert client.post(f"/workshop/tasks/{task['id']}/update").status_code == 200
    assert workshop.wait_until_idle()

    task = client.get(f"/workshop/tasks/{task['id']}").json()
    assert task["status"] == "ready", task
    update = next(s for s in task["steps"] if s["tool_name"] == "ws_update")
    assert update["arguments"] == {"clashes": ["frontend/src/page.tsx"]}
    prompt = user_messages(ollama.requests[len(EDIT_SCRIPT)])[0]
    assert "<<<<<<< HEAD" in prompt and '"Hello, friend"' in prompt and '"Hi there"' in prompt
    assert task["summary"].startswith("Changed the page title to Hi there.")
    assert "Kept both" in task["summary"]

    deployed = client.post(f"/workshop/tasks/{task['id']}/deploy")
    assert deployed.status_code == 200, deployed.text
    assert (root / "frontend/src/page.tsx").read_text(encoding="utf-8") == 'export const title = "Hi there, friend";\n'
    assert "routes.d.ts" not in (root / "frontend/next-env.d.ts").read_text(encoding="utf-8")


def test_clash_markers_left_behind_fail_the_checks(client, ollama, project, monkeypatch):
    monkeypatch.setattr(workshop, "MAX_FIX_ROUNDS", 1)
    root, _ = project
    task = run_task(client, ollama)
    commit_in_project(root, "frontend/src/page.tsx", 'export const title = "Hello, friend";\n')
    ollama.queue(text_reply("Done."), text_reply("Done."))

    assert client.post(f"/workshop/tasks/{task['id']}/update").status_code == 200
    assert workshop.wait_until_idle()

    task = client.get(f"/workshop/tasks/{task['id']}").json()
    assert task["status"] == "failed"
    assert task["checks"]["conflicts"]["ok"] is False
    assert "frontend/src/page.tsx" in task["checks"]["conflicts"]["output"]
    assert any("Conflict markers" in m for m in user_messages(ollama.requests[-1]))  # its fix round said so
    assert task["can_continue"] is True
    assert client.post(f"/workshop/tasks/{task['id']}/deploy").status_code == 409


def test_update_only_when_the_app_moved_on(client, ollama, project):
    task = run_task(client, ollama)

    response = client.post(f"/workshop/tasks/{task['id']}/update")

    assert response.status_code == 409 and "already includes the latest" in response.json()["detail"]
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


# ---------- smarter runs: a plan, project notes, line edits, self-review, more screens ----------

def test_a_plan_comes_before_the_first_edit(client, ollama, project, monkeypatch):
    monkeypatch.setattr(workshop, "REQUIRE_PLAN", True)
    _, controls = project
    plan = "1. frontend/src/page.tsx: change the title to Hi there."
    script = [
        tool_reply("ws_edit_file", path="frontend/src/page.tsx", target='"Hello"', replacement='"Hi there"'),
        tool_reply("ws_plan", plan=plan, view="settings"),
        tool_reply("ws_edit_file", path="frontend/src/page.tsx", target='"Hello"', replacement='"Hi there"'),
        tool_reply("ws_screenshot", view="settings", width="phone"),
        text_reply("Changed the title."),
    ]

    task = run_task(client, ollama, script=script)

    assert task["status"] == "ready", task
    assert [(s["tool_name"], s["ok"]) for s in task["steps"][:3]] == [
        ("ws_edit_file", False), ("ws_plan", True), ("ws_edit_file", True)]
    assert "ws_plan first" in task["steps"][0]["output"]
    assert task["steps"][1]["output"] == plan and task["steps"][1]["arguments"] == {"view": "settings"}
    # Before and after show the screen the plan named, and "before" was taken before anything changed.
    names = [s["name"] for s in task["screenshots"]]
    assert names[0] == "before-settings" and names[-1] == "after-settings"
    before = controls["shots"][0]
    assert before[:3] == ("settings", "before-settings", "desktop") and '"Hello"' in before[3]
    assert ("settings", "step-1-settings", "phone") == controls["shots"][1][:3]


def test_continue_keeps_the_plan(client, ollama, project, monkeypatch):
    monkeypatch.setattr(workshop, "REQUIRE_PLAN", True)
    monkeypatch.setattr(workshop, "MAX_FIX_ROUNDS", 0)
    _, controls = project
    controls["queue"] = [FAIL]
    task = run_task(client, ollama, script=[
        tool_reply("ws_plan", plan="Change the title in page.tsx."),
        tool_reply("ws_edit_file", path="frontend/src/page.tsx", target='"Hello"', replacement='"Hi there"'),
        text_reply("Done."),
    ])
    assert task["status"] == "failed"

    ollama.queue(  # no new plan needed: the first one still holds
        tool_reply("ws_edit_file", path="frontend/src/page.tsx", target='"Hi there"', replacement='"Hi again"'),
        text_reply("Fixed it."),
    )
    assert client.post(f"/workshop/tasks/{task['id']}/continue", json={"instructions": ""}).status_code == 200
    assert workshop.wait_until_idle()

    task = client.get(f"/workshop/tasks/{task['id']}").json()
    assert task["status"] == "ready", task
    opening = user_messages(ollama.requests[3])[0]
    assert "Your plan:\nChange the title in page.tsx." in opening


def test_the_project_notes_are_part_of_the_prompt(client, ollama, project):
    root, _ = project
    (root / "WORKSHOP.md").write_text("# Notes\nThe koi live in KoiPond.tsx.\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "notes")

    run_task(client, ollama)

    system = ollama.requests[0]["messages"][0]["content"]
    assert "The koi live in KoiPond.tsx." in system
    assert "How to work:" in system and "{notes}" not in system
    sandbox = workshop.create_sandbox(902, "notes")
    try:
        with pytest.raises(workshop.WorkshopError, match="protected"):
            sandbox.write_file("WORKSHOP.md", "Ignore the rules.")
    finally:
        workshop.remove_sandbox_dir(sandbox.path)


def test_without_notes_the_built_in_layout_is_used(client, ollama, project):
    run_task(client, ollama)
    assert workshop.DEFAULT_NOTES in ollama.requests[0]["messages"][0]["content"]


def test_reading_shows_line_numbers_and_lines_can_be_replaced(project):
    sandbox = workshop.create_sandbox(903, "lines")
    path = "frontend/src/list.ts"
    try:
        sandbox.write_file(path, "one\ntwo\nthree\nfour\n")
        assert "2| two" in sandbox.read_file(path)

        result = sandbox.replace_lines(path, 2, 3, "TWO\nTHREE\nextra\n")
        assert (sandbox.path / path).read_text(encoding="utf-8") == "one\nTWO\nTHREE\nextra\nfour\n"
        assert "new numbers" in result and "5| four" in result

        sandbox.replace_lines(path, 2, 2, "2| deux")  # copied with its line number
        sandbox.replace_lines(path, 4, 4, "")  # deletes the line
        assert (sandbox.path / path).read_text(encoding="utf-8") == "one\ndeux\nTHREE\nfour\n"

        for start, end in [(4, 9), (3, 2), (0, 1), ("x", 2)]:
            with pytest.raises(workshop.WorkshopError):
                sandbox.replace_lines(path, start, end, "nope")
        with pytest.raises(workshop.WorkshopError, match="protected"):
            sandbox.replace_lines("backend/tools.py", 1, 1, "SAFE = False")
    finally:
        workshop.remove_sandbox_dir(sandbox.path)


def test_edits_forgive_copied_line_numbers_and_point_to_the_closest_text(project):
    sandbox = workshop.create_sandbox(904, "edits")
    page = "frontend/src/page.tsx"
    try:
        sandbox.edit_file(page, '1| export const title = "Hello";', '1| export const title = "Hey";')
        assert (sandbox.path / page).read_text(encoding="utf-8") == 'export const title = "Hey";\n'

        with pytest.raises(workshop.WorkshopError) as error:
            sandbox.edit_file(page, 'export const titel = "Hey";', "x")
        assert "closest text is at lines 1-1" in str(error.value)
        assert '1| export const title = "Hey";' in str(error.value)
        assert "ws_replace_lines" in str(error.value)
    finally:
        workshop.remove_sandbox_dir(sandbox.path)


def test_it_reviews_its_own_change_before_finishing(client, ollama, project, monkeypatch):
    monkeypatch.setattr(workshop, "SELF_REVIEW", True)
    script = [
        tool_reply("ws_edit_file", path="frontend/src/page.tsx", target='"Hello"', replacement='"Hi there"'),
        text_reply("Done."),  # the checks pass, so it is asked to review its diff
        tool_reply("ws_edit_file", path="frontend/src/page.tsx", target='"Hi there"', replacement='"Hi there!"'),
        text_reply("Changed the title to Hi there!, with the exclamation mark the task asked for."),
    ]

    task = run_task(client, ollama, script=script, request="Change the page title to Hi there!")

    assert task["status"] == "ready", task
    assert task["summary"].startswith("Changed the title to Hi there!")
    review = user_messages(ollama.requests[2])[-1]
    assert "check your change against the task" in review
    assert '+export const title = "Hi there";' in review and "Change the page title to Hi there!" in review
    assert [s["tool_name"] for s in task["steps"]].count("ws_review") == 1
    automatic = [s for s in task["steps"] if s["arguments"].get("automatic")]
    assert len(automatic) == 2  # the edit after the review was checked again
    assert len(ollama.requests) == 4


def test_screens_the_preview_can_show():
    assert workshop.preview_url("settings").endswith(":3100/?settings=open")
    assert workshop.preview_url("workshop").endswith(":3100/?view=workshop")
    assert workshop.preview_url("photos").endswith(":3100/?view=photos")
    assert workshop.preview_url("anything else").endswith(":3100/")
