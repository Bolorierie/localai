"""
Workshop: the assistant improves its own app, safely.

A task runs in a sandbox: a git worktree (a separate copy of the project on its own
branch, kept outside the project folder so the running app does not reload), with the
frontend's node_modules shared through a junction. The model can only list, read,
search and edit files inside that sandbox, run the fixed checks (TypeScript and the
tests) and take screenshots of a second copy of the app on port 3100. Protected files
(its own safety rules, keys, existing tests) cannot be changed.

When the model is done, the checks run again; if they pass, the change is committed on
the task's branch. Nothing reaches the real app until the user clicks Deploy (a git
merge, which the running dev servers pick up), and Roll back reverts that merge.
"""

import asyncio
import base64
import difflib
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx
from sqlalchemy import select

from .database import SessionLocal
from .models import WorkshopTask

logger = logging.getLogger("localai.workshop")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# Outside the project folder: the backend's auto-reload must not see sandbox edits.
# Not under AppData: the Microsoft Store Python redirects writes there into its own private
# folder, where the browser taking screenshots can't find them.
SANDBOX_ROOT = (
    Path.home()
    / ".localai-workshop"
    / f"{PROJECT_ROOT.name}-{hashlib.sha1(str(PROJECT_ROOT).lower().encode()).hexdigest()[:8]}"
)
# Rewritten by Next.js itself while it runs; not part of a task's change.
GENERATED_FILES = ["frontend/next-env.d.ts", "frontend/AGENTS.md"]
PREVIEW_PORT = 3100
BACKEND_URL = "http://127.0.0.1:8000"
MAX_STEPS = int(os.environ.get("LOCALAI_WORKSHOP_STEPS", "30"))
CONTEXT_TOKENS = int(os.environ.get("LOCALAI_WORKSHOP_CTX", "16384"))  # Ollama context for coding runs
AUTHOR = ["-c", "user.name=Local AI Workshop", "-c", "user.email=workshop@localai.local"]

# Files the Workshop may never change: its own rules, the approval policy and tools,
# web safety checks, key storage, and project plumbing.
PROTECTED_FILES = {
    "backend/workshop.py", "backend/agent.py", "backend/tools.py", "backend/web.py", "backend/keys.py",
    ".gitignore", "pytest.ini", "requirements.txt", "run.py", "start.bat", "start.ps1", "stop.bat", "stop.ps1",
    "frontend/package.json", "frontend/package-lock.json",
    "WORKSHOP.md",  # the notes every task starts from: the user keeps them, not the model
}
NOTES_FILE = "WORKSHOP.md"
EDIT_TOOLS = {"ws_edit_file", "ws_write_file", "ws_replace_lines"}
REQUIRE_PLAN = True  # the model writes a plan (ws_plan) before its first edit
SELF_REVIEW = True  # once the checks pass, the model reviews its own diff before finishing
# Screens the preview can show, and how wide the browser window is.
VIEWS = {"home": "", "chat": "?chat=latest", "photos": "?view=photos", "workshop": "?view=workshop",
         "settings": "?settings=open"}
# Headless Edge/Chrome won't make a window narrower than about 500 px; that is already the phone layout.
WINDOW_SIZES = {"desktop": "1280,860", "phone": "500,900"}
HIDDEN_PARTS = {".git", "venv", "data", "node_modules", ".next", "__pycache__", ".pytest_cache"}
TEXT_SUFFIXES = {".py", ".ts", ".tsx", ".js", ".mjs", ".css", ".md", ".json", ".txt", ".ini", ".html"}


class WorkshopError(Exception):
    """A problem the user (or the model) should see."""


# --------------------------------------------------
# git and process helpers
# --------------------------------------------------

def git(args: list[str], cwd: Path, check: bool = True, timeout: int = 120) -> str:
    result = subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout,
        encoding="utf-8", errors="replace",
    )
    if check and result.returncode != 0:
        raise WorkshopError((result.stderr or result.stdout).strip()[:1500] or f"git {args[0]} failed")
    return result.stdout


def project_is_dirty() -> bool:
    """Uncommitted changes in the real project (they are not part of a new sandbox)."""
    try:
        return bool(git(["status", "--porcelain", "--untracked-files=no"], PROJECT_ROOT).strip())
    except (WorkshopError, OSError):
        return False


def _kill_tree(pid: int) -> None:
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True)
    else:
        try:
            os.kill(pid, 9)
        except OSError:
            pass


def find_browser() -> str | None:
    """Edge or Chrome, used headless for screenshots."""
    candidates = [
        Path(os.environ.get("ProgramFiles(x86)", "")) / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("ProgramFiles", "")) / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("ProgramFiles", "")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
    ]
    for candidate in candidates:
        if str(candidate) and candidate.is_file():
            return str(candidate)
    return shutil.which("msedge") or shutil.which("chrome") or shutil.which("google-chrome")


# --------------------------------------------------
# The sandbox: a git worktree on its own branch
# --------------------------------------------------

class Sandbox:
    def __init__(self, task_id: int, path: Path, branch: str, base_commit: str):
        self.task_id = task_id
        self.path = path
        self.branch = branch
        self.base_commit = base_commit

    @property
    def shots_dir(self) -> Path:
        return SANDBOX_ROOT / "shots" / str(self.task_id)

    # ---- files -------------------------------------------------------

    def resolve(self, relative: str, writing: bool = False) -> Path:
        text = (relative or ".").strip().strip('"').replace("\\", "/")
        if text.startswith("/") or re.match(r"^[A-Za-z]:", text):
            raise WorkshopError("Use a path relative to the project, like frontend/src/app/page.tsx.")
        target = (self.path / text).resolve()
        root = self.path.resolve()
        if target != root and root not in target.parents:
            raise WorkshopError("That path is outside the project.")
        rel = target.relative_to(root).as_posix() if target != root else "."
        parts = set(rel.split("/"))
        if parts & HIDDEN_PARTS:
            raise WorkshopError(f"{rel} is not part of the source code.")
        name = target.name.lower()
        if name.startswith(".env") and name != ".env.example":
            raise WorkshopError("Secret settings files cannot be read or changed.")
        if writing:
            if rel in PROTECTED_FILES:
                raise WorkshopError(f"{rel} is protected (it holds the app's safety rules or setup) and cannot be changed.")
            if rel.startswith("tests/") and self._existed_at_base(rel):
                raise WorkshopError(f"{rel} is an existing test and cannot be changed. You may add new test files.")
        return target

    def _existed_at_base(self, rel: str) -> bool:
        result = subprocess.run(
            ["git", "cat-file", "-e", f"{self.base_commit}:{rel}"], cwd=self.path, capture_output=True
        )
        return result.returncode == 0

    def list_files(self, directory: str = ".") -> str:
        folder = self.resolve(directory)
        if not folder.is_dir():
            raise WorkshopError(f"{directory} is not a folder.")
        lines = []
        for path in sorted(folder.rglob("*")):
            rel = path.relative_to(self.path).as_posix()
            if set(rel.split("/")) & HIDDEN_PARTS or path.is_dir():
                continue
            lines.append(f"{rel} ({path.stat().st_size} bytes)")
            if len(lines) >= 300:
                lines.append("[... more files not listed; list a smaller folder ...]")
                break
        return "\n".join(lines) or "(no files)"

    def read_file(self, relative: str, start_line: Any = None, end_line: Any = None) -> str:
        path = self.resolve(relative)
        if not path.is_file():
            raise WorkshopError(f"{relative} does not exist.")
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        start = max(1, int(start_line or 1))
        end = min(len(lines), int(end_line or start + 399))
        width = len(str(end))
        body = "\n".join(f"{number:>{width}}| {line}" for number, line in enumerate(lines[start - 1:end], start))
        more = f"\n[... lines {end + 1}-{len(lines)} not shown; read again with start_line ...]" if end < len(lines) else ""
        return (f"{relative} (lines {start}-{end} of {len(lines)}; each line starts with its number and '| ', "
                f"which is not part of the file):\n{body}{more}")

    def search(self, query: str, directory: str = ".") -> str:
        needle = query.strip().lower()
        if not needle:
            raise WorkshopError("Search needs some text to look for.")
        folder = self.resolve(directory)
        hits = []
        for path in sorted(folder.rglob("*")):
            rel = path.relative_to(self.path).as_posix()
            if path.is_dir() or set(rel.split("/")) & HIDDEN_PARTS or path.suffix not in TEXT_SUFFIXES:
                continue
            try:
                for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                    if needle in line.lower():
                        hits.append(f"{rel}:{number}: {line.strip()[:200]}")
                        if len(hits) >= 60:
                            return "\n".join(hits) + "\n[... more matches not shown ...]"
            except OSError:
                continue
        return "\n".join(hits) or "No matches."

    def write_file(self, relative: str, content: str) -> str:
        path = self.resolve(relative, writing=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return f"Wrote {relative} ({len(content)} characters)."

    def edit_file(self, relative: str, target: str, replacement: str) -> str:
        path = self.resolve(relative, writing=True)
        if not path.is_file():
            raise WorkshopError(f"{relative} does not exist. Use ws_write_file to create it.")
        text = path.read_text(encoding="utf-8", errors="replace")
        count = text.count(target) if target else 0
        if count == 0 and target:
            # Copied from ws_read_file together with the line numbers: drop them and try again.
            bare = strip_line_numbers(target)
            if bare != target and text.count(bare) == 1:
                target, replacement, count = bare, strip_line_numbers(replacement), 1
        if count == 0:
            raise WorkshopError(
                "The text to replace was not found. " + closest_text_hint(text, target)
                + "Copy the exact text from the file, or use ws_replace_lines with the line numbers."
            )
        if count > 1:
            raise WorkshopError(f"The text to replace appears {count} times. Include more surrounding lines so it is unique.")
        path.write_text(text.replace(target, replacement, 1), encoding="utf-8")
        return f"Edited {relative}."

    def replace_lines(self, relative: str, start_line: Any, end_line: Any, replacement: str) -> str:
        """Replace lines start..end (counted from 1, both included) with new text; empty text deletes them."""
        path = self.resolve(relative, writing=True)
        if not path.is_file():
            raise WorkshopError(f"{relative} does not exist. Use ws_write_file to create it.")
        text = path.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        try:
            start, end = int(start_line), int(end_line)
        except (TypeError, ValueError):
            raise WorkshopError("start_line and end_line must be line numbers from ws_read_file.")
        if not 1 <= start <= end <= len(lines):
            raise WorkshopError(f"{relative} has {len(lines)} lines. Pick start_line and end_line between 1 and "
                                f"{len(lines)}, with start_line no bigger than end_line.")
        new = strip_line_numbers(replacement).split("\n") if replacement else []
        if new and new[-1] == "":  # a final line break would add an empty line
            new.pop()
        lines[start - 1:end] = new
        path.write_text("\n".join(lines) + ("\n" if text.endswith("\n") else ""), encoding="utf-8")
        low, high = max(1, start - 2), min(len(lines), start + len(new) + 1)
        width = len(str(high))
        shown = "\n".join(f"{number:>{width}}| {lines[number - 1]}" for number in range(low, high + 1))
        moved = " Lines after it have new numbers now." if len(new) != end - start + 1 else ""
        return (f"Replaced lines {start}-{end} of {relative} with {len(new)} line{'s' if len(new) != 1 else ''}."
                f"{moved} Lines {low}-{high} now:\n{shown}")

    # ---- checks ------------------------------------------------------

    def run_checks(self) -> dict[str, Any]:
        """TypeScript check and the backend tests. Returns {"ok": bool, "typescript": {...}, "tests": {...}}."""
        frontend = self.path / "frontend"
        node = shutil.which("node")
        typescript: dict[str, Any] = {"ok": True, "output": "Skipped (no frontend tools found)."}
        if node and (frontend / "node_modules" / "typescript").exists():
            subprocess.run([node, "node_modules/next/dist/bin/next", "typegen"], cwd=frontend,
                           capture_output=True, text=True, timeout=120)
            result = subprocess.run([node, "node_modules/typescript/bin/tsc", "--noEmit", "-p", "."], cwd=frontend,
                                    capture_output=True, text=True, timeout=300, encoding="utf-8", errors="replace")
            output = (result.stdout + result.stderr).strip()
            typescript = {"ok": result.returncode == 0, "output": output[-4000:] or "No type errors."}
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:warnings", "-p", "no:cacheprovider"],
            cwd=self.path, capture_output=True, text=True, timeout=600, encoding="utf-8", errors="replace",
        )
        output = (result.stdout + result.stderr).strip()
        tests = {"ok": result.returncode == 0, "output": output[-4000:]}
        return {"ok": typescript["ok"] and tests["ok"], "typescript": typescript, "tests": tests}

    # ---- preview and screenshots ------------------------------------

    def screenshot(self, view: str, name: str, width: str = "desktop") -> Path:
        browser = find_browser()
        if not browser:
            raise WorkshopError("No Edge or Chrome found for screenshots.")
        preview.ensure(self)
        self.shots_dir.mkdir(parents=True, exist_ok=True)
        target = self.shots_dir / f"{name}.png"
        target.unlink(missing_ok=True)
        result = subprocess.run(
            [browser, "--headless=new", "--disable-gpu", "--hide-scrollbars",
             f"--window-size={WINDOW_SIZES.get(width, WINDOW_SIZES['desktop'])}",
             f"--user-data-dir={SANDBOX_ROOT / 'browser-profile'}", "--virtual-time-budget=8000",
             f"--screenshot={target}", preview_url(view)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        if not target.is_file():
            detail = " ".join((result.stderr or "").strip().splitlines()[-2:])[:300]
            raise WorkshopError(
                f"The screenshot could not be taken (browser exit code {result.returncode})."
                + (f" Browser said: {detail}" if detail else "")
            )
        return target


def preview_url(view: str) -> str:
    return f"http://localhost:{PREVIEW_PORT}/{VIEWS.get(view, '')}"


_LINE_NUMBER = re.compile(r"^\s*\d+\| ?")


def strip_line_numbers(text: str) -> str:
    """Remove the "12| " prefixes ws_read_file adds, when every non-empty line has one (copied along by mistake)."""
    lines = text.split("\n")
    filled = [line for line in lines if line.strip()]
    if not filled or not all(_LINE_NUMBER.match(line) for line in filled):
        return text
    return "\n".join(_LINE_NUMBER.sub("", line, count=1) if line.strip() else line for line in lines)


def closest_text_hint(text: str, target: str) -> str:
    """Where the file has text most like the target (ignoring indentation), so the next try can get it right."""
    lines = text.splitlines()
    wanted = [line.strip() for line in target.strip("\n").splitlines()][:60]
    if not lines or not any(wanted):
        return ""
    joined = "\n".join(wanted)
    size = len(wanted)
    best, best_at = 0.0, -1
    for index in range(max(1, len(lines) - size + 1)):
        window = "\n".join(line.strip() for line in lines[index:index + size])
        matcher = difflib.SequenceMatcher(None, window, joined, autojunk=False)
        if matcher.real_quick_ratio() <= best or matcher.quick_ratio() <= best:
            continue
        ratio = matcher.ratio()
        if ratio > best:
            best, best_at = ratio, index
    if best < 0.6:
        return ""
    end = min(len(lines), best_at + size)
    width = len(str(end))
    shown = "\n".join(f"{number:>{width}}| {lines[number - 1]}" for number in range(best_at + 1, end + 1))
    return f"The closest text is at lines {best_at + 1}-{end}:\n{shown}\n"


class Preview:
    """A second copy of the app's frontend (port 3100) running from the sandbox, using the real backend."""

    def __init__(self) -> None:
        self.process: subprocess.Popen | None = None
        self.task_id: int | None = None
        self.lock = threading.Lock()

    def _pid_file(self) -> Path:
        return SANDBOX_ROOT / "preview.pid"

    def stop(self) -> None:
        with self.lock:
            if self.process is not None:
                _kill_tree(self.process.pid)
                self.process = None
            pid_file = self._pid_file()
            if pid_file.exists():  # left over from before the app restarted
                try:
                    _kill_tree(int(pid_file.read_text().strip()))
                except ValueError:
                    pass
                pid_file.unlink(missing_ok=True)
            self.task_id = None

    def ensure(self, sandbox: Sandbox) -> None:
        if self.task_id != sandbox.task_id or self.process is None or self.process.poll() is not None:
            self.stop()
            node = shutil.which("node")
            frontend = sandbox.path / "frontend"
            if not node or not (frontend / "node_modules" / "next").exists():
                raise WorkshopError("The frontend tools are missing, so the sandbox app cannot start.")
            env = dict(os.environ, NEXT_PUBLIC_API_BASE_URL=BACKEND_URL, PORT=str(PREVIEW_PORT))
            flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
            with self.lock:
                # webpack: Turbopack refuses node_modules that live outside the sandbox folder
                self.process = subprocess.Popen(
                    [node, "node_modules/next/dist/bin/next", "dev", "--webpack", "-p", str(PREVIEW_PORT)],
                    cwd=frontend, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags,
                )
                SANDBOX_ROOT.mkdir(parents=True, exist_ok=True)
                self._pid_file().write_text(str(self.process.pid))
                self.task_id = sandbox.task_id
        deadline = time.time() + 180
        while time.time() < deadline:
            try:
                # Any answer means it's up (the first request also waits for the page to compile). An error
                # page is still worth a screenshot: it shows what broke.
                httpx.get(f"http://localhost:{PREVIEW_PORT}/", timeout=90)
                return
            except httpx.HTTPError:
                pass
            time.sleep(1)
        raise WorkshopError("The sandbox app did not start in time.")


preview = Preview()


def create_sandbox(task_id: int, title: str) -> Sandbox:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:30] or "task"
    branch = f"self/{task_id}-{slug}"
    path = SANDBOX_ROOT / "tasks" / str(task_id)
    if path.exists():
        remove_sandbox_dir(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    git(["worktree", "prune"], PROJECT_ROOT, check=False)
    base = git(["rev-parse", "HEAD"], PROJECT_ROOT).strip()
    git(["worktree", "add", "-b", branch, str(path), base], PROJECT_ROOT)
    _link_modules(path)
    return Sandbox(task_id, path, branch, base)


def reopen_sandbox(task_id: int, branch: str, base: str) -> Sandbox:
    """A fresh sandbox on a task's existing branch (Deploy removes the folder; the branch keeps the work)."""
    path = SANDBOX_ROOT / "tasks" / str(task_id)
    if path.exists():
        remove_sandbox_dir(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    git(["worktree", "prune"], PROJECT_ROOT, check=False)
    git(["worktree", "add", str(path), branch], PROJECT_ROOT)
    _link_modules(path)
    return Sandbox(task_id, path, branch, base)


def _link_modules(path: Path) -> None:
    """Share the project's frontend/node_modules with the sandbox instead of installing them again."""
    modules = PROJECT_ROOT / "frontend" / "node_modules"
    if modules.is_dir() and sys.platform == "win32":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(path / "frontend" / "node_modules"), str(modules)],
                       capture_output=True)
    elif modules.is_dir():
        os.symlink(modules, path / "frontend" / "node_modules")


def remove_sandbox_dir(path: Path) -> None:
    """Remove a worktree folder. The shared node_modules link is removed first, so the real one is never touched."""
    link = path / "frontend" / "node_modules"
    if os.path.lexists(link):
        if os.path.islink(link):
            os.unlink(link)
        else:
            os.rmdir(link)  # a junction: removes only the link (fails safely if it were a real folder)
    git(["worktree", "remove", "--force", str(path)], PROJECT_ROOT, check=False)
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)
    git(["worktree", "prune"], PROJECT_ROOT, check=False)


# --------------------------------------------------
# The model's tools
# --------------------------------------------------

def _tool(name: str, description: str, properties: dict, required: list[str] | None = None) -> dict:
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties, "required": required or []},
    }}


_SCREENS = "home: start screen; chat: the latest conversation; photos: Photos page; workshop: Workshop page; settings: the Settings dialog open."

TOOLS = [
    _tool("ws_list_files", "List the project's source files in a folder.",
          {"dir": {"type": "string", "description": "Folder relative to the project, e.g. frontend/src/components."}}),
    _tool("ws_read_file", "Read a source file (up to 400 lines at a time). Each line is shown as '12| code'; the number "
          "is not part of the file.",
          {"path": {"type": "string"}, "start_line": {"type": "integer"}, "end_line": {"type": "integer"}}, ["path"]),
    _tool("ws_search", "Find text in the source files (case-insensitive). Shows file:line: text.",
          {"query": {"type": "string"}, "dir": {"type": "string"}}, ["query"]),
    _tool("ws_plan", "Before changing any file, write your plan: a short list of the files you will change and what "
          "you will change in each. Call it again if the plan changes.",
          {"plan": {"type": "string"},
           "view": {"type": "string", "enum": list(VIEWS),
                    "description": "The screen where the change shows, for the before/after screenshots. " + _SCREENS}},
          ["plan"]),
    _tool("ws_replace_lines", "Replace lines start_line to end_line (both included, numbers from ws_read_file) with "
          "new text. Empty text deletes them. Read the file again before the next change: later line numbers shift.",
          {"path": {"type": "string"}, "start_line": {"type": "integer"}, "end_line": {"type": "integer"},
           "replacement": {"type": "string"}}, ["path", "start_line", "end_line", "replacement"]),
    _tool("ws_edit_file", "Replace one exact, unique piece of text in a file. Copy the text exactly from the file "
          "(without the line numbers).",
          {"path": {"type": "string"}, "target": {"type": "string"}, "replacement": {"type": "string"}},
          ["path", "target", "replacement"]),
    _tool("ws_write_file", "Create a new file, or replace a whole file.",
          {"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"]),
    _tool("ws_check", "Run the TypeScript check and the backend tests on the sandbox. Fix everything it reports.", {}),
    _tool("ws_screenshot", "Take a screenshot of the sandbox app to see how the change looks.",
          {"view": {"type": "string", "enum": list(VIEWS), "description": _SCREENS},
           "width": {"type": "string", "enum": list(WINDOW_SIZES),
                     "description": "phone: a narrow window (about 500 pixels) with the phone layout."}}),
]

SYSTEM_PROMPT = """You are improving the source code of "Local AI", the app you run inside, working in a sandbox copy of the project.
Your changes only reach the real app after the user reviews them and clicks Deploy.

{notes}

How to work:
1. Find the relevant files with ws_search or ws_list_files, and read them with ws_read_file.
2. Before changing anything, call ws_plan: which files you will change, what you will change in each, and which screen shows it.
3. Make small, focused changes: ws_replace_lines with the line numbers from ws_read_file (read the file again after each change, the numbers shift), or ws_edit_file with the exact text. Keep TypeScript types correct and keep the existing style.
4. Run ws_check after changing code and fix every error it reports.
5. For visual changes, use ws_screenshot on the screen you changed to look at the result and improve it.
6. When the task is done and ws_check passes, reply with a short summary of what you changed and why. That reply ends the task.
Never stop to announce what you will do next ("Let me write the file:"): do it with the tools right away. A reply without a tool call means you are finished.
Write the summary in the language of the task."""

# Used when the project has no WORKSHOP.md.
DEFAULT_NOTES = """Project layout:
- frontend/ (Next.js 16, React 19, TypeScript, Tailwind CSS 4). Main screen: frontend/src/app/page.tsx. Components: frontend/src/components/. Data and API calls: frontend/src/lib/ (types.ts, api.ts). Colors are theme tokens in frontend/src/app/globals.css, used as Tailwind classes like bg-panel, text-mute, border-line. Icons come from lucide-react. Client components start with "use client".
- backend/ (FastAPI, Python): main.py (endpoints), settings.py, models.py, schemas.py. Tests in tests/.
Protected (you cannot change them): backend/workshop.py, backend/agent.py, backend/tools.py, backend/web.py, backend/keys.py, existing files in tests/, setup files."""


def system_prompt(sandbox: Sandbox) -> str:
    """The rules plus the project's own notes (WORKSHOP.md), so the model doesn't spend steps finding its way."""
    notes_path = sandbox.path / NOTES_FILE
    try:
        notes = notes_path.read_text(encoding="utf-8", errors="replace").strip()[:6000]
    except OSError:
        notes = ""
    return SYSTEM_PROMPT.format(notes=notes or DEFAULT_NOTES)


PLAN_FIRST = ("Write your plan with ws_plan first: which files you will change and what you will change in each. "
              "Then make the change.")
REVIEW_MESSAGE = (
    "The checks pass. Before you finish, check your change against the task.\n\nThe task:\n{request}\n\n"
    "Everything you changed (a diff: lines starting with - were removed, + were added):\n{diff}\n\n"
    "Does it do what the task asked, and only that? If you removed or rewrote anything the task did not ask for, "
    "or something is missing, fix it now with the tools and run ws_check. If it is right, reply with your final summary."
)

MAX_FIX_ROUNDS = 3  # times failing checks are sent back to the model before giving up
MAX_NUDGES = 2  # times the model is reminded to act instead of describing what it will do

NUDGE_MESSAGE = (
    "You described more work but did not do it. Do it now with the tools (for example ws_write_file or "
    "ws_edit_file). Only reply without a tool call when everything is finished and ws_check passes."
)
FIX_MESSAGE = (
    "The checks failed, so the task is not finished yet (fix round {round} of {total}). Fix these errors with "
    "the tools, run ws_check, and only reply with a summary when it passes.\n\n{errors}"
)

_UNFINISHED = re.compile(
    r"\b(let me|let's|i will|i'll|i am going to|i'm going to|next,? i|now i)\b", re.IGNORECASE
)


def looks_unfinished(text: str) -> bool:
    """A reply that announces more work ("Let me write the complete file:") instead of finishing."""
    tail = text.strip()[-240:]
    return not tail or tail.endswith(":") or bool(_UNFINISHED.search(tail))


def check_report(result: dict[str, Any]) -> str:
    """The failing parts of a checks result, for the model to fix."""
    if result["ok"]:
        return "All checks passed: TypeScript and the backend tests."
    parts = []
    if result.get("conflicts") and not result["conflicts"]["ok"]:
        parts.append(result["conflicts"]["output"])
    if not result["typescript"]["ok"]:
        parts.append("TypeScript errors:\n" + result["typescript"]["output"][-2500:])
    if not result["tests"]["ok"]:
        parts.append("Test failures:\n" + result["tests"]["output"][-2500:])
    return "\n\n".join(parts)


# --------------------------------------------------
# Running a task (background thread)
# --------------------------------------------------

_run_lock = threading.Lock()
_running: dict[int, threading.Event] = {}  # task id -> stop flag


def running_task_id() -> int | None:
    return next(iter(_running), None)


def _save(task_id: int, **fields: Any) -> None:
    with SessionLocal() as session:
        task = session.get(WorkshopTask, task_id)
        if task is None:
            return
        for key, value in fields.items():
            setattr(task, key, value)
        session.commit()


def _append(task_id: int, field: str, item: dict) -> None:
    with SessionLocal() as session:
        task = session.get(WorkshopTask, task_id)
        if task is None:
            return
        items = json.loads(getattr(task, field) or "[]")
        if field == "screenshots":  # a newer screenshot with the same name replaces the old one
            items = [i for i in items if i.get("name") != item.get("name")]
        items.append(item)
        setattr(task, field, json.dumps(items, ensure_ascii=False))
        session.commit()


def _record_step(task_id: int, name: str, args: dict[str, Any], ok: bool, output: str) -> None:
    _append(task_id, "steps", {
        "tool_name": name,
        "arguments": {k: v for k, v in args.items() if k not in ("content", "target", "replacement", "plan")},
        "ok": ok,
        "output": output[:3000],
        "photos": [],
    })


def _merging(sandbox: Sandbox) -> bool:
    """Whether the sandbox is in the middle of combining its work with a newer version of the app."""
    return bool(git(["rev-parse", "-q", "--verify", "MERGE_HEAD"], sandbox.path, check=False).strip())


_CONFLICT_MARKER = re.compile(r"^(<{7}|>{7})( |$)")


def leftover_conflicts(sandbox: Sandbox) -> list[str]:
    """While combining with a newer version: changed files that still have git's conflict markers."""
    if not _merging(sandbox):
        return []
    found = []
    for name in git(["diff", "--name-only", "HEAD"], sandbox.path).splitlines():
        path = sandbox.path / name
        if path.suffix.lower() not in TEXT_SUFFIXES or not path.is_file():
            continue
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        hits = [n for n, line in enumerate(lines, 1) if _CONFLICT_MARKER.match(line)]
        if hits:
            found.append(f"{name} (line {hits[0]})")
    return found


def run_all_checks(sandbox: Sandbox) -> dict[str, Any]:
    """The checks, plus: no conflict markers may be left behind when combining with a newer version."""
    result = sandbox.run_checks()
    leftovers = leftover_conflicts(sandbox)
    if leftovers:
        result = {**result, "ok": False, "conflicts": {
            "ok": False,
            "output": "Conflict markers (<<<<<<<, =======, >>>>>>>) are still in: " + ", ".join(leftovers)
                      + ". Rewrite each clash so it keeps both versions' features, and remove the marker lines.",
        }}
    return result


def _restore_generated(sandbox: Sandbox) -> None:
    """Put back files Next.js rewrites by itself (from the commit, not the index), so they never count as changes.
    While combining with a newer version of the app, its copy wins."""
    source = "MERGE_HEAD" if _merging(sandbox) else "HEAD"
    for generated in GENERATED_FILES:
        git(["checkout", source, "--", generated], sandbox.path, check=False)


def _has_changes(sandbox: Sandbox) -> bool:
    """Whether the files differ from the sandbox's starting commit. Stages everything (the commit does too)."""
    _restore_generated(sandbox)
    git(["add", "-A"], sandbox.path)
    return bool(git(["diff", "--cached", "--name-only", "HEAD"], sandbox.path).strip())


def _model_sees_images(provider: str, model: str) -> bool:
    if provider != "ollama":
        return True
    from . import agent

    try:
        response = httpx.post(f"{agent.OLLAMA_URL}/api/show", json={"model": model}, timeout=10)
        return "vision" in (response.json().get("capabilities") or [])
    except (httpx.HTTPError, ValueError):
        return False


def _compact(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Shorten old tool output and drop old screenshots so long runs fit in a small model's context."""
    tool_positions = [i for i, m in enumerate(messages) if m.get("role") == "tool"]
    keep_full = set(tool_positions[-8:])
    image_positions = [i for i, m in enumerate(messages) if m.get("images")]
    keep_image = set(image_positions[-1:])
    compacted = []
    for index, message in enumerate(messages):
        message = dict(message)
        if message.get("role") == "tool" and index not in keep_full and len(message.get("content", "")) > 400:
            message["content"] = message["content"][:400] + "\n[... older output shortened ...]"
        if message.get("images") and index not in keep_image:
            message.pop("images")
            message["content"] = "(An earlier screenshot was here.)"
        compacted.append(message)
    return compacted


def _execute(
    sandbox: Sandbox, name: str, args: dict[str, Any], shot_number: int
) -> tuple[bool, str, Path | None, dict[str, Any] | None]:
    """(ok, output for the model, screenshot or None, checks result when the tool was ws_check)."""
    try:
        if name == "ws_list_files":
            return True, sandbox.list_files(str(args.get("dir") or ".")), None, None
        if name == "ws_read_file":
            return True, sandbox.read_file(str(args.get("path", "")), args.get("start_line"), args.get("end_line")), None, None
        if name == "ws_search":
            return True, sandbox.search(str(args.get("query", "")), str(args.get("dir") or ".")), None, None
        if name == "ws_edit_file":
            return True, sandbox.edit_file(str(args.get("path", "")), str(args.get("target", "")),
                                           str(args.get("replacement", ""))), None, None
        if name == "ws_replace_lines":
            return True, sandbox.replace_lines(str(args.get("path", "")), args.get("start_line"), args.get("end_line"),
                                               str(args.get("replacement") or "")), None, None
        if name == "ws_write_file":
            return True, sandbox.write_file(str(args.get("path", "")), str(args.get("content", ""))), None, None
        if name == "ws_check":
            result = run_all_checks(sandbox)
            return result["ok"], check_report(result), None, result
        if name == "ws_screenshot":
            view = str(args.get("view") or "home")
            view = view if view in VIEWS else "home"
            width = "phone" if args.get("width") == "phone" else "desktop"
            path = sandbox.screenshot(view, f"step-{shot_number}-{view}", width)
            return True, f"Screenshot of the {view} view taken{' at phone width' if width == 'phone' else ''}.", path, None
        return False, f"Unknown tool: {name}", None, None
    except WorkshopError as error:
        return False, str(error), None, None
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        return False, f"{name} failed: {error}", None, None


async def _complete(provider: str, model: str, messages: list[dict[str, Any]], tools: list[dict]) -> dict[str, Any]:
    from . import agent

    options = {"num_ctx": CONTEXT_TOKENS} if provider == "ollama" else None
    reply: dict[str, Any] | None = None
    async for kind, value in agent.model_stream(provider, model, _compact(messages), tools, options=options):
        if kind == "message":
            reply = value
    if reply is None:
        raise WorkshopError("The model sent no reply.")
    return reply


async def _run(
    task_id: int, sandbox: Sandbox, request: str, opening: str, stop: threading.Event, before_shot: bool
) -> None:
    """request: the user's task (for the commit). opening: the first message to the model."""
    from . import agent

    provider, model = agent.current_choice()
    sees_images = _model_sees_images(provider, model)
    _save(task_id, provider=provider, model=model)

    # With a plan, the before screenshot waits for it: the plan says which screen the change shows on,
    # and no file can change before it.
    planned = not REQUIRE_PLAN or bool(_last_plan(task_id))
    shoot_before_at_plan = before_shot and not planned
    if before_shot and planned:
        _before_screenshot(task_id, sandbox, "home")

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt(sandbox)},
        {"role": "user", "content": opening},
    ]
    summary = ""
    shots = len(list(sandbox.shots_dir.glob("step-*.png"))) if sandbox.shots_dir.exists() else 0
    last_checks: dict[str, Any] | None = None
    edited_since_check = True
    fix_rounds = 0
    nudges = 0
    reviewed = not SELF_REVIEW
    for _ in range(MAX_STEPS):
        if stop.is_set():
            break
        reply = await _complete(provider, model, messages, TOOLS)
        _, text = agent.split_thinking(reply.get("content") or "")
        calls = reply.get("tool_calls") or []

        if not calls:  # the model says it is finished; make sure it really is
            text = text.strip()
            if looks_unfinished(text) and nudges < MAX_NUDGES:
                nudges += 1
                _record_step(task_id, "ws_nudge", {}, True,
                             "The model described more work instead of doing it, so it was told to keep going.")
                messages += [{"role": "assistant", "content": text}, {"role": "user", "content": NUDGE_MESSAGE}]
                continue
            if await asyncio.to_thread(_has_changes, sandbox):
                if last_checks is None or edited_since_check:
                    last_checks = await asyncio.to_thread(run_all_checks, sandbox)
                    edited_since_check = False
                    _record_step(task_id, "ws_check", {"automatic": True}, last_checks["ok"],
                                 "Automatic check before finishing.\n" + check_report(last_checks))
                if not last_checks["ok"] and fix_rounds < MAX_FIX_ROUNDS:
                    fix_rounds += 1
                    messages += [
                        {"role": "assistant", "content": text},
                        {"role": "user", "content": FIX_MESSAGE.format(
                            round=fix_rounds, total=MAX_FIX_ROUNDS, errors=check_report(last_checks))},
                    ]
                    continue
                if last_checks["ok"] and not reviewed:  # one look at its own diff before it is done
                    reviewed = True
                    _record_step(task_id, "ws_review", {}, True,
                                 "Asked to check its own change against the task before finishing.")
                    diff = await asyncio.to_thread(_review_diff, sandbox)
                    messages += [
                        {"role": "assistant", "content": text},
                        {"role": "user", "content": REVIEW_MESSAGE.format(request=request, diff=diff)},
                    ]
                    continue
            summary = text
            break

        messages.append({"role": "assistant", "content": text, "tool_calls": calls})
        for call in calls:
            if stop.is_set():
                break
            name, args = agent.parse_tool_call(call)
            if name == "ws_plan":
                plan = str(args.get("plan") or "").strip()
                view = str(args.get("view") or "home")
                if plan:
                    planned = True
                    output = "Plan saved. Now carry it out with the tools."
                    if shoot_before_at_plan:  # nothing has changed yet: this is how it looks before
                        shoot_before_at_plan = False
                        await asyncio.to_thread(_before_screenshot, task_id, sandbox, view if view in VIEWS else "home")
                else:
                    output = "The plan was empty. " + PLAN_FIRST
                _record_step(task_id, "ws_plan", {"view": view} if plan else {}, bool(plan), plan or output)
                messages.append({"role": "tool", "tool_name": name, "tool_call_id": call.get("id"), "content": output})
                continue
            if name in EDIT_TOOLS and not planned:
                _record_step(task_id, name, args, False, PLAN_FIRST)
                messages.append({"role": "tool", "tool_name": name, "tool_call_id": call.get("id"), "content": PLAN_FIRST})
                continue
            shots += name == "ws_screenshot"
            ok, output, image, checks_result = await asyncio.to_thread(_execute, sandbox, name, args, shots)
            if ok and name in EDIT_TOOLS:
                edited_since_check = True
            if checks_result is not None:
                last_checks, edited_since_check = checks_result, False
            _record_step(task_id, name, args, ok, output)
            messages.append({"role": "tool", "tool_name": name, "tool_call_id": call.get("id"), "content": output[:8000]})
            if image is not None:
                _append(task_id, "screenshots", {"name": image.stem, "label": f"Step {shots}"})
                if sees_images:
                    messages.append({
                        "role": "user",
                        "content": f"Here is the screenshot ({args.get('view') or 'home'} view).",
                        "images": [base64.b64encode(image.read_bytes()).decode()],
                    })
    else:
        summary = summary or f"Stopped after {MAX_STEPS} steps."

    if stop.is_set():
        _save(task_id, status="stopped", summary=summary or "Stopped by you.", finished_at=datetime.now(timezone.utc))
        return

    _save(task_id, status="checking", summary=summary)
    if not await asyncio.to_thread(_has_changes, sandbox):
        _save(task_id, status="failed", error="The model did not change any files.", finished_at=datetime.now(timezone.utc))
        return

    # Reuse the last result when nothing was edited since.
    checks = last_checks if last_checks is not None and not edited_since_check else await asyncio.to_thread(run_all_checks, sandbox)
    _save(task_id, checks=json.dumps(checks, ensure_ascii=False))
    await asyncio.to_thread(_after_screenshot, task_id, sandbox)

    if not checks["ok"]:
        rounds = f" even after {fix_rounds} fix round{'s' if fix_rounds != 1 else ''}" if fix_rounds else ""
        _save(task_id, status="failed",
              error=f"The checks did not pass{rounds}, so nothing was committed. Continue lets it keep working on it.",
              finished_at=datetime.now(timezone.utc))
        return

    title = _title(request)
    if not _has_changes(sandbox):  # also puts back generated files the checks and screenshots rewrote
        _save(task_id, status="failed", error="The model did not change any files.", finished_at=datetime.now(timezone.utc))
        return
    git([*AUTHOR, "commit", "-q", "-m", f"Workshop: {title}", "-m", summary or "No summary.",
         "-m", f"Requested in the app: {request[:500]}"], sandbox.path)
    head = git(["rev-parse", "HEAD"], sandbox.path).strip()
    _save(task_id, status="ready", result_commit=head, finished_at=datetime.now(timezone.utc))


def _plan_from_steps(steps_json: str | None) -> str:
    for step in reversed(json.loads(steps_json or "[]")):
        if step.get("tool_name") == "ws_plan" and step.get("ok"):
            return str(step.get("output") or "")
    return ""


def _last_plan(task_id: int) -> str:
    """The task's latest plan, from any run of it (a Continue or Update keeps the first run's plan)."""
    with SessionLocal() as session:
        task = session.get(WorkshopTask, task_id)
        return _plan_from_steps(task.steps) if task else ""


def _before_screenshot(task_id: int, sandbox: Sandbox, view: str) -> None:
    try:  # how it looks before any change
        sandbox.screenshot(view, f"before-{view}")
        _append(task_id, "screenshots", {"name": f"before-{view}", "label": "Before"})
    except WorkshopError as error:
        logger.info("No before screenshot: %s", error)


def _after_screenshot(task_id: int, sandbox: Sandbox) -> None:
    """The same screen as the before screenshot (home when there is none), now with the change."""
    with SessionLocal() as session:
        task = session.get(WorkshopTask, task_id)
        shots = json.loads(task.screenshots or "[]") if task else []
    before = next((s["name"] for s in shots if str(s.get("name", "")).startswith("before-")), "before-home")
    view = before.removeprefix("before-")
    view = view if view in VIEWS else "home"
    try:
        sandbox.screenshot(view, f"after-{view}")
        _append(task_id, "screenshots", {"name": f"after-{view}", "label": "After"})
    except WorkshopError as error:
        logger.info("No after screenshot: %s", error)


def _review_diff(sandbox: Sandbox, limit: int = 6000) -> str:
    """Everything the task changed so far, for the model's self-review."""
    _has_changes(sandbox)  # stages it, without files Next.js rewrote
    patch = git(["diff", "--cached", sandbox.base_commit], sandbox.path)
    return patch[:limit] + ("\n[... rest of the diff not shown ...]" if len(patch) > limit else "")


def _worker(task_id: int, job: Callable[[], Awaitable[None]]) -> None:
    """Runs one task's job (a model run, or an update) in a background thread."""
    try:
        asyncio.run(job())
    except Exception as error:  # noqa: BLE001 - report every failure on the task
        logger.exception("Workshop task %s failed", task_id)
        message = str(error) or type(error).__name__
        _save(task_id, status="failed", error=message[:2000], finished_at=datetime.now(timezone.utc))
    finally:
        preview.stop()
        with _run_lock:
            _running.pop(task_id, None)


def _title(request: str) -> str:
    first = " ".join(request.strip().split("\n")[0].split())
    return first[:80] + ("…" if len(first) > 80 else "")


def start_task(request: str) -> int:
    request = request.strip()
    if len(request) < 5:
        raise WorkshopError("Describe the change you want in a sentence or two.")
    title = _title(request)
    with _run_lock:
        if _running:
            raise WorkshopError("Another Workshop task is still running. Wait for it or stop it first.")
        with SessionLocal() as session:
            task = WorkshopTask(request=request, title=title, status="running")
            session.add(task)
            session.commit()
            task_id = task.id
        try:
            sandbox = create_sandbox(task_id, title)
        except (WorkshopError, OSError, subprocess.SubprocessError) as error:
            _save(task_id, status="failed", error=f"Could not create the sandbox: {error}",
                  finished_at=datetime.now(timezone.utc))
            raise WorkshopError(f"Could not create the sandbox: {error}")
        _save(task_id, branch=sandbox.branch, sandbox_path=str(sandbox.path), base_commit=sandbox.base_commit)
        stop = threading.Event()
        _running[task_id] = stop
    threading.Thread(target=_worker, args=(task_id, lambda: _run(task_id, sandbox, request, request, stop, True)),
                     name=f"workshop-{task_id}", daemon=True).start()
    return task_id


def can_continue(task: WorkshopTask) -> bool:
    # Not checking _running here: a failed or stopped run is over, even while its cleanup takes a moment,
    # and the page stops refreshing once the status is final.
    return (
        task.status in ("failed", "stopped")
        and bool(task.sandbox_path and task.branch and task.base_commit)
        and Path(task.sandbox_path).exists()
    )


def _continue_prompt(sandbox: Sandbox, request: str, error: str | None, checks_json: str | None,
                     instructions: str, plan: str = "") -> str:
    _has_changes(sandbox)  # stages the work so far, without files Next.js rewrote
    stat = git(["diff", "--cached", "--stat", sandbox.base_commit], sandbox.path).strip()
    patch = git(["diff", "--cached", sandbox.base_commit], sandbox.path)
    if len(patch) > 6000:
        patch = patch[:6000] + "\n[... rest of the diff not shown ...]"
    problems = ""
    if checks_json:
        checks = json.loads(checks_json)
        if not checks.get("ok"):
            problems = check_report(checks)
    if not problems:
        problems = error or "It was stopped before it finished."
    extra = f"\n\nExtra instructions from the user: {instructions}" if instructions else ""
    return (
        f"Task: {request}\n\n"
        "You already worked on this task in this sandbox, but it is not finished. Your earlier conversation is "
        "not remembered, so read the files you need again before changing them.\n\n"
        + (f"Your plan:\n{plan}\n\n" if plan else "")
        + f"Your changes so far:\n{stat or '(no changes yet)'}\n\n{patch}\n\n"
        f"What went wrong last time:\n{problems}{extra}\n\n"
        "Continue the task: fix what is broken, run ws_check, and reply with a short summary when it passes."
    )


def continue_task(task_id: int, instructions: str = "") -> None:
    """Pick up a failed or stopped task in its own sandbox, with what went wrong and any extra instructions."""
    instructions = " ".join(instructions.split())[:2000]
    with _run_lock:
        if task_id in _running:
            raise WorkshopError("This task is still finishing up. Try again in a moment.")
        if _running:
            raise WorkshopError("Another Workshop task is still running. Wait for it or stop it first.")
        with SessionLocal() as session:
            task = _get(session, task_id)
            if task.status not in ("failed", "stopped"):
                raise WorkshopError("Only a failed or stopped task can be continued.")
            if not can_continue(task):
                raise WorkshopError("This task's sandbox is gone, so it can't be continued. Start a new task instead.")
            request = task.request
            sandbox = Sandbox(task_id, Path(task.sandbox_path), task.branch, task.base_commit)
            opening = _continue_prompt(sandbox, request, task.error, task.checks, instructions,
                                       _plan_from_steps(task.steps))
            if instructions:
                task.request = f"{request}\n\nFollow-up: {instructions}"
            task.status, task.error, task.finished_at = "running", None, None
            session.commit()
            full_request = task.request
        stop = threading.Event()
        _running[task_id] = stop
    threading.Thread(target=_worker, args=(task_id, lambda: _run(task_id, sandbox, full_request, opening, stop, False)),
                     name=f"workshop-{task_id}", daemon=True).start()


# --------------------------------------------------
# Update: catch a finished task up with the latest version of the app
# --------------------------------------------------

def is_behind(task: WorkshopTask) -> bool:
    """A finished task made from an older version of the app (you pulled updates, or deployed something else
    since). Deploy may then clash; Update combines it with the latest version first."""
    return task.status == "ready" and bool(task.branch) and _branch_is_behind(task.branch)


def _branch_is_behind(branch: str) -> bool:
    result = subprocess.run(["git", "merge-base", "--is-ancestor", "HEAD", branch], cwd=PROJECT_ROOT,
                            capture_output=True)
    return result.returncode == 1  # 0: has the latest version; 128: no such branch


def _merge_latest(sandbox: Sandbox, latest: str, title: str) -> list[str]:
    """Merge the app's latest commit into the task's branch. Returns the files that clash (empty: merged)."""
    result = subprocess.run(
        ["git", *AUTHOR, "merge", "--no-ff", "--no-edit", "-m", f"Workshop: update to the latest app ({title})", latest],
        cwd=sandbox.path, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
    )
    if result.returncode == 0:
        return []
    clashes = git(["diff", "--name-only", "--diff-filter=U"], sandbox.path).splitlines()
    if not clashes:
        git(["merge", "--abort"], sandbox.path, check=False)
        raise WorkshopError("Could not combine it with the latest version of the app: "
                            + (result.stderr or result.stdout).strip()[:1000])
    return clashes


def _clash_excerpts(sandbox: Sandbox, files: list[str], limit: int = 6000) -> str:
    """The clashing parts of each file, with a little context, so the model can see them right away."""
    parts = []
    for name in files:
        try:
            lines = (sandbox.path / name).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        start = None
        for index, line in enumerate(lines):
            if line.startswith("<<<<<<<"):
                start = index
            elif line.startswith(">>>>>>>") and start is not None:
                low, high = max(0, start - 3), min(len(lines), index + 4)
                parts.append(f"In {name}:\n" + "\n".join(lines[low:high]))
                start = None
    text = "\n\n".join(parts)
    return text[:limit] + ("\n[... more clashes not shown; read the files ...]" if len(text) > limit else "")


def _clash_prompt(sandbox: Sandbox, request: str, clashes: list[str]) -> str:
    return (
        f"Task: {request}\n\n"
        "You finished this task earlier, but the app has changed since then (newer updates were added). Your change "
        "was combined with the latest version, but git could not combine these files by itself:\n"
        + "\n".join(f"- {name}" for name in clashes)
        + "\n\nIn each clash, the part between <<<<<<< HEAD and ======= is your version; the part between ======= "
        "and >>>>>>> is the app's newer version. Rewrite every clash so the file keeps BOTH the app's newer "
        "features and your change, and remove all the marker lines. Read each file before editing it.\n\n"
        f"The clashes:\n\n{_clash_excerpts(sandbox, clashes)}\n\n"
        "Then run ws_check, fix anything it reports, and reply with a short summary when it passes."
    )


async def _update(task_id: int, sandbox: Sandbox, request: str, clashes: list[str], previous_summary: str,
                  stop: threading.Event) -> None:
    if clashes:
        _record_step(task_id, "ws_update", {"clashes": clashes}, True,
                     "Combined with the latest version of the app. These files clash and need sorting out: "
                     + ", ".join(clashes))
        opening = _clash_prompt(sandbox, request, clashes)
    else:
        _record_step(task_id, "ws_update", {}, True, "Combined with the latest version of the app without clashes.")
        checks = await asyncio.to_thread(run_all_checks, sandbox)
        _record_step(task_id, "ws_check", {"automatic": True}, checks["ok"],
                     "Checking the combined version.\n" + check_report(checks))
        if checks["ok"]:
            _save(task_id, status="checking", checks=json.dumps(checks, ensure_ascii=False))
            await asyncio.to_thread(_after_screenshot, task_id, sandbox)
            head = git(["rev-parse", "HEAD"], sandbox.path).strip()
            _save(task_id, status="ready", result_commit=head, finished_at=datetime.now(timezone.utc))
            return
        opening = (
            f"Task: {request}\n\nYou finished this task earlier. Your change was just combined with the latest "
            "version of the app (newer updates were added), and now the checks fail:\n\n"
            f"{check_report(checks)}\n\nFix these errors with the tools without removing the app's newer features, "
            "run ws_check, and reply with a short summary when it passes."
        )
    await _run(task_id, sandbox, request, opening, stop, False)
    with SessionLocal() as session:  # keep what the change does; add how the update went
        task = session.get(WorkshopTask, task_id)
        if task is not None and previous_summary and task.summary and task.summary != previous_summary:
            task.summary = f"{previous_summary}\n\nUpdated to the latest version of the app: {task.summary}"
            session.commit()


def update_task(task_id: int) -> None:
    """Combine a finished task with the latest version of the app, so Deploy won't clash. Clashing files go to
    the model to sort out; either way the checks run again before it is ready to deploy."""
    with _run_lock:
        if _running:
            raise WorkshopError("Another Workshop task is still running. Wait for it or stop it first.")
        with SessionLocal() as session:
            task = _get(session, task_id)
            if task.status != "ready" or not task.branch:
                raise WorkshopError("Only a finished task that is ready to deploy can be updated.")
            if not is_behind(task):
                raise WorkshopError("It already includes the latest version of the app. Deploy it as it is.")
            request, branch, title, summary = task.request, task.branch, task.title, task.summary or ""
        latest = git(["rev-parse", "HEAD"], PROJECT_ROOT).strip()
        sandbox = reopen_sandbox(task_id, branch, latest)
        clashes = _merge_latest(sandbox, latest, title)
        # From now on the change is shown against the latest version.
        _save(task_id, status="running", base_commit=latest, result_commit=None, error=None, finished_at=None)
        stop = threading.Event()
        _running[task_id] = stop
    threading.Thread(target=_worker, args=(task_id, lambda: _update(task_id, sandbox, request, clashes, summary, stop)),
                     name=f"workshop-{task_id}", daemon=True).start()


def stop_task(task_id: int) -> None:
    flag = _running.get(task_id)
    if flag is None:
        raise WorkshopError("That task is not running.")
    flag.set()


def wait_until_idle(timeout: float = 60.0) -> bool:
    """For tests."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not _running:
            return True
        time.sleep(0.05)
    return False


def mark_interrupted() -> None:
    """At startup: tasks that were running when the app stopped can't continue."""
    preview.stop()
    with SessionLocal() as session:
        for task in session.execute(
            select(WorkshopTask).where(WorkshopTask.status.in_(["running", "checking"]))
        ).scalars():
            task.status = "failed"
            task.error = "Stopped because the app restarted."
            task.finished_at = datetime.now(timezone.utc)
        session.commit()


# --------------------------------------------------
# Review, deploy, roll back, discard
# --------------------------------------------------

def _get(session, task_id: int) -> WorkshopTask:
    task = session.get(WorkshopTask, task_id)
    if task is None:
        raise WorkshopError("Task not found.")
    return task


def diff(task_id: int) -> dict[str, Any]:
    with SessionLocal() as session:
        task = _get(session, task_id)
        base, head, path = task.base_commit, task.result_commit, task.sandbox_path
    if not base:
        return {"files": [], "patch": ""}
    if head:
        cwd, spec = PROJECT_ROOT, [base, head]
    elif path and Path(path).exists():
        git(["add", "-A"], Path(path))  # include new files in the sandbox's view of the change
        cwd, spec = Path(path), ["--cached", base]
    else:
        return {"files": [], "patch": ""}
    files = []
    for line in git(["diff", "--numstat", *spec], cwd).splitlines():
        added, removed, name = (line.split("\t") + ["", "", ""])[:3]
        files.append({"path": name, "added": int(added) if added.isdigit() else 0,
                      "removed": int(removed) if removed.isdigit() else 0})
    patch = git(["diff", *spec], cwd)
    if len(patch) > 200_000:
        patch = patch[:200_000] + "\n[... diff shortened ...]"
    return {"files": files, "patch": patch}


def deploy(task_id: int) -> None:
    if _running:
        raise WorkshopError("Wait until the running task finishes: deploying restarts the app's backend.")
    with SessionLocal() as session:
        task = _get(session, task_id)
        if task.status != "ready" or not task.branch:
            raise WorkshopError("Only a finished task whose checks passed can be deployed.")
        branch, title, sandbox_path = task.branch, task.title, task.sandbox_path
    if sandbox_path:  # the commit lives on the branch; the sandbox folder is no longer needed
        remove_sandbox_dir(Path(sandbox_path))
    before = git(["rev-parse", "HEAD"], PROJECT_ROOT).strip()
    try:
        git([*AUTHOR, "merge", "--no-ff", "-m", f"Deploy Workshop task: {title}", branch], PROJECT_ROOT)
    except WorkshopError as error:
        git(["merge", "--abort"], PROJECT_ROOT, check=False)
        hints = []
        if _branch_is_behind(branch):
            hints.append("Your app changed since this task started and both touch the same code: press Update to "
                         "combine it with the latest version first.")
        if project_is_dirty():
            hints.append("Your project has uncommitted changes that clash with it: commit or undo them first.")
        raise WorkshopError(" ".join(["Could not deploy. Nothing was changed.", *hints, f"Details: {error}"]))
    merged = git(["rev-parse", "HEAD"], PROJECT_ROOT).strip()
    # Saved right away: the merge makes the backend reload within moments.
    _save(task_id, status="deployed", merge_commit=merged, deployed_from=before, deployed_at=datetime.now(timezone.utc))
    git(["branch", "-d", branch], PROJECT_ROOT, check=False)


def rollback(task_id: int) -> None:
    if _running:
        raise WorkshopError("Wait until the running task finishes.")
    with SessionLocal() as session:
        task = _get(session, task_id)
        if task.status != "deployed" or not task.merge_commit:
            raise WorkshopError("Only a deployed task can be rolled back.")
        merge_commit, title = task.merge_commit, task.title
    if subprocess.run(["git", "merge-base", "--is-ancestor", merge_commit, "HEAD"], cwd=PROJECT_ROOT).returncode != 0:
        raise WorkshopError("That deploy is not part of the current version any more, so it can't be rolled back here.")
    try:
        git([*AUTHOR, "revert", "--no-edit", "-m", "1", merge_commit], PROJECT_ROOT)
    except WorkshopError as error:
        git(["revert", "--abort"], PROJECT_ROOT, check=False)
        raise WorkshopError("Could not roll back: later changes depend on it. Nothing was changed. Details: " + str(error))
    _save(task_id, status="rolled_back", finished_at=datetime.now(timezone.utc))


def discard(task_id: int) -> None:
    with SessionLocal() as session:
        task = _get(session, task_id)
        if task.id in _running:
            raise WorkshopError("Stop the task first.")
        if task.status in ("deployed", "rolled_back", "discarded"):
            raise WorkshopError("This task can't be discarded.")
        branch, sandbox_path = task.branch, task.sandbox_path
    if sandbox_path:
        remove_sandbox_dir(Path(sandbox_path))
    if branch:
        git(["branch", "-D", branch], PROJECT_ROOT, check=False)
    shutil.rmtree(SANDBOX_ROOT / "shots" / str(task_id), ignore_errors=True)
    _save(task_id, status="discarded", finished_at=datetime.now(timezone.utc))


def screenshot_path(task_id: int, name: str) -> Path:
    if not re.fullmatch(r"[a-z0-9-]+", name):
        raise WorkshopError("Bad screenshot name.")
    path = SANDBOX_ROOT / "shots" / str(task_id) / f"{name}.png"
    if not path.is_file():
        raise WorkshopError("Screenshot not found.")
    return path
