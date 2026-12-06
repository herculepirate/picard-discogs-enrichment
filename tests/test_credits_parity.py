"""CRD-5: every credit of a release and its recordings, the same as TagMender writes them.

One MusicBrainz release and one Discogs release (tests/data/credits_parity/, the same three
files as TagMender's tests/data/credits_parity/) give expected.json through the plugin's
mapping here and through TagMender's in its tests/test_crd5_credits_parity.py. With Picard's
own Python (flatpak run --command=python3 org.musicbrainz.Picard -m unittest
tests.test_credits_parity) Picard's own mapping of the release plus what the plugin adds
gives the same credits too.

Run: python3 -m unittest tests.test_credits_parity"""
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

import discogs_mapping as dm  # noqa: E402
import discogs_mb_credits as mbc  # noqa: E402
import tm_credits_map as cm  # noqa: E402

DATA = HERE / "data" / "credits_parity"
TAGMENDER = Path.home() / "Documents/Github/tagmender"

try:
    from picard.mbjson import _relations_to_metadata, add_isrcs_to_metadata
    from picard.metadata import Metadata
except Exception:
    _relations_to_metadata = None


def load(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def discogs_tags(release, mapping):
    """As TagMender's test: each track's credit, company and identifier tags."""
    def keep(k):
        return mapping.credits_map.is_credit_tag(k) or k.startswith(("discogs_company_", "discogs_identifier_")) \
            or k == "barcode"
    album = {k: (list(v) if isinstance(v, list) else [v]) for k, v in mapping.extract_discogs_fields(release).items()
             if keep(k)}
    scope = mapping.track_credit_scope(release)
    out = []
    for entry in release.get("tracklist") or []:
        t = {k: list(v) for k, v in album.items()}
        t.update(mapping.track_credits(entry, scope, release))
        out.append(t)
    return out


class Parity(unittest.TestCase):
    def test_musicbrainz_release_gives_tagmenders_tags(self):
        self.assertEqual(cm.mb_track_credits(load("mb_release.json")), load("expected.json")["musicbrainz"])

    def test_discogs_release_gives_tagmenders_tags(self):
        self.assertEqual(discogs_tags(load("discogs_release.json"), dm), load("expected.json")["discogs"])

    def test_extras_are_what_picard_leaves_out(self):
        rel = load("mb_release.json")
        album = mbc.release_extras(rel)
        self.assertEqual(album["engineer"], ["Max Master"])                 # (mastering)
        self.assertEqual(album["credit:liner notes"], ["Lin Notes"])
        self.assertEqual(album["credit:phonographic copyright"], ["Parity Music Ltd."])
        self.assertNotIn("producer", album)                                 # (Picard's own)
        one = mbc.track_extras(rel["media"][0]["tracks"][0])
        self.assertEqual(one["iswc"], ["T-123.456.789-0"])
        self.assertEqual(one["publisher"], ["Song Publishing Co."])
        self.assertEqual(one["credit:recording date"], ["1998-11-02/1998-11-20"])
        self.assertEqual(one["movement"], ["Song One"])
        for k in ("composer", "performer:bass guitar", "mixer", "work", "isrc"):
            self.assertNotIn(k, one)                                        # (Picard's own)

    def test_relationship_warning(self):
        self.assertEqual(mbc.relationship_warning(True, True), "")
        self.assertIn("track relationships", mbc.relationship_warning(True, False))
        self.assertIn("release relationships", mbc.relationship_warning(False, True))

    @unittest.skipUnless((TAGMENDER / "tests" / "data" / "credits_parity").exists(), "TagMender checkout not found")
    def test_fixtures_are_tagmenders(self):
        for name in ("mb_release.json", "discogs_release.json", "expected.json"):
            self.assertEqual((DATA / name).read_bytes(),
                             (TAGMENDER / "tests" / "data" / "credits_parity" / name).read_bytes(), name)


class _Config:
    setting = {"standardize_artist_names": "none", "translate_artist_names": False, "standardize_instruments": True,
               "standardize_vocals": True, "translation_locales": ["en"], "translate_from_sortname": False,
               "translate_artist_names_script_exception": False, "script_exceptions": []}


@unittest.skipIf(_relations_to_metadata is None, "Picard not installed (run with Picard's flatpak python3)")
class WithPicard(unittest.TestCase):
    def test_picards_own_tags_and_the_plugins_are_tagmenders(self):
        from unittest import mock
        with mock.patch("picard.mbjson.get_config", return_value=_Config()):
            self._check()

    def _check(self):
        rel, want = load("mb_release.json"), load("expected.json")["musicbrainz"]
        cfg = _Config()
        album = Metadata()
        _relations_to_metadata((rel.get("release-group") or {}).get("relations") or [], album, config=cfg,
                               entity="releasegroup")
        _relations_to_metadata(rel.get("relations") or [], album, config=cfg, entity="release")
        mbc.add_to(album, mbc.release_extras(rel, mbc.picard_name_of(cfg)))
        tracks = [t for m in rel["media"] for t in m["tracks"]]
        for node, expected in zip(tracks, want):
            m = Metadata()
            m.copy(album)
            rec = node["recording"]
            _relations_to_metadata(rec.get("relations") or [], m, config=cfg, entity="recording")
            add_isrcs_to_metadata(rec.get("isrcs") or [], m)
            mbc.add_to(m, mbc.track_extras(node, mbc.picard_name_of(cfg)))
            got = {k: sorted(m.getall(k)) for k in m.keys() if cm.is_credit_tag(k)}
            self.assertEqual(got, {k: sorted(v) for k, v in expected.items()})


if __name__ == "__main__":
    unittest.main()
