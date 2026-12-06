"""Discogs' answers kept on disk, so a restart of Picard does not ask Discogs again.

A small in-memory LRU sits in front of an sqlite file next to the OCR cache
(~/.cache/discogs-enrichment/discogs-responses.sqlite, or under $XDG_CACHE_HOME - a Flatpak
Picard's own cache folder). Measured before (227 albums): about half of all Discogs requests
repeated one an earlier session had made, and the old in-memory cache was emptied whole at 256
answers.

- Keyed by the request's path and query only. Nothing of the request's headers (the token) is
  stored; a path carrying a credential in its query is never cached at all.
- Each answer is kept for a time that depends on what it is (ttl_for): releases, masters and
  artists change little (30 days), searches and a master's versions list grow (3 days), a
  "not found" (404) for a day. Errors (no answer, 429, 5xx, 401/403) are never kept.
- Bounded: MAX_ENTRIES answers or MAX_BYTES, the least recently used dropped first.
- Thread-safe (one lock): answers are stored on Picard's main thread, looked up from the
  worker too.
- Never raises: a corrupt, locked or unwritable file means no disk cache (the memory one still
  works), never an error in Picard.

Pure Python: no Qt, no Picard.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any

DAY = 24 * 3600
TTL_LONG = 30 * DAY          # a release, a master, an artist
TTL_SHORT = 3 * DAY          # a search, a master's versions
TTL_NOT_FOUND = 1 * DAY      # a 404
MEMORY_ENTRIES = 512
MAX_ENTRIES = 200_000
MAX_BYTES = 200 * 1024 * 1024
# how often (stores) the disk's size is checked against the bounds
CHECK_EVERY = 200
# a hit refreshes the entry's "last used" on disk at most this often
TOUCH_AFTER_S = 3600
FILENAME = 'discogs-responses.sqlite'

_CREDENTIAL = re.compile(r'[?&](token|key|secret|oauth[_a-z]*)=', re.I)
_MASTER = re.compile(r'^/masters/\d+/?$')


def default_path() -> Path:
    """Beside the OCR cache (discogs_ocr_bridge.cache_file)."""
    base = os.environ.get('XDG_CACHE_HOME') or str(Path.home() / '.cache')
    return Path(base) / 'discogs-enrichment' / FILENAME


def cacheable_key(path: str) -> str | None:
    """The cache key of a request PATH (path and query, no host), or None when it must not be
    cached (it carries a credential)."""
    path = str(path or '')
    if not path.startswith('/') or _CREDENTIAL.search(path):
        return None
    return path


def ttl_for(path: str, status: int = 200) -> float | None:
    """How long an answer to PATH with STATUS is kept (seconds), or None: not kept."""
    if status == 404:
        return TTL_NOT_FOUND
    if status != 200:
        return None
    p = path.split('?', 1)[0]
    if p.startswith('/database/search'):
        return TTL_SHORT
    if p.startswith('/masters/'):
        return TTL_LONG if _MASTER.match(p) else TTL_SHORT    # (/masters/{id}/versions: 3 days)
    if p.startswith(('/releases/', '/artists/')):
        return TTL_LONG
    return TTL_SHORT


class ResponseCache:
    """get(key) -> (found, status, document); put(key, document, status); clear()."""

    def __init__(self, path: str | Path | None = None, *, memory_entries: int = MEMORY_ENTRIES,
                 max_entries: int = MAX_ENTRIES, max_bytes: int = MAX_BYTES, clock=time.time,
                 log=None) -> None:
        self._path = Path(path) if path else None
        self._memory: OrderedDict[str, tuple[float, int, Any]] = OrderedDict()
        self._memory_entries = max(1, int(memory_entries))
        self._max_entries = int(max_entries)
        self._max_bytes = int(max_bytes)
        self._clock = clock
        self._log = log
        self._lock = threading.RLock()
        self._db: sqlite3.Connection | None = None
        self._opened = False         # (opened lazily, once: a failure leaves the disk cache off)
        self._stores = 0

    # -- the disk ---------------------------------------------------------------------------

    def _warn(self, message: str) -> None:
        try:
            if self._log is not None:
                self._log.warning('Discogs Enrichment: response cache: %s', message)
        except Exception:
            pass

    def _conn(self) -> sqlite3.Connection | None:
        if self._opened:
            return self._db
        self._opened = True
        if self._path is None:
            return None
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(str(self._path), timeout=0.5, check_same_thread=False,
                                 isolation_level=None)
            try:
                db.execute('PRAGMA journal_mode=WAL')
                db.execute('PRAGMA synchronous=NORMAL')
                db.execute('CREATE TABLE IF NOT EXISTS answers (key TEXT PRIMARY KEY, status INTEGER NOT NULL, '
                           'body TEXT NOT NULL, expires REAL NOT NULL, used REAL NOT NULL, size INTEGER NOT NULL)')
                db.execute('CREATE INDEX IF NOT EXISTS answers_used ON answers (used)')
                db.execute('SELECT COUNT(*) FROM answers').fetchone()
            except Exception:
                db.close()
                raise
            self._db = db
        except Exception as exc:
            self._db = None
            self._warn(f'{self._path} not usable ({exc!r}); answers are kept in memory only')
        return self._db

    def _disk_failed(self, exc: Exception) -> None:
        """A locked database is skipped this once; a corrupt or vanished one is given up."""
        if isinstance(exc, sqlite3.OperationalError) and 'locked' in str(exc).lower():
            return
        self._warn(f'{self._path} failed ({exc!r}); answers are kept in memory only from now')
        try:
            if self._db is not None:
                self._db.close()
        except Exception:
            pass
        self._db = None

    # -- the API ----------------------------------------------------------------------------

    def get(self, key: str) -> tuple[bool, int, Any]:
        """(True, status, document) for a live answer to KEY, else (False, 0, None)."""
        try:
            with self._lock:
                now = self._clock()
                kept = self._memory.get(key)
                if kept is not None:
                    if kept[0] > now:
                        self._memory.move_to_end(key)
                        return True, kept[1], kept[2]
                    del self._memory[key]
                db = self._conn()
                if db is None:
                    return False, 0, None
                try:
                    row = db.execute('SELECT status, body, expires, used FROM answers WHERE key = ?',
                                     (key,)).fetchone()
                    if row is None:
                        return False, 0, None
                    status, body, expires, used = row
                    if expires <= now:
                        db.execute('DELETE FROM answers WHERE key = ?', (key,))
                        return False, 0, None
                    document = json.loads(body)
                    if now - used > TOUCH_AFTER_S:
                        db.execute('UPDATE answers SET used = ? WHERE key = ?', (now, key))
                except (sqlite3.Error, ValueError) as exc:
                    self._disk_failed(exc)
                    return False, 0, None
                self._remember(key, expires, int(status), document)
                return True, int(status), document
        except Exception:
            return False, 0, None

    def __contains__(self, key) -> bool:
        return self.get(str(key))[0]

    def put(self, key: str, document: Any, status: int = 200) -> bool:
        """Keep DOCUMENT as the answer to KEY (when its status and key allow). Returns whether
        it was kept."""
        try:
            key = cacheable_key(key)
            ttl = ttl_for(key or '', int(status or 0))
            if key is None or ttl is None:
                return False
            if status == 200 and not isinstance(document, dict):
                return False
            if status == 404:
                document = None
            with self._lock:
                now = self._clock()
                expires = now + ttl
                self._remember(key, expires, int(status), document)
                db = self._conn()
                if db is None:
                    return True
                try:
                    body = json.dumps(document, separators=(',', ':'))
                    db.execute('INSERT OR REPLACE INTO answers (key, status, body, expires, used, size) '
                               'VALUES (?, ?, ?, ?, ?, ?)', (key, int(status), body, expires, now,
                                                              len(body) + len(key)))
                    self._stores += 1
                    if (self._stores - 1) % CHECK_EVERY == 0:
                        self._bound(db, now)
                except (sqlite3.Error, TypeError, ValueError) as exc:
                    self._disk_failed(exc)
            return True
        except Exception:
            return False

    def _remember(self, key, expires, status, document) -> None:
        self._memory[key] = (expires, status, document)
        self._memory.move_to_end(key)
        while len(self._memory) > self._memory_entries:
            self._memory.popitem(last=False)

    def _bound(self, db, now) -> None:
        """Expired answers dropped, then the least recently used until within the bounds."""
        db.execute('DELETE FROM answers WHERE expires <= ?', (now,))
        count, size = db.execute('SELECT COUNT(*), COALESCE(SUM(size), 0) FROM answers').fetchone()
        if count <= self._max_entries and size <= self._max_bytes:
            return
        # (down to 90% of the bounds, so the next stores do not each trim again)
        keep_n = int(self._max_entries * 0.9)
        keep_b = int(self._max_bytes * 0.9)
        drop_n = max(0, count - keep_n)
        if size > keep_b:
            # the oldest rows whose sizes add up to what must go
            drop_b, n = size - keep_b, 0
            for (s,) in db.execute('SELECT size FROM answers ORDER BY used'):
                if drop_b <= 0:
                    break
                drop_b -= s
                n += 1
            drop_n = max(drop_n, n)
        if drop_n:
            db.execute('DELETE FROM answers WHERE key IN (SELECT key FROM answers ORDER BY used LIMIT ?)',
                       (drop_n,))

    def size(self) -> tuple[int, int]:
        """(answers, bytes) on disk (0, 0 without a disk cache)."""
        try:
            with self._lock:
                db = self._conn()
                if db is None:
                    return 0, 0
                count, size = db.execute('SELECT COUNT(*), COALESCE(SUM(size), 0) FROM answers').fetchone()
                return int(count), int(size)
        except Exception:
            return 0, 0

    def forget_memory(self) -> None:
        """Drop the in-memory answers (the disk's stay)."""
        try:
            with self._lock:
                self._memory.clear()
        except Exception:
            pass

    def clear(self) -> None:
        """Drop every answer, in memory and on disk."""
        try:
            with self._lock:
                self._memory.clear()
                db = self._conn()
                if db is not None:
                    try:
                        db.execute('DELETE FROM answers')
                    except sqlite3.Error as exc:
                        self._disk_failed(exc)
        except Exception:
            pass

    def close(self) -> None:
        """Close the file (opened again on the next use)."""
        try:
            with self._lock:
                if self._db is not None:
                    try:
                        self._db.close()
                    except Exception:
                        pass
                self._db = None
                self._opened = False
        except Exception:
            pass
