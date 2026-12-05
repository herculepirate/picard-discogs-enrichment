"""What your copy is, written where a player sees it - TagMender's rules, on Picard's tags:

  Edition in the Album tag   "Nightfall [2004 Remaster]", "Lateralus [2005 Vinyl Rip]",
                             "Brave [1999 SACD]", "[2015 Remaster HD]" (tm_editions: naming.edition,
                             ED-1..7). The original CD or download has none; a bootleg is no remaster.
                             A vinyl rip always names the rip (VIN-12, whatever the option):
                             "Jet Lag [1977 Vinyl Rip AlfredoCatalani 7E-1101 ripped 2012]"
  Version tags               ALBUMVERSION (the edition) and RELEASECOMMENT (MusicBrainz's
                             disambiguation), read by LMS and other media servers
  Grouping                   "Vinyl Rip", "Tape Rip" or "HD Audio" where the file has no Grouping
                             (tm_marks: MED-6, MED-8)
  Vinyl rip comment          "Vinyl rip: PBTHAL · 24-bit/96 kHz · ripped 2012 · <turntable>" beside
                             what the comment says (tm_vinylrip: VIN-4)
  Comments                   keep, or remove a ripper's or shop's comment (TagMender's
                             cleanup.comments)
  Compilations               COMPILATION on a single artist's best-of too; ITUNESCOMPILATION and COMP
                             in Vorbis/APE files; Grouping "Compilation" (tm_album_artist_deps:
                             compilations.py)
  Genres                     your own names ("funeral doom metal = Doom Metal") and at most N
                             (TagMender's enrich.map_genres)
  Lyrics file                a track's time-synced lyrics saved as "<track>.lrc" beside it, never
                             over one that is there (TagMender's enrich --lrc)

The pure part needs no Picard; refresh() and the hooks run inside it: the files are measured
(bit depth, rate) and the folder's rip notes read on the plugin's "copy" worker, and the tags
written to the album, its tracks and their files - again whenever Discogs writes its tags or a
file joins its track, so the edition follows the release finally chosen.
"""
from __future__ import annotations

import os
import re
import threading
import weakref

try:
    from . import tm_album_artist_deps as comp
    from . import tm_editions as ted
    from . import tm_marks as tmarks
    from . import tm_match_core as mc
    from . import tm_readers as tr
    from . import tm_vinylrip as tvr
    from .discogs_kind import NAMES, copy_kind
except ImportError:  # run outside Picard (tests)
    import tm_album_artist_deps as comp
    import tm_editions as ted
    import tm_marks as tmarks
    import tm_match_core as mc
    import tm_readers as tr
    import tm_vinylrip as tvr
    from discogs_kind import NAMES, copy_kind

EDITION_MODES = ('off', 'edition', 'edition_year')
COMMENT_MODES = ('keep', 'remove')
# how many files are measured for HD (ED-5: the first tracks say)
HD_FILES = 3


# ---- settings --------------------------------------------------------------------------------
# TagMender's mark of an album whose pressing is not proven (its TAGMENDER / TAGMENDER_REASON, the
# reason as TagMender's reasons.encode writes it): both tools mark such an album both ways
# (user, 2026-12-02), so either - and you - finds it again
TAGMENDER_PARTIAL_REASON = 'ambiguous_release: album known, pressing not established (Discogs Enrichment)'


MARK_KEYS = ('tagmender', 'tagmender_reason')


def _spellings(m, key) -> list[str]:
    """The names KEY has in M: TagMender's (TAGMENDER) and Picard's lower case - an MP3's TXXX
    keeps the case it was written in (both in one file after an earlier plugin), other formats
    load as lower case. Looked up, never scanned."""
    if m is None:
        return []
    try:
        return [n for n in (key.upper(), key) if n in m]
    except Exception:
        return []


def _unset(m, name) -> None:
    if hasattr(m, 'unset'):
        m.unset(name)
    else:
        m.pop(name, None)


def _delete(m, name) -> None:
    if hasattr(m, 'delete'):
        m.delete(name)
    else:
        m.pop(name, None)


_REASON_CODES = re.compile(r'\s*([a-z_]+(?:,[a-z_]+)*):')
# the doubts the plugin's proof of the pressing settles: TagMender's reason codes (reasons.CODES)
PRESSING_DOUBTS = frozenset({'ambiguous_release'})


def _pressing_doubt_only(m) -> bool:
    """M (metadata) carries a Partial mark whose every reason is a doubt about the pressing - the
    plugin's own, TagMender's unproven or guessed pressing - not another problem TagMender found
    (incomplete_album, conflicting_sources, disc_not_proven ...): those stay Partial."""
    if not any('Partial' in _get(m, n) for n in _spellings(m, 'tagmender')):
        return False
    reasons = [r for n in _spellings(m, 'tagmender_reason') for r in _get(m, n)]
    if not reasons:
        return False
    for reason in reasons:
        found = _REASON_CODES.match(reason)
        if not found or not set(found.group(1).split(',')) <= PRESSING_DOUBTS:
            return False
    return True


def mark_pressing(targets, unproven: bool, originals=None) -> None:
    """TAGMENDER=Partial with its reason on TARGETS ((metadata, index) pairs) while the pressing is
    unproven. Once proven, each target whose Partial mark doubts only the pressing - its own, in
    its metadata, or in ORIGINALS (id of a file's metadata -> its metadata as loaded, all a file
    has left when Picard clears existing tags) - becomes Resolved, its reason gone; any other mark
    is left as it is. Written as TagMender names it; settle_mark gives a file the one name its
    format keeps before saving."""
    for target, _index in targets:
        try:
            if unproven:
                marks = {'tagmender': 'Partial', 'tagmender_reason': TAGMENDER_PARTIAL_REASON}
            else:
                orig = (originals or {}).get(id(target))
                own = _spellings(target, 'tagmender')
                if not _pressing_doubt_only(target if own else orig):
                    continue
                marks = {'tagmender': 'Resolved', 'tagmender_reason': None}
            for key, value in marks.items():
                if value is None:
                    for name in _spellings(target, key) or [key.upper()]:
                        _delete(target, name)
                    continue
                for name in _spellings(target, key):
                    if name != key.upper():
                        _unset(target, name)
                target[key.upper()] = value
        except Exception:
            pass


def _is_id3(file) -> bool:
    return any(c.__name__ == 'ID3File' for c in type(file).__mro__)


def settle_mark(file) -> None:
    """Just before Picard saves FILE: TagMender's mark under the one name the file keeps it by.
    Picard merges a file's own tags with its track's, so one metadata can hold TAGMENDER (the
    plugin's, or an MP3's TXXX) beside tagmender (Picard's name for a FLAC/MP4/APE one, or an
    earlier plugin's MP3 frame); saved as they are, an MP3 gets two frames that disagree and a
    FLAC one key with two values. The plugin's TAGMENDER wins. An MP3 keeps it as TagMender
    writes it (TXXX:TAGMENDER, any other spelling's frame removed, as TagMender's tagio removes
    it); another format under the name the file has for it, and no queued deletion of another
    spelling (Picard deletes after writing, case-blind there) takes it away. Never raises."""
    try:
        m, orig = file.metadata, getattr(file, 'orig_metadata', None)
        id3 = _is_id3(file)
        for key in MARK_KEYS:
            names = [n for n in _spellings(m, key) if _get(m, n)]
            if not names:
                continue
            value = m.getall(names[0]) if hasattr(m, 'getall') else m[names[0]]
            on_disk = _spellings(orig, key)
            keep = key.upper() if id3 or not on_disk else on_disk[0]
            for name in (key, key.upper()):
                if name != keep:
                    _unset(m, name)
            deleted = getattr(m, 'deleted_tags', None)
            if deleted is not None:
                deleted.discard(key)
                deleted.discard(key.upper())
            m[keep] = value
            if id3:
                for name in on_disk:
                    if name != keep:
                        _delete(m, name)
    except Exception:
        pass


def prefs(settings) -> dict:
    g = settings.get if hasattr(settings, 'get') else (lambda k, d=None: settings[k] if k in settings else d)
    mode = str(g('ed_album', 'off') or 'off')
    return {
        'edition': mode if mode in EDITION_MODES else 'off',
        'version_tags': bool(g('ed_version_tags', True)),
        'audiophile': bool(g('ed_audiophile', True)),
        'grouping': bool(g('mark_grouping', True)),
        'vinyl_comment': bool(g('vinyl_comment', True)),
        'comments': str(g('comments', 'keep') or 'keep'),
        'comp_extra_flags': bool(g('comp_extra_flags', True)),
        'comp_grouping': bool(g('comp_grouping', True)),
        'comp_single_artist': bool(g('comp_single_artist', False)),
        'genre_max': int(g('genre_max', 5) or 0),
        'genre_map': parse_map(g('genre_map', '') or ''),
        'lrc': bool(g('lyrics_lrc', False)),
    }


def parse_map(text: str) -> dict:
    """"from = to" lines (also "from -> to") as {folded from: to}."""
    out = {}
    for line in str(text or '').splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        for sep in ('->', '=>', '='):
            if sep in line:
                k, v = (x.strip() for x in line.split(sep, 1))
                if k and v:
                    out[mc.fold(k)] = v
                break
    return out


# ---- the pure rules --------------------------------------------------------------------------
def _get(m, key) -> list[str]:
    try:
        values = m.getall(key)
    except AttributeError:
        values = m.get(key) or []
        values = values if isinstance(values, list) else [values]
    return [str(v) for v in values if str(v).strip()]


def edition_tags(m, hd: bool = False, audiophile: bool = True) -> dict:
    """The tags naming.edition reads, from one metadata object (and the copy's HD, ED-5). ED-10: the
    label, catalogue number and Discogs series name an audiophile organization's pressing - never
    with the option off, nor for a pressing not proven yours (discogs_pressing=unproven)."""
    t = {}
    for key in ('media', 'date', 'originaldate', 'originalyear', 'releasestatus', 'album', 'label',
                'catalognumber', 'discogs_series'):
        v = _get(m, key)
        if v:
            t[key] = v
    # Discogs' format descriptions ("Deluxe Edition", "Reissue", "Unofficial Release") read with
    # the medium, as TagMender reads Discogs' "CD, Album, Deluxe Edition" (not written so)
    descriptions = _get(m, 'discogs_format_descriptions')
    if descriptions and t.get('media'):
        t['media'] = [', '.join([t['media'][0], *descriptions])] + t['media'][1:]
    comment = _get(m, '~releasecomment') or _get(m, 'releasecomment')
    if comment:
        t['releasecomment'] = comment
    if hd:
        t['~edition_hd'] = ['1']
    if not audiophile or _get(m, 'discogs_pressing')[:1] == ['unproven']:
        t['~audiophile_off'] = ['1']
    return t


def edition_of(m, mode: str, hd: bool = False, audiophile: bool = True) -> str:
    """TagMender's edition for this release ("2004 Remaster", "1994 MFSL", "Vinyl Rip", "HD"), ""
    for none."""
    return ted.edition(edition_tags(m, hd, audiophile), mode) if mode in ted.EDITIONS and mode != 'off' else ''


def audiophile_of(m, audiophile: bool = True) -> str:
    """ED-10: the audiophile organization of the proven pressing ("MFSL"), "" for none - set as
    %_audiophile% for the naming script's edition lines (TagMender's naming.tagscript)."""
    t = edition_tags(m, audiophile=audiophile)
    return ted.audiophile_mark(t) if ted.edition_parts(t)[0] else ''


def rip_edition(m, facts: dict, audiophile: bool = True) -> str:
    """TagMender's VIN-12 / VIN-13 (with ED-2, VIN-3 and VIN-11): a vinyl rip's Album tag names the
    rip as its folder does - "1977 Vinyl Rip PBTHAL SRM-1-1184 ripped 2012" - always, whatever the
    edition option; the pressing not proven yours (discogs_pressing=unproven), or a release that is
    no record: "Vinyl Rip PBTHAL ripped 2012", never another pressing's year or catalogue number;
    never a barcode a database lists as the catalogue number. TagMender's own function
    (tm_editions.album_rip_edition), so both write the same. "" when the copy is no vinyl rip."""
    if facts.get('mark') != tmarks.VINYL:
        return ''
    rip = facts.get('rip') or {}
    t = edition_tags(m, audiophile=audiophile)
    t['~rip_vinyl'] = ['1']
    if _get(m, 'discogs_pressing')[:1] == ['unproven']:
        t['~edition_unproven'] = ['1']
    number = ''.join(_get(m, 'catalognumber')[:1]).strip()
    if number and number.casefold() != '[none]':
        t['~rip_catalog'] = [tvr._CATNO_FORMAT_TAIL.sub('', number).strip() or number]
    for key, value in (('~ripper', rip.get('ripper')), ('~rip_version', rip.get('version') if rip.get('ripper') else ''),
                       ('~rip_year', rip.get('year'))):
        if value:
            t[key] = [str(value)]
    return ted.album_rip_edition(t, 'edition_year')


def titled(album: str, ed: str, previous: str = '') -> str:
    """ALBUM with " [ED]" after it, once - TagMender's ED-6 (a "[Remastered]" the title carries
    gives way to the edition) and ED-3b (the edition's own name, "(Deluxe Edition)", is not said
    twice). PREVIOUS: the edition this plugin added before, taken off first."""
    album = str(album or '')
    if previous and album.endswith(f' [{previous}]'):
        album = album[:-len(f' [{previous}]')]
    if not ed or not album:
        return album
    if album.endswith(f' [{ed}]'):
        return album
    if re.search(r'(?:Remaster|Reissue)(?: HD)?$', ed):
        album = ted._GENERIC_VERSION_MARK.sub('', album) or album
    named = ted.edition_name({'media': [ed]})
    if named:
        album = re.sub(r'\s*[\(\[]' + re.escape(named) + r'[\)\]]', '', album, flags=re.I).strip() or album
    return f'{album} [{ed}]'


def map_genres(genres, mapping: dict, most: int) -> list[str]:
    """Your names for genres ("funeral doom metal = Doom Metal"), each once, at most MOST (0: all)."""
    out = []
    for g in genres or ():
        g = mapping.get(mc.fold(g), str(g).strip())
        if g and mc.fold(g) not in {mc.fold(x) for x in out}:
            out.append(g)
    return out[:most] if most > 0 else out


def compilation_tags(m, path: str, p: dict, grouping_free: bool = False) -> dict:
    """TagMender's compilation marks for one file: {tag: values} to write. COMPILATION on a single
    artist's best-of (comp_single_artist), ITUNESCOMPILATION/COMP in Vorbis and APE files
    (comp_extra_flags), Grouping "Compilation" where empty (comp_grouping). GROUPING_FREE: the
    Grouping there is one of the marks, so it may be replaced."""
    t = {k: _get(m, k) for k in ('musicbrainz_albumartistid', 'albumartist', 'releasetype', 'compilation',
                                 'grouping')}
    if grouping_free:
        t['grouping'] = []
    if any('compilation' in x.casefold() for x in _get(m, 'media') + _get(m, 'discogs_format_descriptions')):
        t[comp.HIDDEN_COMPILATION] = ['1']
    va = comp.is_various(t)
    single = p['comp_single_artist'] and not va and comp.is_single_compilation(t)
    if not (va or single or (t.get('compilation') == ['1'])):
        return {}
    out = {}
    if t.get('compilation') != ['1'] and (va or single):
        out['compilation'] = ['1']
    if p['comp_extra_flags'] and os.path.splitext(str(path or ''))[1].lower() in comp.FREE_FORM:
        for k in comp.EXTRA_FLAGS:
            if _get(m, k) != ['1']:
                out[k] = ['1']
    if p['comp_grouping'] and not t.get('grouping'):
        out['grouping'] = ['Compilation']
    return out


def lrc_text(m) -> str:
    """A track's time-synced lyrics ("[00:12.34] ..."): LRCLIB's kept by the plugin, or the
    lyrics tag when it is in LRC form; "" for none."""
    synced = ''.join(_get(m, '~lyrics_synced'))
    if synced.strip():
        return synced
    text = '\n'.join(_get(m, 'lyrics'))
    return text if re.search(r'^\s*\[\d{1,2}:\d{2}(?:[.:]\d{1,3})?\]', text, re.M) else ''


# ---- reading the copy (worker thread) --------------------------------------------------------
def copy_facts(paths: list[str], folder: str, media: list[str], p: dict, release: dict) -> dict:
    """What the files and the folder say: {"hd": bool, "mark": "Vinyl Rip"|"Tape Rip"|"HD Audio"|"",
    "rip_line": the vinyl rip's comment line or ""}. Reads the files (bit depth, rate) and the
    folder's notes - on a worker, never Picard's main thread."""
    lossless = [x for x in paths if os.path.splitext(x)[1].lower() in tmarks.LOSSLESS]
    hd = any(tmarks.is_hd(x) for x in lossless[:HD_FILES])
    media, ignored = media_of_copy(media, folder)
    # VIN-10: your copy's own word that it is a vinyl rip (its files' sides, the ripper's notes,
    # an album tag "[Vinyl Rip 24bit 96khz]"), as TagMender passes it - never over a CD rip log;
    # a shop's download (its tags) is no record or tape, whatever release Picard matched
    try:
        kind, kind_why = copy_kind(paths, folder) if folder and paths else ('', '')
    except Exception:
        kind, kind_why = '', ''
    vinyl = kind == 'vinyl'
    if kind in ('digital', 'cd'):
        # (a download, or a CD rip: no record or tape, whatever release Picard matched)
        off = [m for m in media if mc.media_kind(m) in ('vinyl', 'cassette')]
        media = [m for m in media if m not in off]
        ignored = ignored + off
    mark = tmarks.of_album([{'media': media}], [], folder, vinyl) if paths or media else ''
    if hd and not mark:
        mark = tmarks.HD
    rip_line, rip = '', {}
    if mark == tmarks.VINYL and folder:
        try:
            d = tvr.describe(folder, paths[:HD_FILES], catno=release.get('catno', ''),
                             comments=release.get('comments') or (), pressing_year=release.get('year', ''),
                             original_year=release.get('original_year', ''), artist=release.get('artist', ''),
                             scans='')
            rip = {k: d.get(k) or '' for k in ('ripper', 'version', 'year')}
            rip_line = tvr.comment_line(d) if p['vinyl_comment'] else ''
        except Exception:
            rip_line = ''
    return {'hd': hd, 'mark': mark, 'rip_line': rip_line, 'rip': rip, 'media_ignored': ignored,
            'vinyl_copy': vinyl, 'kind': kind, 'kind_why': kind_why}


def media_of_copy(media, folder: str) -> tuple[list, list]:
    """The release's media, less a vinyl or tape your copy cannot be: a folder with a CD rip
    log (one with the disc's table of contents: EAC, XLD, CUERipper ...) was ripped from a CD,
    whatever the release Picard matched says (Steve Howe - The Steve Howe Album: Picard matched
    the 1979 LP; the folder holds the 1995 CD and its EAC log). Not when the folder name says
    vinyl. Returns (media kept, media ignored)."""
    media = list(media or ())
    off = [m for m in media if mc.media_kind(m) in ('vinyl', 'cassette')]
    if not off or not folder or mc.folder_says_vinyl(os.path.basename(str(folder))):
        return media, []
    try:
        cd_log = any(log.get('toc') for log in tr.rip_logs(folder))
    except Exception:
        cd_log = False
    if not cd_log:
        return media, []
    return [m for m in media if m not in off], off


# ---- writing one metadata object -------------------------------------------------------------
def _put(m, key, values, changed) -> None:
    before = _get(m, key)
    if before == list(values):
        return
    if values:
        m[key] = list(values) if len(values) > 1 else values[0]
    else:
        m.delete(key)
    changed[key] = (before, list(values))


# what the rules write to Grouping: a Grouping holding only these is theirs to change
MARKS = frozenset({tmarks.HD, tmarks.VINYL, tmarks.TAPE, 'Compilation'})


_RIP_EDITION = re.compile(r'\b(?:Vinyl|Tape) Rip\b', re.I)


def apply_to(m, path: str, p: dict, facts: dict, previous_edition: str = '',
             on_disk_grouping=()) -> tuple[dict, str]:
    """Every rule on one metadata object (the album's, a track's or a file's). Returns
    ({tag: (before, after)}, the edition now in its Album tag). ON_DISK_GROUPING: the Grouping
    already in the file(s) on disk - Picard's metadata never carries it, and saving would replace
    it. A Grouping of your own is never replaced; one that is only a mark ("HD Audio", "Vinyl
    Rip", "Tape Rip", "Compilation") follows what the copy is now."""
    changed: dict = {}
    yours = [v for v in on_disk_grouping or () if v not in MARKS]
    current = _get(m, 'grouping')
    free = not yours and all(v in MARKS for v in current)
    # compilations first: Grouping "Compilation" before a copy's mark (TagMender's order)
    comp_tags = compilation_tags(m, path, p, grouping_free=free)
    wanted = comp_tags.pop('grouping', None)
    for k, v in comp_tags.items():
        _put(m, k, v, changed)
    if yours:
        if current != yours:                      # (a mark written before: your own comes back)
            _put(m, 'grouping', yours, changed)
    elif free and (p['grouping'] or p['comp_grouping']):
        if p['grouping'] and facts.get('mark'):
            # (user, 2026-12-02: a Various Artists album that is also hi-res, a vinyl or a tape rip
            # keeps both marks - "Compilation" and "HD Audio" - neither lost)
            wanted = list(wanted or []) + [facts['mark']]
        if wanted and current != list(wanted):
            _put(m, 'grouping', list(wanted), changed)
        elif not wanted and current:              # (the copy is no longer HD / vinyl / tape)
            _put(m, 'grouping', [], changed)
    aud = p.get('audiophile', True)
    ed = rip_edition(m, facts, aud) or edition_of(m, p['edition'], facts.get('hd', False), aud)
    # ED-10: the naming script's %_audiophile% (Picard names the folder; TagMender's edition lines)
    # (a hidden variable, never saved: not reported as a tag changed)
    mark = audiophile_of(m, aud)
    try:
        if mark:
            m['~audiophile'] = mark
        elif _get(m, '~audiophile'):
            m.delete('~audiophile')
    except Exception:
        pass
    album = ''.join(_get(m, 'album')[:1])
    if album:
        new = titled(album, ed, previous_edition)
        if new != album:
            _put(m, 'album', [new], changed)
    if p['version_tags'] and ed:
        _put(m, 'albumversion', [ed], changed)
        comment = _get(m, '~releasecomment')
        if comment:
            _put(m, 'releasecomment', comment, changed)
    elif p['version_tags'] and facts.get('kind') in ('cd', 'digital'):
        # (your copy is no longer a rip of a record or tape - Yellowjackets - Samurai Samba:
        # Picard matched the LP, your copy proved the CD): the rip's edition written before goes
        was = ''.join(_get(m, 'albumversion')[:1])
        if was and (was == previous_edition or _RIP_EDITION.search(was)):
            _put(m, 'albumversion', [], changed)
    # comments: removed (keeping TagMender's own vinyl-rip line), then the rip's line added
    keys = [k for k in _keys(m) if k == 'comment' or k.startswith('comment:')]
    if p['comments'] == 'remove':
        for k in keys:
            own = [ln for v in _get(m, k) for ln in re.split(r'\r?\n', v) if tvr.own_line(ln)]
            _put(m, k, own[:1], changed)
    line = facts.get('rip_line') or ''
    if line:
        _put(m, 'comment', tvr.merged_values(_get(m, 'comment'), line), changed)
    elif facts.get('kind') in ('cd', 'digital'):
        # (a CD rip or a download, no vinyl rip: the rip's line written before goes, your own comments stay)
        for k in keys:
            values = _get(m, k)
            kept = ['\n'.join(ln for ln in re.split(r'\r?\n', v) if not tvr.own_line(ln)) for v in values]
            kept = [v for v in kept if v.strip()]
            if kept != values:
                _put(m, k, kept, changed)
    if p['genre_max'] or p['genre_map']:
        genres = _get(m, 'genre')
        if genres:
            _put(m, 'genre', map_genres(genres, p['genre_map'], p['genre_max']), changed)
    return changed, ed


def _keys(m) -> list[str]:
    try:
        return [str(k) for k in m.keys()]
    except Exception:
        return []


# ---- inside Picard ---------------------------------------------------------------------------
# per album: {"ref", "edition" (the Album tag's edition the plugin added), "busy", "again", "facts"}
_STATE: dict = {}
_LOCK = threading.Lock()


def _state(album) -> dict:
    s = _STATE.get(id(album))
    if s is None or s['ref']() is not album:
        if len(_STATE) > 1000:
            _STATE.clear()
        s = _STATE[id(album)] = {'ref': weakref.ref(album), 'edition': {}, 'busy': False, 'again': False,
                                 'facts': None}
    return s


def wanted(p: dict) -> bool:
    """Always: a vinyl rip's Album tag names the rip whatever the options (VIN-3, VIN-12)."""
    return True


def refresh_late(track, targets_of, ui_refresh) -> None:
    """A file joined its track: the album's marks again (its bit depth, its comment)."""
    album = getattr(track, 'album', None)
    if album is None or getattr(album, 'metadata', None) is None:
        return
    st = _STATE.get(id(album))
    op = st.get('op') if st and st['ref']() is album else None
    if op is None:
        from .discogs_logging import plugin_log
        op = plugin_log.new_operation('copy')
    refresh(album, album.metadata, op, targets_of, ui_refresh)


def refresh(album, metadata, op, targets_of, ui_refresh, settings=None) -> None:
    """Read the copy (worker) and write every rule to the album, its tracks and their files.
    Called when MusicBrainz matched, after Discogs wrote its tags and when a file joins its
    track; one reading at a time per album (another request while one runs runs once after)."""
    from .discogs_http_bridge import Worker
    from .discogs_logging import plugin_log
    from .discogs_runtime import log
    if settings is None:
        from .discogs_runtime import settings as _s
        settings = _s
    p = prefs(settings)
    if not wanted(p):
        return
    st = _state(album)
    st['op'] = op
    if st['busy']:
        st['again'] = True
        return
    st['busy'] = True
    paths = _paths(album)
    folder = _folder(paths)
    release = {'catno': metadata.get('catalognumber') or '', 'year': (metadata.get('date') or '')[:4],
               'original_year': (metadata.get('originaldate') or metadata.get('originalyear') or '')[:4],
               'artist': metadata.get('albumartist') or '', 'comments': _get(metadata, 'comment')}
    media = _get(metadata, 'media')

    def job():
        return copy_facts(paths, folder, media, p, release)

    def done(result=None, error=None):
        st['busy'] = False
        try:
            if error is not None:
                plugin_log.event(op, f'your copy: not read ({error!r})')
                result = {'hd': False, 'mark': '', 'rip_line': ''}
            if not _alive(album):
                return
            st['facts'] = result
            _write(album, metadata, op, targets_of, ui_refresh, p, result, st)
        except Exception:
            log.error('Discogs Enrichment: writing the copy\'s marks failed', exc_info=True)
        finally:
            if st['again'] and _alive(album):
                st['again'] = False
                refresh(album, metadata, op, targets_of, ui_refresh, settings)

    Worker.shared('copy').submit(job, done)


def _write(album, metadata, op, targets_of, ui_refresh, p, facts, st) -> None:
    from .discogs_logging import plugin_log
    changed_any, ed_now = {}, ''
    on_disk = _groupings_on_disk(album)
    everyone = sorted({v for vs in on_disk.values() for v in vs})
    for target, index in targets_of(album, metadata):
        path = _path_of(album, target)
        key = id(target)
        changed, ed = apply_to(target, path, p, facts, st['edition'].get(key, '') or st['edition'].get('*', ''),
                               everyone if index is None else on_disk.get(index, ()))
        st['edition'][key] = ed
        if target is metadata:
            ed_now = ed
            changed_any.update(changed)
    st['edition']['*'] = ed_now
    if facts.get('media_ignored') and not st.get('told_ignored'):
        st['told_ignored'] = True
        said = (f'it is {NAMES.get(facts.get("kind"), "")} ({facts.get("kind_why")})'
                if facts.get('kind') == 'digital' else 'your folder has a CD rip log')
        plugin_log.decision(op, f'your copy: the matched release is {", ".join(facts["media_ignored"])}, '
                                f'but {said} - no vinyl or tape marks')
    if changed_any:
        what = ', '.join(f'{k}: {now}' for k, (_was, now) in sorted(changed_any.items()))
        plugin_log.decision(op, f'your copy: {what[:300]}')
        ui_refresh(album)


def _groupings_on_disk(album) -> dict:
    """{track index: the Grouping values its files have on disk} (their original tags)."""
    out = {}
    for i, track in enumerate(getattr(album, 'tracks', None) or ()):
        values = []
        for f in getattr(track, 'files', None) or ():
            orig = getattr(f, 'orig_metadata', None)
            if orig is not None:
                values += [v for v in _get(orig, 'grouping') if v not in values]
        if values:
            out[i] = values
    return out


def _paths(album) -> list[str]:
    try:
        return [f.filename for f in album.iterfiles() if getattr(f, 'filename', None)]
    except Exception:
        return []


def _folder(paths) -> str:
    dirs = {os.path.dirname(x) for x in paths}
    if len(dirs) == 1:
        return next(iter(dirs))
    common = os.path.commonpath(list(dirs)) if dirs else ''
    return common if common and common != os.path.sep else ''


def _path_of(album, target) -> str:
    try:
        for f in album.iterfiles():
            if getattr(f, 'metadata', None) is target:
                return f.filename
    except Exception:
        pass
    return ''


def _alive(album) -> bool:
    try:
        return album.id in album.tagger.albums and album.tagger.albums[album.id] is album
    except Exception:
        return False


def write_lrc(file, settings=None) -> str:
    """After a save: the track's time-synced lyrics as "<track>.lrc" beside it, when the option
    is on and no .lrc is there. Returns the path written, or ""."""
    if settings is None:
        from .discogs_runtime import settings as _s
        settings = _s
    if not prefs(settings)['lrc']:
        return ''
    m = getattr(file, 'metadata', None)
    name = getattr(file, 'filename', '') or ''
    text = lrc_text(m) if m is not None else ''
    if not (text and name):
        return ''
    target = os.path.splitext(name)[0] + '.lrc'
    if os.path.exists(target):
        return ''
    with open(target, 'w', encoding='utf-8') as fh:
        fh.write(text if text.endswith('\n') else text + '\n')
    return target
