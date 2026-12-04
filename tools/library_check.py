#!/usr/bin/env python3
"""What the plugin reads of each album in a music folder, and what it would decide.

    python3 tools/library_check.py ~/Music                 # the folders' evidence only
    python3 tools/library_check.py ~/Music --ocr           # and the scans (OCR helper)
    python3 tools/library_check.py ~/Music --decide        # and the Discogs verdict (network)

Run outside Picard, on your system's Python, with the plugin's own code (discogs_evidence,
discogs_ocr, discogs_decide). Nothing in the folders is changed and nothing is tagged.

--decide asks Discogs and MusicBrainz as the plugin does, one request a second per site, and
keeps every answer in --cache, so a second run makes no requests. The Discogs token is read
from $DISCOGS_TOKEN, else from Picard's settings for this plugin; it is never printed.
There is no matched MusicBrainz release here (Picard has not matched one), so "linked" and
"musicbrainz" never appear: what is counted is what your copy proves on its own.
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import discogs_decide as dd  # noqa: E402
import discogs_evidence as de  # noqa: E402
import discogs_kind as dk  # noqa: E402
import discogs_mapping as dm  # noqa: E402
import discogs_ocr as do  # noqa: E402
import tm_readers as tr  # noqa: E402

UA = 'PicardDiscogsEnrichment-library-check +https://github.com/herculepirate/picard-discogs-enrichment'
PICARD_INI = (Path.home() / '.var/app/org.musicbrainz.Picard/config/MusicBrainz/Picard.ini',
              Path.home() / '.config/MusicBrainz/Picard.ini')


def _plugin_uuid() -> str:
    m = re.search(r'uuid\s*=\s*"([0-9a-f-]+)"', (ROOT / 'MANIFEST.toml').read_text())
    return m.group(1) if m else ''


def discogs_token() -> str:
    if os.environ.get('DISCOGS_TOKEN'):
        return os.environ['DISCOGS_TOKEN']
    uuid = _plugin_uuid()[:8]
    for ini in PICARD_INI:
        if not ini.exists() or not uuid:
            continue
        section = False
        for line in ini.read_text(errors='ignore').splitlines():
            if line.startswith('['):
                section = line.startswith(f'[plugin.{uuid}')
            elif section and line.startswith('token='):
                return line.split('=', 1)[1].strip()
    return ''


class Http:
    """get_json / get_text for discogs_decide: real requests, one a second per site, every
    answer cached on disk. Each site's connection is kept open between requests (no new TLS
    handshake each time), and the answers of the album being read are kept in memory too
    (forget_album: the next album's start)."""

    def __init__(self, cache: Path, token: str) -> None:
        self.cache = cache
        cache.mkdir(parents=True, exist_ok=True)
        self.token = token
        self.last: dict[str, float] = {}
        self.sent: Counter = Counter()
        self.kept: dict[str, str] = {}           # url -> body, this album's (read again: no disk)
        self.conns: dict[tuple, http.client.HTTPConnection] = {}

    def forget_album(self) -> None:
        self.kept.clear()

    def _fetch(self, url: str, host: str):
        body = self.kept.get(url)
        if body is None:
            body = self._fetch_cached(url, host)
            if body is not None:
                self.kept[url] = body
        return body

    def _open(self, url: str, headers: dict):
        """(status, Location, body bytes) of a GET over the site's kept-open connection. A
        connection the site closed meanwhile is opened again, once."""
        u = urllib.parse.urlsplit(url)
        key = (u.scheme, u.netloc)
        path = (u.path or '/') + ('?' + u.query if u.query else '')
        while True:
            conn = self.conns.get(key)
            reused = conn is not None
            if conn is None:
                cls = http.client.HTTPSConnection if u.scheme == 'https' else http.client.HTTPConnection
                conn = self.conns[key] = cls(u.netloc, timeout=30)
                if hasattr(tr, 'ipv4_first'):
                    conn._create_connection = tr.ipv4_first     # (NET-1: IPv4 first, code only)
            try:
                conn.request('GET', path, headers=headers)
                r = conn.getresponse()
                data = r.read()
            except (http.client.HTTPException, OSError):
                conn.close()
                self.conns.pop(key, None)
                if reused:
                    continue                      # (closed by the site while idle: once more, afresh)
                raise
            if r.will_close:
                conn.close()
                self.conns.pop(key, None)
            return r.status, r.getheader('Location'), data

    def _fetch_cached(self, url: str, host: str):
        f = self.cache / (hashlib.sha1(url.encode()).hexdigest() + '.json')
        if f.exists():
            return json.loads(f.read_text())['body']
        wait = 1.05 - (time.time() - self.last.get(host, 0))
        if wait > 0:
            time.sleep(wait)
        headers = {'User-Agent': UA}
        if host == 'discogs' and self.token:
            headers['Authorization'] = f'Discogs token={self.token}'
        body = None
        for _ in range(6):
            self.last[host] = time.time()         # (one a second, from one request's start to the next)
            try:
                status, moved, data = self._open(url, headers)
                if 300 <= status < 400 and moved:  # (a redirect: urllib follows it)
                    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
                        data, status = r.read(), 200
            except urllib.error.HTTPError as e:
                status, data = e.code, b''
            except Exception:
                break
            if 200 <= status < 300:
                body = data.decode('utf-8', 'replace')
                break
            if status in (429, 503):              # (rate limited: Discogs 429, MusicBrainz 503)
                time.sleep(5 if status == 429 else 2)
                continue
            body = '' if status == 404 else None
            break
        self.sent[host] += 1
        if body is not None:
            f.write_text(json.dumps({'url': url, 'body': body}))
        return body

    def get_json(self, url, host):
        body = self._fetch(url, host)
        try:
            return json.loads(body) if body else None
        except ValueError:
            return None

    def get_text(self, url, host):
        return self._fetch(url, host) or ''


def albums(root: Path):
    """Each album folder's audio files, as Picard would load them (one folder, or a set of
    disc folders read together)."""
    seen = set()
    for folder, _dirs, names in sorted(os.walk(root, followlinks=True)):
        paths = [os.path.join(folder, n) for n in sorted(names)
                 if os.path.splitext(n)[1].lower() in de.AUDIO_EXT]
        if not paths:
            continue
        loc = de.album_location(paths)
        if loc and loc.get('exclude') and tr.is_disc_dir(Path(folder)):
            # (a disc folder of a set: Picard loads the set's discs as one album - Tool - Lateralus
            # [... 614223116013], "Disc 01" and "Disc 02" - so every disc's files are read together)
            loc = de.album_location(paths + sorted(str(p) for p in loc['exclude'])) or loc
        if loc is None or loc['album_dir'] in seen:
            continue
        seen.add(loc['album_dir'])
        yield loc


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('root', help='a music folder')
    ap.add_argument('--ocr', action='store_true', help="read the scans (the OCR helper)")
    ap.add_argument('--decide', action='store_true', help='ask Discogs what the plugin would decide')
    ap.add_argument('--deep', action='store_true',
                    help='undecided: read the scans again, harder, and decide again (as the plugin does)')
    ap.add_argument('--mbid', default='',
                    help='the MusicBrainz release Picard matched (one album): decide as Picard does, '
                         'with its barcode, catalogue number, disc IDs and Discogs links')
    ap.add_argument('--limit', type=int, default=0, help='albums at most (0: all)')
    ap.add_argument('--only-evidence', action='store_true',
                    help='decide only albums whose copy says something of its pressing')
    ap.add_argument('--cache', default=str(Path.home() / '.cache/discogs-enrichment/library-check'))
    args = ap.parse_args(argv)

    ocr = probe = None
    if args.ocr:
        from discogs_ocr_bridge import OcrBridge, partial_message, unavailable_message
        ocr = OcrBridge()
        probe = ocr.probe()
        if not probe.get('ok'):
            print(unavailable_message(probe), file=sys.stderr)
            ocr = None
        elif partial_message(probe):
            print(partial_message(probe), file=sys.stderr)
    http = None
    if args.decide:
        token = discogs_token()
        if not token:
            print('no Discogs token ($DISCOGS_TOKEN or the plugin settings): searching unauthenticated',
                  file=sys.stderr)
        http = Http(Path(args.cache).expanduser(), token)

    counts, kinds = Counter(), Counter()
    started = time.time()
    for n, loc in enumerate(albums(Path(args.root).expanduser()), 1):
        if http:
            http.forget_album()
        with tr.reading():          # (each file of the album read once: read_file, copy_kind)
            if args.limit and n > args.limit:
                break
            t = time.time()
            try:
                album = de.read_copy(loc)
                scans = ocr.read(loc['album_dir'], have_barcode=bool(album.get('barcodes'))) if ocr else None
                merged = do.merge_scans(album, loc['album_dir'], scans)
                ev = de.copy_evidence(album)
            except Exception as exc:
                counts['error'] += 1
                print(f'[error  ] {loc["album_folder"]}: {type(exc).__name__}: {exc}')
                continue
            has = de.has_copy_evidence(ev)
            counts['evidence' if has else 'no evidence'] += 1
            for k in ('barcodes', 'catnos', 'discids', 'note_barcodes', 'scan_codes'):
                if ev.get(k):
                    kinds[k] += 1
            line = f'{loc["artist_folder"]} / {loc["album_folder"]}'
            status = ''
            try:
                files = [str(p) for p in sorted(Path(loc['album_dir']).rglob('*'))
                         if p.suffix.lower() in ('.flac', '.wav', '.m4a', '.mp3', '.wv', '.ape', '.dsf', '.aiff')]
                ck = kind = dk.copy_kind(files, loc['album_dir'])
            except Exception as exc:
                ck, kind = ('', ''), ('?', repr(exc))    # (read once: what is decided with, and shown)
            if http and (has or not args.only_evidence):
                matched = {}
                if args.mbid:
                    rel = http.get_json(f'https://musicbrainz.org/ws/2/release/{args.mbid}?inc=url-rels+labels+discids'
                                        f'+media&fmt=json', 'mb') or {}
                    matched = dict(
                        mb_release_id=args.mbid,
                        mb_discids={d.get('id') for m in rel.get('media') or () for d in m.get('discs') or ()},
                        linked=[str(x) for x in tr.mb_linked_discogs_ids(rel) if str(x).isdigit()],
                        mb_facts={'barcode': rel.get('barcode') or '', 'date': rel.get('date') or '',
                                  'catalognumber': ';'.join(li.get('catalog-number') or '' for li in
                                                            rel.get('label-info') or () if li.get('catalog-number')),
                                  'releasecountry': rel.get('country') or ''})
                r = dd.decide(album, http, dm, ocr_text=merged.get('text') or '', scan_probe=merged.get('probe'),
                              likely=True, kind=ck, **matched)
                if args.deep and ocr and r['status'] in ('review', 'nomatch') and not r.get('ruled_out') \
                        and scans and scans.get('ok') and scans.get('images'):
                    deep = ocr.read(loc['album_dir'], have_barcode=bool(album.get('barcodes')), deep=True)
                    print(f'          deep reading: {deep.get("seconds")} s, barcodes '
                          f'{deep.get("deep_barcodes") or "none"}; first verdict {r["status"]}')
                    if deep.get('ok'):
                        again = de.read_copy(loc)
                        merged2 = do.merge_scans(again, loc['album_dir'], deep)
                        r = dd.decide(again, http, dm, ocr_text=merged2.get('text') or '',
                                      scan_probe=merged2.get('probe'), likely=True, kind=ck, **matched)
                if r['status'] == 'move' and r.get('move_to'):
                    # as Picard: your files go to that MusicBrainz release, which is looked up afresh -
                    # your disc ID on it, the Discogs releases it links to
                    mbid = r['move_to']
                    rel = http.get_json(f'https://musicbrainz.org/ws/2/release/{mbid}?inc=url-rels+discids+media'
                                        f'&fmt=json', 'mb') or {}
                    linked = [str(x) for x in tr.mb_linked_discogs_ids(rel) if str(x).isdigit()]
                    on = {d.get('id') for m in rel.get('media') or () for d in m.get('discs') or ()}
                    print(f'          moved to MusicBrainz {mbid} (links Discogs {", ".join(linked) or "none"})')
                    again = de.read_copy(loc)
                    m2 = do.merge_scans(again, loc['album_dir'], scans)
                    r = dd.decide(again, http, dm, ocr_text=m2.get('text') or '', scan_probe=m2.get('probe'),
                                  likely=True, kind=ck, mb_release_id=mbid, mb_discids=on, linked=linked)
                status = r['status']
                counts[status] += 1
                c = (r.get('best') or {}).get('cand') or {}
                pick = f' -> {c.get("id")} {c.get("year")} {c.get("country")}' if c else ''
                print(f'[{status:7}] {line}{pick}')
                # PRF-1: what the plugin writes of the pressing
                mbp = dd.musicbrainz_proven(r, album, matched.get('mb_facts'))
                if mbp:
                    print(f'          the MusicBrainz release matched is yours: {mbp}')
                writes = status in ('auto', 'likely', 'move') or (
                    status in ('linked', 'musicbrainz', 'discogs') and mbp
                    and (status != 'discogs' or str(c.get('id')) in set(matched.get('linked') or ())))
                print(f'          writes: {"the pressing (proven)" if writes else "album-wide only (pressing unproven)"}')
                # BAR-16 (as the plugin's enrichment): the proven pressing's barcode wins over your copy's
                proven_codes = sorted(c.get('barcodes') or ()) if writes and status in ('auto', 'likely', 'move') \
                    else [x for x in [str((matched.get('mb_facts') or {}).get('barcode') or '')] if x] if mbp else []
                own_codes = ev.get('barcodes') or []
                written_barcode = proven_codes[0] if len(proven_codes) == 1 else 'the release\'s' if proven_codes \
                    else own_codes[0] if len(own_codes) == 1 else 'several' if own_codes else '-'
                if status in ('auto', 'likely'):
                    print(f'          {dd.explain(r["best"])[:200]}')
                elif r.get('why'):
                    print(f'          why: {"; ".join(r["why"][:2])[:200]}')
                if status in ('review', 'nomatch'):
                    # what the plugin writes all the same (tag without intervention)
                    ap_ = dd.album_pick(r)
                    shared = dd.shared_pressing_keys(r, http, dm) if ap_ else []
                    sid = r.get('shared_ids') or ()
                    print(f'          album-wide from: {(ap_ or {}).get("cand", {}).get("id", "NONE - no Discogs data")}'
                          + (f'; shared pressing tags {shared}' if shared and str(ap_["cand"].get("id")) in sid else ''))
                    rels = dd.album_releases(r, http, dm, ck[0]) if ap_ else []
                    if r.get('album_label') and 'label' not in shared:
                        print(f'          label (every release of the album): {r["album_label"]}')
                    if len(rels) > 1:
                        one, pooled = rels[0], dm.pool_album_wide(rels, r.get('album_master'))
                        gained = sorted(k for k in pooled if pooled[k] != one.get(k))
                        print(f'          tagged from the original: {r.get("album_base")}')
                        print(f'          pooled from {len(rels)} releases of the album; more than the one: '
                              f'{", ".join(gained) or "nothing"}')
            else:
                print(f'[{"copy" if has else "-":7}] {line}')
                own_codes = ev.get('barcodes') or []
                written_barcode = own_codes[0] if len(own_codes) == 1 else 'several' if own_codes else '-'
            if has:
                print('          ' + '; '.join(de.evidence_summary(ev)))
            print(f'          made from: {kind[0] or "unknown"}{" (" + kind[1] + ")" if kind[1] else ""}; '
                  f'barcode written: {written_barcode}')
            scanned = do.scans_summary(scans, merged)
            if scanned:
                print(f'          scans: {scanned}')
            sys.stdout.flush()
            counts['seconds'] += round(time.time() - t)

    total = counts['evidence'] + counts['no evidence'] + counts['error']
    print(f'\n{total} album(s) in {time.time() - started:.0f} s: {counts["evidence"]} with evidence of the '
          f'pressing, {counts["no evidence"]} without, {counts["error"]} unreadable')
    print('evidence: ' + ', '.join(f'{k} {v}' for k, v in sorted(kinds.items())))
    if http:
        print('verdicts: ' + ', '.join(f'{k} {counts[k]}' for k in ('auto', 'likely', 'review', 'nomatch') if counts[k])
              + f'; requests sent: {dict(http.sent)}')
    return 1 if counts['error'] else 0


if __name__ == '__main__':
    sys.exit(main())
