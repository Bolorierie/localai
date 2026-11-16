"""App settings the user changes in the Settings dialog, stored in the local database."""

import json
from typing import Any

from sqlalchemy.orm import Session

from .database import SessionLocal
from .models import AppSetting

DEFAULTS: dict[str, Any] = {
    "internet": True,  # let the assistant search the web and read pages
    "provider": "ollama",  # "ollama" (this PC) or "gemini" (Google, cloud)
    "model": None,  # None: LOCALAI_MODEL from .env for Ollama
}


def get_all(session: Session) -> dict[str, Any]:
    values = dict(DEFAULTS)
    for row in session.query(AppSetting).all():
        if row.key in DEFAULTS:
            values[row.key] = json.loads(row.value)
    return values


def update(session: Session, changes: dict[str, Any]) -> dict[str, Any]:
    for key, value in changes.items():
        if key not in DEFAULTS:
            continue
        row = session.get(AppSetting, key)
        if row is None:
            session.add(AppSetting(key=key, value=json.dumps(value)))
        else:
            row.value = json.dumps(value)
    session.commit()
    return get_all(session)


def internet_allowed() -> bool:
    with SessionLocal() as session:
        return bool(get_all(session)["internet"])
