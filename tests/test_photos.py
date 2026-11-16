"""
Photo search: reading GPS and dates, indexing folders, searching by place and
date, thumbnails, and the search_photos tool. Photos are generated in tmp_path.
"""

from datetime import datetime

import pytest
from PIL import ExifTags, Image

from backend import photos, tools
from fakes import text_reply, tool_reply

SHANGHAI = (31.2304, 121.4737)
ULAANBAATAR = (47.9184, 106.9177)


def dms(value):
    degrees = int(value)
    minutes = int((value - degrees) * 60)
    seconds = round((value - degrees - minutes / 60) * 3600, 3)
    return (float(degrees), float(minutes), float(seconds))


def make_photo(path, where=None, taken=None, kind="JPEG"):
    image = Image.new("RGB", (64, 48), (200, 120, 40))
    exif = Image.Exif()
    if taken:
        exif.get_ifd(ExifTags.IFD.Exif)[36867] = taken.strftime("%Y:%m:%d %H:%M:%S")
    if where:
        lat, lon = where
        gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
        gps[1], gps[2] = ("N" if lat >= 0 else "S"), dms(abs(lat))
        gps[3], gps[4] = ("E" if lon >= 0 else "W"), dms(abs(lon))
    image.save(path, kind, exif=exif)
    return path


@pytest.fixture(autouse=True)
def cache_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(photos, "CACHE_DIR", tmp_path / "photo-cache")


@pytest.fixture
def library(tmp_path):
    folder = tmp_path / "Pictures"
    (folder / "Trips").mkdir(parents=True)
    make_photo(folder / "Trips" / "shanghai.jpg", SHANGHAI, datetime(2024, 5, 3, 14, 22))
    make_photo(folder / "home.jpg", ULAANBAATAR, datetime(2023, 8, 10, 9, 0))
    make_photo(folder / "screenshot.png", kind="PNG")
    return folder


def add_and_index(client, folder):
    response = client.post("/photos/folders", json={"path": str(folder)})
    assert response.status_code == 201, response.text
    assert photos.wait_until_idle()
    return client.get("/photos/status").json()


def names(client, **params):
    result = client.get("/photos/search", params=params).json()
    return sorted(p["name"] for p in result["photos"])


def test_reads_gps_and_camera_date(tmp_path):
    info = photos.read_photo_info(make_photo(tmp_path / "a.jpg", SHANGHAI, datetime(2024, 5, 3, 14, 22, 5)))

    assert info.taken_at == datetime(2024, 5, 3, 14, 22, 5)
    assert info.lat == pytest.approx(SHANGHAI[0], abs=1e-4)
    assert info.lon == pytest.approx(SHANGHAI[1], abs=1e-4)
    assert (info.width, info.height) == (64, 48)


def test_southern_and_western_coordinates_are_negative(tmp_path):
    info = photos.read_photo_info(make_photo(tmp_path / "rio.jpg", (-22.9068, -43.1729)))
    assert info.lat == pytest.approx(-22.9068, abs=1e-4)
    assert info.lon == pytest.approx(-43.1729, abs=1e-4)


def test_index_then_search_by_place_and_date(client, library):
    status = add_and_index(client, library)

    assert status["photos"] == 3
    assert status["with_location"] == 2
    assert status["with_camera_date"] == 2
    assert status["folders"][0]["photo_count"] == 3
    assert {y["year"] for y in status["years"]} >= {2023, 2024}

    assert names(client, place="Shanghai") == ["shanghai.jpg"]
    assert names(client, place="china") == ["shanghai.jpg"]
    assert names(client, place="Ulaanbaatar, Mongolia") == ["home.jpg"]
    assert names(client, place="MN") == ["home.jpg"]
    assert names(client, year=2023) == ["home.jpg"]
    assert names(client, year=2024, month=5) == ["shanghai.jpg"]
    assert names(client, date_from="2023-01-01", date_to="2024-12-31") == ["home.jpg", "shanghai.jpg"]
    assert names(client, place="Tokyo") == []

    places = client.get("/photos/places").json()
    assert {(p["place"], p["region"], p["country"]) for p in places} == {
        ("Shanghai", "Shanghai", "China"),  # "Shanghai Shi" in the place data
        ("Ulaanbaatar", "Ulaanbaatar", "Mongolia"),
    }


def test_thumbnails_and_previews_are_jpegs(client, library):
    add_and_index(client, library)
    photo_id = client.get("/photos/search", params={"place": "Shanghai"}).json()["photos"][0]["id"]

    for kind in ("thumbnail", "preview"):
        response = client.get(f"/photos/{photo_id}/{kind}")
        assert response.status_code == 200
        assert response.headers["content-type"] == "image/jpeg"
        assert response.content[:2] == b"\xff\xd8"

    assert client.get("/photos/99999/thumbnail").status_code == 404


def test_reindex_picks_up_new_and_deleted_photos(client, library):
    add_and_index(client, library)
    (library / "home.jpg").unlink()
    make_photo(library / "new.jpg", SHANGHAI, datetime(2025, 1, 2))

    client.post("/photos/reindex")
    assert photos.wait_until_idle()

    assert names(client, place="Shanghai") == ["new.jpg", "shanghai.jpg"]
    assert names(client, place="Mongolia") == []
    assert client.get("/photos/status").json()["photos"] == 3


def test_folder_rules(client, library, tmp_path):
    assert client.post("/photos/folders", json={"path": str(tmp_path / "missing")}).status_code == 400
    assert client.post("/photos/folders", json={"path": "relative\\folder"}).status_code == 400
    assert client.post("/photos/folders", json={"path": library.anchor}).status_code == 400

    add_and_index(client, library)
    again = client.post("/photos/folders", json={"path": str(library)})
    inside = client.post("/photos/folders", json={"path": str(library / "Trips")})
    assert again.status_code == 400 and "already" in again.json()["detail"]
    assert inside.status_code == 400 and "Already included" in inside.json()["detail"]


def test_removing_a_folder_keeps_the_files(client, library):
    status = add_and_index(client, library)

    after = client.delete(f"/photos/folders/{status['folders'][0]['id']}").json()

    assert after["photos"] == 0 and after["folders"] == []
    assert (library / "Trips" / "shanghai.jpg").exists()


def test_assistant_finds_photos_and_shows_them(client, conversation, ollama, library):
    add_and_index(client, library)
    ollama.queue(tool_reply("search_photos", place="Shanghai"), text_reply("One photo from Shanghai."))

    reply = client.post(
        f"/conversations/{conversation}/messages", json={"content": "Find my Shanghai photos"}
    ).json()

    step = reply["steps"][0]
    assert step["ok"] is True
    assert [p["name"] for p in step["photos"]] == ["shanghai.jpg"]
    assert step["photos"][0]["taken_at"] == "2024-05-03 14:22"
    assert "Shanghai" in ollama.requests[1]["messages"][-1]["content"]

    saved = client.get(f"/conversations/{conversation}/messages").json()[-1]
    assert saved["steps"][0]["photos"][0]["country"] == "China"


def test_search_tool_explains_missing_folders_and_locations(client, library):
    empty = tools.execute_tool("search_photos", {"place": "Shanghai"})
    assert empty.ok is False and "No photo folders" in empty.output

    add_and_index(client, library)
    none = tools.execute_tool("search_photos", {"place": "Paris"})
    assert none.ok is True and none.photos == []
    assert "2 of 3 indexed photos have a location" in none.output

    bad = tools.execute_tool("search_photos", {"date_from": "May 2024"})
    assert bad.ok is False and "2024-05-31" in bad.output
