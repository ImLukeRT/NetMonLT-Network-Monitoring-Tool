"""Secrets (SNMPv3 keys, webhook addresses): where they are read from, and kept.

An environment variable always wins, so nothing changes for anyone who uses those. Otherwise a
secret comes from the system's own protected store: Windows Credential Manager, the macOS Keychain
or a Linux Secret Service. That needs the optional `keyring` package, which the Windows app has.

A secret is never written to a file, the database or the log, and never sent back to the browser:
callers can ask whether one is set, and by what, but only the code that uses it reads it.
"""

import os
import re
from typing import Any

SERVICE = "NetMonLT"
MAX_SECRET_LENGTH = 1024
FROM_ENVIRONMENT, FROM_STORE = "environment", "store"
_NAME_RE = re.compile(r"[A-Z][A-Z0-9_]{0,79}")
# Only the system's own encrypted stores. `keyring` can also find plain-text and "null" backends,
# which would quietly break the promise above.
_TRUSTED_BACKENDS = {
    "keyring.backends.Windows": "Windows Credential Manager",
    "keyring.backends.macOS": "the macOS Keychain",
    "keyring.backends.SecretService": "your desktop's password store",
    "keyring.backends.kwallet": "KWallet",
}


class SecretStoreError(Exception):
    """The secret could not be stored or removed. The message never contains the secret."""


def _backend() -> tuple[Any, str] | None:
    """(keyring backend, what to call it), or None if this computer has no trusted store."""
    try:
        import keyring
        import keyring.backends.chainer
    except ImportError:
        return None
    try:
        found = keyring.get_keyring()
        candidates = (found.backends if isinstance(found, keyring.backends.chainer.ChainerBackend)
                      else [found])
    except Exception:  # noqa: BLE001 - a broken desktop service is the same as having none
        return None
    for backend in candidates:
        label = _TRUSTED_BACKENDS.get(type(backend).__module__)
        if label:
            return backend, label
    return None


def store_label() -> str | None:
    """What the protected store is called here, or None if there isn't one."""
    found = _backend()
    return found[1] if found else None


def source(name: str) -> str | None:
    """Where `name` is set: FROM_ENVIRONMENT, FROM_STORE or None. Never the value."""
    if os.environ.get(name):
        return FROM_ENVIRONMENT
    return FROM_STORE if _stored(name) else None


def get(name: str) -> str | None:
    return os.environ.get(name) or _stored(name)


def _stored(name: str) -> str | None:
    found = _backend()
    if found is None:
        return None
    try:
        return found[0].get_password(SERVICE, name) or None
    except Exception:  # noqa: BLE001 - locked or unavailable: treated as not set
        return None


def put(name: str, value: str) -> None:
    """Store a secret, or remove it if `value` is empty."""
    if not _NAME_RE.fullmatch(name):
        raise SecretStoreError("that is not a name NetMonLT stores secrets under")
    if len(value) > MAX_SECRET_LENGTH or any(ord(c) < 32 for c in value):
        raise SecretStoreError("that is too long, or contains characters a secret cannot have")
    found = _backend()
    if found is None:
        raise SecretStoreError(
            f"this computer has no protected place to keep it. Set the environment variable {name} "
            "instead, before starting NetMonLT.")
    backend, label = found
    try:
        if value:
            backend.set_password(SERVICE, name, value)
        elif backend.get_password(SERVICE, name) is not None:
            backend.delete_password(SERVICE, name)
    except Exception as exc:  # noqa: BLE001 - backends raise many types; none may leak the value
        raise SecretStoreError(f"{label} refused to store it ({type(exc).__name__}).") from None


class Secrets:
    """A read-only mapping over `get`, for code that expects something like os.environ."""

    def get(self, name: str, default: str | None = None) -> str | None:
        return get(name) or default

    def __getitem__(self, name: str) -> str:
        value = get(name)
        if value is None:
            raise KeyError(name)
        return value
