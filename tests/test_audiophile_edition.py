"""ED-10 in the plugin: an audiophile organization's proven pressing is named after it in the
Album tag's edition and ALBUMVERSION ("1994 MFSL"), and %_audiophile% is set for the file naming
script; the option "Name audiophile pressings" (ed_audiophile) turns it off."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import discogs_copy as dc  # noqa: E402


class M(dict):
    def getall(self, k):
        v = self.get(k)
        return v if isinstance(v, list) else ([v] if v else [])

    def delete(self, k):
        self.pop(k, None)


def skylarking(**extra):
    return M({'media': ['CD'], 'date': ['1994-11-15'], 'originaldate': ['1986-10-27'],
              'label': ['Mobile Fidelity Sound Lab', 'Geffen Records'], 'catalognumber': ['UDCD 615'],
              'album': ['Skylarking'], **extra})


class AudiophileEdition(unittest.TestCase):
    def test_named_after_the_organization(self):
        m = skylarking()
        self.assertEqual(dc.edition_of(m, 'edition_year'), '1994 MFSL')
        self.assertEqual(dc.edition_of(m, 'edition'), 'MFSL')
        self.assertEqual(dc.audiophile_of(m), 'MFSL')

    def test_off_and_unproven(self):
        self.assertEqual(dc.edition_of(skylarking(), 'edition_year', audiophile=False), '1994 Remaster')
        self.assertEqual(dc.audiophile_of(skylarking(), audiophile=False), '')
        self.assertEqual(dc.audiophile_of(skylarking(discogs_pressing=['unproven'])), '')

    def test_option_default_on(self):
        self.assertTrue(dc.prefs({})['audiophile'])
        self.assertFalse(dc.prefs({'ed_audiophile': False})['audiophile'])

    def test_apply_writes_the_album_and_the_naming_variable(self):
        m = skylarking()
        p = dict(dc.prefs({'ed_album': 'edition_year'}))
        changed, ed = dc.apply_to(m, '', p, {'kind': 'cd'})
        self.assertEqual(ed, '1994 MFSL')
        self.assertEqual(m['album'], 'Skylarking [1994 MFSL]')
        self.assertEqual(m['albumversion'], '1994 MFSL')
        self.assertEqual(m['~audiophile'], 'MFSL')
        self.assertNotIn('~audiophile', changed)            # (a hidden variable: no tag changed)

    def test_naming_variable_set_with_the_album_edition_off(self):
        m = skylarking()
        dc.apply_to(m, '', dict(dc.prefs({})), {'kind': 'cd'})
        self.assertEqual(m.getall('album'), ['Skylarking'])
        self.assertEqual(m['~audiophile'], 'MFSL')


if __name__ == '__main__':
    unittest.main(verbosity=2)
