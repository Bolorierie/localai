"""
Recognizing people: finding faces, picking a person, matching, "not them",
searching by person, the chat tool, and the one-time model download.

A fake face engine stands in for the OpenCV models: each photo's file name
decides which faces it "contains", with known face vectors.
"""

import hashlib
import time
from datetime import datetime

import httpx
import numpy as np
import pytest
from PIL import Image
from sqlalchemy import select

from backend import faces, photos, tools
from backend.database import SessionLocal
from backend.models import Face, Photo
from fakes import text_reply, tool_reply
from test_photos import SHANGHAI, ULAANBAATAR, make_photo

rng = np.random.default_rng(7)


def face_vector(base: int, noise: float = 0.25) -> bytes:
    """A unit vector near axis `base`: same base = same person."""
    vector = np.zeros(faces.EMBEDDING_SIZE, dtype=np.float32)
    vector[base] = 1.0
    vector += rng.normal(0, noise / np.sqrt(faces.EMBEDDING_SIZE), faces.EMBEDDING_SIZE).astype(np.float32)
    return (vector / np.linalg.norm(vector)).astype(np.float32).tobytes()


ME, MOM = 0, 1
FACES_BY_NAME = {"me": [ME], "mom": [MOM], "group": [ME, MOM], "nobody": []}


class FakeEngine:
    def faces_in(self, path):
        people = FACES_BY_NAME[path.stem.rstrip("0123456789")]
        return [
            faces.DetectedFace(x=0.1 + 0.4 * i, y=0.2, w=0.3, h=0.4, score=0.95, embedding=face_vector(p))
            for i, p in enumerate(people)
        ]


@pytest.fixture
def face_models(monkeypatch, tmp_path):
    monkeypatch.setattr(faces, "ready", lambda: True)
    monkeypatch.setattr(faces, "models_ready", lambda: True)
    monkeypatch.setattr(faces, "FaceEngine", FakeEngine)
    monkeypatch.setattr(photos, "CACHE_DIR", tmp_path / "photo-cache")


@pytest.fixture
def family(tmp_path):
    folder = tmp_path / "Family"
    folder.mkdir()
    make_photo(folder / "me1.jpg", SHANGHAI, datetime(2024, 5, 3))
    make_photo(folder / "me2.jpg", ULAANBAATAR, datetime(2023, 8, 1))
    make_photo(folder / "mom1.jpg", SHANGHAI, datetime(2024, 5, 4))
    make_photo(folder / "group1.jpg", SHANGHAI, datetime(2024, 5, 5))
    make_photo(folder / "nobody1.jpg", ULAANBAATAR, datetime(2025, 1, 1))
    return folder


def index(client, folder):
    assert client.post("/photos/folders", json={"path": str(folder)}).status_code == 201
    assert photos.wait_until_idle()
    return client.get("/photos/status").json()


def face_ids(photo_name):
    with SessionLocal() as session:
        return list(session.execute(
            select(Face.id).join(Photo, Photo.id == Face.photo_id).where(Photo.name == photo_name).order_by(Face.x)
        ).scalars())


def names(client, **params):
    response = client.get("/photos/search", params=params)
    assert response.status_code == 200, response.text
    return sorted(p["name"] for p in response.json()["photos"])


def add_me(client):
    response = client.post("/photos/people", json={"name": "Bolor", "face_ids": face_ids("me1.jpg"), "is_me": True})
    assert response.status_code == 201, response.text
    return response.json()


def test_faces_are_found_after_indexing(client, face_models, family):
    status = index(client, family)

    assert status["faces"]["faces_found"] == 5
    assert status["faces"]["photos_scanned"] == status["faces"]["photos_total"] == 5
    picker = client.get("/photos/faces").json()
    assert picker["total"] == 5


def test_pick_yourself_then_find_your_photos(client, face_models, family):
    index(client, family)

    status = add_me(client)

    me = status["people"][0]
    assert (me["name"], me["is_me"], me["photo_count"]) == ("Bolor", True, 3)
    assert me["cover_face_id"] == face_ids("me1.jpg")[0]
    assert names(client, person="me") == ["group1.jpg", "me1.jpg", "me2.jpg"]
    assert names(client, person="bolor") == ["group1.jpg", "me1.jpg", "me2.jpg"]
    assert names(client, person="me", place="Shanghai") == ["group1.jpg", "me1.jpg"]
    assert names(client, person="me", year=2023) == ["me2.jpg"]
    assert client.get("/photos/faces").json()["total"] == 2  # mom's two faces are still unnamed


def test_not_them_removes_a_photo_for_good(client, face_models, family):
    index(client, family)
    me = add_me(client)["people"][0]

    status = client.post(f"/photos/people/{me['id']}/reject", json={"photo_id": _photo_id("me2.jpg")}).json()

    assert status["people"][0]["photo_count"] == 2
    assert names(client, person="me") == ["group1.jpg", "me1.jpg"]
    client.post("/photos/reindex")  # rescans and re-matching keep the decision
    assert photos.wait_until_idle()
    assert names(client, person="me") == ["group1.jpg", "me1.jpg"]


def test_two_people_and_forgetting_one(client, face_models, family):
    index(client, family)
    add_me(client)
    mom_faces = [face_ids("group1.jpg")[1]]  # pick mom from the group photo
    status = client.post("/photos/people", json={"name": "Mom", "face_ids": mom_faces}).json()

    assert {p["name"]: p["photo_count"] for p in status["people"]} == {"Bolor": 3, "Mom": 2}
    assert names(client, person="Mom") == ["group1.jpg", "mom1.jpg"]

    mom_id = next(p["id"] for p in status["people"] if p["name"] == "Mom")
    after = client.delete(f"/photos/people/{mom_id}").json()

    assert [p["name"] for p in after["people"]] == ["Bolor"]
    missing = client.get("/photos/search", params={"person": "Mom"})
    assert missing.status_code == 400 and "People set up: Bolor" in missing.json()["detail"]


def test_person_rules(client, face_models, family):
    index(client, family)
    add_me(client)

    duplicate = client.post("/photos/people", json={"name": "bolor", "face_ids": face_ids("mom1.jpg")})
    no_faces = client.post("/photos/people", json={"name": "Dad", "face_ids": [999999]})

    assert duplicate.status_code == 400 and "already" in duplicate.json()["detail"]
    assert no_faces.status_code == 400


def test_assistant_finds_photos_of_me(client, conversation, ollama, face_models, family):
    index(client, family)
    add_me(client)
    ollama.queue(
        tool_reply("search_photos", person="me", place="Shanghai"),
        text_reply("Two photos of you in Shanghai."),
    )

    reply = client.post(f"/conversations/{conversation}/messages", json={"content": "photos of me in Shanghai"}).json()

    assert sorted(p["name"] for p in reply["steps"][0]["photos"]) == ["group1.jpg", "me1.jpg"]
    system_prompt = ollama.requests[0]["messages"][0]["content"]
    assert "Bolor (the user)" in system_prompt


def test_search_tool_explains_missing_me(client, face_models, family):
    index(client, family)
    result = tools.execute_tool("search_photos", {"person": "me"})
    assert result.ok is False and "Photos page" in result.output


def test_face_crop_is_a_jpeg(client, face_models, family):
    index(client, family)
    face_id = face_ids("me1.jpg")[0]

    response = client.get(f"/photos/faces/{face_id}/crop")

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/jpeg"
    assert client.get("/photos/faces/999999/crop").status_code == 404


def test_removing_a_folder_removes_its_faces(client, face_models, family):
    status = index(client, family)
    add_me(client)

    after = client.delete(f"/photos/folders/{status['folders'][0]['id']}").json()

    assert after["faces"]["faces_found"] == 0
    assert after["people"][0]["photo_count"] == 0
    assert (family / "me1.jpg").exists()


def test_changed_photo_is_checked_for_faces_again(client, face_models, family):
    index(client, family)
    add_me(client)
    time.sleep(0.05)
    make_photo(family / "me2.jpg", ULAANBAATAR, datetime(2023, 8, 2))  # edited photo

    client.post("/photos/reindex")
    assert photos.wait_until_idle()

    status = client.get("/photos/status").json()
    assert status["faces"]["photos_scanned"] == 5
    assert names(client, person="me") == ["group1.jpg", "me1.jpg", "me2.jpg"]


def _photo_id(name):
    with SessionLocal() as session:
        return session.execute(select(Photo.id).where(Photo.name == name)).scalar_one()


# --------------------------------------------------
# One-time model download
# --------------------------------------------------

@pytest.fixture
def small_models(monkeypatch):
    files = {"detector": b"detector-bytes", "recognizer": b"recognizer-bytes" * 10}
    monkeypatch.setattr(faces, "MODELS", {
        key: faces.ModelFile(f"{key}.onnx", f"https://example.test/{key}.onnx",
                             hashlib.sha256(data).hexdigest(), len(data))
        for key, data in files.items()
    })
    monkeypatch.setattr(faces, "opencv_available", lambda: True)
    started = []
    monkeypatch.setattr(photos, "start_indexing", lambda: started.append(True))
    return files, started


def wait_for_download():
    deadline = time.time() + 10
    while faces.download.running and time.time() < deadline:
        time.sleep(0.02)


def test_models_download_once_and_are_checked(monkeypatch, small_models):
    files, started = small_models
    requested = []

    def serve(request):
        requested.append(request.url.path)
        return httpx.Response(200, content=files[request.url.path.strip("/").removesuffix(".onnx")])

    monkeypatch.setattr(faces, "_transport", httpx.MockTransport(serve))

    faces.start_model_download()
    wait_for_download()

    assert faces.download.error is None
    assert faces.models_ready()
    assert started == [True]  # then faces are looked for in the indexed photos
    assert faces.download.done_bytes == sum(len(d) for d in files.values())

    requested.clear()
    faces.start_model_download()
    wait_for_download()
    assert requested == []  # already there: nothing downloaded again


def test_a_tampered_model_is_rejected(monkeypatch, small_models):
    monkeypatch.setattr(faces, "_transport", httpx.MockTransport(lambda r: httpx.Response(200, content=b"evil")))

    faces.start_model_download()
    wait_for_download()

    assert "checksum" in faces.download.error
    assert not faces.models_ready()
    assert not any(faces.MODEL_DIR.glob("*.part"))
