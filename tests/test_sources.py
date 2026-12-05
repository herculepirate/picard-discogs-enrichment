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
                         ['discogs_company_copyright', 'discogs_company_mastered_at',
                          'discogs_company_phonographic_copyright', 'discogs_company_recorded_at',
                          'discogs_credit_artwork', 'discogs_credit_lacquer_cut_by'])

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



class OriginalRelease(unittest.TestCase):
    """An unproven album is tagged from the album's original release in what your copy was made
    from (a vinyl rip: the original record pressing), every tag but that pressing's."""

    def _http(self, versions, releases):
        class Http:
            def __init__(self):
                self.releases = {str(r['id']): r for r in releases}

            def get_json(self, url, host):
                return {'versions': versions}
        return Http()

    @staticmethod
    def _rel(i, released, n=3):
        return {'id': i, 'master_id': 9, 'released': released,
                'tracklist': [{'type_': 'track', 'title': str(t)} for t in range(n)]}

    def test_a_vinyl_rip_the_first_record_pressing(self):
        versions = [{'id': 5, 'major_formats': ['Vinyl'], 'released': '1980'},
                    {'id': 2, 'major_formats': ['CD'], 'released': '1977'},
                    {'id': 3, 'major_formats': ['Vinyl'], 'released': '1977'},
                    {'id': 4, 'major_formats': ['Vinyl'], 'released': '1977'}]
        http = self._http(versions, [self._rel(5, '1980-01-01'), self._rel(2, '1977-01-01'),
                                     self._rel(3, '1977-06-00'), self._rel(4, '1977-02-04')])
        got = dd.original_release({'copy_titles': ['a', 'b', 'c']}, http, {'id': 9, 'main_release': 2}, 'vinyl')
        self.assertEqual(got['id'], 4)                  # (the earliest record; the CD is not one)

    def test_an_undated_release_is_no_original(self):
        # PFM - Photos Of Ghosts: an undated reissue (Discogs' year 0) is not the 1973 LP
        versions = [{'id': 2200099, 'major_formats': ['Vinyl'], 'released': '0'},
                    {'id': 1268068, 'major_formats': ['Vinyl'], 'released': '1973'}]
        undated = dict(self._rel(2200099, None), year=0)
        http = self._http(versions, [undated, self._rel(1268068, '1973')])
        got = dd.original_release({'copy_titles': ['a', 'b', 'c']}, http, {'id': 9, 'main_release': 1268068}, 'vinyl')
        self.assertEqual(got['id'], 1268068)

    def test_the_main_release_first_in_its_year(self):
        # Ron Thal - The Adventures of BumbleFoot: the US CD (main, "1995") before a Japanese CD
        # dated 1995-07-21 - a year alone says nothing of which came first
        versions = [{'id': 6466535, 'major_formats': ['CD'], 'released': '1995'},
                    {'id': 13507306, 'major_formats': ['CD'], 'released': '1995'},
                    {'id': 1, 'major_formats': ['CD'], 'released': '1994'}]
        http = self._http(versions, [self._rel(6466535, '1995'), self._rel(13507306, '1995-07-21'),
                                     self._rel(1, '1994-12-01')])
        got = dd.original_release({'copy_titles': ['a', 'b', 'c']}, http, {'id': 9, 'main_release': 6466535}, 'cd')
        self.assertEqual(got['id'], 1)                  # (an earlier year still first)
        http.releases.pop('1')
        got = dd.original_release({'copy_titles': ['a', 'b', 'c']}, http, {'id': 9, 'main_release': 6466535}, 'cd')
        self.assertEqual(got['id'], 6466535)

    def test_the_original_whose_tracks_are_your_files(self):
        versions = [{'id': 3, 'major_formats': ['Vinyl'], 'released': '1977'},
                    {'id': 4, 'major_formats': ['Vinyl'], 'released': '1978'}]
        http = self._http(versions, [self._rel(3, '1977', n=8), self._rel(4, '1978')])
        got = dd.original_release({'copy_titles': ['a', 'b', 'c']}, http, {'id': 9}, 'vinyl')
        self.assertEqual(got['id'], 4)

    def test_a_download_none_listed_the_original_cd(self):
        # Lord Huron - The Cosmic Selector Vol. 1: no file release; the CDs, not the main LP
        versions = [{'id': 34573393, 'major_formats': ['Vinyl'], 'released': '2025'},
                    {'id': 34581832, 'major_formats': ['CD'], 'released': '2025'}]
        http = self._http(versions, [self._rel(34573393, '2025-07-18'), self._rel(34581832, '2025-07-18')])
        got = dd.original_release({'copy_titles': ['a', 'b', 'c']}, http,
                                  {'id': 9, 'main_release': 34573393}, 'digital')
        self.assertEqual(got['id'], 34581832)

    def test_no_release_in_your_format_the_albums_original(self):
        # (what your copy was made from unknown, or a cassette rip of an album on record and CD only)
        versions = [{'id': 33924789, 'major_formats': ['Vinyl'], 'released': '2025'},
                    {'id': 33848571, 'major_formats': ['CD'], 'released': '2025'}]
        http = self._http(versions, [self._rel(33924789, '2025-05-02'), self._rel(33848571, '2025-05-02')])
        for kind in ('', 'cassette'):
            got = dd.original_release({'copy_titles': ['a', 'b', 'c']}, http,
                                      {'id': 9, 'main_release': 33848571}, kind)
            self.assertEqual(got['id'], 33848571)


class TiedBase(unittest.TestCase):
    def test_your_copy_narrows_it_the_earliest_of_those(self):
        # Metallica - Ride the Lightning [1989 Vinyl Rip 838 140-1]: the 1989 Vertigo pressings
        # carry it; the base is the earliest of them, not the 1984 Megaforce LP
        def rel(i, released):
            return {'id': i, 'master_id': 9, 'released': released,
                    'tracklist': [{'type_': 'track', 'title': str(t)} for t in range(3)]}
        rels = {1: rel(1, '1984-07-27'), 2: rel(2, '1989-05-00'), 3: rel(3, '1989-02-00')}

        class Http:
            releases = {str(k): v for k, v in rels.items()}

            def get_json(self, url, host):
                return {'id': 9, 'main_release': 1,
                        'versions': [{'id': 1, 'major_formats': ['Vinyl'], 'released': '1984'}]}
        scored = [{'cand': {'id': i}, 'tracks_ok': True, 'confidence': 90, 'artist_sim': 1.0, 'title_sim': 1.0}
                  for i in (2, 3)]
        v = {'scored': scored, 'shared_ids': ['2', '3'], 'copy_titles': ['a', 'b', 'c']}
        dd.album_releases(v, Http(), dm, 'vinyl')
        self.assertEqual(v['album_base'], '3')
        v = {'scored': scored, 'copy_titles': ['a', 'b', 'c']}          # (nothing narrows it)
        dd.album_releases(v, Http(), dm, 'vinyl')
        self.assertEqual(v['album_base'], '1')


class PoolAllVersions(unittest.TestCase):
    def test_versions_the_search_did_not_score_are_pooled(self):
        # ORG-3: Low Roar - House In The Woods - the master's 5 versions, 3 scored; the others'
        # album-wide tags are collected too (tracks as your files, any format)
        def rel(i, released, credits=(), n=3):
            return {'id': i, 'master_id': 9, 'released': released,
                    'extraartists': [{'name': nm, 'role': r} for nm, r in credits],
                    'tracklist': [{'type_': 'track', 'title': str(t)} for t in range(n)]}
        rels = {1: rel(1, '2025'), 2: rel(2, '2025'), 3: rel(3, '2026', [('Liner Writer', 'Liner Notes')]),
                4: rel(4, '2026', [('Other Album', 'Producer')], n=9)}

        class Http:
            releases = {str(k): v for k, v in rels.items()}

            def get_json(self, url, host):
                if 'versions' in url:
                    return {'versions': [{'id': i, 'major_formats': ['CD'], 'released': '2025'} for i in rels]}
                return {'id': 9, 'main_release': 1}
        scored = [{'cand': {'id': i}, 'tracks_ok': True, 'confidence': 90, 'artist_sim': 1.0, 'title_sim': 1.0}
                  for i in (1, 2)]
        out = dm.pool_album_wide(dd.album_releases({'scored': scored, 'copy_titles': ['a', 'b', 'c']}, Http(), dm))
        self.assertEqual(out['discogs_credit_liner_notes'], ['Liner Writer'])
        self.assertNotIn('producer', out)               # (9 tracks: not your files)

    def test_a_version_with_fewer_or_more_tracks_of_the_album_is_pooled(self):
        # ORG-4: Lord Huron - Long Lost - its LPs (13 of the download's 16 tracks) hold the credits
        def rel(i, titles, credits=()):
            return {'id': i, 'master_id': 9, 'released': '2021',
                    'extraartists': [{'name': nm, 'role': r} for nm, r in credits],
                    'tracklist': [{'type_': 'track', 'title': t} for t in titles]}
        yours = [f'Song {i}' for i in range(16)]
        rels = {1: rel(1, yours), 2: rel(2, yours[:13], [('Ben Schneider', 'Producer')]),
                3: rel(3, yours[:2], [('Single Mixer', 'Mixed By')])}

        class Http:
            releases = {str(k): v for k, v in rels.items()}

            def get_json(self, url, host):
                if 'versions' in url:
                    return {'versions': [{'id': i, 'major_formats': ['Vinyl'], 'released': '2021'} for i in rels]}
                return {'id': 9, 'main_release': 1}
        scored = [{'cand': {'id': 1}, 'tracks_ok': True, 'confidence': 90, 'artist_sim': 1.0, 'title_sim': 1.0}]
        out = dm.pool_album_wide(dd.album_releases({'scored': scored, 'copy_titles': yours}, Http(), dm))
        self.assertEqual(out['producer'], ['Ben Schneider'])
        self.assertNotIn('mixer', out)                  # (a two-track single: not the album)

    def test_a_move_to_the_proven_musicbrainz_release_pools_the_album_too(self):
        # (Low Roar - 0: the disc ID moved it to its MusicBrainz release, Discogs unproven - the
        # album's pool was not read, its tags came from one AAC download's entry)
        src = (HERE.parent / '__init__.py').read_text(encoding='utf-8')
        self.assertIn("v.get('status') == 'move' and not (v.get('best') and proof_rank(v['best']) == 3)", src)


class EditionCredits(unittest.TestCase):
    def test_remastering_from_the_base_only(self):
        # (user, 2026-12-02): a reissue's remastering engineer is not the album's
        base = {'id': 1, 'master_id': 9, 'extraartists': [{'name': 'Bob Ludwig', 'role': 'Mastered By'},
                                                         {'name': 'Al Producer', 'role': 'Producer'}]}
        reissue = {'id': 2, 'master_id': 9,
                   'extraartists': [{'name': 'Remaster Guy', 'role': 'Remastered By [2015]'},
                                    {'name': 'Liner Writer', 'role': 'Liner Notes'},
                                    {'name': 'Cutter', 'role': 'Lacquer Cut By'}],
                   'companies': [{'name': 'Abbey Road', 'entity_type_name': 'Remastered At'},
                                 {'name': 'EMI', 'entity_type_name': 'Phonographic Copyright (p)'}]}

        class Http:
            releases = {'1': base, '2': reissue}

            def get_json(self, url, host):
                return {'id': 9, 'main_release': 1, 'versions': [{'id': 1, 'major_formats': ['CD'], 'released': '1977'}]}
        scored = [{'cand': {'id': i}, 'tracks_ok': True, 'confidence': 90, 'artist_sim': 1.0, 'title_sim': 1.0}
                  for i in (1, 2)]
        out = dm.pool_album_wide(dd.album_releases({'scored': scored}, Http(), dm, 'cd'))
        self.assertEqual(sorted(out['engineer']), ['Bob Ludwig'])
        self.assertEqual(out['producer'], ['Al Producer'])
        self.assertEqual(out['discogs_credit_liner_notes'], ['Liner Writer'])
        self.assertEqual(out['discogs_company_phonographic_copyright'], ['EMI'])
        self.assertNotIn('discogs_credit_lacquer_cut_by', out)
        self.assertNotIn('discogs_company_remastered_at', out)


class MusicBrainzOriginal(unittest.TestCase):
    """MusicBrainz preferred, pressing unproven: the release group's original in what your copy
    was made from, the Discogs release it links, the other releases' credits pooled."""

    @staticmethod
    def _http(releases, links=None, rels=None):
        class Http:
            def get_json(self, url, host):
                if 'inc=release-groups' in url:
                    return {'release-group': {'id': 'rg'}}
                if 'release-group=rg' in url:
                    return {'releases': releases}
                rid = url.split('/release/')[1].split('?')[0]
                if 'url-rels' in url:
                    return {'relations': [{'url': {'resource': f'https://www.discogs.com/release/{d}'}}
                                          for d in (links or {}).get(rid, ())]}
                return {'relations': (rels or {}).get(rid, [])}
        return Http()

    @staticmethod
    def _r(i, date, fmt, n=3, status='Official'):
        return {'id': i, 'date': date, 'status': status, 'media': [{'format': fmt, 'track-count': n}]}

    def test_a_vinyl_rip_the_first_record(self):
        rels = [self._r('cd77', '1977-01-01', 'CD'), self._r('lp80', '1980', '12" Vinyl'),
                self._r('lp77', '1977-02-04', '12" Vinyl'), self._r('lp77b', '1977-03', '12" Vinyl', n=5)]
        artist = [{'target-type': 'artist', 'type': 'producer', 'artist': {'name': 'P'}}]
        got = dd.musicbrainz_original(self._http(rels, {'lp77': ['123']}, {'cd77': artist}), 'cd77', 'vinyl', 3)
        self.assertEqual((got['id'], got['discogs']), ('lp77', '123'))
        self.assertEqual(got['pool'], [artist])         # (the other releases your files fit)

    def test_a_download_digital_media_else_the_cd(self):
        rels = [self._r('lp', '2025-05-02', '12" Vinyl'), self._r('cd', '2025-05-02', 'CD'),
                self._r('dl', '2025-05-09', 'Digital Media')]
        self.assertEqual(dd.musicbrainz_original(self._http(rels), 'lp', 'digital', 3)['id'], 'dl')
        self.assertEqual(dd.musicbrainz_original(self._http(rels[:2]), 'lp', 'digital', 3)['id'], 'cd')

    def test_unknown_format_the_groups_earliest_official(self):
        rels = [self._r('boot', '1975', 'CD', status='Bootleg'), self._r('cd', '1978', 'CD'),
                self._r('lp', '1977', '12" Vinyl')]
        self.assertEqual(dd.musicbrainz_original(self._http(rels), 'cd', '', 3)['id'], 'lp')


class PressingMarks(unittest.TestCase):
    """Both tools mark an unproven album both ways (user, 2026-12-02): DISCOGS_PRESSING=unproven and
    TagMender's TAGMENDER=Partial with its reason; once proven, Partial becomes Resolved."""

    def test_partial_then_resolved(self):
        import discogs_copy as dc
        t = {}
        dc.mark_pressing([(t, None)], True)
        self.assertEqual(t['TAGMENDER'], 'Partial')            # (as TagMender spells it: tagio)
        self.assertTrue(t['TAGMENDER_REASON'].startswith('ambiguous_release: '))
        dc.mark_pressing([(t, None)], False)
        self.assertEqual(t['TAGMENDER'], 'Resolved')
        self.assertNotIn('TAGMENDER_REASON', t)
        other = {'tagmender': 'Resolved'}
        dc.mark_pressing([(other, None)], False)                # (TagMender's own mark left alone)
        self.assertEqual(other, {'tagmender': 'Resolved'})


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
