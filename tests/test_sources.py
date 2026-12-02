"""The tag source decides which database identifies the pressing first: "Discogs preferred" -
Discogs, from your copy, MusicBrainz breaking ties and filling only what Discogs did not write;
"MusicBrainz preferred" (and the others) - the release Picard matched, Discogs filling.

Run: python3 tests/test_sources.py"""
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import discogs_decide as dd  # noqa: E402
import discogs_evidence as de  # noqa: E402
import discogs_mapping as dm  # noqa: E402
from test_decide import FakeHttp, release  # noqa: E402
from test_evidence import LENGTHS, _album  # noqa: E402

OFF = list(LENGTHS[:2]) + [LENGTHS[2] + 450]      # the last track 6 s longer than yours


class Order(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.album = de.read_copy(de.album_location(_album(Path(self.tmp.name), 'Nightfall (1987)', log=False)))

    def tearDown(self):
        self.tmp.cleanup()

    def _decide(self, http, first, **kw):
        return dd.decide(self.album, http, dm, first=first, **kw)

    def test_musicbrainz_first_keeps_its_link(self):
        http = FakeHttp([release(1, 'ACT 1'), release(2, 'ACT 2', year=2005, country='Poland', lengths=OFF)])
        r = self._decide(http, 'mb', linked=['2'], mb_facts={'catalognumber': 'ACT 2'})
        self.assertEqual((r['status'], str(r['best']['cand']['id']), r['same_as_mb']), ('linked', '2', True))

    def test_discogs_first_ranks_by_your_copy(self):
        # Discogs ranks 1 clearly first (every track fits); MusicBrainz's link (2) does not decide
        http = FakeHttp([release(1, 'ACT 1'), release(2, 'ACT 2', year=2005, country='Poland', lengths=OFF)])
        r = self._decide(http, 'discogs', linked=['2'], mb_facts={'catalognumber': 'ACT 2'})
        self.assertEqual((r['status'], str(r['best']['cand']['id'])), ('discogs', '1'), r['why'])
        self.assertIs(r['same_as_mb'], False)      # (MusicBrainz is another pressing: album-wide only)

    def test_discogs_first_tie_broken_by_musicbrainz(self):
        http = FakeHttp([release(1, 'ACT 1'), release(2, 'ACT 1', country='Germany')])
        r = self._decide(http, 'discogs', linked=['2'])
        self.assertEqual((r['status'], str(r['best']['cand']['id'])), ('linked', '2'), r['why'])
        r = self._decide(http, 'discogs', mb_facts={'catalognumber': 'ACT 1'})
        self.assertEqual(r['status'], 'review', r['why'])   # (both carry it: no tie broken)

    def test_a_download_is_no_cassette(self):
        # The Holy Flesh - Emissary and Vessel: Discogs lists the cassette and an LP; the files are
        # a download
        http = FakeHttp([release(1, 'CAL 161', fmt='Cassette'), release(2, 'MAVET 14', fmt='Vinyl')])
        for first in ('mb', 'discogs'):
            r = self._decide(http, first, kind=('digital', "a shop's tags"),
                             mb_facts={'catalognumber': 'CAL 161', 'date': '1987'})
            self.assertEqual(r['status'], 'nomatch', (first, r['why']))
            self.assertTrue(r.get('ruled_out'))

    def test_a_vinyl_rip_is_no_cd(self):
        # Tool - Lateralus: MusicBrainz links the CD; the folder is a vinyl rip
        http = FakeHttp([release(1, 'CD 1'), release(2, 'LP 1', fmt='Vinyl')])
        for first in ('mb', 'discogs'):
            r = self._decide(http, first, linked=['1'], kind=('vinyl', 'your rip notes'))
            if r['status'] in ('linked', 'musicbrainz', 'discogs', 'auto', 'likely'):
                self.assertEqual(str(r['best']['cand']['id']), '2', (first, r['why']))


class AlbumPick(unittest.TestCase):
    """Nothing waits for you: an unproven album is filled from the release of the album that
    fits your files best (every tag that is not the pressing's)."""

    def _x(self, rid, conf, ok=True, against=()):
        return {'cand': {'id': rid}, 'confidence': conf, 'tracks_ok': ok, 'clues_against': list(against)}

    def test_clean_first_then_confidence(self):
        v = {'scored': [self._x(1, 95, against=['another country']), self._x(2, 80), self._x(3, 85),
                        self._x(4, 99, ok=False), self._x(5, 40)]}
        self.assertEqual(dd.album_pick(v)['cand']['id'], 3)

    def test_ruled_out_all_still_the_album(self):
        v = {'scored': [self._x(1, 70, against=['a cassette']), self._x(2, 90, against=['an LP'])]}
        self.assertEqual(dd.album_pick(v)['cand']['id'], 2)

    def test_nothing_fits(self):
        self.assertIsNone(dd.album_pick({'scored': [self._x(1, 99, ok=False), self._x(2, 30)]}))


class SamePressing(unittest.TestCase):
    def _s(self, rid, barcodes=(), catnos=()):
        return {'cand': {'id': rid, 'barcodes': list(barcodes), 'catnos': list(catnos)}}

    def test_rules(self):
        self.assertTrue(dd.same_pressing(self._s(1), ['1'], {}))
        self.assertTrue(dd.same_pressing(self._s(1, barcodes=['614223116020']), [], {'barcode': '614223116020'}))
        self.assertTrue(dd.same_pressing(self._s(1, catnos=['CAL-161']), [], {'catalognumber': 'CAL 161'}))
        self.assertIs(dd.same_pressing(self._s(1, catnos=['MAVET14']), [], {'catalognumber': 'CAL 161'}), False)
        self.assertIs(dd.same_pressing(self._s(1), ['2'], {}), False)
        self.assertIsNone(dd.same_pressing(self._s(1), [], {}))


class AlbumWide(unittest.TestCase):
    def test_no_pressing_details(self):
        fields = {'genre': ['Rock'], 'discogs_style': ['Prog Rock'], 'discogs_master_id': '1517',
                  'originalyear': '2001', 'performer:bass': 'Justin Chancellor', 'media': 'CD',
                  'catalognumber': '61422-31160-2', 'label': 'Volcano', 'barcode': '614223116020',
                  'releasecountry': 'US', 'date': '2003', 'discogs_release_id': '7304432',
                  'discogs_company_pressed_by': 'Sonopress USA', 'discogs_notes': 'Jewel case'}
        self.assertEqual(sorted(dm.album_wide_only(fields)),
                         ['discogs_master_id', 'discogs_style', 'genre', 'originalyear', 'performer:bass'])


    def test_credits_and_the_albums_companies_are_the_albums(self):
        fields = {'discogs_credit_artwork': ['Jane Doe'], 'discogs_credit_lacquer_cut_by': ['RRS'],
                  'discogs_company_copyright': ['Every Shade Of Music, LLC'],
                  'discogs_company_phonographic_copyright': ['Every Shade Of Music, LLC'],
                  'discogs_company_recorded_at': ['Sound City'],
                  'discogs_company_distributed_by': ['UMG Commercial Services'],
                  'discogs_company_licensed_to': ['Verve Label Group'],
                  'discogs_company_mastered_at': ['Sterling Sound'],
                  'discogs_identifier_matrix_runout': ['602475465928-A RE2'],
                  'discogs_community_have': '78', 'discogs_uri': 'https://www.discogs.com/release/1'}
        self.assertEqual(sorted(dm.album_wide_only(fields)),
                         ['discogs_company_copyright', 'discogs_company_phonographic_copyright',
                          'discogs_company_recorded_at', 'discogs_credit_artwork'])

    def test_pooled_from_every_release_of_the_album(self):
        # The Head And The Heart - Aperture: the picked Canadian LP lists one genre, no style,
        # no copyright; the other releases of its master do
        ca = {'genre': ['Folk, World, & Country'], 'discogs_master_id': '3840351',
              'albumartistsort': 'Head And The Heart, The', 'originaldate': '2025-05-09'}
        us = {'originaldate': '2025-05-02', 'genre': ['Folk, World, & Country'], 'discogs_style': ['Folk'],
              'discogs_company_copyright': ['Every Shade Of Music, LLC'], 'discogs_master_id': '3840351'}
        signed = {'genre': ['Rock', 'Pop', 'Folk, World, & Country'], 'discogs_master_id': '3840351'}
        out = dm.pool_album_wide([ca, us, signed])
        self.assertEqual(out['genre'], ['Folk, World, & Country', 'Rock', 'Pop'])
        self.assertEqual(out['discogs_style'], ['Folk'])
        self.assertEqual(out['discogs_company_copyright'], ['Every Shade Of Music, LLC'])
        self.assertEqual(out['discogs_master_id'], '3840351')
        self.assertEqual(out['albumartistsort'], 'Head And The Heart, The')
        self.assertEqual(out['originaldate'], '2025-05-02')     # (the album's first release)

    def test_genres_and_styles_the_masters_when_it_lists_them(self):
        # Lord Huron - The Cosmic Selector Vol. 1: the cassette's stray genres stay out
        cd = {'genre': ['Rock'], 'discogs_style': ['Indie Rock'], 'producer': ['Ben Schneider']}
        tape = {'genre': ['Jazz', 'Rock', 'Funk / Soul'], 'mixer': ['Lars Stalfors']}
        out = dm.pool_album_wide([cd, tape], {'genres': ['Rock'], 'styles': ['Indie Rock']})
        self.assertEqual((out['genre'], out['discogs_style']), (['Rock'], ['Indie Rock']))
        self.assertEqual((out['producer'], out['mixer']), (['Ben Schneider'], ['Lars Stalfors']))
        # a master with no style: the releases' (The Head And The Heart - Aperture: "Folk")
        out = dm.pool_album_wide([cd, {'discogs_style': ['Folk']}], {'genres': ['Folk, World, & Country']})
        self.assertEqual((out['genre'], out['discogs_style']), (['Folk, World, & Country'], ['Indie Rock', 'Folk']))

    def test_only_the_releases_of_the_picks_master(self):
        rel = {1: {'id': 1, 'master_id': 9, 'genres': ['Folk, World, & Country']},
               2: {'id': 2, 'master_id': 9, 'styles': ['Folk']},
               3: {'id': 3, 'master_id': 7, 'styles': ['Black Metal']}}

        class Http:
            releases = {str(k): v for k, v in rel.items()}

            def get_json(self, url, host):
                return {'id': 9, 'genres': ['Folk, World, & Country']}
        scored = [{'cand': {'id': i}, 'tracks_ok': True, 'confidence': c, 'artist_sim': 1.0, 'title_sim': 1.0}
                  for i, c in ((1, 100), (2, 74), (3, 90))]
        got = dd.album_releases({'scored': scored}, Http(), dm)
        self.assertEqual([sorted(f) for f in got], [['discogs_master_id', 'genre'], ['discogs_master_id', 'discogs_style']])



class CreditRoles(unittest.TestCase):
    def test_jobs_are_no_performers(self):
        credits = [{'name': n, 'role': r} for n, r in (
            ('Q Prime', 'Management'), ('Ann Exec', 'Executive-Producer'), ('Ben Schneider', 'Written-By'),
            ('Sam PM', 'Product Manager'), ('Cat Cover', 'Cover'), ('Ted Text', 'Adapted By (Text)'),
            ('Mark Barry', 'Drums'), ('Ben Schneider', 'Lead Vocals'), ('Pat Prog', 'Programmed By'),
            ('Kim Strings', 'Strings [Section]'))]
        got = dm.extract_credits(credits)
        self.assertEqual(sorted(k for k in got if k.startswith('performer:')),
                         ['performer:drums', 'performer:lead vocals', 'performer:programmed by', 'performer:strings'])
        self.assertEqual(got['producer'], ['Ann Exec'])
        self.assertEqual(got['writer'], ['Ben Schneider'])
        self.assertIn('discogs_credit_management', got)
        self.assertIn('discogs_credit_product_manager', got)
        self.assertIn('discogs_credit_cover', got)


if __name__ == '__main__':
    unittest.main()
