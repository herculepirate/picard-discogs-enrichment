"""Discogs' answers kept on disk, so a restart of Picard does not ask Discogs again.

A small in-memory LRU sits in front of an sqlite file next to the OCR cache
(~/.cache/discogs-enrichment/discogs-responses.sqlite, or under $XDG_CACHE_HOME - a Flatpak
Picard's own cache folder). Measured before (227 albums): about half of all Discogs requests
repeated one an earlier session had made, and the old in-memory cache was emptied whole at 256
answers.

- Keyed by the request's path and query only. Nothing of the request's headers (the token) is
  stored; a path carrying a credential in its query is never cached at all.
- Each answer is kept for a time that depends on what it is (ttl_for). Errors (no answer, 429,
  5xx, 401/403) are never kept.
- Bounded: MAX_ENTRIES answers or MAX_BYTES, the least recently used dropped first.
- Picard's main thread (where answers arrive) only ever does one indexed read or one small
  write, waiting at most BUSY_MS for the file (else: a miss, or kept in memory only). Everything
  slow - counting, dropping expired and least used answers, the WAL checkpoint - runs in
  maintain(), on a background thread of its own, started after every CHECK_EVERY stores.
- Each thread has its own connection (WAL: readers never wait for the writer).
- Never raises: a corrupt or unwritable file means no disk cache (the memory one still works).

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
TTL_LONG = 7 * DAY           # a release, a master, an artist
TTL_SHORT = 1 * DAY          # a search, a master's versions
TTL_NOT_FOUND = 1 * DAY      # a 404
MEMORY_ENTRIES = 512
MAX_ENTRIES = 200_000
MAX_BYTES = 200 * 1024 * 1024
# stores between two maintain() runs (on a background thread)
CHECK_EVERY = 200
# how long a call waits for the file another thread is writing (then: a miss / memory only)
BUSY_MS = 50
# rows dropped per statement by maintain() (each its own short write), and the pause after
# each, the write lock free for Picard's main thread to store an answer
TRIM_BATCH = 50
TRIM_PAUSE_S = 0.005
# how long a store waits for maintain()'s write in progress (then: memory only, this once)
PUT_WAIT_S = 0.010
SCHEMA_VERSION = 2
# the WAL file is kept to this size once checkpointed (a big trim must not leave hundreds of MB)
WAL_LIMIT = 16 * 1024 * 1024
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
        return TTL_LONG if _MASTER.match(p) else TTL_SHORT    # (/masters/{id}/versions: short)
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
        self._lock = threading.Lock()        # (the memory, the counters: never held over disk work)
        # (one writer at a time in this process, handed over at once: sqlite's own busy wait
        # polls in growing sleeps, and a store waiting on a trim's batches could miss every gap)
        self._writing = threading.Lock()
        self._local = threading.local()      # (each thread's connection)
        self._generation = 0                 # (bumped by clear(): every connection opened again)
        self._broken = False                 # (the disk given up: memory only)
        self._touched: dict[str, float] = {} # (keys used since maintain(): their "used" on disk)
        self._stores = 0                     # (since the last maintain())
        self._maintaining: threading.Thread | None = None

    # -- the disk ---------------------------------------------------------------------------

    def _warn(self, message: str) -> None:
        try:
            if self._log is not None:
                self._log.warning('Discogs Enrichment: response cache: %s', message)
        except Exception:
            pass

    def _conn(self) -> sqlite3.Connection | None:
        """This thread's connection (opened on first use; None: no disk cache)."""
        if self._broken or self._path is None:
            return None
        loc = self._local
        if getattr(loc, 'generation', None) == self._generation and getattr(loc, 'db', None) is not None:
            return loc.db
        self._drop_local()
        generation = self._generation
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(str(self._path), timeout=BUSY_MS / 1000, isolation_level=None)
            try:
                db.execute('PRAGMA journal_mode=WAL')
                db.execute('PRAGMA synchronous=NORMAL')
                # (no checkpoint when a store commits - on the main thread; maintain() does it)
                db.execute('PRAGMA wal_autocheckpoint=0')
                # (a WAL grown by a big trim is cut back to this once it is folded in)
                db.execute(f'PRAGMA journal_size_limit={WAL_LIMIT}')
                if db.execute('PRAGMA user_version').fetchone()[0] != SCHEMA_VERSION:
                    db.execute('DROP TABLE IF EXISTS answers')
                    db.execute(f'PRAGMA user_version={SCHEMA_VERSION}')
                # (the body last: the small columns read without walking past it)
                db.execute('CREATE TABLE IF NOT EXISTS answers (key TEXT PRIMARY KEY, status INTEGER NOT NULL, '
                           'expires REAL NOT NULL, used REAL NOT NULL, size INTEGER NOT NULL, body TEXT NOT NULL)')
                db.execute('CREATE INDEX IF NOT EXISTS answers_used ON answers (used)')
                db.execute('CREATE INDEX IF NOT EXISTS answers_expires ON answers (expires)')
            except Exception:
                db.close()
                raise
            if generation != self._generation:
                db.close()                    # (cleared while it opened: the old file - not used)
                return None
            loc.db, loc.generation = db, generation
            return db
        except Exception as exc:
            busy = isinstance(exc, sqlite3.OperationalError) and \
                ('locked' in str(exc).lower() or 'busy' in str(exc).lower())
            # (busy, or the file removed by Clear cache while it opened: this once without the disk)
            if not busy and generation == self._generation:
                self._give_up(exc)
            return None

    def _drop_local(self) -> None:
        db = getattr(self._local, 'db', None)
        self._local.db = None
        if db is not None:
            try:
                db.close()
            except Exception:
                pass

    def _give_up(self, exc: Exception) -> None:
        self._broken = True
        self._drop_local()
        self._warn(f'{self._path} not usable ({exc!r}); answers are kept in memory only')

    def _disk_failed(self, exc: Exception) -> None:
        """A busy database is skipped this once; a corrupt or vanished one is given up."""
        if isinstance(exc, sqlite3.OperationalError) and \
                ('locked' in str(exc).lower() or 'busy' in str(exc).lower()):
            return
        if getattr(self._local, 'generation', None) != self._generation:
            self._drop_local()               # (the file was removed by Clear cache meanwhile)
            return
        self._give_up(exc)

    # -- the API (any thread; on Picard's main thread too) ------------------------------------

    def get(self, key: str) -> tuple[bool, int, Any]:
        """(True, status, document) for a live answer to KEY, else (False, 0, None). One indexed
        read at most; nothing written (when it was used is noted for maintain())."""
        try:
            now = self._clock()
            generation = self._generation
            with self._lock:
                kept = self._memory.get(key)
                if kept is not None:
                    if kept[0] > now:
                        self._memory.move_to_end(key)
                        self._touched[key] = now
                        return True, kept[1], kept[2]
                    del self._memory[key]
            db = self._conn()
            if db is None:
                return False, 0, None
            try:
                row = db.execute('SELECT status, expires, body FROM answers WHERE key = ?', (key,)).fetchone()
            except sqlite3.Error as exc:
                self._disk_failed(exc)
                return False, 0, None
            if row is None or row[1] <= now:
                return False, 0, None         # (an expired one is dropped by maintain())
            status, expires, body = row
            try:
                document = json.loads(body)
            except ValueError:
                return False, 0, None
            with self._lock:
                if generation != self._generation:
                    return False, 0, None     # (read before Clear cache: never put back)
                self._remember(key, expires, int(status), document)
                self._touched[key] = now
            return True, int(status), document
        except Exception:
            return False, 0, None

    def __contains__(self, key) -> bool:
        return self.get(str(key))[0]

    def put(self, key: str, document: Any, status: int = 200) -> bool:
        """Keep DOCUMENT as the answer to KEY (when its status and key allow): in memory, and
        one small write to the file (skipped when the file is busy). Returns whether it was kept."""
        try:
            key = cacheable_key(key)
            ttl = ttl_for(key or '', int(status or 0))
            if key is None or ttl is None:
                return False
            if status == 200 and not isinstance(document, dict):
                return False
            if status == 404:
                document = None
            now = self._clock()
            expires = now + ttl
            with self._lock:
                self._remember(key, expires, int(status), document)
            db = self._conn()
            if db is not None:
                try:
                    body = json.dumps(document, separators=(',', ':'))
                    if not self._writing.acquire(timeout=PUT_WAIT_S):
                        return True           # (maintain() busy: kept in memory only, this once)
                    try:
                        db.execute('INSERT OR REPLACE INTO answers (key, status, expires, used, size, body) '
                                   'VALUES (?, ?, ?, ?, ?, ?)', (key, int(status), expires, now,
                                                                  len(body) + len(key), body))
                    finally:
                        self._writing.release()
                except (sqlite3.Error, TypeError, ValueError) as exc:
                    self._disk_failed(exc)
                else:
                    with self._lock:
                        self._stores += 1
                        due = self._stores >= CHECK_EVERY
                    if due:
                        self._maintain_later()
            return True
        except Exception:
            return False

    def _remember(self, key, expires, status, document) -> None:
        self._memory[key] = (expires, status, document)
        self._memory.move_to_end(key)
        while len(self._memory) > self._memory_entries:
            self._memory.popitem(last=False)

    # -- upkeep, off the main thread ------------------------------------------------------------

    def _maintain_later(self) -> None:
        """maintain() on a thread of its own (one at a time)."""
        with self._lock:
            if self._maintaining is not None and self._maintaining.is_alive():
                return
            self._stores = 0
            t = threading.Thread(target=self.maintain, name='discogs-enrichment-cache', daemon=True)
            self._maintaining = t
        t.start()

    def wait_idle(self, timeout: float = 30.0) -> None:
        """Until a running maintain() is done (tests; closing)."""
        t = self._maintaining
        if t is not None and t is not threading.current_thread():
            t.join(timeout)

    def maintain(self) -> None:
        """When answers were used, expired answers dropped, the least recently used too until
        within the bounds, the WAL folded into the file. Short writes in batches. Not on the
        main thread: started by put() on a thread of its own."""
        try:
            db = self._conn()
            if db is None:
                return
            generation = self._generation
            now = self._clock()
            with self._lock:
                touched, self._touched = self._touched, {}
            touched = list(touched.items())
            for i in range(0, len(touched), TRIM_BATCH):
                with self._writing:
                    db.execute('BEGIN')
                    try:
                        db.executemany('UPDATE answers SET used = ? WHERE key = ? AND used < ?',
                                       [(t, k, t) for k, t in touched[i:i + TRIM_BATCH]])
                    finally:
                        db.execute('COMMIT')
                time.sleep(TRIM_PAUSE_S)
            while generation == self._generation:
                with self._writing:
                    dropped = db.execute('DELETE FROM answers WHERE key IN (SELECT key FROM answers '
                                         'WHERE expires <= ? LIMIT ?)', (now, TRIM_BATCH)).rowcount
                if not dropped:
                    break
                time.sleep(TRIM_PAUSE_S)
            count, size = db.execute('SELECT COUNT(*), COALESCE(SUM(size), 0) FROM answers').fetchone()
            if count > self._max_entries or size > self._max_bytes:
                # (down to 90% of the bounds, so the next stores do not each trim again)
                keep_n, keep_b = int(self._max_entries * 0.9), int(self._max_bytes * 0.9)
                while (count > keep_n or size > keep_b) and generation == self._generation:
                    rows = db.execute('SELECT key, size FROM answers ORDER BY used LIMIT ?',
                                      (TRIM_BATCH,)).fetchall()
                    if not rows:
                        break
                    drop, n = [], count
                    for k, s in rows:
                        if n <= keep_n and size <= keep_b:
                            break
                        drop.append(k)
                        n -= 1
                        size -= s
                    # (one statement, one short write; then the lock is free a moment)
                    with self._writing:
                        db.execute(f'DELETE FROM answers WHERE key IN ({",".join("?" * len(drop))})', drop)
                    count = n
                    time.sleep(TRIM_PAUSE_S)
            self._checkpoint(db)
        except sqlite3.Error as exc:
            self._disk_failed(exc)
        except Exception:
            pass

    def _checkpoint(self, db) -> None:
        """Fold the WAL into the file and cut it back: a PASSIVE checkpoint (never waits for, or
        blocks, a writer), then - the WAL still over WAL_LIMIT - a TRUNCATE one, which blocks
        writers while it runs: under the write lock, so a store meanwhile skips the disk
        (PUT_WAIT_S) rather than wait for it."""
        try:
            db.execute('PRAGMA wal_checkpoint(PASSIVE)').fetchall()
            wal = Path(str(self._path) + '-wal')
            if wal.exists() and wal.stat().st_size > WAL_LIMIT:
                with self._writing:
                    db.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchall()
        except (sqlite3.Error, OSError):
            pass

    def size(self) -> tuple[int, int]:
        """(answers, bytes) on disk (0, 0 without a disk cache). A full count: not for the main
        thread."""
        try:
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
        """Drop every answer, in memory and on disk: the file is removed (no long DELETE on the
        main thread) and every thread's connection opened again on its next use."""
        try:
            self._drop_local()
            # (the file first, then the generation: a connection opened, or an answer read,
            # before the generation moved is from the old file - _conn() and get() check it)
            if self._path is not None:
                for suffix in ('', '-wal', '-shm'):
                    try:
                        os.unlink(str(self._path) + suffix)
                    except FileNotFoundError:
                        pass
                    except OSError as exc:
                        self._warn(f'{self._path}{suffix} not removed ({exc!r})')
            with self._lock:
                self._generation += 1
                self._memory.clear()
                self._touched.clear()
                self._stores = 0
            self._broken = False             # (a new file: worth trying again)
        except Exception:
            pass

    def close(self) -> None:
        """Close this thread's connection (opened again on the next use)."""
        try:
            self._drop_local()
        except Exception:
            pass
