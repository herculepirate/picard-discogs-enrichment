"""discogs_lone (REC-10 in Picard): a TagMender file with a recording ID and no release ID has the
lone ID dropped before Picard places it - clustered with its album, never a standalone recording.

Run: python3 tests/test_lone_recording.py"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import discogs_lone as dl  # noqa: E402

REC = '8bd9f407-9b3f-4cb7-b9f4-03ca8bedfd71'
ALB = '85f62c3f-846c-4dea-bc3c-7bc3d626df15'


try:                                             # (Picard's own Metadata, where it is installed:
    from picard.metadata import Metadata as PicardMetadata   # python3 from Picard's flatpak)
except Exception:
    PicardMetadata = None


class Meta(dict):
    """Picard's Metadata as far as the processor uses it."""
    def __init__(self, **kw):
        super().__init__({k: [v] if isinstance(v, str) else v for k, v in kw.items()})
        self.deleted = []

    def getall(self, name):
        return self.get(name, [])

    def unset(self, name):
        self.pop(name, None)
        self.deleted.append(name)


class File:
    def __init__(self, **kw):
        self.metadata, self.filename = Meta(**kw), '/x/01.flac'


class Api:
    class logger:
        @staticmethod
        def info(*a):
            pass


class LoneRecording(unittest.TestCase):
    def run_it(self, **kw):
        f = File(**kw)
        dl.drop_lone_recording(Api, f)
        return f.metadata

    def test_tagmenders_lone_recording_id_is_set_aside(self):
        m = self.run_it(tagmender='Partial', musicbrainz_recordingid=REC, album='This is Not, We Are')
        self.assertNotIn('musicbrainz_recordingid', m)
        self.assertEqual(m.deleted, ['musicbrainz_recordingid'])
        self.assertEqual(m['album'], ['This is Not, We Are'])

    def test_with_its_release_id_it_stays(self):
        m = self.run_it(tagmender='Partial', musicbrainz_recordingid=REC, musicbrainz_albumid=ALB)
        self.assertIn('musicbrainz_recordingid', m)

    def test_another_taggers_file_is_left_as_picard_loads_it(self):
        m = self.run_it(musicbrainz_recordingid=REC)
        self.assertIn('musicbrainz_recordingid', m)

    def test_no_valid_id_nothing_to_do(self):
        self.assertEqual(self.run_it(tagmender='Partial', musicbrainz_recordingid='not-an-id').deleted, [])
        m = self.run_it(tagmender='Partial', musicbrainz_recordingid=REC, musicbrainz_albumid='junk')
        self.assertEqual(m.deleted, ['musicbrainz_recordingid'])     # (an invalid release ID is none)
        # (Picard reads the first value of each ID)
        m = self.run_it(tagmender='Partial', musicbrainz_recordingid=['junk', REC])
        self.assertEqual(m.deleted, [])
        m = self.run_it(tagmender='Partial', musicbrainz_recordingid=REC, musicbrainz_albumid=['junk', ALB])
        self.assertEqual(m.deleted, ['musicbrainz_recordingid'])

    def test_an_mp3s_upper_case_mark_is_seen(self):
        m = self.run_it(TAGMENDER='Partial', musicbrainz_recordingid=REC)
        self.assertEqual(m.deleted, ['musicbrainz_recordingid'])

    def test_never_raises(self):
        class Broken:
            @property
            def metadata(self):
                raise RuntimeError('gone')
        dl.drop_lone_recording(Api, Broken())


@unittest.skipIf(PicardMetadata is None, "Picard's own Metadata (run with python3 from Picard's flatpak)")
class WithPicardsMetadata(unittest.TestCase):
    """With Picard's real Metadata: the ID set aside is not marked deleted, so a release's recording
    ID copied in when the file joins its track (File.copy_metadata: deleted tags deleted again)
    stays."""

    def test_the_releases_recording_id_survives_the_match(self):
        class F:
            filename = '/x/01.mp3'
        f = F()
        f.metadata = PicardMetadata()
        f.metadata['TAGMENDER'] = 'Partial'
        f.metadata['musicbrainz_recordingid'] = REC
        dl.drop_lone_recording(Api, f)
        self.assertEqual(f.metadata.getall('musicbrainz_recordingid'), [])
        self.assertNotIn('musicbrainz_recordingid', f.metadata.deleted_tags)
        # (File.copy_metadata, as when the file joins a release's track)
        track = PicardMetadata()
        track['musicbrainz_recordingid'] = 'new-from-the-release'
        track['musicbrainz_albumid'] = ALB
        deleted = set(f.metadata.deleted_tags)
        f.metadata.copy(track)
        for tag in deleted:
            del f.metadata[tag]
        self.assertEqual(f.metadata.getall('musicbrainz_recordingid'), ['new-from-the-release'])


if __name__ == '__main__':
    unittest.main()
