"""
API keys for cloud AI services.

Saved keys live in Windows Credential Manager (through the keyring package), never in
project files, the database or logs, and the app never sends a saved key back to the
browser: only whether one is set and its last 4 characters. A key in the matching
environment variable (or the .env file, which git ignores) is used when none is saved.
"""

import os
import re

SERVICE = "localai"

# Key name -> environment variable that can also hold it.
KEY_ENV = {
    "google": "GOOGLE_API_KEY",  # Google AI Studio (Gemini)
}

# Tests replace this with a dict so they never touch the real Credential Manager.
_memory: dict[str, str] | None = None


class KeyError_(Exception):
    """A problem the user should see (named to avoid clashing with the built-in KeyError)."""


def _backend():
    import keyring

    return keyring


def get(name: str) -> str | None:
    if name not in KEY_ENV:
        return None
    saved = None
    if _memory is not None:
        saved = _memory.get(name)
    else:
        try:
            saved = _backend().get_password(SERVICE, name)
        except Exception:
            saved = None
    return saved or os.environ.get(KEY_ENV[name]) or None


def save(name: str, value: str) -> None:
    if name not in KEY_ENV:
        raise KeyError_("Unknown key.")
    value = value.strip()
    if not value:
        raise KeyError_("Paste the key first.")
    if re.search(r"\s", value) or not 20 <= len(value) <= 200:
        raise KeyError_("That does not look like an API key. Copy it again from Google AI Studio.")
    if _memory is not None:
        _memory[name] = value
        return
    try:
        _backend().set_password(SERVICE, name, value)
    except Exception as error:
        raise KeyError_(f"Could not save the key in Windows Credential Manager: {error}")


def remove(name: str) -> None:
    if name not in KEY_ENV:
        raise KeyError_("Unknown key.")
    if _memory is not None:
        _memory.pop(name, None)
        return
    try:
        _backend().delete_password(SERVICE, name)
    except Exception:
        pass  # nothing saved


def info(name: str) -> dict:
    """Safe to show: whether a key is set, where it comes from, and its last 4 characters."""
    saved = None
    if _memory is not None:
        saved = _memory.get(name)
    else:
        try:
            saved = _backend().get_password(SERVICE, name)
        except Exception:
            saved = None
    from_env = os.environ.get(KEY_ENV.get(name, ""), "")
    value = saved or from_env
    return {
        "set": bool(value),
        "source": "saved" if saved else ("environment" if from_env else None),
        "hint": f"…{value[-4:]}" if value else None,
    }
