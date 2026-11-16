"""
Smart Downloads & Document Organizer
------------------------------------
Hybrid local automation:
1. Fast rule engine & regex (instant, handles 90%+ of files)
2. Mongolian & English document keyword heuristics (instant)
3. Ollama local LLM (Qwen3 4B) for ambiguous filenames / documents
4. Safe by design: Dry-run by default, collision protection, and undo support
"""

import os
import sys
import json
import shutil
import logging
import argparse
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import httpx

# ---------------------------------------------------------------------------
# Configuration & Category Mapping
# ---------------------------------------------------------------------------

DEFAULT_DOWNLOADS = Path.home() / "Downloads"
HISTORY_FILE = Path(__file__).resolve().parent / "organize_history.json"
OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = os.environ.get("LOCALAI_MODEL", "qwen3.5:9b")

# Extensions that don't need any content or AI inspection
EXTENSION_MAP: Dict[str, str] = {
    # Installers & Executables
    ".exe": "Installers",
    ".msi": "Installers",
    ".bat": "Installers",
    ".cmd": "Installers",
    ".iso": "Installers",
    ".dmg": "Installers",
    ".apk": "Installers",

    # Archives
    ".zip": "Archives",
    ".rar": "Archives",
    ".7z": "Archives",
    ".tar": "Archives",
    ".gz": "Archives",
    ".bz2": "Archives",
    ".xz": "Archives",

    # Images
    ".jpg": "Media/Images",
    ".jpeg": "Media/Images",
    ".png": "Media/Images",
    ".gif": "Media/Images",
    ".webp": "Media/Images",
    ".svg": "Media/Images",
    ".ico": "Media/Images",
    ".bmp": "Media/Images",
    ".tiff": "Media/Images",

    # Videos
    ".mp4": "Media/Videos",
    ".mkv": "Media/Videos",
    ".mov": "Media/Videos",
    ".avi": "Media/Videos",
    ".wmv": "Media/Videos",
    ".webm": "Media/Videos",

    # Audio
    ".mp3": "Media/Audio",
    ".wav": "Media/Audio",
    ".flac": "Media/Audio",
    ".aac": "Media/Audio",
    ".m4a": "Media/Audio",
    ".ogg": "Media/Audio",

    # Code / Data
    ".py": "Code_Data",
    ".json": "Code_Data",
    ".sql": "Code_Data",
    ".db": "Code_Data",
    ".sqlite": "Code_Data",
    ".yaml": "Code_Data",
    ".yml": "Code_Data",
    ".sh": "Code_Data",
    ".html": "Code_Data",
    ".css": "Code_Data",
    ".js": "Code_Data",
    ".ts": "Code_Data",

    # Torrents
    ".torrent": "Torrents",
}

# Document extensions eligible for heuristic & AI inspection
DOCUMENT_EXTENSIONS = {".pdf", ".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".txt", ".md", ".csv"}

# In-flight & temporary files to ignore
IGNORE_EXTENSIONS = {".crdownload", ".tmp", ".part", ".download", ".opdownload", ".swp"}
IGNORE_FILENAMES = {"desktop.ini", "thumbs.db", ".ds_store"}

# Fast Mongolian & English keyword patterns for instant document sorting
KEYWORD_RULES: List[Tuple[List[str], str]] = [
    # Finance & Invoices
    ([
        "орлого", "зарлага", "баримт", "төлбөр", "цалин", "нэхэмжлэх", 
        "тооцоо", "татвар", "хаан банк", "голомт", "данс", "гүйлгээ", 
        "нөхөн төлбөр", "үнэ", "хөнгөлөлт", "invoice", "receipt", "bill", 
        "salary", "payroll", "payment", "tax", "statement"
    ], "Documents/Finance"),

    # Work, Reports & Presentations
    ([
        "тайлан", "төлөвлөгөө", "хурлын тэмдэглэл", "төсөл", "удирдамж", 
        "биелэлт", "нөөц", "тээвэр", "тээвэрлэлт", "монос", "дижитал воркс", 
        "эрсдэл", "танилцуулга", "илтгэл", "илтгэх", "хэлэлцүүлэг", "цаг ашиглалт", 
        "ажиллах хуваарь", "хуваарь", "жагсаалт", "tailan", "taniltsuulga", 
        "iltgel", "iltgeh", "report", "summary", "minutes", "meeting", "project", 
        "plan", "presentation", "kpi"
    ], "Documents/Work_Reports"),

    # University & Study
    ([
        "сорил", "шалгалт", "даалгавар", "бие даалт", "биедаалт", "курсын", 
        "хичээл", "шүүлэг", "сургалт", "төгсөлт", "шутис", "мхтс", "муис", 
        "семинар", "лаборатори", "лекц", "боть", "лаборатори", "lab", "soril", 
        "shalgalt", "daalgavar", "biy daalt", "attempt", "review", 
        "exam", "quiz", "homework", "assignment", "lecture", "student", 
        "thesis", "csa", "it30"
    ], "Documents/Study_University"),

    # Guidelines, Handbooks & Legal
    ([
        "хууль", "журам", "дүрэм", "заавар", "гарын авлага", "аргачлал", 
        "тогтолцоо", "хабэа", "стандарт", "гэрээ", "маягт", "manual", 
        "guide", "handbook", "policy", "regulation", "contract", "agreement", "law"
    ], "Documents/Guidelines_Manuals"),

    # Official / Personal & eMongolia
    ([
        "тодорхойлолт", "лавлагаа", "гэрчилгээ", "паспорт", "иргэний", 
        "диплом", "нас баралт", "төрсний", "гэрлэлтийн", "emongolia", 
        "e-mongolia", "profile", "cv", "resume", "certificate", "id_card"
    ], "Documents/Official_Personal"),
]

AI_CATEGORIES = [
    "Documents/Finance",
    "Documents/Work_Reports",
    "Documents/Study_University",
    "Documents/Guidelines_Manuals",
    "Documents/Official_Personal",
    "Documents/General",
]

# ---------------------------------------------------------------------------
# Classification Logic
# ---------------------------------------------------------------------------

def is_file_ready(path: Path, min_age_seconds: int = 60) -> bool:
    """Ensure file isn't actively being written or downloaded."""
    try:
        if path.is_dir():
            return False
        if path.name.lower() in IGNORE_FILENAMES or path.name.startswith("."):
            return False
        if path.suffix.lower() in IGNORE_EXTENSIONS:
            return False
        
        mtime = path.stat().st_mtime
        age = datetime.now().timestamp() - mtime
        return age >= min_age_seconds
    except Exception:
        return False


def classify_fast(path: Path) -> Optional[Tuple[str, str]]:
    """Stage 1 & 2: Instant classification via file extension or keywords."""
    ext = path.suffix.lower()

    # Rule 1: Fixed extension mapping (Installers, Archives, Media, Code)
    if ext in EXTENSION_MAP:
        return EXTENSION_MAP[ext], f"Rule (ext: {ext})"

    # Rule 2: Non-document unrecognized files
    if ext not in DOCUMENT_EXTENSIONS:
        return "Miscellaneous", f"Rule (unknown ext: {ext})"

    # Rule 3: Document keyword match
    name_lower = path.stem.lower()
    for keywords, category in KEYWORD_RULES:
        for kw in keywords:
            if kw in name_lower:
                return category, f"Keyword match ('{kw}')"

    # Ambiguous document -> Candidate for AI
    return None


def classify_with_ollama_batch(
    files: List[Path],
    model: str = DEFAULT_MODEL,
    batch_size: int = 5,
    timeout: float = 90.0
) -> Dict[Path, Tuple[str, str]]:
    """Stage 3: Ollama local LLM classification for ambiguous files in chunks."""
    if not files:
        return {}

    results: Dict[Path, Tuple[str, str]] = {}
    categories_str = ", ".join(AI_CATEGORIES)

    # Process in small chunks to keep model thinking time reasonable
    for i in range(0, len(files), batch_size):
        chunk = files[i:i + batch_size]
        print(f"  [AI] Classifying batch {i // batch_size + 1}/{(len(files) + batch_size - 1) // batch_size} ({len(chunk)} files)...")
        valid_names = "\n".join(f"- {p.name}" for p in chunk)

        prompt = (
            f"You are a file sorting assistant. Classify each of the following files into exactly one category.\n"
            f"Allowed categories:\n"
            f"{categories_str}\n\n"
            f"Files:\n{valid_names}\n\n"
            f"Respond ONLY in this format for each file:\n"
            f"<filename> => <category>\n"
        )

        try:
            with httpx.Client(timeout=timeout) as client:
                resp = client.post(
                    f"{OLLAMA_URL}/api/chat",
                    json={
                        "model": model,
                        "messages": [{"role": "user", "content": prompt}],
                        "stream": False,
                    }
                )
                resp.raise_for_status()
                content = resp.json().get("message", {}).get("content", "")

            for line in content.splitlines():
                if "=>" in line:
                    parts = line.split("=>")
                    fname = parts[0].strip().lstrip("-").strip()
                    cat = parts[1].strip().replace("*", "").replace("`", "").strip()

                    for p in chunk:
                        if p.name == fname:
                            matched_cat = next((c for c in AI_CATEGORIES if c.lower() in cat.lower()), "Documents/General")
                            results[p] = (matched_cat, f"Ollama AI ({model})")
                            break

        except Exception as e:
            print(f"  [Warning] Batch classification failed ({e}). Falling back to Documents/General.")

    # Any files not resolved by Ollama default to Documents/General
    for p in files:
        if p not in results:
            results[p] = ("Documents/General", "Fallback (General)")

    return results


# ---------------------------------------------------------------------------
# File Operations & Safety
# ---------------------------------------------------------------------------

def get_unique_destination(dest_path: Path) -> Path:
    """Avoid overwriting existing files by appending counter (e.g. file (1).pdf)."""
    if not dest_path.exists():
        return dest_path

    parent = dest_path.parent
    stem = dest_path.stem
    suffix = dest_path.suffix
    counter = 1

    while True:
        candidate = parent / f"{stem} ({counter}){suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


def record_history(entries: List[Dict]):
    """Save move log for undo operations."""
    existing = []
    if HISTORY_FILE.exists():
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                existing = json.load(f)
        except Exception:
            existing = []

    existing.append({
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "count": len(entries),
        "moves": entries
    })

    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(existing, f, indent=2, ensure_ascii=False)


def undo_last() -> dict:
    """Reverts the most recent organization operation."""
    if not HISTORY_FILE.exists():
        msg = "No history file found. Nothing to undo."
        print(msg)
        return {"status": "error", "message": msg, "reverted": 0}

    with open(HISTORY_FILE, "r", encoding="utf-8") as f:
        history = json.load(f)

    if not history:
        msg = "History is empty. Nothing to undo."
        print(msg)
        return {"status": "error", "message": msg, "reverted": 0}

    last_run = history.pop()
    moves = last_run.get("moves", [])
    print(f"Undoing run from {last_run.get('timestamp')} ({len(moves)} files)...")

    reverted = 0
    for item in moves:
        src = Path(item["source"])
        dest = Path(item["destination"])

        if dest.exists():
            # Ensure target parent exists
            src.parent.mkdir(parents=True, exist_ok=True)
            safe_src = get_unique_destination(src)
            shutil.move(str(dest), str(safe_src))
            reverted += 1
            print(f"  Restored: {dest.name} -> {safe_src}")
        else:
            print(f"  [Skipped] File not found at destination: {dest}")

    # Save remaining history
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(history, f, indent=2, ensure_ascii=False)

    print(f"\nUndo complete! Reverted {reverted}/{len(moves)} files.")
    return {"status": "success", "reverted": reverted, "total": len(moves)}


# ---------------------------------------------------------------------------
# Main Routine
# ---------------------------------------------------------------------------

def run_organizer(
    source_dir: Path,
    target_dir: Path,
    execute: bool = False,
    use_ai: bool = True,
    model: str = DEFAULT_MODEL,
    min_age_seconds: int = 60
):
    print("=" * 80)
    print(f" SMART DOWNLOADS & DOCUMENT ORGANIZER")
    print(f" Source Directory: {source_dir}")
    print(f" Target Directory: {target_dir}")
    print(f" Mode:             {'EXECUTE (Moving files)' if execute else 'DRY RUN (Preview only)'}")
    print(f" Local AI Model:   {model if use_ai else 'Disabled (Rules only)'}")
    print("=" * 80 + "\n")

    if not source_dir.exists():
        print(f"Error: Source directory '{source_dir}' does not exist.")
        return

    # Gather top-level files in source_dir (do not recurse into already organized subfolders)
    candidate_files = [p for p in source_dir.iterdir() if is_file_ready(p, min_age_seconds=min_age_seconds)]
    if not candidate_files:
        print("No eligible files to organize in the source folder.")
        return

    print(f"Found {len(candidate_files)} file(s) to process.\n")

    fast_plan: Dict[Path, Tuple[str, str]] = {}
    ambiguous_files: List[Path] = []

    for file_path in candidate_files:
        res = classify_fast(file_path)
        if res:
            fast_plan[file_path] = res
        else:
            ambiguous_files.append(file_path)

    # Classify ambiguous files with Ollama if enabled
    ai_plan: Dict[Path, Tuple[str, str]] = {}
    if ambiguous_files:
        if use_ai:
            print(f"Querying Ollama ({model}) for {len(ambiguous_files)} ambiguous document(s)...")
            ai_plan = classify_with_ollama_batch(ambiguous_files, model=model)
        else:
            for p in ambiguous_files:
                ai_plan[p] = ("Documents/General", "Rules only (Default)")

    full_plan = {**fast_plan, **ai_plan}

    # Print planned movements table
    print(f"{'File Name':<45} | {'Category':<26} | {'Reason'}")
    print("-" * 95)

    moves_to_record = []
    category_counts: Dict[str, int] = {}

    for file_path, (category, reason) in full_plan.items():
        fname_display = (file_path.name[:42] + "...") if len(file_path.name) > 45 else file_path.name
        print(f"{fname_display:<45} | {category:<26} | {reason}")

        dest_folder = target_dir / category
        final_dest = get_unique_destination(dest_folder / file_path.name)

        moves_to_record.append({
            "source": str(file_path.resolve()),
            "destination": str(final_dest.resolve()),
            "category": category,
            "method": reason
        })
        category_counts[category] = category_counts.get(category, 0) + 1

    print("-" * 95)
    print("\nSummary by Category:")
    for cat, count in sorted(category_counts.items(), key=lambda x: -x[1]):
        print(f"  {cat:<30}: {count} file(s)")

    if execute:
        print("\nExecuting file moves...")
        moved_count = 0
        for item in moves_to_record:
            src = Path(item["source"])
            dest = Path(item["destination"])
            dest.parent.mkdir(parents=True, exist_ok=True)
            try:
                shutil.move(str(src), str(dest))
                moved_count += 1
            except Exception as e:
                print(f"  Error moving {src.name}: {e}")

        record_history(moves_to_record)
        print(f"\nSuccessfully moved {moved_count}/{len(moves_to_record)} files.")
        print(f"History recorded. Run with '--undo' anytime to revert.")
        return {
            "status": "success",
            "mode": "execute",
            "moved_count": moved_count,
            "total_candidates": len(candidate_files),
            "categories": category_counts
        }
    else:
        print("\n[Dry Run] No files were moved.")
        print("To execute these moves, run with the '--execute' flag.")
        return {
            "status": "success",
            "mode": "preview",
            "planned_count": len(moves_to_record),
            "total_candidates": len(candidate_files),
            "categories": category_counts
        }


def main():
    parser = argparse.ArgumentParser(
        description="Smart Downloads & Document Organizer using rules and Ollama Qwen3 4B."
    )
    parser.add_argument(
        "--source",
        type=Path,
        default=DEFAULT_DOWNLOADS,
        help="Source directory (defaults to ~/Downloads)"
    )
    parser.add_argument(
        "--target",
        type=Path,
        default=None,
        help="Target base directory (defaults to categorized folders within source)"
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Perform actual file moves (defaults to Dry Run mode)"
    )
    parser.add_argument(
        "--no-ai",
        action="store_true",
        help="Disable Ollama AI and use rule-based matching only"
    )
    parser.add_argument(
        "--model",
        type=str,
        default=DEFAULT_MODEL,
        help=f"Ollama model name (default: {DEFAULT_MODEL})"
    )
    parser.add_argument(
        "--min-age",
        type=int,
        default=60,
        help="Ignore files modified within the last N seconds (default: 60)"
    )
    parser.add_argument(
        "--undo",
        action="store_true",
        help="Undo the last organize operation"
    )

    args = parser.parse_args()

    if args.undo:
        undo_last()
        return

    target_dir = args.target if args.target is not None else args.source

    run_organizer(
        source_dir=args.source,
        target_dir=target_dir,
        execute=args.execute,
        use_ai=not args.no_ai,
        model=args.model,
        min_age_seconds=args.min_age
    )


if __name__ == "__main__":
    main()
