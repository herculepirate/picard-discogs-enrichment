"""LBL-3 in the plugin: an unproven album's label is written when every release of the album (each
version of its Discogs master) is on it - TagMender's match_core.one_album_label, so both apps
write the same label (Michael Angelo Batio - 2X Again: M.A.C.E. Music)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import discogs_decide as dd  # noqa: E402


class Http:
    def __init__(self, labels, pages=1, fail=False):
        self.doc = {'pagination': {'pages': pages}, 'versions': [{'id': i, 'label': x} for i, x in enumerate(labels)]}
        self.fail, self.urls = fail, []

    def get_json(self, url, host):
        self.urls.append(url)
        if self.fail:
            raise OSError('offline')
        return self.doc


class AlbumLabel(unittest.TestCase):
    def test_every_version_on_one_label(self):
        http = Http(['M.A.C.E. Music', 'M.A.C.E. Music (2)'])
        self.assertEqual(dd.album_label(http, 1558206), 'M.A.C.E. Music')
        self.assertEqual(http.urls, ['https://api.discogs.com/masters/1558206/versions?per_page=100'])

    def test_none(self):
        self.assertEqual(dd.album_label(Http(['M.A.C.E. Music', 'Topline Music']), 2305948), '')
        self.assertEqual(dd.album_label(Http(['Not On Label', 'Not On Label']), 1), '')
        self.assertEqual(dd.album_label(Http(['A', 'A'], pages=2), 1), '')
        self.assertEqual(dd.album_label(Http(['A'], fail=True), 1), '')
        self.assertEqual(dd.album_label(Http(['A']), None), '')


if __name__ == '__main__':
    unittest.main(verbosity=2)
