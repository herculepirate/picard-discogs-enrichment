"""discogs_mapping: what Discogs may replace of MusicBrainz's tags.

Run: python3 tests/test_merge.py"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import discogs_mapping as dm  # noqa: E402


class MythologyMerge(unittest.TestCase):
    """Derek Sherinian - Mythology (Discogs 3144697)."""

    def test_sort_names_are_musicbrainz(self):
        for mode in (dm.MODE_OVERRIDE, dm.MODE_COMBINE, dm.MODE_DISCOGS_ONLY):
            self.assertIsNone(dm.resolve_field_value(['Sherinian, Derek'], 'Derek Sherinian', mode,
                                                     field='albumartistsort'), mode)
        self.assertEqual(dm.resolve_field_value([], 'Derek Sherinian', dm.MODE_OVERRIDE,
                                                field='artistsort'), ['Derek Sherinian'])

    def test_a_year_never_replaces_its_full_date(self):
        self.assertIsNone(dm.resolve_field_value(['2004-11-08'], '2004', dm.MODE_OVERRIDE, field='originaldate'))
        self.assertEqual(dm.resolve_field_value(['2004'], '2004-11-08', dm.MODE_OVERRIDE, field='originaldate'),
                         ['2004-11-08'])
        self.assertEqual(dm.resolve_field_value(['2004-11-08'], '1999', dm.MODE_OVERRIDE, field='date'), ['1999'])

    def test_the_barcode_is_no_catalogue_number(self):
        release = {'labels': [{'name': 'Inside Out Music', 'catno': 'IOMCD 191'},
                              {'name': 'Inside Out Music', 'catno': 'IOMACD 2099'},
                              {'name': 'Inside Out Music', 'catno': '6 93723 40582 7'}],
                   'identifiers': [{'type': 'Barcode', 'value': '693723405827'}]}
        fields = dm.extract_discogs_fields(release)
        self.assertEqual(fields['catalognumber'], ['IOMCD 191', 'IOMACD 2099'])


class SameArtistOtherCapitals(unittest.TestCase):
    """NAM-16 (user, 2026-12-04: "what about moe. vs Moe. vs moe"): Discogs' "Moe." for
    MusicBrainz's "moe." is the same artist in Discogs' capitals: the spelling there stays."""

    def test_the_artists_spelling_stays_in_every_mode(self):
        for mode in (dm.MODE_COMBINE, dm.MODE_OVERRIDE, dm.MODE_FILL_GAPS):
            for field in ('albumartist', 'artist', 'artists', 'albumartists'):
                self.assertIsNone(dm.resolve_field_value(['moe.'], 'Moe.', mode, field=field), (mode, field))

    def test_another_name_a_title_or_discogs_only_as_before(self):
        self.assertEqual(dm.resolve_field_value(['moe.'], 'Phish', dm.MODE_OVERRIDE, field='albumartist'), ['Phish'])
        self.assertEqual(dm.resolve_field_value(['Death in Vain'], 'Death In Vain', dm.MODE_OVERRIDE, field='title'),
                         ['Death In Vain'])
        self.assertEqual(dm.resolve_field_value(['moe.'], 'Moe.', dm.MODE_DISCOGS_ONLY, field='albumartist'),
                         ['Moe.'])
        self.assertEqual(dm.resolve_field_value([], 'Moe.', dm.MODE_COMBINE, field='albumartist'), ['Moe.'])


if __name__ == '__main__':
    unittest.main()
