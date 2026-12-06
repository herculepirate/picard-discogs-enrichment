"""What is remembered to go faster never changes an answer: one album's files read once while
it is looked at (TagMender's tagio.reading), a file changed meanwhile read again; MusicBrainz
and CUETools answers kept for the album (PicardHttp), never a failure; library_check's Http
keeping the site's connection open and the album's answers in memory.

Run: python3 tests/test_speed.py"""
import http.server
import importlib.util
import json
import sqlite3
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(HERE))

from mutagen.id3 import TIT2  # noqa: E402
from mutagen.wave import WAVE  # noqa: E402

import discogs_cache as dc  # noqa: E402
import discogs_evidence as de  # noqa: E402
import discogs_activity as da  # noqa: E402
import discogs_kind as dk  # noqa: E402
import discogs_ocr as do  # noqa: E402
import library_check as lc  # noqa: E402
import tm_readers as tr  # noqa: E402
from test_copy import wav  # noqa: E402


def _bridge():
    """discogs_http_bridge loaded with stand-ins for Picard and Qt (not installed here)."""
    stubs = {
        'PyQt6': types.ModuleType('PyQt6'), 'PyQt6.QtCore': types.ModuleType('PyQt6.QtCore'),
        'picard': types.ModuleType('picard'), 'picard.util': types.ModuleType('picard.util'),
        'picard.util.thread': types.ModuleType('picard.util.thread'),
        'picard.webservice': types.ModuleType('picard.webservice'),
        'speedpkg': types.ModuleType('speedpkg'),
        'speedpkg.discogs_client': types.ModuleType('speedpkg.discogs_client'),
        'speedpkg.discogs_runtime': types.ModuleType('speedpkg.discogs_runtime'),
        'speedpkg.discogs_logging': types.ModuleType('speedpkg.discogs_logging'),
    }
    stubs['speedpkg.discogs_logging'].plugin_log = mock.Mock()
    stubs['PyQt6.QtCore'].QUrl = str
    stubs['picard.util.thread'].to_main = lambda f, *a, **k: f(*a, **k)
    stubs['picard.webservice'].WSRequest = dict
    stubs['speedpkg'].__path__ = []
    stubs['speedpkg.discogs_client']._RESPONSE_CACHE = {}
    stubs['speedpkg.discogs_client'].DISCOGS_HOST = 'api.discogs.com'
    stubs['speedpkg.discogs_client'].USER_AGENT = 'test'
    stubs['speedpkg.discogs_runtime'].log = mock.Mock()
    with mock.patch.dict(sys.modules, stubs):
        spec = importlib.util.spec_from_file_location('speedpkg.discogs_http_bridge',
                                                      ROOT / 'discogs_http_bridge.py')
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    return mod


class AlbumAnswersKept(unittest.TestCase):
    """PicardHttp: one album's MusicBrainz and CUETools answers are not sent for again."""

    def http(self, answers):
        bridge = _bridge()
        h = bridge.PicardHttp(None, None)
        sent = []

        def wait(start):
            doc, status = answers[len(sent)]
            sent.append(1)
            h.last_status = status
            return doc, (None if status == 200 else 'error')
        h._wait = wait
        return h, sent

    def test_an_answer_is_asked_once_and_each_caller_has_its_own(self):
        h, sent = self.http([({'id': 'x', 'media': [1]}, 200)])
        a = h.get_json('https://musicbrainz.org/ws/2/release/x?fmt=json', 'mb')
        a['media'].append('changed by a caller')
        b = h.get_json('https://musicbrainz.org/ws/2/release/x?fmt=json', 'mb')
        self.assertEqual(b, {'id': 'x', 'media': [1]})
        self.assertEqual(len(sent), 1)

    def test_a_failure_is_asked_again_a_404_is_not(self):
        h, sent = self.http([(None, 503), ({'id': 'x'}, 200), (None, 404)])
        url = 'https://musicbrainz.org/ws/2/release/x?fmt=json'
        self.assertIsNone(h.get_json(url, 'mb'))
        self.assertEqual(h.get_json(url, 'mb'), {'id': 'x'})
        self.assertEqual(len(sent), 2)
        gone = 'https://musicbrainz.org/ws/2/discid/abc?fmt=json'
        self.assertIsNone(h.get_json(gone, 'mb'))
        self.assertIsNone(h.get_json(gone, 'mb'))
        self.assertEqual(len(sent), 3)

    def test_a_busy_discogs_is_noted_a_missing_release_is_not(self):
        # (OUT-3: a database that did not answer is no verdict - the album's mark is left as it is)
        h, sent = self.http([(None, 429), (None, 503), (None, 0), (None, 404), (None, 401), (None, 403)])
        h.client = types.SimpleNamespace(_get=lambda path, done, **k: None,
                                         cached_answer=lambda path: (False, 0, None))
        for i in range(3):                             # (busy, down, no answer)
            h.unavailable.clear()
            self.assertIsNone(h.get_json(f'https://api.discogs.com/releases/{i}', 'discogs'))
            self.assertEqual(h.unavailable, {'discogs'})
        for i in range(3, 6):                          # (no such release; a refused token: answers)
            h.unavailable.clear()
            self.assertIsNone(h.get_json(f'https://api.discogs.com/releases/{i}', 'discogs'))
            self.assertEqual(h.unavailable, set())

    def test_text_kept_too(self):
        h, sent = self.http([('<xml/>', 200)])
        url = 'https://db.cue.tools/lookup2.php?toc=1'
        self.assertEqual(h.get_text(url, 'ctdb'), '<xml/>')
        self.assertEqual(h.get_text(url, 'ctdb'), '<xml/>')
        self.assertEqual(len(sent), 1)


class AlbumsSideBySide(unittest.TestCase):
    """Worker (plugin 0.17.30): albums looked up side by side - one reading its scans no longer
    holds those behind it - those of one folder still in turn, in the order submitted."""

    def run_jobs(self, specs, threads=3):
        bridge = _bridge()
        w = bridge.Worker('test', threads)
        log, done, lock = [], threading.Event(), threading.Lock()
        left = [len(specs)]

        def job_of(name, secs):
            def job():
                with lock:
                    log.append(('start', name))
                threading.Event().wait(secs)
                with lock:
                    log.append(('end', name))
                return name
            return job

        def then(result=None, error=None):
            with lock:
                left[0] -= 1
                if not left[0]:
                    done.set()
        for name, key, secs in specs:
            w.submit(job_of(name, secs), then, key=key)
        self.assertTrue(done.wait(10), 'the jobs did not finish')
        return log

    def test_a_slow_album_holds_no_other_folder(self):
        log = self.run_jobs([('scans', '/a', 0.5), ('quick1', '/b', 0.01), ('quick2', '/c', 0.01)])
        self.assertLess(log.index(('end', 'quick2')), log.index(('end', 'scans')))

    def test_one_folders_albums_in_turn_and_in_order(self):
        log = self.run_jobs([('first', '/a', 0.2), ('second', '/a', 0.01), ('third', '/a', 0.01),
                             ('other', '/b', 0.01)])
        mine = [e for e in log if e[1] in ('first', 'second', 'third')]
        self.assertEqual(mine, [('start', 'first'), ('end', 'first'), ('start', 'second'), ('end', 'second'),
                                ('start', 'third'), ('end', 'third')])
        self.assertLess(log.index(('end', 'other')), log.index(('end', 'first')))

    def test_one_thread_by_default(self):
        bridge = _bridge()
        self.assertEqual(bridge.THREADS.get('discogs', 1), 1)       # (0.17.31: one album at a time)
        self.assertEqual(len(bridge.Worker('web')._threads), 1)


class FilesReadOnce(unittest.TestCase):
    """copy_kind and read_copy within tr.reading(): each file read once, the same answers."""

    def album(self):
        root = Path(tempfile.mkdtemp())
        d = root / 'Band' / 'Album'
        d.mkdir(parents=True)
        for i in range(1, 4):
            wav(d / f'{i:02d} Song {i}.wav')
        return d

    def answers(self, d):
        files = sorted(str(p) for p in d.glob('*.wav'))
        loc = de.album_location(files)
        album = de.read_copy(loc)
        return dk.copy_kind(files, str(d)), de.copy_evidence(album), album.get('tracks')

    def test_same_answers_fewer_reads(self):
        d = self.album()
        reads = []
        real = tr._read_file
        with mock.patch.object(tr, '_read_file', lambda p, b=None: reads.append(p) or real(p, b)):
            plain = self.answers(d)
            n_plain = len(reads)
            reads.clear()
            with tr.reading():
                kept = self.answers(d)
        self.assertEqual(kept, plain)
        self.assertEqual(len(reads), 3)
        self.assertGreater(n_plain, 3)

    def test_a_file_changed_meanwhile_is_read_again(self):
        d = self.album()
        f = sorted(d.glob('*.wav'))[0]
        with tr.reading():
            self.assertEqual(tr.read_file(f)['title'], '')
            w = WAVE(str(f))
            w.add_tags()
            w.tags.add(TIT2(text=['Retitled']))
            w.save()
            self.assertEqual(tr.read_file(f)['title'], 'Retitled')


class DeepReadingOnlyWithoutCodes(unittest.TestCase):
    """The scans are read again, harder, only when the first reading read no code at all
    (measured: 42 deep readings after codes were read, no verdict changed)."""

    def scans(self, **kw):
        out = {'ok': True, 'images': 3, 'ocr_barcodes': [], 'rings': '', 'page_text': ''}
        out.update(kw)
        return out

    def test_skipped_when_a_barcode_was_decoded(self):
        wanted, why = do.deep_reading_wanted(self.scans(ocr_barcodes=['5016583122102']))
        self.assertFalse(wanted)
        self.assertIn('5016583122102', why)

    def test_skipped_when_a_catalogue_number_or_barcode_was_printed(self):
        self.assertFalse(do.deep_reading_wanted(self.scans(page_text='Sony Records SRCS 7891 Made in Japan'))[0])
        self.assertFalse(do.deep_reading_wanted(self.scans(spines='UPC 5016583122102'))[0])
        self.assertFalse(do.deep_reading_wanted(self.scans(digits='5 016583 122102'))[0])

    def test_skipped_when_a_matrix_was_read(self):
        self.assertFalse(do.deep_reading_wanted(self.scans(rings='QDISS0201CDD-1 15 A00'))[0])
        self.assertFalse(do.deep_reading_wanted(self.scans(rings='Made in Japan GQCS-91470'))[0])

    def test_ring_noise_is_no_matrix(self):
        for noise in ('15 A00 Made in EU', 'ab12c 2003 xx-1', 'L042', '15 A00\nL042 x1', 'IFPI', '1994'):
            self.assertTrue(do.deep_reading_wanted(self.scans(rings=noise))[0], noise)

    def test_real_matrices_count(self):
        for ring, code in (('SONY DADC A0100543454-0101', 'A0100543454-0101'),
                           ('ATLANTIC 82613-2', '82613-2'), ('538 972-2 01', '972-2'),
                           ('DIDP 30123', '30123'), ('IFPI L041', 'IFPI L041'), ('ifpi 0123', 'ifpi 0123')):
            wanted, why = do.deep_reading_wanted(self.scans(rings=ring))
            self.assertFalse(wanted, ring)
            self.assertIn(code, why)

    def test_codes_only_in_the_folders_documents_do_not_count(self):
        # (an .nfo / notes / rip log with a barcode and catalogue number: typed, not on the scans)
        docs = 'Release info\nUPC: 5016583122102\nCat#: SRCS 7891\nMatrix: QDISS0201CDD-1'
        wanted, why = do.deep_reading_wanted(self.scans(docs_text=docs, page_text='Thanks to everyone'))
        self.assertTrue(wanted)
        self.assertEqual(why, '')

    def test_run_when_no_code_was_read(self):
        wanted, why = do.deep_reading_wanted(self.scans(rings='Made in EU',
                                                        page_text='All songs written by the band. Thanks 1994'))
        self.assertTrue(wanted)
        self.assertEqual(why, '')

    def test_the_plugin_asks_before_reading_harder(self):
        src = (ROOT / '__init__.py').read_text()
        gate = src.index('deep_reading_wanted(scans)')
        self.assertLess(gate, src.index("_stage('reading your scans again, harder (OCR)')"))
        self.assertLess(gate, src.index('deep=True'))


TOKEN = 'sEcReTtOkEn123'


def _client_module():
    """discogs_client loaded with the plugin's own pure modules and stand-ins for Picard and Qt."""
    class QTimer:
        @staticmethod
        def singleShot(_ms, fn):
            fn()

    class Attr:
        HttpStatusCodeAttribute = 'status'
    qtcore, qtnet = types.ModuleType('PyQt6.QtCore'), types.ModuleType('PyQt6.QtNetwork')
    class QUrl(str):
        def toString(self):
            return str(self)
    qtcore.QTimer, qtcore.QUrl = QTimer, QUrl
    qtnet.QNetworkRequest = types.SimpleNamespace(Attribute=Attr)
    ws = types.ModuleType('picard.webservice')
    ws.WSRequest = lambda **kw: kw
    pkg = types.ModuleType('cachepkg')
    pkg.__path__ = [str(ROOT)]
    stubs = {'PyQt6': types.ModuleType('PyQt6'), 'PyQt6.QtCore': qtcore, 'PyQt6.QtNetwork': qtnet,
             'picard': types.ModuleType('picard'), 'picard.webservice': ws, 'cachepkg': pkg}
    with mock.patch.dict(sys.modules, stubs):
        import importlib
        mod = importlib.import_module('cachepkg.discogs_client')
    return mod


class _Reply:
    def __init__(self, status):
        self.status = status

    def attribute(self, _attr):
        return self.status


class DiscogsAnswersKeptOnDisk(unittest.TestCase):
    """Discogs' answers outlive a restart (sqlite beside the OCR cache), each for its time,
    bounded, never an error, never the token."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.file = self.dir / 'discogs-responses.sqlite'
        self.now = [1_000_000.0]

    def cache(self, **kw):
        return dc.ResponseCache(self.file, clock=lambda: self.now[0], **kw)

    def test_beside_the_ocr_cache(self):
        import discogs_ocr_bridge as ob
        self.assertEqual(dc.default_path().parent, ob.cache_file().parent)

    def test_an_answer_outlives_a_restart(self):
        c = self.cache()
        self.assertTrue(c.put('/releases/1', {'id': 1}))
        c.close()
        again = self.cache()                    # (Picard restarted: a new cache, the same file)
        self.assertEqual(again.get('/releases/1'), (True, 200, {'id': 1}))
        self.assertIn('/releases/1', again)
        self.assertNotIn('/releases/2', again)

    def test_each_answer_for_its_time(self):
        self.assertEqual(dc.ttl_for('/releases/1'), 7 * dc.DAY)
        self.assertEqual(dc.ttl_for('/masters/7'), 7 * dc.DAY)
        self.assertEqual(dc.ttl_for('/artists/3'), 7 * dc.DAY)
        self.assertEqual(dc.ttl_for('/masters/7/versions?per_page=100&page=1'), dc.DAY)
        self.assertEqual(dc.ttl_for('/database/search?type=release&barcode=1'), dc.DAY)
        self.assertEqual(dc.ttl_for('/releases/1', 404), dc.DAY)
        c = self.cache()
        c.put('/database/search?q=x', {'results': []})
        c.put('/releases/1', {'id': 1})
        c.close()
        self.now[0] += 2 * dc.DAY                # (a search is two days old: asked again)
        c = self.cache()
        self.assertFalse(c.get('/database/search?q=x')[0])
        self.assertTrue(c.get('/releases/1')[0])
        self.now[0] += 6 * dc.DAY
        self.assertFalse(c.get('/releases/1')[0])   # (from memory too: expired)
        self.assertFalse(self.cache().get('/releases/1')[0])

    def test_errors_never_kept_a_not_found_for_a_day(self):
        c = self.cache()
        for status in (0, 401, 403, 429, 500, 502, 503):
            self.assertFalse(c.put(f'/releases/{status}', {'message': 'x'}, status))
            self.assertFalse(c.get(f'/releases/{status}')[0])
        self.assertTrue(c.put('/releases/404', {'message': 'Release not found.'}, 404))
        c.close()
        self.assertEqual(self.cache().get('/releases/404'), (True, 404, None))
        self.now[0] += dc.DAY + 1
        self.assertFalse(self.cache().get('/releases/404')[0])

    def test_bounded_least_recently_used_first(self):
        c = self.cache(memory_entries=3, max_entries=10)
        for i in range(10):
            self.now[0] += 1
            c.put(f'/releases/{i}', {'id': i})
        self.now[0] += 1
        self.assertTrue(c.get('/releases/0')[0])        # (used again: kept)
        self.now[0] += 1
        c.put('/releases/10', {'id': 10})
        self.assertEqual(c.size()[0], 11)               # (stores never trim: maintain() does)
        c.maintain()
        self.assertLessEqual(len(c._memory), 3)
        self.assertLessEqual(c.size()[0], 10)
        fresh = self.cache()
        self.assertTrue(fresh.get('/releases/0')[0])
        self.assertTrue(fresh.get('/releases/10')[0])
        self.assertFalse(fresh.get('/releases/1')[0])       # (the least recently used: gone)

    def test_bounded_by_size(self):
        c = self.cache(max_bytes=2000)
        with mock.patch.object(dc, 'CHECK_EVERY', 5):
            for i in range(20):
                self.now[0] += 1
                c.put(f'/releases/{i}', {'id': i, 'notes': 'x' * 300})
            c.wait_idle()
        c.maintain()
        self.assertLessEqual(c.size()[1], 2000)
        self.assertTrue(self.cache().get('/releases/19')[0])

    def test_a_credential_is_never_a_key(self):
        c = self.cache()
        c.put('/releases/1', {'id': 1})
        self.assertIsNone(dc.cacheable_key(f'/database/search?q=x&token={TOKEN}'))
        self.assertFalse(c.put(f'/database/search?q=x&token={TOKEN}', {'results': []}))
        c.close()
        self.assertNotIn(TOKEN.encode(), self.file.read_bytes())

    def test_a_corrupt_or_unusable_file_is_no_cache_never_an_error(self):
        self.file.write_bytes(b'this is not a database' * 100)
        c = self.cache()
        self.assertTrue(c.put('/releases/1', {'id': 1}))     # (kept in memory)
        self.assertEqual(c.get('/releases/1'), (True, 200, {'id': 1}))
        self.assertFalse(c.get('/releases/2')[0])
        c.clear()
        blocked = dc.ResponseCache(self.dir / 'a-file' / 'below-a-file.sqlite')
        (self.dir / 'a-file').write_text('')
        self.assertTrue(blocked.put('/releases/1', {'id': 1}))
        self.assertTrue(blocked.get('/releases/1')[0])

    def test_used_from_two_threads(self):
        c = self.cache()
        errors = []

        c.put('/releases/0-0', {'id': 0})          # (the file made before the threads start)

        def work(n):
            # (as in Picard: answers stored on one thread - the main one - looked up from others)
            try:
                for i in range(400):
                    if n == 0:
                        c.put(f'/releases/0-{i}', {'id': i})
                    c.get(f'/releases/0-{i // 2}')
            except Exception as exc:            # pragma: no cover
                errors.append(exc)
        threads = [threading.Thread(target=work, args=(n,)) for n in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        c.wait_idle()
        self.assertEqual(c.size()[0], 400)
        self.assertEqual(self.cache().get('/releases/0-399'), (True, 200, {'id': 399}))

    def big_file(self, rows=2000, body=30_000):
        """A cache file of ROWS answers of BODY bytes each (60 MB by default)."""
        c = self.cache()
        c.put('/releases/seed', {'id': 0})
        db = sqlite3.connect(str(self.file))
        text = json.dumps({'notes': 'x' * body})
        db.executemany('INSERT INTO answers (key, status, expires, used, size, body) VALUES (?, 200, ?, ?, ?, ?)',
                       [(f'/releases/{i}', self.now[0] + dc.DAY, self.now[0] - i, len(text), text)
                        for i in range(rows)])
        db.commit()
        db.close()
        c.close()

    def test_the_main_thread_stays_quick_on_a_big_file(self):
        import time as _t
        self.big_file()
        c = self.cache()
        c.get('/releases/warm')                          # (the connection opened)
        slow = []
        body = {'notes': 'y' * 30_000}
        with mock.patch.object(c, 'maintain') as maintain:
            for i in range(60):
                started = _t.perf_counter()
                c.put(f'/database/search?q={i}', body)
                c.get(f'/releases/{i * 30}')
                slow.append(_t.perf_counter() - started)
        slow.sort()
        self.assertLess(slow[len(slow) // 2], 0.010, slow)
        self.assertLess(slow[-1], 0.050, slow)
        maintain.assert_not_called()                     # (60 stores: under CHECK_EVERY)

    def test_stores_stay_quick_while_a_big_trim_runs(self):
        import time as _t
        self.big_file()
        c = self.cache(max_bytes=4 * 1024 * 1024)
        c.get('/releases/warm')                          # (this thread's connection opened)
        trim = threading.Thread(target=c.maintain)
        times = []
        trim.start()
        while trim.is_alive() or len(times) < 20:
            started = _t.perf_counter()
            c.put(f'/database/search?q={len(times)}', {'results': ['r' * 2000]})
            times.append(_t.perf_counter() - started)
            _t.sleep(0.002)
        trim.join()
        self.assertLessEqual(c.size()[1], 4 * 1024 * 1024)   # (the trim really ran)
        times.sort()
        self.assertLess(times[len(times) // 2], 0.010, times[-5:])
        self.assertLess(times[-1], 0.025, times[-5:])

    def test_trimming_never_on_the_calling_thread(self):
        c = self.cache(max_entries=5)
        ran_on = []
        real = c.maintain
        with mock.patch.object(dc, 'CHECK_EVERY', 3), \
                mock.patch.object(c, 'maintain', lambda: (ran_on.append(threading.current_thread()), real())):
            c._maintaining = None
            for i in range(9):
                c.put(f'/releases/{i}', {'id': i})
                c.wait_idle()
        self.assertTrue(ran_on)
        self.assertNotIn(threading.current_thread(), ran_on)
        self.assertLessEqual(c.size()[0], 5 + 3)

    def test_the_wal_is_cut_back_after_a_big_trim(self):
        self.big_file()
        c = self.cache(max_bytes=4 * 1024 * 1024)
        c.put('/releases/new', {'id': 1})
        c.maintain()
        self.assertLessEqual(c.size()[1], 4 * 1024 * 1024)
        wal = Path(str(self.file) + '-wal')
        self.assertLessEqual(wal.stat().st_size if wal.exists() else 0, dc.WAL_LIMIT)
        self.assertTrue(self.cache().get('/releases/new')[0])

    def test_an_answer_read_before_clear_is_never_put_back(self):
        c = self.cache()
        c.put('/releases/1', {'id': 1})
        c.forget_memory()
        real = dc.json.loads

        def cleared_meanwhile(body):              # (Clear cache between the read and the memory)
            c.clear()
            return real(body)
        with mock.patch.object(dc.json, 'loads', cleared_meanwhile):
            self.assertFalse(c.get('/releases/1')[0])
        self.assertEqual(len(c._memory), 0)
        self.assertFalse(c.get('/releases/1')[0])
        self.assertFalse(self.cache().get('/releases/1')[0])

    def test_a_connection_opened_while_clearing_is_not_used(self):
        c = self.cache()
        c.put('/releases/1', {'id': 1})
        c.close()
        c.forget_memory()
        real = dc.sqlite3.connect
        once = []

        def slow_connect(*a, **k):                # (another thread clears while this one opens)
            db = real(*a, **k)
            if not once:
                once.append(1)
                t = threading.Thread(target=c.clear)
                t.start()
                t.join()
            return db
        with mock.patch.object(dc.sqlite3, 'connect', slow_connect):
            self.assertFalse(c.get('/releases/1')[0])
            self.assertFalse(c.get('/releases/1')[0])      # (the new, empty file)
            self.assertTrue(c.put('/releases/2', {'id': 2}))
        c.close()
        fresh = self.cache()
        self.assertFalse(fresh.get('/releases/1')[0])
        self.assertTrue(fresh.get('/releases/2')[0])

    def test_clear_removes_the_file_at_once(self):
        import time as _t
        self.big_file()
        c = self.cache()
        self.assertTrue(c.get('/releases/1')[0])
        started = _t.perf_counter()
        c.clear()
        self.assertLess(_t.perf_counter() - started, 0.1)
        self.assertFalse(c.get('/releases/1')[0])
        self.assertTrue(c.put('/releases/2', {'id': 2}))
        self.assertEqual(self.cache().get('/releases/2'), (True, 200, {'id': 2}))
        self.assertEqual(self.cache().size()[0], 1)

    def test_clear_cache_empties_the_disk_disable_does_not(self):
        cl = _client_module()
        cl._RESPONSE_CACHE = self.cache()
        cl._RESPONSE_CACHE.put('/releases/1', {'id': 1})
        cl.clear_cache(persistent=False)
        self.assertTrue(self.cache().get('/releases/1')[0])
        cl.clear_cache()
        self.assertFalse(self.cache().get('/releases/1')[0])

    def client(self, cl, sent):
        webservice = types.SimpleNamespace(add_request=sent.append)
        c = cl.DiscogsClient(webservice, TOKEN)
        c.op = 'test'
        return c

    def test_the_client_after_a_restart_asks_discogs_no_more(self):
        cl = _client_module()
        cl._RESPONSE_CACHE = self.cache()
        sent, got = [], []
        c = self.client(cl, sent)
        c._get('/releases/1', lambda d, r, e: got.append((d, e)))
        c._get('/releases/2', lambda d, r, e: got.append((d, e)))
        c._get('/releases/3', lambda d, r, e: got.append((d, e)))
        self.assertEqual(len(sent), 3)
        self.assertIn(TOKEN, sent[0]['headers']['Authorization'])
        sent[0]['handler']({'id': 1}, _Reply(200), None)
        sent[1]['handler'](None, _Reply(404), 'not found')
        sent[2]['handler'](None, _Reply(503), 'busy')
        cl._RESPONSE_CACHE.close()
        # restart
        cl._RESPONSE_CACHE = self.cache()
        sent2, got2 = [], []
        c = self.client(cl, sent2)
        c._get('/releases/1', lambda d, r, e: got2.append((d, r, e)))
        c._get('/releases/2', lambda d, r, e: got2.append((d, r, e)))
        c._get('/releases/3', lambda d, r, e: got2.append((d, r, e)))
        self.assertEqual(len(sent2), 1)                       # (only the one Discogs was busy for)
        self.assertEqual(sent2[0]['url'], 'https://api.discogs.com/releases/3')
        self.assertEqual(got2[0], ({'id': 1}, None, None))
        self.assertIsNone(got2[1][0])
        self.assertTrue(got2[1][2])                            # (a "not found": still an error)
        self.assertEqual(got2[1][1].attribute('status'), 404)  # (read as one: Discogs is not busy)
        cl._RESPONSE_CACHE.close()
        self.assertNotIn(TOKEN.encode(), self.file.read_bytes())
        for f in self.dir.iterdir():
            self.assertNotIn(TOKEN.encode(), f.read_bytes())

    def bridge_over(self, cl):
        bridge = _bridge()
        cl._RESPONSE_CACHE = self.cache()
        cl._RESPONSE_CACHE.put('/releases/1', {'id': 1})
        cl._RESPONSE_CACHE.put('/releases/404', None, 404)
        sent = []
        h = bridge.PicardHttp(self.client(cl, sent), None, budget=2)
        waits = []
        h._wait = lambda start: (waits.append(1), ({'id': 1}, None))[1]
        return h, waits

    def test_the_bridge_budget_counts_what_is_really_sent(self):
        cl = _client_module()
        with mock.patch.object(cl, 'settings', {'use_cache': True}):
            h, waits = self.bridge_over(cl)
            for _ in range(5):
                self.assertEqual(h.get_json('https://api.discogs.com/releases/1', 'discogs'), {'id': 1})
            self.assertIsNone(h.get_json('https://api.discogs.com/releases/404', 'discogs'))
        self.assertEqual((h.used, len(waits), h.spent), (0, 0, False))
        self.assertEqual(h.unavailable, set())
        with mock.patch.object(cl, 'settings', {'use_cache': False}):
            h, waits = self.bridge_over(cl)
            for _ in range(5):
                h.get_json('https://api.discogs.com/releases/1', 'discogs')
        self.assertEqual((h.used, len(waits), h.spent), (2, 2, True))   # (reuse off: each one sent)

    def test_the_bridge_hands_out_copies_never_the_caches_own(self):
        cl = _client_module()
        with mock.patch.object(cl, 'settings', {'use_cache': True}):
            h, waits = self.bridge_over(cl)
            got = h.get_json('https://api.discogs.com/releases/1', 'discogs')
            got['tracklist'] = ['changed by a caller']
            self.assertEqual(cl._RESPONSE_CACHE.get('/releases/1')[2], {'id': 1})
            self.assertEqual(h.get_json('https://api.discogs.com/releases/1', 'discogs'), {'id': 1})
            # (a live answer: the one the cache keeps is not the caller's either)
            sent = []
            h.client = self.client(cl, sent)
            h._wait = lambda start: (start(lambda d, r, e: None), (cl._RESPONSE_CACHE.get('/releases/5')[2], None))[1]
            cl._RESPONSE_CACHE.forget_memory()
            sent_doc = {'id': 5}
            h.client._get = lambda path, done, **k: (cl._RESPONSE_CACHE.put(path, sent_doc), done(sent_doc, None, None))
            live = h.get_json('https://api.discogs.com/releases/5', 'discogs')
            live['notes'] = 'changed'
            self.assertNotIn('notes', cl._RESPONSE_CACHE.get('/releases/5')[2])

    def test_the_use_cache_option_is_honoured(self):
        cl = _client_module()
        cl._RESPONSE_CACHE = self.cache()
        cl._RESPONSE_CACHE.put('/releases/1', {'id': 1})
        sent = []
        with mock.patch.object(cl, 'settings', {'use_cache': False}):
            c = self.client(cl, sent)
            c._get('/releases/1', lambda d, r, e: None)
            sent[0]['handler']({'id': 1, 'fresh': True}, _Reply(200), None)
        self.assertEqual(len(sent), 1)
        self.assertEqual(cl._RESPONSE_CACHE.get('/releases/1')[2], {'id': 1})   # (not stored)


class FolderReadOncePerAlbum(unittest.TestCase):
    """The evidence job reads the album's folder once: read_copy's answer copied for each use,
    the copy worker's copy_kind answer used when it was for the same folder."""

    def album(self):
        root = Path(tempfile.mkdtemp())
        d = root / 'Band' / 'Album [CD]'
        d.mkdir(parents=True)
        for i in range(1, 4):
            wav(d / f'{i:02d} Song {i}.wav')
        return d, sorted(str(p) for p in d.glob('*.wav'))

    def test_read_once_each_use_its_own_copy(self):
        d, files = self.album()
        loc = de.album_location(files)
        calls = []
        real = tr.read_album
        with mock.patch.object(tr, 'read_album', lambda *a, **k: calls.append(a) or real(*a, **k)):
            once = de.FolderReading(loc)
            quick, album_d, again = once.read(), once.read(), once.read()
        self.assertEqual(len(calls), 1)
        self.assertEqual(once.reads, 1)
        self.assertEqual(quick, de.read_copy(loc))
        album_d['marked'] = True                   # (deciding marks the album it reads)
        (album_d.get('tracks') or [{}])[0]['changed'] = True
        self.assertNotIn('marked', again)
        self.assertEqual(again, quick)
        self.assertEqual(de.copy_evidence(album_d), de.copy_evidence(quick))

    def test_the_copy_workers_kind_is_used(self):
        d, files = self.album()
        loc = de.album_location(files)
        kind = mock.Mock(return_value=('cd', 'the folder name'))
        self.assertEqual(de.FolderReading(loc, (loc['album_dir'], ('vinyl', 'x'))).kind(files, kind),
                         ('vinyl', 'x'))
        self.assertEqual(de.FolderReading(loc, (loc['album_dir'], ('', ''))).kind(files, kind), ('', ''))
        kind.assert_not_called()
        # (not there yet, or for another folder - a disc of a set: worked out here)
        self.assertEqual(de.FolderReading(loc, None).kind(files, kind), ('cd', 'the folder name'))
        self.assertEqual(de.FolderReading(loc, ('/elsewhere', ('vinyl', 'x'))).kind(files, kind),
                         ('cd', 'the folder name'))
        self.assertEqual(kind.call_count, 2)
        self.assertEqual(de.FolderReading(loc).kind(files, dk.copy_kind), dk.copy_kind(files, str(d)))

    def test_the_evidence_job_reads_through_it(self):
        src = (ROOT / '__init__.py').read_text()
        job = src[src.index('def _job_reading(times):'):src.index('def _apply(release_id, why')]
        self.assertNotIn('read_copy(', job)
        self.assertNotIn('copy_kind(paths', job)
        self.assertEqual(job.count('once.read()'), 3)


class RequestsAndStagesLogged(unittest.TestCase):
    """One log line per MusicBrainz request (what, how long, sent or kept) and one timing line
    per album (folder, ocr, discogs, musicbrainz, decide, total)."""

    def test_one_line_per_musicbrainz_request(self):
        bridge = _bridge()
        h = bridge.PicardHttp(None, None)
        h.op = 'album#0001'
        answers = [({'id': 'x'}, 200), (None, 503)]

        def wait(start):
            doc, status = answers.pop(0)
            h.last_status = status
            return doc, (None if status == 200 else 'error')
        h._wait = wait
        url = 'https://musicbrainz.org/ws/2/release/x?inc=labels&fmt=json'
        h.get_json(url, 'mb')
        h.get_json(url, 'mb')                                   # (the album's answer: kept)
        h.get_json('https://musicbrainz.org/ws/2/release/y?fmt=json', 'mb')
        log = bridge.plugin_log
        self.assertEqual(log.response.call_count, 2)
        sent = log.response.call_args_list[0]
        self.assertEqual(sent.args[:2], ('album#0001', 'MusicBrainz'))
        self.assertTrue(sent.kwargs['ok'])
        self.assertIsInstance(sent.kwargs['seconds'], float)
        self.assertEqual(sent.kwargs['detail'], '/ws/2/release/x?inc=labels&fmt=json')
        self.assertFalse(log.response.call_args_list[1].kwargs['ok'])
        self.assertIn('HTTP 503', log.response.call_args_list[1].kwargs['detail'])
        log.request.assert_called_once_with('album#0001', 'MusicBrainz', '/ws/2/release/x?inc=labels&fmt=json',
                                            cached=True)
        self.assertEqual(h.waited['mb'][1:], [3, 1])

    def test_discogs_time_counted_cached_or_sent(self):
        bridge = _bridge()
        kept = {'/releases/1': {'id': 1}}
        client = types.SimpleNamespace(
            _get=None, cached_answer=lambda p: (True, 200, kept[p]) if p in kept else (False, 0, None))
        h = bridge.PicardHttp(client, None)
        h._wait = lambda start: ({'id': 2}, None)
        self.assertEqual(h.get_json('https://api.discogs.com/releases/1', 'discogs'), {'id': 1})
        self.assertEqual(h.get_json('https://api.discogs.com/releases/2', 'discogs'), {'id': 2})
        self.assertEqual(h.waited['discogs'][1:], [2, 1])
        self.assertEqual(h.used, 1)
        self.assertEqual(set(h.releases), {'1', '2'})

    def test_the_timing_line(self):
        now = [100.0]
        t = da.StageTimes(clock=lambda: now[0])
        for name, secs in (('reading your folder', 2), ('reading your scans (OCR)', 60),
                           ('choosing the pressing', 20), ('reading your scans again, harder (OCR)', 30),
                           ('choosing the pressing', 5)):
            t.stage(name)
            now[0] += secs
        line = t.summary({'discogs': [9.0, 8, 6], 'mb': [4.0, 5, 2]}, queued=3.0)
        self.assertEqual(line, 'total 117.0 s: folder 2.0 s, ocr 90.0 s, discogs 9.0 s (8 asked, 6 from cache), '
                               'musicbrainz 4.0 s (5 asked, 2 from cache), decide 12.0 s '
                               '(and 3.0 s waiting its turn behind other albums)')

    def test_every_stage_of_the_job_is_timed(self):
        src = (ROOT / '__init__.py').read_text()
        job = src[src.index('def _job_reading(times):'):src.index('def _apply(release_id, why')]
        self.assertNotIn('busy.stage(', job.replace('            busy.stage(name)', ''))
        for name in da.STAGE_GROUPS:
            self.assertIn(f"_stage('{name}')", job)


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    peers = []

    def do_GET(self):
        _Handler.peers.append(self.client_address)
        body, code = (b'{"ok": "' + self.path.encode() + b'"}', 200) if not self.path.startswith('/gone') \
            else (b'', 404)
        self.send_response(code)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class LibraryCheckHttp(unittest.TestCase):
    def setUp(self):
        _Handler.peers = []
        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), _Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f'http://127.0.0.1:{self.server.server_address[1]}'
        self.h = lc.Http(Path(tempfile.mkdtemp()), '')
        self.h.last = {}

    def tearDown(self):
        for c in self.h.conns.values():
            c.close()
        self.server.shutdown()
        self.server.server_close()

    def test_one_connection_answers_kept(self):
        with mock.patch.object(lc.time, 'sleep'):
            self.assertEqual(self.h.get_json(self.base + '/a', 'x'), {'ok': '/a'})
            self.assertEqual(self.h.get_json(self.base + '/b', 'x'), {'ok': '/b'})
            self.assertEqual(self.h.get_text(self.base + '/gone', 'x'), '')
        self.assertEqual(len(set(_Handler.peers)), 1)
        self.assertEqual(dict(self.h.sent), {'x': 3})
        # asked again: from memory, then (the next album) from the disk cache; never the site
        for f in self.h.cache.iterdir():
            kept = json.loads(f.read_text())
            kept['body'] = kept['body'].replace('"ok"', '"disk"')
            f.write_text(json.dumps(kept))
        self.assertEqual(self.h.get_json(self.base + '/a', 'x'), {'ok': '/a'})
        self.h.forget_album()
        self.assertEqual(self.h.get_json(self.base + '/a', 'x'), {'disk': '/a'})
        self.assertEqual(len(_Handler.peers), 3)


if __name__ == '__main__':
    unittest.main()
