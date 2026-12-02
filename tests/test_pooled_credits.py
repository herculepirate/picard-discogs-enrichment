"""CRD-2 (user, 2026-12-02: every credit the album's releases give is kept): a credit another
release of the album scopes to its tracks goes on your track of the same title, or album-wide
when none of its tracks is yours - one rule with TagMender (discogs_mapping.pooled_track_credits).
Daniel Rossen - Silent Hour Golden Mile: Jonathan Low, "Recorded By" tracks 3 and 5 of another CD
than the album's base, was no longer written anywhere.

Run: python3 tests/test_pooled_credits.py"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import discogs_decide as dd  # noqa: E402
import discogs_mapping as dm  # noqa: E402


def _release(rid, positions, titles, credits=(), wide=()):
    return {'id': rid, 'master_id': 9,
            'extraartists': [{'name': n, 'role': r, 'tracks': t} for n, r, t in credits]
            + [{'name': n, 'role': r, 'tracks': ''} for n, r in wide],
            'tracklist': [{'type_': 'track', 'position': p, 'title': t} for p, t in zip(positions, titles)]}


TITLES = ['Up On High', 'Silent Song', 'Return To Form', 'Saint Nothing', 'Golden Mile']
BASE = _release(1, ['1', '2', '3', '4', '5'], TITLES, [('Eric Slick', 'Drums', '5')],
                [('Daniel Rossen', 'Recorded By'), ('Greg Calbi', 'Mastered By')])
OTHER_CD = _release(2, ['1', '2', '3', '4', '5'], TITLES,
                    [('Jonathan Low', 'Recorded By', '3, 5'), ('Scott Hirsch', 'Lap Steel Guitar', '1,3')],
                    [('Daniel Rossen', 'Recorded By')])
VINYL = _release(3, ['A1', 'A2', 'B1', 'B2', 'B3', 'B4'], TITLES + ['Vinyl Bonus'],
                 [('Ian Davis', 'Arranged By', 'B1'), ('Bonus Guy', 'Guitar', 'B4'), ('Nobody', 'Drums', 'C9')])


class CRD2_PooledTrackCredits(unittest.TestCase):
    def test_CRD2_scoped_credits_of_another_release_on_your_tracks_by_title(self):
        per, wide = dm.pooled_track_credits(TITLES, [OTHER_CD, VINYL])
        self.assertEqual(per[2], {'engineer': ['Jonathan Low'], 'performer:lap steel guitar': ['Scott Hirsch'],
                                  'arranger': ['Ian Davis']})       # (the vinyl's B1 is "Return To Form")
        self.assertEqual(per[4], {'engineer': ['Jonathan Low']})
        self.assertEqual(per[1], {})
        # (none of its tracks yours: album-wide; naming no position of its own release: left off, CRD-1)
        self.assertEqual(wide, {'performer:guitar': ['Bonus Guy']})

    def test_CRD2_another_spelling_and_the_same_place(self):
        other = _release(4, ['1', '2', '3', '4', '5'], ['x', 'y', 'Return to Form (Remastered)', 'z', 'w'],
                         [('Al', 'Producer', '3')])
        per, _wide = dm.pooled_track_credits(TITLES, [other])
        self.assertEqual(per[2], {'producer': ['Al']})

    def test_CRD2_merge_keeps_the_albums_names_of_the_tag(self):
        got = dm.merge_track_credits({'performer:drums': ['Eric Slick']}, {'engineer': ['Jonathan Low']},
                                     {'engineer': ['Daniel Rossen', 'Greg Calbi']})
        self.assertEqual(got, {'performer:drums': ['Eric Slick'],
                               'engineer': ['Daniel Rossen', 'Greg Calbi', 'Jonathan Low']})

    def test_CRD2_album_releases_puts_them_on_the_base_tracks(self):
        class Http:
            releases = {'1': BASE, '2': OTHER_CD, '3': VINYL}

            def get_json(self, url, host):
                if 'versions' in url:
                    return {'versions': []}
                return {'id': 9, 'main_release': 1}
        scored = [{'cand': {'id': i}, 'tracks_ok': True, 'confidence': c, 'artist_sim': 1.0, 'title_sim': 1.0}
                  for i, c in ((1, 100), (2, 95), (3, 90))]
        try:
            pooled = dd.album_releases({'scored': scored}, Http(), dm, 'cd')
            out = dm.pool_album_wide(pooled)
            self.assertEqual(out['performer:guitar'], ['Bonus Guy'])          # (album-wide: no track yours)
            tracks = [t for d in dm.parse_discs(BASE) for t in d['tracks']]
            got = [dm.extract_track_fields(t, i + 1, 5) for i, t in enumerate(tracks)]
            self.assertEqual(got[2]['engineer'], ['Daniel Rossen', 'Greg Calbi', 'Jonathan Low'])
            self.assertEqual(got[4]['engineer'], ['Daniel Rossen', 'Greg Calbi', 'Jonathan Low'])
            self.assertEqual(got[4]['performer:drums'], ['Eric Slick'])       # (the base's own, CRD-1)
            self.assertEqual(got[0]['performer:lap steel guitar'], ['Scott Hirsch'])
            self.assertNotIn('engineer', got[1])
            self.assertIsNone(BASE['tracklist'][2].get('~discogs_credits'))  # (the release itself unchanged)
        finally:
            dm.remember_pooled_credits(1, [])
        self.assertIsNone(dm.pooled_credits_for(1))


if __name__ == '__main__':
    unittest.main()
