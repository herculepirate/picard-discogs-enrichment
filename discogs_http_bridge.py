"""TagMender's synchronous http (get_json / get_text) over Picard's web service.

TagMender's look-up code (discogs_search, toc_releases ...) asks for a URL and waits for the
answer. Picard's web service is asynchronous and lives on the main thread. So that code runs on
the plugin's own worker thread (Worker), and each request it makes is handed to the main thread
(picard.util.thread.to_main), sent through Picard's web service - its rate limits (one request
a second per host), retries and the plugin's Discogs response cache - and waited for.

A Discogs budget caps the requests one album may make; once it is spent get_json returns
None, which TagMender's code reads as "nothing found" (it then decides with what it has).
Cached answers cost nothing.
"""
from __future__ import annotations

import copy
import queue
import threading
import time
from typing import Any, Callable

from PyQt6.QtCore import QUrl

from picard.util.thread import to_main
from picard.webservice import WSRequest

from .discogs_client import DISCOGS_HOST, USER_AGENT
from .discogs_runtime import log
from .discogs_logging import plugin_log

# Discogs requests one automatic look-up may make (searches and release details); Picard
# sends them one a second, which is Discogs' limit of 60 a minute.
AUTO_BUDGET = 25
# How long one request is waited for before it counts as failed.
TIMEOUT_S = 90


class PicardHttp:
    """get_json(url, host) / get_text(url, host) for TagMender's code, on the worker thread.

    host "discogs": through the plugin's DiscogsClient (token, cache, log); "mb" and "ctdb":
    Picard's web service directly. `releases` keeps every Discogs release fetched, by id."""

    def __init__(self, client, webservice, budget: int = AUTO_BUDGET) -> None:
        self.client = client
        self.webservice = webservice
        self.budget = budget
        self.used = 0
        self.spent = False
        self.releases: dict[str, dict] = {}
        self.last_status = 0
        # sites that could not be asked (an error other than "not found": 503, timeout ...)
        self.unavailable: set[str] = set()
        # MusicBrainz and CUETools answers of this album, by URL: asked again (deciding again
        # after the scans are read harder, the MusicBrainz release of the pick), they are not
        # sent again - each would wait its turn at one a second. (Discogs' are kept by the
        # client's own cache.) Only answers (404 too) are kept: a request that failed is asked again.
        self.answers: dict[tuple[str, str], Any] = {}
        # the album's operation id in the troubleshooting log, and the time waited for each
        # site: {host: [seconds, asked, from cache]} (the album's timing line)
        self.op = ''
        self.waited: dict[str, list] = {}

    def _count(self, host: str, seconds: float, cached: bool) -> None:
        w = self.waited.setdefault(host, [0.0, 0, 0])
        w[0] += seconds
        w[1] += 1
        w[2] += 1 if cached else 0

    def _fetched(self, host: str, url: str, seconds: float | None, error=None) -> None:
        """One log line per MusicBrainz (or CUETools) request: what, how long, kept or sent."""
        self._count(host, seconds or 0.0, seconds is None)
        try:
            source = {'mb': 'MusicBrainz', 'ctdb': 'CUETools'}.get(host, host)
            where = url.split('://', 1)[-1]
            where = where[where.find('/'):] if '/' in where else where
            if seconds is None:
                plugin_log.request(self.op or 'lookup', source, where, cached=True)
            else:
                plugin_log.response(self.op or 'lookup', source, ok=not error, seconds=seconds,
                                    detail=where + (f' - HTTP {self.last_status or "?"}' if error else ''))
        except Exception:
            pass

    def _wait(self, start: Callable[[Callable], None]) -> tuple[Any, Any]:
        """Run START(done) on the main thread; block until done(document, reply, error)."""
        if threading.current_thread() is threading.main_thread():
            raise RuntimeError('PicardHttp must be used from a worker thread')
        finished = threading.Event()
        box: dict[str, Any] = {}

        def done(document, reply, error):
            box['document'], box['error'] = document, error
            try:
                from PyQt6.QtNetwork import QNetworkRequest
                box['status'] = int(reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute) or 0)
            except Exception:
                box['status'] = 0
            finished.set()

        def begin():
            try:
                start(done)
            except Exception as exc:          # (never left waiting for a request never sent)
                box['document'], box['error'] = None, exc
                finished.set()

        to_main(begin)
        if not finished.wait(TIMEOUT_S):
            log.warning('Discogs Enrichment: no answer within %d s; carrying on without it', TIMEOUT_S)
            self.last_status = 0
            return None, 'timeout'
        self.last_status = box.get('status', 0)
        return box.get('document'), box.get('error')

    def get_json_or_raise(self, url: str) -> dict | None:
        """A MusicBrainz (or other non-Discogs) answer: the document, None for "no such thing"
        (404), and OSError when the site could not be asked - which TagMender's album-artist
        code reads as "unknown" (the credit is kept) rather than "no members"."""
        started = time.monotonic()
        document, error = self._wait(lambda done: self._send(url, 'json', done))
        self._fetched('mb', url, time.monotonic() - started, error)
        if not error and isinstance(document, dict):
            return document
        if getattr(self, 'last_status', 0) == 404:
            return None
        raise OSError(f'not answered: {error!r}')

    def get_json(self, url: str, host: str) -> dict | None:
        if host == 'discogs' and self.client is None:
            return None                               # (no token: Discogs is not asked)
        if host == 'discogs':
            path = url.split(DISCOGS_HOST, 1)[1] if DISCOGS_HOST in url else url
            # (one look-up, as _get makes it - the reuse option honoured: an answer kept costs no
            # budget and is not asked for; any other is a request, counted)
            found, status, document = self.client.cached_answer(path)
            if found:
                self._count('discogs', 0.0, True)
                try:
                    plugin_log.request(self.op or 'lookup', 'Discogs', path, cached=True)
                except Exception:
                    pass
                self.last_status = status
                if status != 200 or not isinstance(document, dict):
                    return None                       # (a "not found" kept: an answer, not a busy site)
                # (the caller's own copy: the cache's dict stays as Discogs sent it, whatever
                # TagMender's code does with what it is given - about a millisecond, on the worker)
                document = copy.deepcopy(document)
                if path.startswith('/releases/') and document.get('id'):
                    self.releases[str(document['id'])] = document
                return document
            if self.used >= self.budget:
                self.spent = True
                return None
            self.used += 1
            started = time.monotonic()
            document, error = self._wait(lambda done: self.client._get(path, done, looked_up=True))
            self._count('discogs', time.monotonic() - started, False)
            if error and (self.last_status in (0, 429) or self.last_status >= 500):
                self.unavailable.add('discogs')       # (busy, down, no answer - never a 404 or a refused token)
            if error or not isinstance(document, dict):
                return None
            document = copy.deepcopy(document)        # (the one just kept in the cache too)
            if path.startswith('/releases/') and document.get('id'):
                self.releases[str(document['id'])] = document
            return document
        if ('json', url) in self.answers:
            self._fetched(host, url, None)
            return copy.deepcopy(self.answers[('json', url)])
        started = time.monotonic()
        document, error = self._wait(lambda done: self._send(url, 'json', done))
        self._fetched(host, url, time.monotonic() - started, error)
        if error and self.last_status != 404:
            self.unavailable.add(host)
        if not error and isinstance(document, dict):
            self.answers[('json', url)] = copy.deepcopy(document)
            return document
        if error and self.last_status == 404:
            self.answers[('json', url)] = None        # ("no such thing" is an answer too)
        return None

    def get_text(self, url: str, host: str) -> str:
        if ('text', url) in self.answers:
            self._fetched(host, url, None)
            return self.answers[('text', url)]
        started = time.monotonic()
        document, error = self._wait(lambda done: self._send(url, None, done))
        self._fetched(host, url, time.monotonic() - started, error)
        if error or document is None:
            if error and self.last_status == 404:
                self.answers[('text', url)] = ''
            return ''
        if isinstance(document, (bytes, bytearray)):
            text = bytes(document).decode('utf-8', 'replace')
        else:
            text = str(document)
        self.answers[('text', url)] = text
        return text

    def _send(self, url: str, parse: str | None, done: Callable) -> None:
        self.webservice.add_request(WSRequest(
            method='GET', url=QUrl(url), handler=done, parse_response_type=parse,
            priority=False, important=False, headers={'User-Agent': USER_AGENT}))


# One thread each (0.17.31: 0.17.30's three side by side made Picard slower - three OCR helpers
# at once, each with its own tesseract pool, the plugin's MusicBrainz requests ahead of Picard's
# own album loads, more threads against Picard's for the interpreter lock). Jobs of one KEY
# (submit) still go in turn, in order, should a worker be given more threads.
THREADS: dict[str, int] = {}


class Worker:
    """Threads for the plugin's look-ups (THREADS, one by default): Picard's own thread pool
    (file loading) is never blocked by a look-up waiting on the network."""

    _instances: dict[str, 'Worker'] = {}

    def __init__(self, name: str = 'discogs', threads: int = 1) -> None:
        self._jobs: queue.Queue = queue.Queue()
        self._turns = threading.Lock()
        self._queued: dict[str, list] = {}       # (each key's jobs not yet finished, in order)
        self._waiting: dict[object, tuple] = {}   # (a key's later jobs set aside till their turn)
        self._threads = [threading.Thread(target=self._run, name=f'discogs-enrichment-{name}-{i}', daemon=True)
                         for i in range(max(1, threads))]
        for t in self._threads:
            t.start()

    @property
    def _thread(self) -> threading.Thread:
        return self._threads[0]

    @classmethod
    def shared(cls, name: str = 'discogs') -> 'Worker':
        """The worker of that name: "discogs" (folder, scans, Discogs), "web" (web sources: never
        held up behind a long scan reading)."""
        w = cls._instances.get(name)
        if w is None or not all(t.is_alive() for t in w._threads):
            w = cls._instances[name] = cls(name, THREADS.get(name, 1))
        return w

    def submit(self, job: Callable[[], Any], then: Callable[..., None], key: str = '') -> None:
        """Run JOB on the worker; then THEN(result=...) or THEN(error=...) on the main thread.
        Jobs of one KEY (an album's folder) run one at a time, in the order submitted."""
        ticket = object()
        if key:
            with self._turns:
                self._queued.setdefault(key, []).append(ticket)
        self._jobs.put((job, then, key, ticket))

    def pending(self) -> int:
        return self._jobs.qsize()

    def _take(self, item) -> bool:
        """Whether ITEM may run now: the first of its key's jobs. A later one is set aside
        (its thread free for other folders' albums) and queued again when its turn comes."""
        _job, _then, key, ticket = item
        if not key:
            return True
        with self._turns:
            if self._queued[key][0] is ticket:
                return True
            self._waiting[ticket] = item
            return False

    def _finished(self, key: str, ticket) -> None:
        if not key:
            return
        with self._turns:
            self._queued[key].pop(0)
            if self._queued[key]:
                nxt = self._waiting.pop(self._queued[key][0], None)
                if nxt is not None:
                    self._jobs.put(nxt)
            else:
                del self._queued[key]

    def _run(self) -> None:
        while True:
            item = self._jobs.get()
            if not self._take(item):
                continue
            job, then, key, ticket = item
            try:
                try:
                    result = job()
                finally:
                    self._finished(key, ticket)
            except Exception as exc:
                log.error('Discogs Enrichment: look-up failed', exc_info=True)
                to_main(then, error=exc)
            else:
                to_main(then, result=result)
