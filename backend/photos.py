"""
Photo search: where and when each photo was taken, read from the photo's own
EXIF data (GPS position and camera date). Positions become place names with an
offline lookup (reverse_geocoder), so nothing leaves the PC.

The user chooses which folders are indexed (Photos page). The assistant can
only search what is indexed, through the read-only search_photos tool.
Photo files are only read, never changed; thumbnails go to data/photo-cache.
"""

import logging
import os
import subprocess
import sys
import threading
import unicodedata
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from PIL import ExifTags, Image, ImageOps
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from . import faces
from .countries import COUNTRY_ALIASES, country_name
from .database import SessionLocal
from .models import Face, Photo, PhotoFolder

logger = logging.getLogger("localai.photos")

try:
    from pillow_heif import register_heif_opener

    register_heif_opener()  # iPhone photos (.heic)
    HEIC_SUPPORTED = True
except ImportError:
    HEIC_SUPPORTED = False

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = PROJECT_ROOT / "data" / "photo-cache"

PHOTO_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff"} | (
    {".heic", ".heif"} if HEIC_SUPPORTED else set()
)
SKIP_DIR_NAMES = {"node_modules", "appdata", "__pycache__", "venv", ".git", "photo-cache"}

THUMBNAIL_PX = 360
PREVIEW_PX = 1600
COMMIT_EVERY = 200


class PhotoError(Exception):
    """A problem the user should see, e.g. a folder that does not exist."""


# --------------------------------------------------
# Reading one photo
# --------------------------------------------------

@dataclass
class PhotoInfo:
    taken_at: datetime | None
    lat: float | None
    lon: float | None
    width: int | None
    height: int | None


def _gps_coordinate(value: Any, ref: Any) -> float | None:
    try:
        degrees, minutes, seconds = (float(part) for part in value)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    result = degrees + minutes / 60 + seconds / 3600
    if isinstance(ref, bytes):
        ref = ref.decode("ascii", "ignore")
    if str(ref).strip().upper().startswith(("S", "W")):
        result = -result
    return result


def read_photo_info(path: Path) -> PhotoInfo:
    with Image.open(path) as image:
        width, height = image.size
        exif = image.getexif()

        taken_at = None
        raw_date = exif.get_ifd(ExifTags.IFD.Exif).get(36867) or exif.get(306)  # DateTimeOriginal, DateTime
        if raw_date:
            try:
                taken_at = datetime.strptime(str(raw_date).strip()[:19], "%Y:%m:%d %H:%M:%S")
            except ValueError:
                taken_at = None

        gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
        lat = _gps_coordinate(gps.get(2), gps.get(1))
        lon = _gps_coordinate(gps.get(4), gps.get(3))
        if (
            lat is None
            or lon is None
            or not (-90 <= lat <= 90 and -180 <= lon <= 180)
            or (abs(lat) < 1e-6 and abs(lon) < 1e-6)  # 0,0 means "no fix" on many phones
        ):
            lat = lon = None

    return PhotoInfo(taken_at=taken_at, lat=lat, lon=lon, width=width, height=height)


# --------------------------------------------------
# Place names (offline)
# --------------------------------------------------

def normalize(text: str) -> str:
    """Lowercase without accents, so "zurich" finds "Zürich"."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower().strip()


def geocoder_available() -> bool:
    try:
        import reverse_geocoder  # noqa: F401
    except ImportError:
        return False
    return True


def lookup_places(coords: list[tuple[float, float]]) -> list[tuple[str, str, str] | None]:
    """(place, region, country code) for each position, or None when the lookup is unavailable."""
    if not coords:
        return []
    try:
        import reverse_geocoder
    except ImportError:
        return [None] * len(coords)
    results = reverse_geocoder.search(coords, mode=1, verbose=False)
    return [(r.get("name", ""), r.get("admin1", ""), r.get("cc", "")) for r in results]


_REGION_SUFFIXES = (" Shi", " Sheng", " Zizhiqu", " Huizu Zizhiqu", " Uygur Zizhiqu", " Zhuangzu Zizhiqu")


def clean_region(region: str) -> str:
    """"Shanghai Shi" -> "Shanghai": drop administrative suffixes the place data adds to Chinese regions."""
    for suffix in sorted(_REGION_SUFFIXES, key=len, reverse=True):
        if region.endswith(suffix):
            return region[: -len(suffix)]
    return region


def apply_places(photos: list[Photo]) -> None:
    places = lookup_places([(p.lat, p.lon) for p in photos])  # type: ignore[misc]
    for photo, found in zip(photos, places):
        if found is None:
            continue
        place, region, code = found
        photo.place = place or None
        photo.region = clean_region(region) or None
        photo.country_code = code or None
        photo.country = country_name(code)


# --------------------------------------------------
# Indexing (runs in a background thread)
# --------------------------------------------------

@dataclass
class IndexerState:
    running: bool = False
    phase: str = "files"  # "files": reading place and date; "faces": finding faces
    folder: str | None = None
    scanned: int = 0
    total: int = 0
    error: str | None = None


state = IndexerState()
_lock = threading.Lock()


def _photo_files(root: Path) -> list[Path]:
    found: list[Path] = []
    for directory, subdirs, files in os.walk(root, onerror=lambda error: None):
        subdirs[:] = [
            d for d in subdirs
            if not d.startswith((".", "$")) and d.lower() not in SKIP_DIR_NAMES
        ]
        for name in files:
            if Path(name).suffix.lower() in PHOTO_EXTENSIONS:
                found.append(Path(directory) / name)
    return found


def index_folder(folder_id: int, root: Path) -> None:
    files = _photo_files(root)
    state.phase, state.folder, state.total, state.scanned = "files", str(root), len(files), 0

    with SessionLocal() as session:
        existing = {
            photo.path: photo
            for photo in session.execute(select(Photo).where(Photo.folder_id == folder_id)).scalars()
        }
        # Files already indexed through another (overlapping) folder are left to that folder.
        elsewhere = set(
            session.execute(
                select(Photo.path).where(Photo.folder_id != folder_id, Photo.path.startswith(str(root)))
            ).scalars()
        )
        seen: set[str] = set()
        needs_place: list[Photo] = []

        for count, path in enumerate(files, start=1):
            key = str(path)
            state.scanned = count
            if key in elsewhere:
                continue
            seen.add(key)
            try:
                stat = path.stat()
            except OSError:
                continue

            photo = existing.get(key)
            if photo is not None and photo.file_size == stat.st_size and photo.modified_at == stat.st_mtime:
                # Unchanged since the last scan. Fill in a missing place name if the lookup works now.
                if photo.lat is not None and photo.place is None:
                    needs_place.append(photo)
                continue

            try:
                info = read_photo_info(path)
            except Exception:
                logger.debug("Skipping unreadable photo %s", path, exc_info=True)
                continue

            if photo is None:
                photo = Photo(folder_id=folder_id, path=key)
                session.add(photo)
            else:  # the file changed: look for faces again
                faces.delete_faces_of(session, [photo.id])
            photo.faces_scanned = False
            photo.name = path.name
            photo.file_size = stat.st_size
            photo.modified_at = stat.st_mtime
            if info.taken_at is not None:
                photo.taken_at, photo.date_source = info.taken_at, "camera"
            else:
                photo.taken_at, photo.date_source = datetime.fromtimestamp(stat.st_mtime), "file"
            photo.width, photo.height = info.width, info.height
            photo.lat, photo.lon = info.lat, info.lon
            photo.place = photo.region = photo.country_code = photo.country = None
            photo.indexed_at = datetime.now(timezone.utc)
            if info.lat is not None:
                needs_place.append(photo)

            if len(needs_place) >= COMMIT_EVERY:
                apply_places(needs_place)
                needs_place = []
            if count % COMMIT_EVERY == 0:
                session.commit()

        apply_places(needs_place)

        gone = [photo for key, photo in existing.items() if key not in seen]  # deleted or moved away
        faces.delete_faces_of(session, [photo.id for photo in gone])
        for photo in gone:
            session.delete(photo)

        session.flush()
        folder = session.get(PhotoFolder, folder_id)
        if folder is not None:
            folder.needs_index = False
            folder.last_indexed_at = datetime.now(timezone.utc)
            folder.photo_count = session.scalar(
                select(func.count()).select_from(Photo).where(Photo.folder_id == folder_id)
            ) or 0
        session.commit()


def _next_folder() -> tuple[int, Path] | None:
    with SessionLocal() as session:
        folder = session.execute(
            select(PhotoFolder).where(PhotoFolder.needs_index.is_(True)).order_by(PhotoFolder.id).limit(1)
        ).scalar_one_or_none()
        return (folder.id, Path(folder.path)) if folder else None


def _run_indexer() -> None:
    try:
        while True:
            job = _next_folder()
            if job is None:
                if faces.has_unscanned_photos():
                    state.phase, state.folder = "faces", None
                    try:
                        faces.scan_faces(state)
                    except Exception as error:
                        logger.exception("Finding faces failed")
                        state.error = f"Could not look for faces: {error}"
                        return
                    continue
                with _lock:
                    # Check again while holding the lock, so a folder added just now is not missed.
                    if _next_folder() is None:
                        state.running = False
                        state.folder = None
                        return
                continue
            folder_id, root = job
            try:
                index_folder(folder_id, root)
            except Exception as error:  # keep going with the other folders
                logger.exception("Indexing %s failed", root)
                state.error = f"Could not index {root}: {error}"
                with SessionLocal() as session:
                    folder = session.get(PhotoFolder, folder_id)
                    if folder is not None:
                        folder.needs_index = False
                        session.commit()
    finally:
        with _lock:
            state.running = False
            state.folder = None


def start_indexing() -> None:
    """Index every folder marked needs_index, in a background thread. Safe to call repeatedly."""
    with _lock:
        if state.running:
            return
        state.running = True
        state.error = None
    threading.Thread(target=_run_indexer, name="photo-indexer", daemon=True).start()


def wait_until_idle(timeout: float = 30.0) -> bool:
    """For tests: block until the indexer has finished."""
    deadline = datetime.now().timestamp() + timeout
    while datetime.now().timestamp() < deadline:
        with _lock:
            if not state.running:
                return True
        threading.Event().wait(0.05)
    return False


# --------------------------------------------------
# Folders
# --------------------------------------------------

def add_folder(session: Session, raw_path: str) -> PhotoFolder:
    text = raw_path.strip().strip('"').strip("'")
    if not text:
        raise PhotoError("Enter a folder path.")
    path = Path(text).expanduser()
    if not path.is_absolute():
        raise PhotoError("Use a full folder path, for example C:\\Users\\you\\Pictures.")
    path = path.resolve()
    if not path.is_dir():
        raise PhotoError(f"Folder not found: {path}")
    if path == Path(path.anchor):
        raise PhotoError("Pick a folder, not a whole drive.")

    for folder in session.execute(select(PhotoFolder)).scalars():
        existing = Path(folder.path)
        if existing == path:
            raise PhotoError("This folder is already added.")
        if existing in path.parents:
            raise PhotoError(f"Already included through {existing}.")

    folder = PhotoFolder(path=str(path), needs_index=True)
    session.add(folder)
    session.commit()
    session.refresh(folder)
    return folder


def remove_folder(session: Session, folder_id: int) -> None:
    folder = session.get(PhotoFolder, folder_id)
    if folder is None:
        raise PhotoError("Folder not found.")
    if state.running and state.folder == folder.path:
        raise PhotoError("This folder is being indexed right now. Try again when it finishes.")
    photo_ids = list(session.execute(select(Photo.id).where(Photo.folder_id == folder_id)).scalars())
    faces.delete_faces_of(session, photo_ids)
    session.execute(delete(Photo).where(Photo.folder_id == folder_id))
    session.delete(folder)
    session.commit()
    for photo_id in photo_ids:  # only our own cached thumbnails; the photos stay where they are
        for cached in CACHE_DIR.glob(f"{photo_id}-*.jpg"):
            cached.unlink(missing_ok=True)
    with SessionLocal() as other:  # people may have lost reference faces
        faces.match_faces(other)
        other.commit()


def suggested_folders(session: Session) -> list[str]:
    home = Path.home()
    candidates = [
        home / "Pictures",
        home / "OneDrive" / "Pictures",
        home / "Downloads",
        home / "Desktop",
    ]
    added = [Path(p) for p in session.execute(select(PhotoFolder.path)).scalars()]
    result = []
    for candidate in candidates:
        if not candidate.is_dir():
            continue
        if any(a == candidate or a in candidate.parents for a in added):
            continue
        result.append(str(candidate))
    return result


# --------------------------------------------------
# Search
# --------------------------------------------------

def _date(value: Any) -> date:
    try:
        return date.fromisoformat(str(value).strip()[:10])
    except ValueError:
        raise PhotoError(f"Dates must look like 2024-05-31, not '{value}'.")


def date_range(
    year: Any = None, month: Any = None, date_from: Any = None, date_to: Any = None
) -> tuple[datetime | None, datetime | None]:
    start = end = None
    if year not in (None, ""):
        try:
            y = int(year)
            m = int(month) if month not in (None, "") else None
        except (TypeError, ValueError):
            raise PhotoError("Year and month must be numbers.")
        if m is not None and not 1 <= m <= 12:
            raise PhotoError("Month must be between 1 and 12.")
        if m is None:
            start, end = datetime(y, 1, 1), datetime(y + 1, 1, 1)
        else:
            start = datetime(y, m, 1)
            end = start + timedelta(days=monthrange(y, m)[1])
    if date_from not in (None, ""):
        start = datetime.combine(_date(date_from), datetime.min.time())
    if date_to not in (None, ""):
        end = datetime.combine(_date(date_to), datetime.min.time()) + timedelta(days=1)
    return start, end


def search(
    session: Session,
    place: str | None = None,
    year: Any = None,
    month: Any = None,
    date_from: Any = None,
    date_to: Any = None,
    limit: int = 12,
    offset: int = 0,
    person: str | None = None,
) -> tuple[int, list[Photo]]:
    query = select(Photo)

    if person and person.strip():
        try:
            who = faces.resolve_person(session, person)
        except faces.FaceError as error:
            raise PhotoError(str(error))
        query = query.where(Photo.id.in_(select(Face.photo_id).where(Face.person_id == who.id)))

    for token in (place or "").split(","):
        token = normalize(token)
        if not token:
            continue
        code = COUNTRY_ALIASES.get(token) or (token.upper() if len(token) == 2 else None)
        if code is not None:
            query = query.where(Photo.country_code == code.upper())
        else:
            query = query.where(
                func.lower(Photo.place).contains(token, autoescape=True)
                | func.lower(Photo.region).contains(token, autoescape=True)
                | func.lower(Photo.country).contains(token, autoescape=True)
                | Photo.place.in_(_accented_places(session, token))
            )

    start, end = date_range(year, month, date_from, date_to)
    if start is not None:
        query = query.where(Photo.taken_at >= start)
    if end is not None:
        query = query.where(Photo.taken_at < end)

    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = session.execute(
        query.order_by(Photo.taken_at.desc(), Photo.id.desc()).limit(max(1, min(limit, 200))).offset(max(0, offset))
    ).scalars().all()
    return total, list(rows)


def _accented_places(session: Session, token: str) -> list[str]:
    """SQLite's lower() ignores accents, so match places like "Zürich" for "zurich" in Python."""
    names = session.execute(select(Photo.place).where(Photo.place.is_not(None)).distinct()).scalars()
    return [name for name in names if name and not name.isascii() and token in normalize(name)]


def photo_item(photo: Photo) -> dict[str, Any]:
    return {
        "id": photo.id,
        "name": photo.name,
        "taken_at": photo.taken_at.strftime("%Y-%m-%d %H:%M") if photo.taken_at else None,
        "date_source": photo.date_source,
        "place": photo.place,
        "region": photo.region,
        "country": photo.country,
    }


def place_label(photo: Photo) -> str:
    parts = [photo.place]
    if photo.region and photo.place and not photo.region.startswith(photo.place):
        parts.append(photo.region)
    parts.append(photo.country)
    return ", ".join(p for p in parts if p)


def top_places(session: Session, limit: int = 24) -> list[dict[str, Any]]:
    rows = session.execute(
        select(Photo.place, Photo.region, Photo.country, func.count())
        .where(Photo.place.is_not(None))
        .group_by(Photo.place, Photo.region, Photo.country)
        .order_by(func.count().desc(), Photo.place)
        .limit(limit)
    ).all()
    return [
        {"place": place, "region": region, "country": country, "count": count}
        for place, region, country, count in rows
    ]


def summary(session: Session) -> dict[str, Any]:
    count = lambda *where: session.scalar(select(func.count()).select_from(Photo).where(*where)) or 0  # noqa: E731
    year = func.strftime("%Y", Photo.taken_at)
    years = session.execute(
        select(year, func.count()).where(Photo.taken_at.is_not(None)).group_by(year).order_by(year.desc())
    ).all()
    folders = session.execute(select(PhotoFolder).order_by(PhotoFolder.id)).scalars().all()
    return {
        "indexing": state.running,
        "phase": state.phase,
        "current_folder": state.folder,
        "scanned": state.scanned,
        "total": state.total,
        "error": state.error,
        "photos": count(),
        "with_location": count(Photo.lat.is_not(None)),
        "with_camera_date": count(Photo.date_source == "camera"),
        "folders": [
            {
                "id": f.id,
                "path": f.path,
                "photo_count": f.photo_count,
                "needs_index": f.needs_index,
                "last_indexed_at": f.last_indexed_at,
            }
            for f in folders
        ],
        "suggested": suggested_folders(session),
        "years": [{"year": int(y), "count": c} for y, c in years if y],
        "place_names": geocoder_available(),
        "heic": HEIC_SUPPORTED,
        "faces": faces.status(session),
        "people": faces.list_people(session),
    }


# --------------------------------------------------
# Thumbnails and previews (cached JPEGs; originals untouched)
# --------------------------------------------------

def cached_image(photo: Photo, kind: str) -> Path:
    size = THUMBNAIL_PX if kind == "thumbnail" else PREVIEW_PX
    target = CACHE_DIR / f"{photo.id}-{int(photo.modified_at)}-{kind}.jpg"
    if target.exists():
        return target
    source = Path(photo.path)
    if not source.is_file():
        raise PhotoError("The photo file is no longer there.")
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    with Image.open(source) as image:
        image = ImageOps.exif_transpose(image)
        image.thumbnail((size, size))
        if image.mode not in ("RGB", "L"):
            image = image.convert("RGB")
        temp = target.with_suffix(".tmp")
        image.save(temp, "JPEG", quality=82)
        temp.replace(target)
    return target


def reveal_in_explorer(photo: Photo) -> None:
    """Open File Explorer with the photo selected. Windows only."""
    if sys.platform != "win32":
        raise PhotoError("Showing files in a folder only works on Windows.")
    if not Path(photo.path).is_file():
        raise PhotoError("The photo file is no longer there.")
    subprocess.Popen(["explorer.exe", f"/select,{photo.path}"])
