"""
Tools Registry for Local AI Assistant
Provides real system execution capabilities to Ollama via function calling:
- File Editing (read, write, edit files)
- Command Runner (PowerShell execution with safety guards)
- Downloads & Documents Organizer
- Photo Sorter (EXIF metadata & date)
- Storage Cleaner (Duplicate finder, Large file scanner)
"""

import os
import sys
import json
import shutil
import hashlib
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

# Ensure project root is in sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.organize_downloads import (
    DEFAULT_DOWNLOADS,
    run_organizer,
    undo_last,
    is_file_ready
)

# ---------------------------------------------------------------------------
# Path Helper
# ---------------------------------------------------------------------------

def resolve_path(path_str: str) -> Path:
    """Resolves path supporting ~ or relative to project root."""
    p = Path(path_str.strip('\'"'))
    if str(p).startswith("~"):
        return p.expanduser().resolve()
    if not p.is_absolute():
        return (PROJECT_ROOT / p).resolve()
    return p.resolve()


# ---------------------------------------------------------------------------
# Ollama Tool Definitions (JSON Schema)
# ---------------------------------------------------------------------------

TOOLS = [
    # 1. File Editing Tools
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Reads the text content of a file on the local machine.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Absolute or relative path of the file to read."
                    }
                },
                "required": ["path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Creates or overwrites a file on the local machine with the provided content.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Path where the file will be saved."
                    },
                    "content": {
                        "type": "string",
                        "description": "The full text content to write into the file."
                    }
                },
                "required": ["path", "content"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "Replaces a specific target string with new content in a local file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Path of the file to edit."
                    },
                    "target": {
                        "type": "string",
                        "description": "Exact text substring to be replaced."
                    },
                    "replacement": {
                        "type": "string",
                        "description": "New replacement text."
                    }
                },
                "required": ["path", "target", "replacement"]
            }
        }
    },

    # 2. Command Runner
    {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": "Executes a PowerShell terminal command on the user's Windows system and returns output.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "The PowerShell command line to execute."
                    }
                },
                "required": ["command"]
            }
        }
    },

    # 3. Downloads & Documents Organizer
    {
        "type": "function",
        "function": {
            "name": "organize_downloads",
            "description": (
                "Organizes and cleans the user's Downloads folder into clean categories "
                "(Media/Images, Documents/Study_University, Documents/Work_Reports, Documents/Finance, etc.)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "mode": {
                        "type": "string",
                        "enum": ["execute", "preview"],
                        "description": "'execute' moves the files; 'preview' only reports what will be moved."
                    }
                },
                "required": ["mode"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "undo_organize",
            "description": "Reverts the last Downloads organization run, moving files back to their original spots.",
            "parameters": {
                "type": "object",
                "properties": {}
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_downloads_status",
            "description": "Checks how many unorganized files are currently in the Downloads folder.",
            "parameters": {
                "type": "object",
                "properties": {}
            }
        }
    },

    # 4. Photo Sorter
    {
        "type": "function",
        "function": {
            "name": "sort_photos",
            "description": "Sorts photos into Year/Month folders (YYYY/MM) based on camera EXIF date or date taken.",
            "parameters": {
                "type": "object",
                "properties": {
                    "source_dir": {
                        "type": "string",
                        "description": "Directory containing photos (defaults to ~/Pictures or ~/Downloads/Media/Images)."
                    },
                    "execute": {
                        "type": "boolean",
                        "description": "Set true to move files, false to preview."
                    }
                }
            }
        }
    },

    # 5. Storage Cleaner
    {
        "type": "function",
        "function": {
            "name": "find_large_files",
            "description": "Scans a directory to find files larger than a given size threshold (in MB) taking up disk space.",
            "parameters": {
                "type": "object",
                "properties": {
                    "directory": {
                        "type": "string",
                        "description": "Directory to scan (defaults to ~/Downloads)."
                    },
                    "min_size_mb": {
                        "type": "number",
                        "description": "Minimum file size in megabytes (default 100MB)."
                    }
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "find_duplicate_files",
            "description": "Finds duplicate files in a folder by calculating SHA-256 content hashes.",
            "parameters": {
                "type": "object",
                "properties": {
                    "directory": {
                        "type": "string",
                        "description": "Directory to check for duplicates (defaults to ~/Downloads)."
                    }
                }
            }
        }
    }
]


# ---------------------------------------------------------------------------
# Tool Implementations
# ---------------------------------------------------------------------------

BLOCKED_COMMAND_KEYWORDS = [
    "format ", "del /f /s /q c:", "rmdir /s /q c:", "diskpart",
    "remove-item -recurse c:\\windows", "drop database"
]

def tool_read_file(path_str: str) -> str:
    path = resolve_path(path_str)
    if not path.exists():
        return f"Error: File '{path}' does not exist."
    if path.is_dir():
        return f"Error: Path '{path}' is a directory, not a file."

    try:
        content = path.read_text(encoding="utf-8", errors="replace")
        lines = content.splitlines()
        if len(lines) > 250:
            preview = "\n".join(lines[:250])
            return f"{preview}\n\n[... truncated {len(lines) - 250} remaining lines ...]"
        return content
    except Exception as e:
        return f"Error reading file '{path}': {e}"


def tool_write_file(path_str: str, content: str) -> str:
    path = resolve_path(path_str)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return f"Successfully saved file: {path} ({len(content)} characters)."
    except Exception as e:
        return f"Error writing file '{path}': {e}"


def tool_edit_file(path_str: str, target: str, replacement: str) -> str:
    path = resolve_path(path_str)
    if not path.exists():
        return f"Error: File '{path}' does not exist."

    try:
        content = path.read_text(encoding="utf-8", errors="replace")
        if target not in content:
            return f"Error: Target text not found in '{path}'. Please ensure exact whitespace matching."

        new_content = content.replace(target, replacement, 1)
        path.write_text(new_content, encoding="utf-8")
        return f"Successfully replaced target in '{path}'."
    except Exception as e:
        return f"Error editing file '{path}': {e}"


def tool_run_command(command: str) -> str:
    cmd_lower = command.lower()
    for blocked in BLOCKED_COMMAND_KEYWORDS:
        if blocked in cmd_lower:
            return f"Command rejected: dangerous operation detected ('{blocked}')."

    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            timeout=25.0
        )
        out = proc.stdout.strip()
        err = proc.stderr.strip()
        res = []
        if out:
            res.append(f"STDOUT:\n{out}")
        if err:
            res.append(f"STDERR:\n{err}")
        return "\n".join(res) if res else "Command finished with no output."
    except subprocess.TimeoutExpired:
        return "Command timed out after 25 seconds."
    except Exception as e:
        return f"Execution error: {e}"


def tool_sort_photos(source_dir_str: Optional[str] = None, execute: bool = False) -> str:
    src = resolve_path(source_dir_str) if source_dir_str else (DEFAULT_DOWNLOADS / "Media" / "Images")
    if not src.exists():
        src = DEFAULT_DOWNLOADS

    image_exts = {".jpg", ".jpeg", ".png", ".webp", ".tiff", ".bmp", ".dng"}
    candidates = [p for p in src.glob("*.*") if p.is_file() and p.suffix.lower() in image_exts]

    if not candidates:
        return f"No image files found to sort in {src}."

    try:
        from PIL import Image, ExifTags
    except ImportError:
        Image = None

    planned = []
    for img_path in candidates:
        date_taken = None
        if Image:
            try:
                with Image.open(img_path) as im:
                    exif = im.getexif()
                    if exif:
                        for tag_id, value in exif.items():
                            tag_name = ExifTags.TAGS.get(tag_id, "")
                            if tag_name in ("DateTimeOriginal", "DateTime"):
                                date_taken = datetime.strptime(str(value)[:10], "%Y:%m:%d")
                                break
            except Exception:
                pass

        if not date_taken:
            date_taken = datetime.fromtimestamp(img_path.stat().st_mtime)

        year_month = date_taken.strftime("%Y/%m")
        dest_dir = src / "Sorted_Photos" / year_month
        planned.append((img_path, dest_dir / img_path.name))

    if not execute:
        return f"Preview: Found {len(planned)} photos in {src}. Ready to sort into Year/Month folders under 'Sorted_Photos'."

    moved = 0
    for s_file, d_file in planned:
        d_file.parent.mkdir(parents=True, exist_ok=True)
        if not d_file.exists():
            shutil.move(str(s_file), str(d_file))
            moved += 1

    return f"Successfully organized {moved}/{len(planned)} photos into Year/Month folders in {src / 'Sorted_Photos'}."


def tool_find_large_files(directory_str: Optional[str] = None, min_size_mb: float = 100.0) -> str:
    target_dir = resolve_path(directory_str) if directory_str else DEFAULT_DOWNLOADS
    if not target_dir.exists():
        return f"Directory '{target_dir}' does not exist."

    min_bytes = int(min_size_mb * 1024 * 1024)
    large_files = []

    for root, _, files in os.walk(target_dir):
        for f in files:
            fp = Path(root) / f
            try:
                sz = fp.stat().st_size
                if sz >= min_bytes:
                    large_files.append((fp, sz))
            except Exception:
                continue

    if not large_files:
        return f"No files larger than {min_size_mb} MB found in {target_dir}."

    large_files.sort(key=lambda x: -x[1])
    lines = [f"Found {len(large_files)} large file(s) in {target_dir} (>= {min_size_mb} MB):"]
    for path, sz in large_files[:20]:
        sz_mb = round(sz / (1024 * 1024), 2)
        lines.append(f"- {path.name} ({sz_mb} MB) -> {path.parent}")

    return "\n".join(lines)


def tool_find_duplicates(directory_str: Optional[str] = None) -> str:
    target_dir = resolve_path(directory_str) if directory_str else DEFAULT_DOWNLOADS
    if not target_dir.exists():
        return f"Directory '{target_dir}' does not exist."

    size_map: Dict[int, List[Path]] = {}
    for root, _, files in os.walk(target_dir):
        for f in files:
            fp = Path(root) / f
            try:
                sz = fp.stat().st_size
                if sz > 1024:  # Ignore zero-byte or tiny files
                    size_map.setdefault(sz, []).append(fp)
            except Exception:
                continue

    # Only hash files that share the exact same byte size
    potential_duplicates = [paths for paths in size_map.values() if len(paths) > 1]
    if not potential_duplicates:
        return f"No duplicate files detected in {target_dir}."

    hash_map: Dict[str, List[Path]] = {}
    for paths in potential_duplicates:
        for p in paths:
            try:
                h = hashlib.sha256()
                with open(p, "rb") as f:
                    while chunk := f.read(65536):
                        h.update(chunk)
                hash_map.setdefault(h.hexdigest(), []).append(p)
            except Exception:
                continue

    duplicate_groups = [group for group in hash_map.values() if len(group) > 1]
    if not duplicate_groups:
        return f"Scanned files in {target_dir} — no identical content duplicates found."

    wasted_bytes = 0
    lines = [f"Found {len(duplicate_groups)} duplicate group(s):"]
    for group in duplicate_groups:
        orig = group[0]
        dupes = group[1:]
        size = orig.stat().st_size
        wasted_bytes += size * len(dupes)
        lines.append(f"\nOriginal: {orig.name} ({round(size / 1024, 1)} KB)")
        for d in dupes:
            lines.append(f"  Duplicate: {d}")

    wasted_mb = round(wasted_bytes / (1024 * 1024), 2)
    lines.append(f"\nPotential disk space to reclaim: {wasted_mb} MB.")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Master Dispatcher
# ---------------------------------------------------------------------------

def execute_tool(name: str, arguments: Dict[str, Any]) -> str:
    """Dispatches tool execution to the appropriate implementation."""
    try:
        # File Editing
        if name == "read_file":
            return tool_read_file(arguments["path"])
        elif name == "write_file":
            return tool_write_file(arguments["path"], arguments["content"])
        elif name == "edit_file":
            return tool_edit_file(arguments["path"], arguments["target"], arguments["replacement"])

        # Commands
        elif name == "run_command":
            return tool_run_command(arguments["command"])

        # Downloads
        elif name == "organize_downloads":
            mode = arguments.get("mode", "execute")
            should_execute = (mode == "execute")
            result = run_organizer(
                source_dir=DEFAULT_DOWNLOADS,
                target_dir=DEFAULT_DOWNLOADS,
                execute=should_execute,
                use_ai=False,
                min_age_seconds=10
            )
            if not result or result.get("status") != "success":
                return "No eligible files found to organize in the Downloads folder."
            categories = result.get("categories", {})
            cats_summary = ", ".join(f"{cat}: {cnt}" for cat, cnt in sorted(categories.items(), key=lambda x: -x[1]))
            if should_execute:
                return (
                    f"Successfully organized {result.get('moved_count', 0)} files in {DEFAULT_DOWNLOADS}.\n"
                    f"Breakdown:\n{cats_summary}\n"
                    f"Safe undo is available anytime."
                )
            else:
                return f"Preview: {result.get('planned_count', 0)} files ready to organize.\nBreakdown:\n{cats_summary}"

        elif name == "undo_organize":
            result = undo_last()
            if result.get("status") == "success":
                return f"Successfully reverted {result.get('reverted', 0)} files back to their original locations."
            return result.get("message", "Nothing to undo.")

        elif name == "get_downloads_status":
            if not DEFAULT_DOWNLOADS.exists():
                return f"Downloads directory {DEFAULT_DOWNLOADS} not found."
            files = [p for p in DEFAULT_DOWNLOADS.iterdir() if is_file_ready(p, min_age_seconds=0)]
            return f"There are currently {len(files)} files in {DEFAULT_DOWNLOADS} ready to be organized."

        # Photos
        elif name == "sort_photos":
            return tool_sort_photos(arguments.get("source_dir"), arguments.get("execute", False))

        # Storage
        elif name == "find_large_files":
            return tool_find_large_files(arguments.get("directory"), arguments.get("min_size_mb", 100.0))
        elif name == "find_duplicate_files":
            return tool_find_duplicate_files(arguments.get("directory"))

        else:
            return f"Unknown tool: '{name}'"

    except Exception as e:
        return f"Error executing tool '{name}': {str(e)}"
