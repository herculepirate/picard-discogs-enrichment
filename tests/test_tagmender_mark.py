"""TagMender's mark (TAGMENDER / TAGMENDER_REASON) as the plugin writes it: one mark per file, never
two that disagree (an MP3 got TXXX:TAGMENDER=Resolved beside the plugin's TXXX:tagmender=Partial),
and a Partial in the file itself becomes Resolved once the pressing is proven.

The Picard-backed cases run Picard's own load, track merge (Track.update_file_metadata: the file's
tags, then the track's) and save on temporary MP3, FLAC, M4A and WavPack files:
  flatpak run --command=python3 --filesystem=home org.musicbrainz.Picard -m unittest -v tests.test_tagmender_mark
With plain python3 they are skipped; the rest run everywhere."""
import os
import shutil
import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import discogs_copy as dc  # noqa: E402

DATA = Path(__file__).resolve().parent / 'data'

try:
    import picard.config as _pc
    import picard.options  # noqa: F401  (registers Picard's option defaults)
    from picard.config import Option
    from picard.file import File as _PicardFile
    from picard.metadata import Metadata as PicardMetadata
except Exception:
    PicardMetadata = None

REASON = dc.TAGMENDER_PARTIAL_REASON


class Pure(unittest.TestCase):
    def test_new_mark_is_spelled_as_tagmender_writes_it(self):
        t = {}
        dc.mark_pressing([(t, None)], True)
        self.assertEqual(t, {'TAGMENDER': 'Partial', 'TAGMENDER_REASON': REASON})

    def test_one_spelling_in_a_target(self):
        t = {'tagmender': 'Resolved'}               # (a FLAC's own, as Picard loads it)
        dc.mark_pressing([(t, None)], True)
        self.assertEqual(t, {'TAGMENDER': 'Partial', 'TAGMENDER_REASON': REASON})

    def test_partial_in_the_file_becomes_resolved(self):
        t = {'tagmender': 'Partial', 'tagmender_reason': 'ambiguous_release: x'}
        dc.mark_pressing([(t, None)], False)
        self.assertEqual(t, {'TAGMENDER': 'Resolved'})

    def test_each_target_by_its_own_mark(self):
        album, track = {}, {}
        f = {'TAGMENDER': 'Partial', 'TAGMENDER_REASON': 'ambiguous_release: pressing guessed: r1 (tie-break)'}
        other = {'TAGMENDER': 'Unresolved', 'TAGMENDER_REASON': 'no_candidate'}
        dc.mark_pressing([(album, None), (track, 0), (f, 0), (other, 1)], False)
        self.assertEqual((album, track, f), ({}, {}, {'TAGMENDER': 'Resolved'}))
        self.assertEqual(other, {'TAGMENDER': 'Unresolved', 'TAGMENDER_REASON': 'no_candidate'})

    def test_only_a_doubt_about_the_pressing_is_resolved(self):
        # (TagMender's other problems are not the plugin's to settle: they stay for a later run,
        # the watcher and `tagmender unresolved`)
        for reason in ('incomplete_album: track count differs', 'ambiguous_release,conflicting_sources: x',
                       'disc_not_proven: x', 'no codes at all'):
            t = {'TAGMENDER': 'Partial', 'TAGMENDER_REASON': reason}
            dc.mark_pressing([(t, 0)], False)
            self.assertEqual(t, {'TAGMENDER': 'Partial', 'TAGMENDER_REASON': reason}, reason)
        t = {'TAGMENDER': 'Partial'}                 # (no reason: not known to be the pressing)
        dc.mark_pressing([(t, 0)], False)
        self.assertEqual(t, {'TAGMENDER': 'Partial'})
        t = {'TAGMENDER': 'Partial', 'TAGMENDER_REASON': dc.TAGMENDER_PARTIAL_REASON}   # (the plugin's own)
        dc.mark_pressing([(t, 0)], False)
        self.assertEqual(t, {'TAGMENDER': 'Resolved'})

    def test_partial_only_in_the_loaded_file(self):
        orig = {'TAGMENDER': ['Partial'], 'TAGMENDER_REASON': ['ambiguous_release: x']}
        t = {}                                      # (Picard clearing existing tags)
        dc.mark_pressing([(t, None)], False, {id(t): orig})
        self.assertEqual(t, {'TAGMENDER': 'Resolved'})

    def test_resolved_or_other_marks_are_left_alone(self):
        for mark in ('Resolved', 'Unresolved'):
            t = {'TAGMENDER': mark}
            dc.mark_pressing([(t, None)], False)
            self.assertEqual(t, {'TAGMENDER': mark})

    def test_never_raises(self):
        class Broken(dict):
            def __contains__(self, k):
                raise RuntimeError('gone')

            def __setitem__(self, k, v):
                raise RuntimeError('read-only')
        dc.mark_pressing([(Broken(), None), (None, None)], True, {})
        dc.mark_pressing([(Broken(), None)], False, None)
        t = {}
        dc.mark_pressing([(t, None)], False, {id(t): Broken()})
        self.assertEqual(t, {})

        class NoMetadata:
            pass
        dc.settle_mark(NoMetadata())
        dc.settle_mark(None)


def _setting_defaults():
    class Setting(dict):
        def __getitem__(self, k):
            return super().__getitem__(k) if k in self else None
    return Setting({name: opt.default for (section, name), opt in Option.registry.items()
                    if section == 'setting'})


@unittest.skipIf(PicardMetadata is None, "Picard itself (run with python3 from Picard's flatpak)")
class WithPicard(unittest.TestCase):
    """Picard's own load, track merge and save, the plugin's mark and settle_mark in between."""

    @classmethod
    def setUpClass(cls):
        class Signal:
            def emit(self, *a):
                pass

        class Tagger:
            def __getattr__(self, name):
                return Signal()

        class Config:
            setting = _setting_defaults()
            persist, profiles = {}, {}
        cls.setting = Config.setting
        cls._saved = (_pc.config, _pc.setting, getattr(_PicardFile, 'tagger', None))
        _pc.config, _pc.setting = Config(), Config.setting
        _PicardFile.tagger = Tagger()

    @classmethod
    def tearDownClass(cls):
        _pc.config, _pc.setting, _PicardFile.tagger = cls._saved

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.setting['clear_existing_tags'] = False

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    # ---- files ----
    def mp3(self, **frames):
        from mutagen.id3 import ID3, TIT2, TXXX
        from picard.formats.id3 import MP3File
        path = os.path.join(self.dir, '01.mp3')
        with open(path, 'wb') as fh:
            fh.write((b'\xff\xfb\x90\x64' + b'\x00' * 413) * 40)
        tags = ID3()
        tags.add(TIT2(encoding=3, text=['Song']))
        for desc, value in frames.items():
            tags.add(TXXX(encoding=3, desc=desc, text=[value]))
        tags.save(path)
        return self.load(MP3File, path)

    def flac(self, **tags):
        from mutagen.flac import FLAC
        from picard.formats.vorbis import FLACFile
        path = os.path.join(self.dir, '01.flac')
        info = struct.pack('>HH', 4096, 4096) + b'\x00' * 6
        info += ((44100 << 44) | (1 << 41) | (15 << 36)).to_bytes(8, 'big') + b'\x00' * 16
        with open(path, 'wb') as fh:
            fh.write(b'fLaC' + bytes([0x80]) + len(info).to_bytes(3, 'big') + info)
        f = FLAC(path)
        f['TITLE'] = 'Song'
        for k, v in tags.items():
            f[k] = v
        f.save()
        return self.load(FLACFile, path)

    def m4a(self, **atoms):
        from mutagen.mp4 import MP4, MP4FreeForm
        from picard.formats.mp4 import MP4File
        path = os.path.join(self.dir, '01.m4a')
        shutil.copy(DATA / 'silence.m4a', path)
        f = MP4(path)
        f['\xa9nam'] = ['Song']
        for k, v in atoms.items():
            f['----:com.apple.iTunes:' + k] = [MP4FreeForm(v.encode())]
        f.save()
        return self.load(MP4File, path)

    def wv(self, **items):
        from mutagen.wavpack import WavPack
        from picard.formats.apev2 import WavPackFile
        path = os.path.join(self.dir, '01.wv')
        shutil.copy(DATA / 'silence.wv', path)
        f = WavPack(path)
        if f.tags is None:
            f.add_tags()
        f['Title'] = 'Song'
        for k, v in items.items():
            f[k] = v
        f.save()
        return self.load(WavPackFile, path)

    @staticmethod
    def load(cls, path):
        f = cls(path)
        f.orig_metadata = f._load(path)
        f.metadata = PicardMetadata()
        f.metadata.copy(f.orig_metadata)
        return f

    # ---- Picard's steps ----
    @staticmethod
    def track():
        t = PicardMetadata()
        t['title'], t['album'] = 'Song', 'Album'
        return t

    def join(self, f, track):
        """Track.update_file_metadata: the file's own tags (unless cleared), then the track's."""
        if self.setting['clear_existing_tags']:
            m = PicardMetadata(track)
        else:
            m = PicardMetadata(f.metadata)
            m.update(track)
        f.copy_metadata(m)

    def save(self, f):
        dc.settle_mark(f)                          # (the pre-save processor)
        f._save(f.filename, f.metadata)
        return self.read(f.filename)

    @staticmethod
    def read(path):
        import mutagen
        tags = mutagen.File(path).tags
        out = []
        for k in tags.keys():
            v = tags[k]
            name = k[5:] if k.startswith('TXXX:') else k.replace('----:com.apple.iTunes:', '')
            if name.lower().startswith('tagmender'):
                v = list(getattr(v, 'text', v))
                out.append((name, sorted(x.decode() if isinstance(x, bytes) else str(x) for x in v)))
        return sorted(out)

    def applied_then_saved(self, f, unproven):
        """The album's files attached when Discogs' reply lands (the usual case)."""
        track = self.track()
        self.join(f, track)
        dc.mark_pressing([(track, 0), (f.metadata, 0)], unproven, {id(f.metadata): f.orig_metadata})
        return self.save(f)

    def late_then_saved(self, f, unproven):
        """A file joining its track after the verdict: the track's mark merged in, then the plugin's
        late-file mark (apply_to_late_file)."""
        track = self.track()
        dc.mark_pressing([(track, 0)], unproven)
        self.join(f, track)
        dc.mark_pressing([(f.metadata, None)], unproven, {id(f.metadata): f.orig_metadata})
        return self.save(f)

    def recopied_then_saved(self, f, unproven):
        """Applied, then Picard merges the track into the file again (album title change)."""
        track = self.track()
        self.join(f, track)
        dc.mark_pressing([(track, 0), (f.metadata, 0)], unproven, {id(f.metadata): f.orig_metadata})
        self.join(f, track)
        return self.save(f)

    FLOWS = ('applied_then_saved', 'late_then_saved', 'recopied_then_saved')

    def each_flow(self, make, unproven, expected):
        for flow in self.FLOWS:
            for clear in (False, True):
                with self.subTest(flow=flow, clear_existing_tags=clear):
                    self.setting['clear_existing_tags'] = clear
                    # (clearing existing tags, Picard merging the track in again keeps only what
                    # the track has: a Resolved written to a file alone goes, as TagMender's own
                    # marks and every other tag only the file had)
                    want = [] if (clear and not unproven and flow == 'recopied_then_saved') else expected
                    self.assertEqual(getattr(self, flow)(make(), unproven), want)
        self.setting['clear_existing_tags'] = False

    # ---- MP3: TXXX keeps its case ----
    PARTIAL_ID3 = [('TAGMENDER', ['Partial']), ('TAGMENDER_REASON', [REASON])]

    def test_mp3_unproven_overwrites_tagmenders_frame_never_adds_one(self):
        self.each_flow(lambda: self.mp3(TAGMENDER='Resolved'), True, self.PARTIAL_ID3)

    def test_mp3_proven_turns_the_files_partial_to_resolved(self):
        self.each_flow(lambda: self.mp3(TAGMENDER='Partial', TAGMENDER_REASON='ambiguous_release: x'),
                       False, [('TAGMENDER', ['Resolved'])])

    def test_mp3_an_earlier_plugins_lower_case_frames_go(self):
        self.each_flow(lambda: self.mp3(TAGMENDER='Resolved', tagmender='Partial', tagmender_reason='ambiguous_release: x'),
                       True, self.PARTIAL_ID3)
        self.each_flow(lambda: self.mp3(tagmender='Partial', tagmender_reason='ambiguous_release: x'),
                       False, [('TAGMENDER', ['Resolved'])])

    def test_mp3_without_a_mark(self):
        self.each_flow(self.mp3, True, self.PARTIAL_ID3)
        self.each_flow(self.mp3, False, [])

    def test_mp3_resolved_and_proven_is_untouched(self):
        for flow in self.FLOWS:
            with self.subTest(flow=flow):
                self.assertEqual(getattr(self, flow)(self.mp3(TAGMENDER='Resolved'), False),
                                 [('TAGMENDER', ['Resolved'])])
                # (Picard clearing existing tags drops what nobody wrote: the plugin does not
                # write a mark it did not decide)
                self.setting['clear_existing_tags'] = True
                self.assertEqual(getattr(self, flow)(self.mp3(TAGMENDER='Resolved'), False), [])
                self.setting['clear_existing_tags'] = False

    # ---- FLAC: one case-blind key ----
    PARTIAL_VORBIS = [('tagmender', ['Partial']), ('tagmender_reason', [REASON])]

    def test_flac_unproven_one_value(self):
        self.each_flow(lambda: self.flac(TAGMENDER='Resolved'), True, self.PARTIAL_VORBIS)

    def test_flac_proven_turns_the_files_partial_to_resolved(self):
        self.each_flow(lambda: self.flac(TAGMENDER='Partial', TAGMENDER_REASON='ambiguous_release: x'),
                       False, [('tagmender', ['Resolved'])])

    def test_flac_without_a_mark(self):
        self.each_flow(self.flac, True, self.PARTIAL_VORBIS)

    def test_flac_discogs_only_deletions_do_not_take_the_mark(self):
        # (Discogs-only mode deletes every tag Discogs does not supply, both spellings, before the mark)
        for unproven, expected in ((True, self.PARTIAL_VORBIS), (False, [('tagmender', ['Resolved'])])):
            f = self.flac(TAGMENDER='Partial', TAGMENDER_REASON='ambiguous_release: x')
            track = self.track()
            self.join(f, track)
            f.metadata['TAGMENDER'] = 'Partial'
            for name in ('tagmender', 'TAGMENDER'):
                f.metadata.delete(name)
            dc.mark_pressing([(f.metadata, 0)], unproven, {id(f.metadata): f.orig_metadata})
            self.assertEqual(self.save(f), expected)

    # ---- M4A: freeform atoms, Picard's case map ----
    def test_m4a(self):
        self.each_flow(lambda: self.m4a(TAGMENDER='Resolved'), True, self.PARTIAL_ID3)
        self.each_flow(lambda: self.m4a(TAGMENDER='Partial', TAGMENDER_REASON='ambiguous_release: x'),
                       False, [('TAGMENDER', ['Resolved'])])
        self.each_flow(self.m4a, True, self.PARTIAL_ID3)

    # ---- WavPack: APEv2, case-blind ----
    def test_wavpack(self):
        def names(rows):
            return sorted((k.lower(), v) for k, v in rows)
        for flow in self.FLOWS:
            with self.subTest(flow=flow):
                got = getattr(self, flow)(self.wv(TAGMENDER='Resolved'), True)
                self.assertEqual(names(got), self.PARTIAL_VORBIS)
                got = getattr(self, flow)(self.wv(TAGMENDER='Partial', TAGMENDER_REASON='ambiguous_release: x'), False)
                self.assertEqual(names(got), [('tagmender', ['Resolved'])])

    def test_mp3_other_reasons_stay_partial(self):
        kept = [('TAGMENDER', ['Partial']), ('TAGMENDER_REASON', ['incomplete_album: 11 of 12'])]
        for flow in self.FLOWS:
            for clear in (False, True):
                with self.subTest(flow=flow, clear_existing_tags=clear):
                    self.setting['clear_existing_tags'] = clear      # (cleared: Picard's choice)
                    f = self.mp3(TAGMENDER='Partial', TAGMENDER_REASON='incomplete_album: 11 of 12')
                    self.assertEqual(getattr(self, flow)(f, False), [] if clear else kept)
        self.setting['clear_existing_tags'] = False

    def test_other_tags_are_kept(self):
        import mutagen
        f = self.mp3(TAGMENDER='Partial', TAGMENDER_REASON='ambiguous_release: x', DISCOGS_RELEASE_ID='123')
        self.applied_then_saved(f, False)
        self.assertEqual(list(mutagen.File(f.filename).tags['TXXX:DISCOGS_RELEASE_ID'].text), ['123'])
        self.assertEqual(list(mutagen.File(f.filename).tags['TIT2'].text), ['Song'])


def _plugin():
    """The plugin package itself (its __init__), as Picard loads it."""
    import importlib.util
    root = Path(__file__).resolve().parent.parent
    if 'discogs_mark_pkg' not in sys.modules:
        spec = importlib.util.spec_from_file_location('discogs_mark_pkg', root / '__init__.py',
                                                      submodule_search_locations=[str(root)])
        mod = importlib.util.module_from_spec(spec)
        sys.modules['discogs_mark_pkg'] = mod
        spec.loader.exec_module(mod)
    return sys.modules['discogs_mark_pkg']


@unittest.skipIf(PicardMetadata is None, "the plugin's package (run with python3 from Picard's flatpak)")
class Wiring(unittest.TestCase):
    """__init__.py: which targets get the mark, the verdict kept for late files, forgotten on a new
    look-up."""

    class File:
        def __init__(self, **tags):
            self.metadata, self.orig_metadata = PicardMetadata(), PicardMetadata()
            for k, v in tags.items():
                self.metadata[k] = v
                self.orig_metadata[k] = v

    class Files:
        def __init__(self, files):
            self.files = files

        def iterfiles(self):
            return iter(self.files)

    def album(self, placed, unplaced):
        class Album:
            pass
        a = Album()
        a.unmatched_files = self.Files(unplaced)
        a.iterfiles = lambda: iter(placed + unplaced)
        return a

    def test_unplaced_files_are_not_marked(self):
        p = _plugin()
        placed = self.File(TAGMENDER='Partial', TAGMENDER_REASON='ambiguous_release: x')
        unplaced = self.File(TAGMENDER='Partial', TAGMENDER_REASON='ambiguous_release: x')
        album = self.album([placed], [unplaced])
        p._mark_album(album, [(placed.metadata, 0), (unplaced.metadata, None)], False)
        self.assertEqual(placed.metadata.getall('TAGMENDER'), ['Resolved'])
        self.assertEqual(unplaced.metadata.getall('TAGMENDER'), ['Partial'])
        p._mark_album(album, [(placed.metadata, 0), (unplaced.metadata, None)], True)
        self.assertEqual(unplaced.metadata.getall('TAGMENDER'), ['Partial'])
        self.assertEqual(unplaced.metadata.getall('TAGMENDER_REASON'), ['ambiguous_release: x'])

    def test_a_late_file_gets_the_albums_verdict_until_a_new_look_up(self):
        p = _plugin()
        album = self.album([], [])

        class Track:
            pass
        track = Track()
        track.album = album
        p._mark_album(album, [], False)
        late = self.File(tagmender='Partial', tagmender_reason='ambiguous_release: x')
        p._mark_late_file(track, late)
        self.assertEqual(late.metadata.getall('TAGMENDER'), ['Resolved'])
        p._MARK_BY_ALBUM.pop(id(album), None)          # (what process_album does first)
        later = self.File(tagmender='Partial', tagmender_reason='ambiguous_release: x')
        p._mark_late_file(track, later)
        self.assertEqual(later.metadata.getall('tagmender'), ['Partial'])
        self.assertNotIn('TAGMENDER', later.metadata)

    def test_a_busy_database_leaves_every_mark_as_it_is(self):
        # OUT-3: unproven only because MusicBrainz or Discogs did not answer is no verdict
        p = _plugin()
        resolved = self.File(TAGMENDER='Resolved')
        partial = self.File(TAGMENDER='Partial', TAGMENDER_REASON='incomplete_album: y')
        bare = self.File()
        album = self.album([resolved, partial, bare], [])

        class Track:
            pass
        track = Track()
        track.album = album
        p._mark_album(album, [(f.metadata, i) for i, f in enumerate((resolved, partial, bare))], True, ('mb',))
        self.assertEqual(resolved.metadata.getall('TAGMENDER'), ['Resolved'])
        self.assertEqual(partial.metadata.getall('TAGMENDER_REASON'), ['incomplete_album: y'])
        self.assertNotIn('TAGMENDER', bare.metadata)
        late = self.File(TAGMENDER='Resolved')
        p._mark_late_file(track, late)                 # (a late file: no verdict either)
        self.assertEqual(late.metadata.getall('TAGMENDER'), ['Resolved'])
        # (proven all the same - a database busy on something else: the proof stands)
        p._mark_album(album, [(partial.metadata, 0)], False, ('discogs',))
        partial2 = self.File(TAGMENDER='Partial', TAGMENDER_REASON='ambiguous_release: x')
        p._mark_album(album, [(partial2.metadata, 0)], False, ('discogs',))
        self.assertEqual(partial2.metadata.getall('TAGMENDER'), ['Resolved'])
        # (every database answered: unproven is Partial, as before)
        p._mark_album(album, [(bare.metadata, 0)], True, ())
        self.assertEqual(bare.metadata.getall('TAGMENDER'), ['Partial'])

    def test_only_musicbrainz_and_discogs_count_as_busy(self):
        import inspect
        src = inspect.getsource(_plugin().process_album)
        self.assertIn("if h in ('mb', 'discogs')", src)
        self.assertEqual(src.count("state.get('busy')"), 2)

    def test_a_new_look_up_forgets_the_verdict(self):
        import inspect
        src = inspect.getsource(_plugin().process_album)
        self.assertIn('_MARK_BY_ALBUM.pop(id(album), None)', src)

    def test_the_pre_save_hook_never_raises(self):
        _plugin().settle_mark_before_save(None, object())


@unittest.skipIf(PicardMetadata is None, "Picard's own Metadata (run with python3 from Picard's flatpak)")
class Speed(unittest.TestCase):
    """Both run on Picard's main thread (the mark when Discogs' tags are applied, settle_mark before
    each save): a 400-track box set must stay within a frame (16 ms) - budget with headroom for a
    busy machine."""

    def test_a_large_album_is_marked_quickly(self):
        targets, originals = [], {}
        for i in range(400):
            for _ in range(2):
                m = PicardMetadata()
                for k in range(60):
                    m[f'tag{k}'] = 'x'
                m['tagmender'] = 'Partial'
                m['tagmender_reason'] = 'ambiguous_release: x'
                targets.append((m, i))
            originals[id(targets[-1][0])] = targets[-1][0]
        best = min(self._time(lambda u=u: dc.mark_pressing(targets, u, originals)) for u in (True, False) * 3)
        self.assertLess(best, 0.025, f'{best * 1000:.1f} ms')

    def test_settle_mark_per_save(self):
        class F:
            pass
        f = F()
        f.metadata, f.orig_metadata = PicardMetadata(), PicardMetadata()
        for k in range(60):
            f.metadata[f'tag{k}'] = 'x'
        f.metadata['TAGMENDER'], f.metadata['tagmender'] = 'Partial', 'Resolved'
        best = min(self._time(lambda: dc.settle_mark(f)) for _ in range(5))
        self.assertLess(best, 0.001, f'{best * 1000:.3f} ms')

    @staticmethod
    def _time(fn):
        t0 = time.perf_counter()
        fn()
        return time.perf_counter() - t0


if __name__ == '__main__':
    unittest.main()
