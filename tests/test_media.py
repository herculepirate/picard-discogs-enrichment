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


class Barcodes(unittest.TestCase):
    """The barcode tag is the digits the bars encode, never Discogs' printed text."""

    def test_scanned_entry_first_and_digits_only(self):
        def rel(*ids):
            return {'identifiers': [{'type': 'Barcode', 'value': v, 'description': d} for v, d in ids]}
        # Yellowjackets - Club Nocturne, Like a River, Samurai Samba, Politics (US)
        self.assertEqual(dm.release_barcode(rel(('0 9362-47031-2 9', 'Text'), ('0093624703129', 'Scanned'))),
                         '093624703129')
        self.assertEqual(dm.release_barcode(rel(('0 20831-4541-2 65', 'Printed'), ('020831454124', 'Scanned'))),
                         '020831454124')
        self.assertEqual(dm.release_barcode(rel(('0 7599-25204-2 3', 'Text'))), '075992520423')
        self.assertEqual(dm.release_barcode(rel(('0 76732-6236-2 6', 'Printed'))), '076732623626')
        self.assertEqual(dm.extract_discogs_fields(rel(('0 9362-47031-2 9', 'Text')))['barcode'], '093624703129')
        self.assertEqual(dm.release_barcode(rel(('1 2345', None))), '')


class TrackAlignment(unittest.TestCase):
    def test_bonus_tracks_in_the_middle_pair_by_title(self):
        audio = [{'title': 'A'}, {'title': 'B'}, {'title': 'C'}]
        files = [{'title': 'A', 'tracknumber': '1'}, {'title': 'A (Radio Version)', 'tracknumber': '2'},
                 {'title': 'B', 'tracknumber': '3'}, {'title': 'C', 'tracknumber': '4'}]
        got = dm.align_tracks_to_files(audio, files)
        self.assertEqual([g and g['title'] for g in got], ['A', None, 'B', 'C'])


if __name__ == '__main__':
    unittest.main()
