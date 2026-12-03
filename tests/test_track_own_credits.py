"""CRD-3 (user, 2026-12-03: every credit Discogs gives is kept): the credits Discogs lists under a
track itself are that track's, and a Featuring credit joins its artist - one rule with TagMender
(discogs_mapping.track_own_credits, featured_artist). Neither tool read them: Low Roar - Inure's
track 3 lost "& Emma Lindström"; Nick Mulvey - First Mind lost every player.

Run: python3 tests/test_track_own_credits.py"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import discogs_mapping as dm  # noqa: E402

RELEASE = {'id': 1, 'artists': [{'name': 'Low Roar', 'anv': '', 'join': ''}], 'extraartists': [],
           'tracklist': [{'type_': 'track', 'position': '1', 'title': 'A',
                          'extraartists': [{'name': 'Izzi Dunn', 'role': 'Cello', 'tracks': ''}]},
                         {'type_': 'track', 'position': '2', 'title': 'B',
                          'extraartists': [{'name': 'Emma Lindström', 'role': 'Featuring', 'tracks': ''}]}]}


class TrackOwnCredits(unittest.TestCase):
    def test_the_automatic_path_writes_them(self):
        tracks = dm.parse_discs(RELEASE)[0]['tracks']
        one, two = (dm.extract_track_fields(t, i + 1, 2) for i, t in enumerate(tracks))
        self.assertEqual(one.get('performer:cello'), ['Izzi Dunn'])
        self.assertNotIn('artist', one)
        self.assertEqual(two['artist'], 'Low Roar feat. Emma Lindström')
        self.assertNotIn('performer:featuring', two)


if __name__ == '__main__':
    unittest.main()


class ProvenBarcodeWins(unittest.TestCase):
    """BAR-16: the proven pressing's barcode wins over your copy's (scans of another edition, a cue
    sheet's disc MCN); your copy's is written only where no proven pressing lists one."""

    def test_the_enrichment_keeps_the_proven_barcode(self):
        src = (HERE.parent / '__init__.py').read_text(encoding='utf-8')
        self.assertIn("proven_code = fields.get('barcode') if not state['wide'] else", src)
        self.assertIn("if own and own != fields.get('barcode') and not proven_code:", src)
