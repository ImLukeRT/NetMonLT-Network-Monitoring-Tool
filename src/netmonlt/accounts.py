"""Optional accounts: people, their roles and their sessions.

They live in their own small database, apart from monitoring data, so switching between the demo
and real devices does not change who may sign in. With no accounts there is no login, and NetMonLT
answers only the computer it runs on. As soon as one exists, everybody has to sign in, this
computer included: a web server on the same computer that passes requests on would otherwise make
every stranger look local.

  * Passwords are hashed with Argon2id. The number of hashes worked out at once is limited, since
    each needs 64 MB of memory on purpose.
  * A session is a long random token in a cookie. Only its SHA-256 is stored, so a copy of the
    database cannot be used to sign in.
  * An unknown name takes as long to refuse as a wrong password, and gets the same answer.
"""

import contextlib
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from netmonlt.incidents import AUTO_ACTOR

ACCOUNTS_FILE = "netmonlt-accounts.db"
VIEWER, OPERATOR = "viewer", "operator"
ROLES = (VIEWER, OPERATOR)
MIN_PASSWORD, MAX_PASSWORD = 12, 128
MAX_ACCOUNTS = 50
SESSION_MAX_S = 7 * 86400
SESSION_IDLE_S = 12 * 3600
_SEEN_EVERY_S = 60.0
_NAME_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,30}[A-Za-z0-9])?")
_SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL UNIQUE COLLATE NOCASE,
    role          TEXT NOT NULL CHECK (role IN ('viewer', 'operator')),
    password_hash TEXT NOT NULL,
    created       REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    csrf       TEXT NOT NULL,
    created    REAL NOT NULL,
    last_seen  REAL NOT NULL
);
"""


class AccountError(ValueError):
    """Something the person can put right. `field` is where on the form it belongs."""

    def __init__(self, message: str, field: str = "form"):
        super().__init__(message)
        self.field = field


@dataclass(frozen=True)
class User:
    """A signed-in person, for the length of one request."""

    id: int
    name: str
    role: str
    csrf: str

    @property
    def is_operator(self) -> bool:
        return self.role == OPERATOR

    def __repr__(self) -> str:  # the csrf value stays out of logs
        return f"User({self.name!r}, {self.role})"


def check_password(password: str, name: str) -> None:
    """Length matters far more than symbols, so that is what is asked for."""
    if len(password) < MIN_PASSWORD:
        raise AccountError(f"Use at least {MIN_PASSWORD} characters. A few unrelated words work "
                           "well.", "password")
    if len(password) > MAX_PASSWORD:
        raise AccountError(f"Use at most {MAX_PASSWORD} characters.", "password")
    if len(set(password.lower())) < 5:
        raise AccountError("That repeats the same few characters. Use a few unrelated words.",
                           "password")
    if len(name) >= 3 and name.lower() in password.lower():
        raise AccountError("The password must not contain the name.", "password")


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8", "surrogatepass")).hexdigest()


class Accounts:
    def __init__(self, path: str | Path, *, clock: Callable[[], float] = time.time,
                 hasher: PasswordHasher | None = None):
        self._clock, self._hasher = clock, hasher or PasswordHasher()
        self._lock = threading.RLock()
        self._hashing = threading.Semaphore(2)
        if str(path) != ":memory:":
            path = Path(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            with contextlib.suppress(FileExistsError):  # private from the moment it exists
                os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        self._conn = sqlite3.connect(str(path), check_same_thread=False, timeout=5)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        with self._conn:
            self._conn.executescript(_SCHEMA)
        self._nobody = self._hash(secrets.token_urlsafe(32))

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _hash(self, password: str) -> str:
        with self._hashing:
            return self._hasher.hash(password)

    # ---- people
    def any(self) -> bool:
        with self._lock:
            return self._conn.execute("SELECT 1 FROM accounts LIMIT 1").fetchone() is not None

    def list(self) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(
                "SELECT id, name, role, created FROM accounts ORDER BY name")]

    def create(self, name: str, password: str, role: str) -> int:
        name = name.strip()
        if not _NAME_RE.fullmatch(name):
            raise AccountError("Use 1 to 32 letters, numbers, dots, dashes or underscores, with no "
                               "spaces.", "name")
        if name.lower() == AUTO_ACTOR:  # what the simulation signs its own entries with
            raise AccountError("That name is reserved. Choose another.", "name")
        if role not in ROLES:
            raise AccountError("Choose viewer or operator.", "role")
        check_password(password, name)
        hashed = self._hash(password)
        with self._lock, self._conn:
            total = self._conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
            if total == 0 and role != OPERATOR:
                raise AccountError("The first account must be an operator. Otherwise nobody could "
                                   "change anything.", "role")
            if total >= MAX_ACCOUNTS:
                raise AccountError(f"There can be at most {MAX_ACCOUNTS} accounts.")
            try:
                return self._conn.execute(
                    "INSERT INTO accounts(name, role, password_hash, created) VALUES (?, ?, ?, ?)",
                    (name, role, hashed, self._clock())).lastrowid
            except sqlite3.IntegrityError:
                raise AccountError("Somebody already has that name.", "name") from None

    def _row(self, account_id: int) -> sqlite3.Row:
        row = self._conn.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone()
        if row is None:
            raise AccountError("That account no longer exists. Reload the page.")
        return row

    def _keep_an_operator(self, row: sqlite3.Row, what: str) -> None:
        others = self._conn.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(role='operator'), 0) AS operators FROM accounts "
            "WHERE id != ?", (row["id"],)).fetchone()
        if row["role"] == OPERATOR and others["n"] and not others["operators"]:
            raise AccountError(f"This is the only operator, so it cannot be {what}. Make somebody "
                               "else an operator first.")

    def change(self, account_id: int, *, password: str | None = None,
               role: str | None = None) -> None:
        """Change a password, a role or both. If anything is refused, nothing is changed.

        A new password ends every session of that account."""
        if role is not None and role not in ROLES:
            raise AccountError("Choose viewer or operator.", "role")
        hashed = None
        if password is not None:
            with self._lock:
                name = self._row(account_id)["name"]
            check_password(password, name)
            hashed = self._hash(password)
        with self._lock, self._conn:  # one transaction, undone if anything below refuses
            row = self._row(account_id)
            if role == VIEWER and row["role"] != VIEWER:
                self._keep_an_operator(row, "made a viewer")
                if len(self.list()) == 1:
                    raise AccountError("The only account must be an operator.", "role")
            if role is not None:
                self._conn.execute("UPDATE accounts SET role=? WHERE id=?", (role, account_id))
            if hashed is not None:
                self._conn.execute("UPDATE accounts SET password_hash=? WHERE id=?",
                                   (hashed, account_id))
                self._conn.execute("DELETE FROM sessions WHERE account_id=?", (account_id,))

    def set_role(self, account_id: int, role: str) -> None:
        self.change(account_id, role=role)

    def set_password(self, account_id: int, password: str) -> None:
        self.change(account_id, password=password)

    def remove(self, account_id: int) -> None:
        """Delete an account and its sessions. Removing the last one switches login off."""
        with self._lock, self._conn:
            self._keep_an_operator(self._row(account_id), "removed")
            self._conn.execute("DELETE FROM accounts WHERE id=?", (account_id,))

    def find(self, name: str) -> dict | None:
        return next((a for a in self.list() if a["name"].lower() == name.strip().lower()), None)

    # ---- signing in
    def verify(self, name: str, password: str) -> int | None:
        """The account's id if the password is right, else None. Slow on purpose."""
        with self._lock:
            row = self._conn.execute("SELECT id, password_hash FROM accounts WHERE name=?",
                                     (name.strip(),)).fetchone()
        stored = row["password_hash"] if row is not None else self._nobody
        usable = password if len(password) <= MAX_PASSWORD else ""
        try:
            with self._hashing:
                self._hasher.verify(stored, usable)
        except (VerificationError, InvalidHashError, UnicodeError):
            return None
        if row is None:
            return None
        if self._hasher.check_needs_rehash(stored):  # stronger settings in a newer version
            hashed = self._hash(password)
            with self._lock, self._conn:
                self._conn.execute(
                    "UPDATE accounts SET password_hash=? WHERE id=? AND password_hash=?",
                    (hashed, row["id"], stored))
        return row["id"]

    def start_session(self, account_id: int) -> str:
        """A new session's secret token. Always a new one, so none can be planted beforehand."""
        token, now = secrets.token_urlsafe(32), self._clock()
        with self._lock, self._conn:
            self._row(account_id)
            self._conn.execute("DELETE FROM sessions WHERE created < ? OR last_seen < ?",
                               (now - SESSION_MAX_S, now - SESSION_IDLE_S))
            self._conn.execute(
                "INSERT INTO sessions(token_hash, account_id, csrf, created, last_seen) "
                "VALUES (?, ?, ?, ?, ?)",
                (_digest(token), account_id, secrets.token_urlsafe(32), now, now))
        return token

    def user(self, token: str | None) -> User | None:
        """Who a session belongs to. Read each time, so a removed account or changed role takes
        effect at once."""
        if not token or len(token) > 200:
            return None
        now, digest = self._clock(), _digest(token)
        with self._lock:
            row = self._conn.execute(
                "SELECT s.*, a.name, a.role FROM sessions s JOIN accounts a ON a.id = s.account_id "
                "WHERE s.token_hash=?", (digest,)).fetchone()
            if row is None or not hmac.compare_digest(row["token_hash"], digest):
                return None
            if now - row["created"] > SESSION_MAX_S or now - row["last_seen"] > SESSION_IDLE_S:
                with self._conn:
                    self._conn.execute("DELETE FROM sessions WHERE token_hash=?", (digest,))
                return None
            if now - row["last_seen"] > _SEEN_EVERY_S:
                with self._conn:
                    self._conn.execute("UPDATE sessions SET last_seen=? WHERE token_hash=?",
                                       (now, digest))
        return User(row["account_id"], row["name"], row["role"], row["csrf"])

    def end_session(self, token: str | None) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM sessions WHERE token_hash=?", (_digest(token or ""),))
