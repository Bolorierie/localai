import os
import tempfile
from pathlib import Path

import pytest

# Point the app at a throwaway database before backend.database is imported.
_tmp = Path(tempfile.mkdtemp(prefix="localai-tests-"))
os.environ["LOCALAI_DATABASE_URL"] = f"sqlite:///{(_tmp / 'test.db').as_posix()}"

from fastapi.testclient import TestClient  # noqa: E402

from backend import agent, faces, keys, main  # noqa: E402
from backend.database import Base, engine  # noqa: E402
from fakes import FakeOllama  # noqa: E402


@pytest.fixture(autouse=True)
def no_real_face_models(tmp_path, monkeypatch):
    """Tests never use (or download) the real face models in data/models."""
    monkeypatch.setattr(faces, "MODEL_DIR", tmp_path / "models")


@pytest.fixture(autouse=True)
def no_real_api_keys(monkeypatch):
    """Tests never read or write Windows Credential Manager, or a key from the environment."""
    monkeypatch.setattr(keys, "_memory", {})
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("BRAVE_API_KEY", raising=False)


@pytest.fixture
def ollama(monkeypatch):
    fake = FakeOllama()
    monkeypatch.setattr(agent, "ollama_stream", fake)
    return fake


@pytest.fixture
def client():
    Base.metadata.drop_all(engine)
    with TestClient(main.app) as test_client:  # lifespan creates the tables
        yield test_client


@pytest.fixture
def conversation(client):
    return client.post("/conversations", json={"name": "test"}).json()["id"]
