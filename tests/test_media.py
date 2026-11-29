"""Media is the medium only, as Picard writes MusicBrainz's ("2×CD + DVD"); Discogs' format
descriptions are a tag of their own, one value each - and still name the edition.

Run: python3 tests/test_media.py"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import discogs_copy as dc  # noqa: E402
import discogs_mapping as dm  # noqa: E402


class Media(unittest.TestCase):
    def test_medium_only(self):
        cases = [
            ([{'name': 'CD', 'qty': '1', 'descriptions': ['Album']}], 'CD', ['Album']),
            ([{'name': 'CD', 'qty': '2', 'descriptions': ['Album', 'Remastered']},
              {'name': 'DVD', 'qty': '1', 'descriptions': ['NTSC']}], '2×CD + DVD', ['Album', 'Remastered', 'NTSC']),
            ([{'name': 'File', 'qty': '11', 'descriptions': ['FLAC', 'Album']}], 'Digital Media', ['FLAC', 'Album']),
            ([{'name': 'Box Set', 'qty': '1', 'descriptions': ['Limited Edition']},
              {'name': 'Vinyl', 'qty': '3', 'descriptions': ['LP']}], '3×Vinyl', ['Limited Edition', 'Box Set', 'LP']),
            ([{'name': 'SACD', 'qty': '1', 'descriptions': ['Hybrid', 'Multichannel']}], 'Hybrid SACD',
             ['Hybrid', 'Multichannel']),
        ]
        for formats, media, descriptions in cases:
            self.assertEqual(dm.media_of_formats(formats), (media, descriptions))

    def test_release_fields(self):
        f = dm.extract_discogs_fields({'id': 1, 'title': 'Ship', 'formats': [
            {'name': 'CD', 'qty': '1', 'descriptions': ['Album']}]})
        self.assertEqual(f['media'], 'CD')
        self.assertEqual(f['discogs_format_descriptions'], ['Album'])

    def test_the_edition_still_named(self):
        m = {'media': ['CD'], 'discogs_format_descriptions': ['Album', 'Deluxe Edition'],
             'date': ['2020'], 'originalyear': ['1990']}
        self.assertIn('Deluxe Edition', dc.edition_tags(m)['media'][0])
        self.assertEqual(dc.edition_of(m, 'edition_year'), '2020 Deluxe Edition')


if __name__ == '__main__':
    unittest.main()
