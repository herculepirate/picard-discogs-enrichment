"""discogs_mapping is one file with TagMender's plugins_builtin/discogs/discogs_mapping.py: the
behaviours the plugin gained from TagMender's copy when the two were merged (0.17.11) -
CRD-1 credits scoped to tracks, BOOT-1 bootlegs, TRK-3 media-numbered tracklists, a box or
"All Media" counted as no disc, a title written twice written once - and the barcode written
when Discogs lists no valid one (BAR-10).

Run: python3 tests/test_mapping_union.py"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import discogs_mapping as dm  # noqa: E402


def tr(pos, title, kind='track', **kw):
    return dict({'position': pos, 'title': title, 'duration': '3:00', 'type_': kind}, **kw)


def credit(name, role, tracks=''):
    return {'name': name, 'anv': '', 'role': role, 'tracks': tracks}


def track_tags(release):
    """Each track's tags as the plugin builds them: parse_discs, then extract_track_fields."""
    out = []
    for disc in dm.parse_discs(release):
        for n, t in enumerate(disc['tracks'], 1):
            out.append(dm.extract_track_fields(t, n, len(disc['tracks'])))
    return out


class CRD1_ScopedCredits(unittest.TestCase):
    REL = {'formats': [{'name': 'CD', 'qty': '1'}],
           'tracklist': [tr('1', 'One'), tr('2', 'Two'), tr('3', 'Three'), tr('4', 'Four')],
           'extraartists': [credit('Al Producer', 'Producer'),
                            credit('Clare Torry', 'Vocals', '2'),
                            credit('Rick Wright', 'Producer', '3 to 4'),
                            credit('Nobody', 'Guitar', 'A9')]}

    def test_CRD1_the_album_fields_hold_no_scoped_credit(self):
        f = dm.extract_discogs_fields(self.REL)
        self.assertEqual(f.get('producer'), ['Al Producer'])
        self.assertNotIn('performer:vocals', f)
        self.assertNotIn('performer:guitar', f)

    def test_CRD1_a_scoped_credit_is_written_on_its_tracks_only(self):
        tags = track_tags(self.REL)
        self.assertEqual([t.get('performer:vocals') for t in tags], [None, ['Clare Torry'], None, None])

    def test_CRD1_a_scoped_tag_keeps_the_album_wide_names_beside_it(self):
        tags = track_tags(self.REL)
        self.assertEqual([t.get('producer') for t in tags],
                         [None, None, ['Al Producer', 'Rick Wright'], ['Al Producer', 'Rick Wright']])

    def test_CRD1_an_unmatched_track_list_is_left_off(self):
        self.assertFalse(any('performer:guitar' in t for t in track_tags(self.REL)))

    def test_CRD1_the_release_is_not_changed(self):
        dm.parse_discs(self.REL)
        self.assertFalse(any('~discogs_credits' in t for t in self.REL['tracklist']))

    def test_CRD1_positions(self):
        positions = dm.release_positions([tr('A1', 'a'), tr('A2', 'b'), tr('A3', 'c'), tr('B1', 'd')])
        self.assertEqual(dm.credit_track_positions('A1 to A3', positions), ['a1', 'a2', 'a3'])
        self.assertEqual(dm.credit_track_positions('A2, B1', positions), ['a2', 'b1'])
        self.assertIsNone(dm.credit_track_positions('C1', positions))

    def test_CRD1b_a_video_role_goes_on_the_video_disc_only(self):
        rel = {'formats': [{'name': 'CD', 'qty': '1'}, {'name': 'DVD', 'qty': '1'}],
               'tracklist': [tr('CD1-1', 'One'), tr('CD1-2', 'Two'), tr('DVD1-1', 'Film')],
               'extraartists': [credit('Jacques Bourton', 'Film Director')]}
        self.assertEqual(dm.video_disc_of_role('Film Director'), 'video')
        self.assertNotIn('discogs_credit_film_director', dm.extract_discogs_fields(rel))
        tags = track_tags(rel)
        self.assertEqual([bool(t.get('discogs_credit_film_director')) for t in tags], [False, False, True])


class BOOT1_Bootleg(unittest.TestCase):
    def test_BOOT1_unofficial_release_is_a_bootleg(self):
        rel = {'formats': [{'name': 'CD', 'qty': '1', 'descriptions': ['Album', 'Unofficial Release']}]}
        self.assertEqual(dm.extract_discogs_fields(rel).get('releasestatus'), 'bootleg')
        self.assertNotIn('releasestatus', dm.extract_discogs_fields({'formats': [{'name': 'CD'}]}))


class TRK3_MediumNumbered(unittest.TestCase):
    def test_TRK3_one_disc_per_medium_headings_are_sections(self):
        rel = {'formats': [{'name': 'CD', 'qty': '1'}, {'name': 'DVD', 'qty': '1'}],
               'tracklist': [tr(f'CD-{i}', f'T{i}') for i in range(1, 11)]
               + [tr('', 'Bonus Track', 'heading'), tr('CD-11', '1% Of Monster'),
                  tr('DVD-1', 'Film')]}
        self.assertEqual([len(d['tracks']) for d in dm.parse_discs(rel)], [11, 1])


class NoCarrier(unittest.TestCase):
    def test_a_box_or_all_media_is_no_disc(self):
        rel = {'formats': [{'name': 'All Media', 'qty': '1'}, {'name': 'Vinyl', 'qty': '2'},
                           {'name': 'CD', 'qty': '1'}]}
        self.assertEqual(dm.release_disc_count(rel), 3)
        box = {'formats': [{'name': 'Box Set', 'qty': '1'}, {'name': 'CD', 'qty': '4'}]}
        self.assertEqual(dm.release_disc_count(box), 4)


class OnceTitle(unittest.TestCase):
    def test_a_title_written_twice_is_written_once(self):
        self.assertEqual(dm.extract_track_fields({'title': 'In The Beginning Was | In The Beginning Was'},
                                                 1, 1)['title'], 'In The Beginning Was')
        self.assertEqual(dm.once_title('A | B'), 'A | B')


class BAR10_NoValidBarcode(unittest.TestCase):
    def rel(self, *values):
        return {'identifiers': [{'type': 'Barcode', 'value': v, 'description': d} for v, d in values]}

    def test_a_number_printed_under_the_bars_alone_is_written_as_it_is(self):
        # (TagMender's BAR-11: Rick Wakeman - Zodiaque lists its catalogue number as a "Text" barcode)
        self.assertEqual(dm.release_barcode(self.rel(('88561-1024-2', 'Text'))), '88561-1024-2')

    def test_barcode_length_digits_are_written_as_digits(self):
        self.assertEqual(dm.release_barcode(self.rel(('0 7599-25204-2 4', 'Text'))), '075992520424')


if __name__ == '__main__':
    unittest.main()
