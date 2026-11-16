"""
Face recognition for photo search, entirely on this PC.

Two small OpenCV models do the work: YuNet finds faces in a photo, and SFace
turns each face into 128 numbers that are close together for the same person.
The user picks a few faces of a person once ("this is me"); every other face
close enough to one of those is matched to that person. Faces never leave the
PC. The models are downloaded once from OpenCV's model library (about 39 MB)
into data/models and checked against fixed SHA-256 hashes before use.
"""

import hashlib
import logging
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import numpy as np
from PIL import Image, ImageOps
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from .database import SessionLocal
from .models import Face, Person, Photo

logger = logging.getLogger("localai.faces")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MODEL_DIR = PROJECT_ROOT / "data" / "models"

MATCH_THRESHOLD = 0.40  # cosine similarity; OpenCV suggests 0.363 for SFace, a bit stricter avoids mix-ups
MIN_FACE_PX = 36  # smaller faces are too blurry to recognize
MIN_PICKER_FACE = 0.04  # faces offered for "pick a few faces" are at least this share of the photo width
MAX_SIDE_PX = 1280  # photos are shrunk to this before looking for faces
EMBEDDING_SIZE = 128
ME_WORDS = {"me", "myself", "i", "my", "mine", "self"}


class FaceError(Exception):
    """A problem the user should see."""


@dataclass(frozen=True)
class ModelFile:
    name: str
    url: str
    sha256: str
    size: int


MODELS = {
    "detector": ModelFile(
        "face_detection_yunet_2023mar.onnx",
        "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
        "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
        232_589,
    ),
    "recognizer": ModelFile(
        "face_recognition_sface_2021dec.onnx",
        "https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx",
        "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
        38_696_353,
    ),
}

# Tests replace this with httpx.MockTransport.
_transport: httpx.BaseTransport | None = None


# --------------------------------------------------
# Models: availability and one-time download
# --------------------------------------------------

def opencv_available() -> bool:
    try:
        import cv2
    except ImportError:
        return False
    return hasattr(cv2, "FaceDetectorYN") and hasattr(cv2, "FaceRecognizerSF")


def model_path(key: str) -> Path:
    return MODEL_DIR / MODELS[key].name


def models_ready() -> bool:
    return all(model_path(key).is_file() and model_path(key).stat().st_size == m.size for key, m in MODELS.items())


def ready() -> bool:
    return opencv_available() and models_ready()


@dataclass
class DownloadState:
    running: bool = False
    done_bytes: int = 0
    total_bytes: int = 0
    error: str | None = None


download = DownloadState()
_download_lock = threading.Lock()


def _download_one(key: str) -> None:
    model = MODELS[key]
    target = model_path(key)
    if target.is_file() and target.stat().st_size == model.size:
        download.done_bytes += model.size
        return
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".part")
    digest = hashlib.sha256()
    with httpx.Client(timeout=60.0, follow_redirects=True, transport=_transport) as client:
        with client.stream("GET", model.url) as response:
            response.raise_for_status()
            with open(partial, "wb") as out:
                for chunk in response.iter_bytes(1 << 16):
                    out.write(chunk)
                    digest.update(chunk)
                    download.done_bytes += len(chunk)
    if digest.hexdigest() != model.sha256:
        partial.unlink(missing_ok=True)
        raise FaceError(f"{model.name} did not match its expected checksum, so it was not used.")
    partial.replace(target)


def _run_download() -> None:
    try:
        for key in MODELS:
            _download_one(key)
        from . import photos  # find faces in the photos already indexed

        # Started before "downloading" turns off, so the page never sees a moment where nothing runs.
        photos.start_indexing()
    except FaceError as error:
        download.error = str(error)
    except Exception as error:
        logger.exception("Face model download failed")
        download.error = f"Could not download the face models: {error}"
    finally:
        with _download_lock:
            download.running = False


def start_model_download() -> None:
    """Download the face models in the background (skips files already there), then scan photos for faces."""
    if not opencv_available():
        raise FaceError("Face recognition needs the opencv-python-headless package (pip install -r requirements.txt).")
    with _download_lock:
        if download.running:
            return
        download.running = True
        download.error = None
        download.done_bytes = 0
        download.total_bytes = sum(m.size for m in MODELS.values())
    threading.Thread(target=_run_download, name="face-model-download", daemon=True).start()


# --------------------------------------------------
# Finding faces in one photo
# --------------------------------------------------

@dataclass
class DetectedFace:
    x: float
    y: float
    w: float
    h: float
    score: float
    embedding: bytes


def open_upright(path: Path) -> Image.Image:
    """The photo as RGB, turned the way the camera meant it (EXIF orientation)."""
    with Image.open(path) as image:
        upright = ImageOps.exif_transpose(image)
        return upright.convert("RGB")


class FaceEngine:
    """Loads the two models. Create one per thread; OpenCV models are not shared between threads."""

    def __init__(self) -> None:
        import cv2

        try:
            cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_ERROR)
        except AttributeError:
            pass
        self.detector = cv2.FaceDetectorYN.create(str(model_path("detector")), "", (320, 320), 0.8, 0.3, 50)
        self.recognizer = cv2.FaceRecognizerSF.create(str(model_path("recognizer")), "")

    def faces_in(self, path: Path) -> list[DetectedFace]:
        image = open_upright(path)
        image.thumbnail((MAX_SIDE_PX, MAX_SIDE_PX))
        bgr = np.ascontiguousarray(np.asarray(image)[:, :, ::-1])
        height, width = bgr.shape[:2]
        self.detector.setInputSize((width, height))
        _, found = self.detector.detect(bgr)

        faces: list[DetectedFace] = []
        for row in found if found is not None else []:
            x, y, w, h = (float(v) for v in row[:4])
            if min(w, h) < MIN_FACE_PX:
                continue
            feature = self.recognizer.feature(self.recognizer.alignCrop(bgr, row)).flatten().astype(np.float32)
            norm = float(np.linalg.norm(feature))
            if norm == 0:
                continue
            x0, y0 = max(0.0, x), max(0.0, y)
            x1, y1 = min(float(width), x + w), min(float(height), y + h)
            faces.append(DetectedFace(
                x=x0 / width, y=y0 / height, w=(x1 - x0) / width, h=(y1 - y0) / height,
                score=float(row[-1]),
                embedding=(feature / norm).tobytes(),
            ))
        return faces


# --------------------------------------------------
# Scanning photos (called from the photo indexer's background thread)
# --------------------------------------------------

def has_unscanned_photos() -> bool:
    if not ready():
        return False
    with SessionLocal() as session:
        return session.execute(select(Photo.id).where(Photo.faces_scanned.is_(False)).limit(1)).first() is not None


def scan_faces(progress: Any, engine: FaceEngine | None = None) -> None:
    """Find faces in every photo not scanned yet, then match them to people. progress has scanned/total."""
    with SessionLocal() as session:
        photo_ids = list(session.execute(select(Photo.id).where(Photo.faces_scanned.is_(False))).scalars())
    if not photo_ids:
        return
    engine = engine or FaceEngine()
    progress.total, progress.scanned = len(photo_ids), 0

    for start in range(0, len(photo_ids), 25):
        batch = photo_ids[start:start + 25]
        with SessionLocal() as session:
            for photo in session.execute(select(Photo).where(Photo.id.in_(batch))).scalars():
                try:
                    found = engine.faces_in(Path(photo.path))
                except Exception:
                    logger.debug("Could not look for faces in %s", photo.path, exc_info=True)
                    found = []
                session.execute(delete(Face).where(Face.photo_id == photo.id))
                for face in found:
                    session.add(Face(
                        photo_id=photo.id, x=face.x, y=face.y, w=face.w, h=face.h,
                        score=face.score, embedding=face.embedding,
                    ))
                photo.faces_scanned = True  # even when it failed, so a bad file is not retried forever
                progress.scanned += 1
            session.commit()

    with SessionLocal() as session:
        match_faces(session)
        session.commit()


def delete_faces_of(session: Session, photo_ids: list[int]) -> None:
    """Before photos are removed from the index."""
    if photo_ids:
        session.execute(delete(Face).where(Face.photo_id.in_(photo_ids)))


# --------------------------------------------------
# Matching faces to people
# --------------------------------------------------

def _vectors(blobs: list[bytes]) -> np.ndarray:
    return np.frombuffer(b"".join(blobs), dtype=np.float32).reshape(len(blobs), EMBEDDING_SIZE)


def match_faces(session: Session) -> None:
    """Give every face that the user did not pick the closest person, if close enough."""
    references = session.execute(
        select(Face.person_id, Face.embedding).where(Face.is_reference.is_(True), Face.person_id.is_not(None))
    ).all()
    candidates = session.execute(select(Face).where(Face.is_reference.is_(False))).scalars().all()
    if not candidates:
        return
    if not references:
        for face in candidates:
            face.person_id, face.match_score = None, None
        return

    people = sorted({person_id for person_id, _ in references})
    owner = np.array([people.index(person_id) for person_id, _ in references])
    reference_vectors = _vectors([embedding for _, embedding in references])

    for start in range(0, len(candidates), 2000):
        chunk = candidates[start:start + 2000]
        similarity = _vectors([f.embedding for f in chunk]) @ reference_vectors.T  # faces x references
        per_person = np.full((len(chunk), len(people)), -1.0, dtype=np.float32)
        for column, _ in enumerate(people):
            mask = owner == column
            per_person[:, column] = similarity[:, mask].max(axis=1)
        for row, face in enumerate(chunk):
            if face.rejected_person_id in people:
                per_person[row, people.index(face.rejected_person_id)] = -1.0
            best = int(per_person[row].argmax())
            score = float(per_person[row, best])
            if score >= MATCH_THRESHOLD:
                face.person_id, face.match_score = people[best], score
            else:
                face.person_id, face.match_score = None, None


# --------------------------------------------------
# People
# --------------------------------------------------

def list_people(session: Session) -> list[dict[str, Any]]:
    people = session.execute(select(Person).order_by(Person.is_me.desc(), Person.name)).scalars().all()
    result = []
    for person in people:
        photo_count = session.scalar(
            select(func.count(func.distinct(Face.photo_id))).where(Face.person_id == person.id)
        ) or 0
        cover = session.scalar(
            select(Face.id).where(Face.person_id == person.id, Face.is_reference.is_(True))
            .order_by((Face.w * Face.h).desc()).limit(1)
        )
        result.append({
            "id": person.id, "name": person.name, "is_me": person.is_me,
            "photo_count": photo_count, "cover_face_id": cover,
        })
    return result


def _clean_name(name: str) -> str:
    clean = " ".join(name.split())
    if not clean:
        raise FaceError("Enter a name.")
    if len(clean) > 60:
        raise FaceError("Keep the name under 60 characters.")
    return clean


def _faces(session: Session, face_ids: list[int]) -> list[Face]:
    if not face_ids:
        raise FaceError("Pick at least one face.")
    faces = session.execute(select(Face).where(Face.id.in_(face_ids))).scalars().all()
    if len(faces) != len(set(face_ids)):
        raise FaceError("Some of those faces no longer exist. Reload and try again.")
    return list(faces)


def _use_as_references(faces: list[Face], person: Person) -> None:
    for face in faces:
        face.person_id = person.id
        face.is_reference = True
        face.match_score = None
        if face.rejected_person_id == person.id:
            face.rejected_person_id = None


def create_person(session: Session, name: str, face_ids: list[int], is_me: bool = False) -> Person:
    name = _clean_name(name)
    if session.scalar(select(Person.id).where(func.lower(Person.name) == name.lower())):
        raise FaceError(f"Someone named {name} is already set up.")
    faces = _faces(session, face_ids)
    if is_me:
        session.execute(update(Person).values(is_me=False))
    person = Person(name=name, is_me=is_me)
    session.add(person)
    session.flush()
    _use_as_references(faces, person)
    session.flush()
    match_faces(session)
    session.commit()
    return person


def add_faces(session: Session, person_id: int, face_ids: list[int]) -> None:
    person = session.get(Person, person_id)
    if person is None:
        raise FaceError("That person no longer exists.")
    _use_as_references(_faces(session, face_ids), person)
    session.flush()
    match_faces(session)
    session.commit()


def delete_person(session: Session, person_id: int) -> None:
    person = session.get(Person, person_id)
    if person is None:
        raise FaceError("That person no longer exists.")
    session.execute(
        update(Face).where(Face.person_id == person_id).values(person_id=None, is_reference=False, match_score=None)
    )
    session.execute(update(Face).where(Face.rejected_person_id == person_id).values(rejected_person_id=None))
    session.delete(person)
    session.flush()
    match_faces(session)
    session.commit()


def reject_photo(session: Session, person_id: int, photo_id: int) -> None:
    """The user says this photo is not of that person: unmatch the faces and never match them to them again."""
    person = session.get(Person, person_id)
    if person is None:
        raise FaceError("That person no longer exists.")
    session.execute(
        update(Face)
        .where(Face.photo_id == photo_id, Face.person_id == person_id)
        .values(person_id=None, is_reference=False, match_score=None, rejected_person_id=person_id)
    )
    session.flush()
    match_faces(session)
    session.commit()


def resolve_person(session: Session, name: str) -> Person:
    """Find a person by name; "me" finds the person marked as the user."""
    wanted = " ".join(name.split()).lower()
    if wanted in ME_WORDS:
        person = session.execute(select(Person).where(Person.is_me.is_(True))).scalar_one_or_none()
        if person is not None:
            return person
    person = session.execute(select(Person).where(func.lower(Person.name) == wanted)).scalar_one_or_none()
    if person is not None:
        return person
    names = [p.name for p in session.execute(select(Person).order_by(Person.name)).scalars()]
    if wanted in ME_WORDS:
        raise FaceError(
            "The user has not marked which person is them yet. They can do that under People on the Photos page."
        )
    if not names:
        raise FaceError("No people are set up yet. The user can add people under People on the Photos page.")
    raise FaceError(f"No one named '{name}' is set up. People set up: {', '.join(names)}.")


def face_candidates(session: Session, limit: int = 60, offset: int = 0) -> tuple[int, list[Face]]:
    """Clear, unmatched faces for the "pick a few faces" step, biggest first."""
    query = select(Face).where(Face.person_id.is_(None), Face.w >= MIN_PICKER_FACE)
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    faces = session.execute(
        query.order_by((Face.w * Face.h).desc(), Face.id).limit(max(1, min(limit, 200))).offset(max(0, offset))
    ).scalars().all()
    return total, list(faces)


def status(session: Session) -> dict[str, Any]:
    count = lambda *where: session.scalar(select(func.count()).select_from(Photo).where(*where)) or 0  # noqa: E731
    return {
        "opencv": opencv_available(),
        "models_ready": models_ready(),
        "downloading": download.running,
        "downloaded_bytes": download.done_bytes,
        "download_bytes": download.total_bytes or sum(m.size for m in MODELS.values()),
        "download_error": download.error,
        "faces_found": session.scalar(select(func.count()).select_from(Face)) or 0,
        "photos_scanned": count(Photo.faces_scanned.is_(True)),
        "photos_total": count(),
    }


def people_hint() -> str:
    """One sentence for the assistant about who it can find in photos."""
    try:
        with SessionLocal() as session:
            people = session.execute(select(Person).order_by(Person.is_me.desc(), Person.name)).scalars().all()
            labels = [f"{p.name} (the user)" if p.is_me else p.name for p in people]
    except Exception:
        return ""
    if not labels:
        return (
            "No people are set up for face search yet; to find photos of a person, the user first adds them "
            "under People on the Photos page."
        )
    return (
        f"People the user set up for photo search: {', '.join(labels)}. Use search_photos with person "
        "set to one of these names, or 'me' for the user."
    )


# --------------------------------------------------
# Face crops (cached JPEGs for the picker and people avatars)
# --------------------------------------------------

def face_crop(face: Face, photo: Photo, cache_dir: Path, size: int = 160) -> Path:
    target = cache_dir / f"face-{face.id}.jpg"
    if target.exists():
        return target
    source = Path(photo.path)
    if not source.is_file():
        raise FaceError("The photo file is no longer there.")
    image = open_upright(source)
    width, height = image.size
    cx, cy = (face.x + face.w / 2) * width, (face.y + face.h / 2) * height
    half = max(face.w * width, face.h * height) * 0.8  # room around the face
    box = (
        int(max(0, cx - half)), int(max(0, cy - half)),
        int(min(width, cx + half)), int(min(height, cy + half)),
    )
    crop = image.crop(box)
    crop.thumbnail((size, size))
    cache_dir.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(".tmp")
    crop.save(temp, "JPEG", quality=85)
    temp.replace(target)
    return target
