# Discogs Enrichment

A [MusicBrainz Picard](https://picard.musicbrainz.org/) 3 plugin that adds
Discogs as a metadata source alongside MusicBrainz — for the releases
MusicBrainz covers thinly: specific pressings, small labels, reissues, box
sets.

**Requires Picard 3.0 or later.** It will not load in Picard 2.x; the plugin
system changed completely in 3.0.

---

## What it does

**Picks the right pressing, rather than the first hit.** Searching Discogs
opens a sortable table: artist, title, year, country, medium, disc and track
counts, edition markers (Reissue, Remastered, Deluxe, Promo, Mono), label,
catalogue number and community have/want counts. A **Match** column scores
each candidate against what Picard already knows — barcode, catalogue
number, year, country and medium — and hovering it says which facts agreed:
*"Exact: agrees on barcode, catalogue number, year, country and medium."*

**Searches by anything Discogs supports** — barcode, catalogue number,
artist, title, year, label, country, format, track title, credited person,
genre, style, or free text — or by pasting a release ID or URL. A search
that finds nothing widens itself by dropping the most over-specific terms
and tells you which ones it dropped, instead of reporting "no matches" and
leaving you to guess.

**Reads your copy, not just MusicBrainz.** The album's folder says which
pressing you own: a catalogue number in its name (`[Relativity, 88561-1115-2,
U.S.A.]`), a rip log or cue sheet whose disc ID fits your files, a pressing
year, a vinyl or SACD rip, and the barcode and catalogue number printed on
your scans and PDF booklets (OCR). Discogs is searched by these first and its
releases ranked against them. See [Your copy's evidence](#your-copys-evidence).

**The web, where MusicBrainz and Discogs fall short** (off by default):
empty genres and credits, cover art, lyrics, and albums no database has, from
Deezer, iTunes, Bandcamp, Wikipedia, VGMdb and LRCLIB — each used only when
every track's length fits your files. See [Web sources](#web-sources).

**Four tag sources**, each exact about what it overwrites. See
[Tag sources](#tag-sources).

**Every credit, as TagMender writes it.** Picard writes the MusicBrainz
credits of its own role table and leaves the rest out. The plugin adds them,
from the relationships Picard already fetched (no request of its own), with
TagMender's own table (`tm_credits_map.py`), so both write the same tags:
recording and mastering engineers (`ENGINEER`), programming
(`PERFORMER:programming`), a work's publisher (`PUBLISHER`), its ISWC
(`ISWC`, which Picard keeps hidden), its movement, and `CREDIT:<role>` for a
role without a Picard name: liner notes, design, illustration, photography,
art direction, graphic design, artwork, booklet editor, editor, translator,
(C) `CREDIT:copyright`, (P) `CREDIT:phonographic copyright`, where it was
recorded, mixed or mastered (`CREDIT:recorded at` ... where Picard's answer
holds place relationships) and `CREDIT:recording date`. Discogs credits are
named alike: "Photography" and "Photography By" are one tag
(`discogs_credit_photography`), "Libretto By" is `LYRICIST`, and an
instrument is named as MusicBrainz names it ("Backing Vocals" is
`PERFORMER:background vocals`, "Choir" `PERFORMER:choir vocals`,
"Keyboards" `PERFORMER:keyboard`), so a player both databases credit is one
tag. Turn on Picard's **Options > Metadata > Use track relationships** (off
in Picard by default) and **Use release relationships**: without them the
tracks' performers, composers, works and ISWCs (or the album's credits) are
not there to write - the plugin says so in Picard's log and on its options
page.

**Box sets.** Maps the discs Picard has onto the discs Discogs lists, with a
confidence score per pairing and manual override.

**Cover art** — front, front and back, or every image.

**A troubleshooting log**, switchable between basic and detailed,
size-capped, and saved from the settings page.

---

## Installing

Picard 3 installs plugins with its own plugin manager, which keeps each one as
a **git checkout** so its **Update** button can bring it up to date. Install it
through Picard (or `picard-cli`, or `install.sh`, which uses `picard-cli`) and
it stays updatable.

> **Never copy or edit files inside Picard's `plugins3` folder by hand.** Picard
> refuses to update a checkout with local edits ("Plugin … has uncommitted
> changes"). If that has already happened, run `./install.sh --repair`.

> Picard 2.x installed plugins as `.zip` files. Picard 3 does not read those
> at all — if you have a `plugins` folder full of zips, it is the old one and
> is now ignored.

### Option 1 — from inside Picard (easiest, works everywhere)

**Options → Plugins → Install Plugin…**, then paste
`https://github.com/herculepirate/picard-discogs-enrichment`.

### Option 2 — the install script (Linux: apt/.deb or Flatpak)

```bash
git clone https://github.com/herculepirate/picard-discogs-enrichment.git
cd picard-discogs-enrichment
./install.sh
```

It finds your Picard (including the Flatpak) and installs through Picard's own
`picard-cli`, so Picard manages the result.

```bash
./install.sh --status      # installed commit, commits behind, any hand edits
./install.sh --update      # update to the latest commit
./install.sh --repair      # back up hand edits in the installed copy, discard them, update
./install.sh --local       # install from this folder instead of GitHub (development)
./install.sh --uninstall
./install.sh --flavour flatpak   # choose when both a .deb and a Flatpak Picard exist
```

`--repair` copies any edited files to `~/discogs-enrichment-local-edits-<date>/`
(with a `changes.diff`) before discarding them, so nothing is lost. An install
made by an older version of this script (a plain copy) is replaced with a
Picard-managed one automatically.

### Option 3 — `picard-cli` directly

```bash
picard-cli plugins install https://github.com/herculepirate/picard-discogs-enrichment
picard-cli plugins update "Discogs Enrichment"
# Flatpak:
flatpak run --command=picard-cli org.musicbrainz.Picard plugins install https://github.com/herculepirate/picard-discogs-enrichment
```

### After installing

1. Restart Picard.
2. **Options → Plugins** and enable **Discogs Enrichment**.
3. **Options → Plugins → Discogs Enrichment**, paste your Discogs token.

Generate a token at
[discogs.com/settings/developers](https://www.discogs.com/settings/developers)
— "Generate token" is enough; this plugin does not need a full OAuth app.
Discogs only returns cover images to authenticated requests, so art will not
download without one.

### Seeing that it is still working

The Discogs look-up runs after Picard has loaded the album, and reading your
folder and scans can take minutes. While it does:

- **the status bar** (bottom right, beside Picard's own counters) shows a
  moving bar and **Discogs: 2 albums**. Hover over it, or click it, for each
  album and what is being done: waiting its turn behind other albums,
  reading your folder, reading your scans (OCR), choosing the pressing,
  asking Discogs. It disappears when every album is done;
- **the album's row** shows **⏳ Discogs…** after its title until its tags are
  written, and **⚠ choose the Discogs pressing** while the picker waits for
  you to choose (only when you turned on "Ask me when the pressing is not
  proven").

Save an album once its marker is gone: saved earlier, it is changed again
when the Discogs tags arrive, and needs saving again.

---

## Tag sources

Set under **Options → Plugins → Discogs Enrichment**. The four modes differ
in exactly what gets overwritten:

| Mode | Behaviour |
| --- | --- |
| **Discogs only** | Every tag is removed and rewritten from Discogs — including title, track and disc numbers, artist and date. See [what survives](#what-discogs-only-keeps). |
| **MusicBrainz only** | No Discogs data is written, and any Discogs tags a previous run left behind are removed. |
| **Discogs preferred** | **Discogs decides the pressing**, from your copy, and every tag of it is written; MusicBrainz fills only what Discogs did not write. |
| **MusicBrainz preferred** | **MusicBrainz decides the release** (the one Picard matched); Discogs fills only what MusicBrainz left blank. |
| **Keep both** | Both values are kept as a multi-value tag, Discogs first; MusicBrainz decides the release. |

### Which database decides first

**Discogs preferred** (and Discogs only):

1. Nothing is applied when the album loads; your copy is read first.
2. A pressing your copy proves wins: disc ID, barcode, catalogue number, a matrix on your scans.
3. Else Discogs' own ranking by your copy: format (vinyl, tape, CD, download - a pressing of a
   format your copy is not is out), catalogue number, year, country, track lengths. One clearly
   first (90% and 8 points ahead) is applied.
4. A tie is broken by MusicBrainz: the Discogs release it links, else the one carrying its
   barcode or catalogue number. Still tied: the most likely; else the album's tags without the
   pressing's (below).
5. MusicBrainz fills what Discogs did not write. When the release Picard matched is another
   pressing (it links another, its barcode or catalogue number differ, or it is another format
   than your copy), only what is true of the album: titles, names, IDs, credits - not its media,
   catalogue number, label, barcode, country or release date.
6. Discogs lists no pressing your copy can be, or none is proven: everything that is not the
   pressing's, nothing of a pressing (see **Nothing waits for you** below).

**MusicBrainz preferred** (and Keep both, MusicBrainz only):

1. The release Picard matched decides (your disc ID moves the files to the release it is on).
2. MusicBrainz's link to Discogs is applied when the album loads, unless your copy is against it.
3. Else the Discogs release carrying the MusicBrainz release's barcode or catalogue number; else
   the pressing your copy proves.
4. Discogs fills only what MusicBrainz left blank - only what is true of the album when the
   Discogs release is another pressing than MusicBrainz's.

In both, **Media follows your copy**: a download matched to the only release, a cassette, gets
*Digital Media*; a vinyl rip matched to the CD gets *Vinyl*.

**Media is the medium only**, as Picard writes MusicBrainz's: `CD`, `2×CD`, `CD + DVD`,
`Hybrid SACD`, `Digital Media`, `3×Vinyl` - never Discogs' descriptions joined to it (`CD, Album`).
Those go in **discogs_format_descriptions**, one value each (`Album`, `Remastered`, `Deluxe
Edition`, `Box Set`), and still name the edition (*Deluxe Edition*, *Reissue*).

Single-valued fields — album, artist, albumartist, date, barcode, country,
media, disc numbers and the sort fields — never become multi-valued, in any
mode. Two different album titles joined into one string is not useful data.

### Artist names and MusicBrainz artist IDs

Picard writes a collaboration as one joined credit
(`Max Corbacho & Bruno Sanfilippo`) next to several MusicBrainz artist IDs.
Players that group artists by MusicBrainz ID (Lyrion, Navidrome) give that
whole credit to the first ID, so Max Corbacho's artist page is renamed
`Max Corbacho & Bruno Sanfilippo` — and the album never appears under
Bruno Sanfilippo.

Whenever the plugin applies a Discogs release it settles each artist field
(`albumartist` and `artist`) against MusicBrainz's per-artist list:

- **Same artists as MusicBrainz** (in any order, joined by `&`, `/`, `,`,
  `and`, `feat.` …, whether Discogs rewrote the credit or not): a
  collaboration is written as **one name per artist**
  (`Max Corbacho`, `Bruno Sanfilippo`) in MusicBrainz's order, and the
  MusicBrainz artist IDs, the `artists` / `albumartists` lists and the sort
  names are kept in that same order. Each name now sits next to its own ID,
  so the album is listed under every collaborator and no artist page is
  renamed. A single artist, or a group that is one MusicBrainz artist
  (`Simon & Garfunkel`), is left as it is.
- **Discogs credits more artists than MusicBrainz** (MusicBrainz's credit is
  missing a collaborator, e.g. *Croatian Variations*: MusicBrainz credits
  `Blaine L. Reininger`, Discogs `Steven Brown & Blaine L. Reininger`): the
  plugin looks up each Discogs artist's MusicBrainz ID through the Discogs
  link on their MusicBrainz artist page — an exact match, not a name guess,
  and no Discogs requests. When every artist is found, and MusicBrainz's own
  artists are among them, all are written — `Steven Brown`,
  `Blaine L. Reininger` — each with its ID and sort name, in Discogs' order.
  If any artist cannot be found, the rules below apply unchanged.
- **Named differently** (Discogs' "credited as" short names such as
  `Adams / Reich - Solisti New York, Ransom Wilson`, a different spelling,
  or other people) **and MusicBrainz has an ID for every artist**:
  MusicBrainz's names win — `John Adams`, `Steve Reich`, `Solisti New York`,
  `Ransom Wilson`, each with its ID, per-artist list entry and sort name — so
  the album stays on every artist's page. Every other Discogs field (label,
  credits, genres, notes, …) is still applied.
- **"Discogs only" mode, or MusicBrainz lacks an ID for some artist**: the
  credit stays as Discogs wrote it, and the MusicBrainz IDs, per-artist lists
  and sort name of the old credit are removed (unless Discogs supplied that
  tag itself), so the joined name cannot take over a single artist's page.

Release and recording IDs are never touched, so the file stays re-matchable
in Picard.

Role credits (composer, arranger, producer, performer, …) use each artist's
own name, not the sleeve's "credited as" spelling (often a surname alone), so
they merge with MusicBrainz's names instead of listing the same person twice.

**Release country** is written as the code Picard and MusicBrainz use (`IT`,
`GB`, `XE` for Europe, `XW` for Worldwide), converted from Discogs' name
(`Italy`, `UK`, `Europe`). A Discogs country that spans several countries
(`UK & Europe`) has no code, so the existing value is left alone.

### English names only

Off by default (*Options → Plugins → Discogs Enrichment → English names only*).
MusicBrainz names artists in their own script: *ミステリー金田一バンド*, not
*The Mystery Kindaichi Band*. With this on, a name written in another script
(Japanese, Chinese, Korean, Cyrillic, Greek, Arabic, Hebrew, Thai, ...) is
written in English when an English form is known. The first of these wins:

1. the name itself, when it gives both (*金田一耕助の冒険 = The Adventures Of…*);
2. what Discogs writes for the same tag: release title, artist credit, track
   title, credits (Discogs mostly uses English names and romanised titles);
3. the artist's MusicBrainz sort name, turned back (*Mystery Kindaichi Band,
   The* → *The Mystery Kindaichi Band*).

| Replaced | Left as it is |
| --- | --- |
| Album, disc subtitle, track titles | Accented Latin names: *Björk*, *Sigur Rós*, *Motörhead*, French or German titles (already Latin script) |
| Album artist(s), artist(s) | Lyrics, notes, comments: the words themselves, not names |
| Label | Language: the language sung in is a fact about the music |
| Composer, lyricist, performers, producer, engineer… | Sort names (already Latin) |
| Script becomes *Latn* once the album and titles are | A name with no English form known: never emptied, only logged |

Picard's own *Options → Metadata → Translate artist names* (locale English)
does the same for artists from MusicBrainz's aliases, when Discogs has no
entry. The two work together.

### Collaborations on every album

The same one-name-per-artist rewrite also runs on MusicBrainz's own data the
moment Picard loads an album — whether or not Discogs is used, finds a match,
or is switched to "MusicBrainz only" — so no tagging script is needed. It is
on by default: **Options → Plugins → Discogs Enrichment → "Write
collaborations as one artist name per artist"**. Turn it off to keep Picard's
usual joined credit.

If your file-naming script uses `%albumartist%`, a collaboration then expands
to `Max Corbacho; Bruno Sanfilippo`. To name the folder
`Bruno Sanfilippo & Max Corbacho` (sorted, so both orders share one folder)
use `$join($sortmulti(%albumartist%), & )` for the artist folder instead.

### What "Discogs only" keeps

Everything a release database could know is replaced. What survives is only
what Discogs cannot supply and the file could not recover:

- **`musicbrainz_*`** (except the artist IDs, see above) — so the file stays re-matchable. With the release MBID
  intact Picard finds the release again in one lookup. Every MusicBrainz URL
  derives from these: the release page is
  `musicbrainz.org/release/<musicbrainz_albumid>`. (Picard has no separate
  URL tag — of its 163 registered tags the only URL-valued ones are
  `website`, the artist's homepage, and `podcasturl`.)
- **`acoustid_*`, `musicip_fingerprint`** — computed by scanning the audio.
  Wiping them means re-fingerprinting the library.
- **`replaygain_*`** — loudness analysis, hours of CPU across a library.
- **`rating`** — your own listening data; nothing can reconstruct it.
- **`encodedby`, `encodersettings`** — describe the file, not the release.
- **`~`-prefixed names** — Picard's runtime variables. These are never
  written to files in the first place.

`bpm` and `key` are deliberately **not** kept: either can come from a release
database or from a DJ tool's own analysis, and there is no way to tell which
at tagging time. If you analyse your library, protect them with the
**protected tags** setting, which takes a comma-separated list and supports a
trailing wildcard (`replaygain_*`).

Because this mode clears the MusicBrainz title, the plugin writes track
title, number and artist from the Discogs tracklist. Tracks are lined up
against your files by existing track number where available, falling back to
file order — so files listed alphabetically (`01, 10, 11, 2…`) still align
correctly.

---

## Your copy's evidence

MusicBrainz's release is the one Picard *matched*, which for a much-reissued
album may be another pressing than yours. So the plugin also reads the
album's own folder, using TagMender's readers (see [Development](#development)):

| Read from | What it gives |
| --- | --- |
| Folder and file names | Catalogue numbers in brackets (`(Under One Flag, CD FLAG 54, France)`), a remaster or reissue year (`[2004 RM]`), vinyl and SACD rips |
| Rip logs (EAC, XLD) and cue sheets | The disc's table of contents and so its MusicBrainz disc ID, only when it fits your files to the sector; the year it was ripped; catalogue numbers in the paths the ripper wrote to |
| `CDTOC` tags, and lossless files that are whole CD sectors | The disc ID, rebuilt from the files' own lengths |
| Notes (`.txt`, `.nfo`), saved pages | Catalogue numbers and barcodes the ripper typed (searched, never proof) |
| SACD extraction reports (sacd_extract's log or `Disc_summary.txt`, also in each disc's folder `Disc 01/`) | The number read off the disc itself ("Disc Catalog Number: TWSA-1069"): your copy's own |
| Scans (`.jpg`, `.png` … in the folder and its subfolders) | Barcodes decoded off the back or a sticker (proof); the page text: catalogue numbers, labels, "Made in", matrix codes on the disc ring; the barcode's digit band read alone when it will not decode. Needs [OCR](#reading-your-scans-ocr) |
| PDF booklets | Their text (OCR'd when a page has none of its own) |
| Your files' tags | A barcode and catalogue number, unless another tagger wrote them (the files carry release IDs): those came *from* a release and prove nothing |

What it does with them, when your copy says anything of its pressing:

1. **Your disc ID.** When MusicBrainz attaches it to the release Picard matched
   (no request needed), the Discogs releases that MusicBrainz release links to
   are proven by it. Otherwise MusicBrainz's disc ID lookup and the CUETools
   database are asked.
2. **Discogs is searched as TagMender searches it**: your copy's barcodes, then
   its catalogue numbers (with the artist, then the label), then the title,
   then the master's other versions; plus every Discogs release MusicBrainz
   links to.
3. **Every candidate is scored by TagMender's own scorer** — track count and
   lengths, title and artist, your disc ID, barcode, catalogue number, year,
   country, label, format, packaging, rip date — and TagMender decides whether
   it is sure.
4. **The Discogs release is applied on its own only when:**

   | | |
   | --- | --- |
   | **Proven** | TagMender is sure *and* your copy proves the pick: your disc ID, your barcode or your catalogue number, with no other pressing proven as strongly (a disc ID beats a barcode, a barcode a catalogue number; a number two pressings share proves neither) |
   | **Matrix on your disc** | A matrix / runout code Discogs lists for one candidate is printed on your scans (the disc scan: *SHWCD 14120201*), no other candidate's is, and it fits your files — proof of the pressing, a bootleg's too |
   | **Official over bootleg** | Your barcode / catalogue number proves an official release and an unofficial copy of it equally (*Homebrew 6*: the US CD and a Russian bootleg print the same codes), and your scans show nothing of the bootleg's own (its matrix): the official release is taken |
   | **Only one proven** | Your disc ID or barcode is on exactly one candidate, it fits every track, its artist and title are the album's, and nothing of your copy is against it — even when TagMender's overall confidence is under 90% (five pressings of one album at 82%, one of them with your exact disc ID). A release titled as your album *with a subtitle* counts (*Mothballs* → *Mothballs - Groups & Sessions 64-69*) when half its track titles agree — a leading "Group - " in yours aside — or half its lengths |
   | **Linked** | MusicBrainz links that Discogs release to the release Picard matched, and nothing of your copy is against it |
   | **Same as MusicBrainz** | It carries the matched MusicBrainz release's barcode (or its catalogue number and year), and nothing of your copy is against it |
   | **Printed on your scans** | Several pressings carry what your copy proves (one barcode on a 1994 and a 1999 run), and only one of them lists a mark your scans print: a copyright line (*"© 1994 Movieplay S.A."*), a rights society (SPA, MCPS, GEMA …) or a matrix code. If a mark another pressing lists is printed too, you are asked |
   | **Only one unopposed** | Several pressings carry your barcode or catalogue number, and only one has nothing of your copy against it, the country your copy names telling them apart: printed on your scans for it (*"Made in the EU"* on a *UK & Europe* pressing; the Taiwan, Brazil and Mexico runs of the same barcode ruled out), or against every other (*Germany* in the folder name: the *Europe* CD, not the *Russia* one). Under **"…take the most likely"** |
   | **No code printed** | Your back cover was scanned and read whole, no barcode is on it or in your tags, and of the pressings that fit only one lists neither a barcode nor a catalogue number (a codeless promo-style CD, not the Japanese or reissue pressings that print theirs). Under **"…take the most likely"** |
   | **Most likely** | Several pressings carry what your copy proves and nothing printed tells them apart, but TagMender scores one clearly highest (at least 90%, a point or more ahead): its year, country, label and track lengths fit best. The others are named in the log. Turn off with **"When several pressings share my proof, take the most likely"** |

   An unofficial release (a bootleg) is taken only when no official release
   carries what proves it (TagMender's rule: bootlegs copy official barcodes).

   **Picard matched another pressing.** When the disc ID in your rip log or
   cue sheet is on one *other* MusicBrainz release than Picard matched (Picard
   took the vinyl, you ripped the CD), your files are moved to that release —
   as Picard's own disc lookup would put them — and the album left empty is
   removed; the right release then loads and is looked up afresh, so its
   media, barcode and Grouping are your copy's too. On several releases the one
   whose barcode is yours, or whose catalogue number is printed on your scans,
   is taken; failing that (under **"…take the most likely"**) the one CD among
   them with the matched release's catalogue number (PEL 350 → *PEL 350CD*, not
   *PEL 349*). A copy of several discs goes only to a release that has every
   one of your disc IDs, each on a medium of its own (*Yellowjackets — Mint
   Jam*, 2 CDs: both disc IDs are on the 2001 and the 2002 release; your
   scans' barcode 053361306526 is the 2002 one's). When none of them can be
   told apart you are never asked: what your copy proves on Discogs decides,
   as it would with no disc ID. Turn off with **"Move my
   files to the MusicBrainz release my disc ID is on"**.

   **The MusicBrainz release of your pressing.** When your copy proves a
   Discogs release (barcode, disc ID, matrix) that the release Picard matched
   does not link to, MusicBrainz is asked which release links to it — or,
   proven by barcode, which one release has your barcode. When that is
   another release, your files move there (same option). *Jacqueline du Pré —
   The Great Cello Concertos*: Picard matched the 2024 download; your scans'
   barcode is the 2025 SACD box. Each file goes to its own track by its disc
   and track number — the tags, else "Disc 2" and "07 …" — and a hybrid SACD
   listed as CD and SACD layers (8 media for 4 discs) takes your hi-res files
   on its SACD layers, a 16/44.1 rip on its CD layers (TagMender's MED-22).
   When a disc does not fit that way, Picard's own matching places them.

   **Scans first.** A folder with scans of the physical copy (a back cover,
   tray, disc, obi, booklet) always has them read before anything is decided:
   a disc ID is the same on every pressing cut from one master, and the
   barcode, catalogue number and matrix on your scans are what tell them apart
   (Yuka & Chronoship - *Ship*: your disc ID on the UK CD, the Japanese obi
   and matrix on your scans). Only a folder without such scans is decided from
   what costs no OCR - the rip log, disc ID, cue sheet, folder name, tags and
   notes - at once, when your exact disc ID proves the pressing.

   **Read again, harder.** When the first reading leaves the pressing
   undecided, the scans — and the cover art embedded in your files — are read
   again: every page in all four turns, its small print in tiles, barcodes
   enlarged and thresholded, the barcode's digits even when your tags carry
   one. Then it is decided again.

   **A download's entries.** Discogs often lists one download once per
   format (MP3, FLAC, ALAC). An MP3-only entry is not your lossless files; of
   the lossless entries, all lossless files count the same: the one in your
   files' own format, else the one MusicBrainz links, else Discogs' first.

   **Nothing waits for you.** When no pressing is proven - every Discogs entry
   is one your copy rules out (only an MP3 download, for a CD rip), or nothing
   tells the pressings apart - the album still gets every tag that is not the
   pressing's: credits, performers, producer, engineers, mixer, composer,
   lyricist, genres, styles, the master and original year, from the Discogs
   release of the album that fits your files best (every track; nothing of your
   copy against it first, then TagMender's confidence). The pressing's own tags
   - catalogue number, label, barcode, country, release date, the Discogs
   release ID - are not written from it; MusicBrainz's stay unless your copy
   says they are another pressing's, and Media is what your copy is. The album
   gets **discogs_pressing=unproven**, so you can find such albums; **Search
   Discogs…** chooses the pressing later, and takes the mark off. MusicBrainz's
   credits and the web sources fill the rest.

   **Vinyl rips told by more names** (TagMender 0.8.98). A folder naming PBTHAL, who
   rips records only, is a vinyl rip even when its 16/44.1 version is cut to whole CD
   sectors; an album folder that says nothing, in a folder named "[LP]" or "Vinyl", is
   a vinyl rip; and a CD table of contents never fits hi-res audio (fre:ac writes one
   from the cue sheet of a 24/192 vinyl image: a disc ID of no disc). A matrix read on
   your scans proves its pressing also when another country's pressing, cut at the same
   studio, shares part of it and your scans rule that one out ("Made in U.S.A.").

   **Your choice stands.** An album you tag yourself with **Search Discogs…**
   (or the picker) keeps what you chose: its own automatic lookup - which may
   still be waiting its turn behind other albums' scans when you choose - stops
   there, writes nothing over it, and does not read your scans for nothing.

   **One album of several on a release.** When the Discogs release holds more
   than the album Picard matched — a "two on one" CD (*Beginnings / Tomorrow*)
   whose title has the album's as one of its parts, with more tracks — only
   its pressing is written (date, country, label, catalogue number, barcode,
   media, genre, the Discogs links). The album's own title, artists, original
   date, credits and track titles stay those of the album Picard matched.
   When the release is **all** your files — as many as its tracks, their
   titles agreeing in order (the 21 files of *Beginnings / Tomorrow* Picard
   matched to the 9-track *Beginnings*) — they leave that album for a cluster
   of their own and are tagged as the release: its title, artists (each
   track its own half's), track numbers, disc and pressing; the emptied album
   is removed, and you save them from the cluster. Unmatched files that are
   only the release's *other* album are tagged as that part, in a cluster of
   their own (not looked up on MusicBrainz: an album of that name may be
   another track list).
   Such a cluster sits in the left pane because MusicBrainz has no release
   for it, and only MusicBrainz releases go in the right pane. **Lookup** and
   **Scan** leave it, and the files in it, alone: they would match the files
   back to the MusicBrainz album they were taken out of. The status bar says
   so; select the cluster and **Save**.

   A folder with a CD rip log is never marked *Vinyl Rip* or *Tape Rip*
   because the MusicBrainz release Picard matched is an LP or cassette — nor
   is one whose lossless files are whole CD sectors (16-bit/44.1 kHz, every
   track a whole number of 588-sample sectors: a CD rip, log kept or not),
   unless the folder, or the one it is in, says vinyl (PBTHAL cuts his LP rips
   to sectors). *Yellowjackets — Samurai Samba*: Picard matched the 1985 LP;
   the folder had no log, only a CD scan. When a later proof shows your copy
   is a CD or a download, the rip's edition in **albumversion** and its
   "Vinyl rip: …" comment line go too, not only the Album title's bracket.

   A 12–13 digit "catalogue number" one digit off your decoded barcode, and no
   valid barcode itself, is a misread or mistyped barcode: it is not held
   against every pressing. Discogs' compound countries (*UK & Europe*) count as
   Europe.

5. **Otherwise, only if you ask for it.** With **"Ask me when the pressing is
   not proven"** on (off by default since 0.15.0), the release picker opens with TagMender's
   candidates, best first — what your copy proves first (*Proven (disc ID)*,
   *Proven (barcode)*, *Proven (cat. no.)*), a pressing your copy is against
   last (*Doubtful*). It shows each release's **barcode**, and its **Search
   Discogs** box adds releases to the list: type a barcode, a catalogue
   number, or artist and title words. Its Match column shows TagMender's confidence and
   every clue for and against (*"Proven: 100% | for: disc ID (track positions
   of the CD) matches; label Century Media, 77219-2 in the tags"*). Pickers
   open one album at a time and do not block Picard. Off, nothing waits for
   you (above).

Your disc ID on a *different* MusicBrainz release than the one Picard matched
moves the files there when it is one release; on several, the album is treated
as unproven (or asks you, with the option on).

When your copy says nothing of its pressing, the plugin behaves as before: the
MusicBrainz link, or a search by MusicBrainz's barcode and catalogue number.

An automatic look-up makes at most 15 Discogs requests (searches and
releases; repeats come from the cache, which is kept on disk beside the OCR
cache, `discogs-responses.sqlite`: releases, masters and artists for 7 days,
searches and a master's versions for 1, a "not found" for a day, errors never;
at most 200 MB, the least recently used dropped first). Picard sends them one a second, which
is Discogs' limit, and albums are looked up one at a time on the plugin's own
thread, so a large batch takes a while but never slows Picard down. The
troubleshooting log (detailed) lists every candidate with its score and clues.

Discogs' answers are reused for up to 7 days, across restarts; Options →
Clear cache forgets them all.

**Search Discogs…** is pre-filled with your copy's barcode, catalogue number
and pressing year.

A disc ID counts only when its TOC has three tracks or more: a one- or
two-track disc ID, or a single-file image read as one track, is just "a CD
this long". The folder is never read when the album's files are spread over a
folder holding other albums (an artist's or library folder), and nothing in
it is changed. Switch it off under **Options → Plugins → Discogs Enrichment →
"Read the album folder for which pressing you own"**.

### Reading your scans (OCR)

The scans are read as TagMender reads them, by `discogs_ocr_helper.py` on
**your system's Python** — Picard's Flatpak has no Pillow, zbar or tesseract.
Install, on the system (not in Picard):

```bash
sudo apt install tesseract-ocr python3-pil python3-pyzbar python3-numpy poppler-utils
# more languages are read when their packs are installed, e.g. tesseract-ocr-jpn
```

`tesseract-ocr` and `python3-pil` are needed; without `python3-pyzbar` no
barcode is decoded, without `python3-numpy` the digit band and disc rings are
not read, without `poppler-utils` a PDF's own text is not.

**Flatpak Picard** must be allowed to start the helper on your system, once:

```bash
flatpak override --user --talk-name=org.freedesktop.Flatpak org.musicbrainz.Picard
```

then restart Picard. The plugin then runs `flatpak-spawn --host python3 …`.

Up to 15 scans an album are read, the likeliest to carry a code first
(the back, tray, disc and obi before the booklet). Each is read once — a full
set takes a minute or two the first time — and kept in a cache
(`~/.var/app/org.musicbrainz.Picard/cache/discogs-enrichment/ocr.sqlite` for
the Flatpak). A page tesseract reads poorly as a whole (a busy back cover:
a barcode, a grey panel, columns of credits) is read again in tiles, smoothed
and enlarged, for its small print — the copyright line at its foot. Cover
art embedded in your audio files is read as a scan. When that first reading
leaves the pressing undecided and read no code at all (no barcode, catalogue
number or matrix), everything is read again, harder (see above), and cached
too; when it read codes, reading harder tells no more and is skipped. A barcode
decoded off a scan is your copy's own, as a tag would be; the codes printed on the scans are searched too, and the page text is
scored against every candidate. Nothing is sent anywhere.

While OCR is unavailable, **every look-up says so** in the log and Picard's
status bar, naming what is missing. Switch it off under **"Read my scans and
PDF booklets (OCR)"**.

---

### When your copy cannot be told from other pressings

Nothing is ever asked. When your copy fits several pressings equally, or none
is proven:

- **Album-wide tags** (credits, genres, styles, master, original year) come
  from a Discogs release of *your* album: the same artist (never another
  artist's album of the same title), a pressing your copy proves first, and
  what rules a pressing out — its format, its barcode — never makes it another
  album. An edition your copy holds every track of, plus bonus tracks, counts
  (*Tame Impala — Innerspeaker [2021 Remaster]*); each file gets its own
  track's credits by title, and a bonus track no release lists gets none.
- **Pressing tags all the tied pressings share** — label, catalogue number,
  country, barcode, medium, year — are written as yours, whichever it is
  (*Yellowjackets — Mirage à trois*: two US CDs, both 9 23813-2).
- **A catalogue number many pressings carry proves none of them**
  (*Creedence Clearwater Revival — Willy And The Poor Boys*: LBS 83338 on some
  twenty LPs of the UK, Sweden, Denmark and India).
- **Your own barcode**, decoded off your scans, is always written, as digits.

## Your copy and editions

What your copy is, written where a player shows it — TagMender's rules
(`tm_editions.py`, `tm_marks.py`, `tm_vinylrip.py`, generated from its
`naming.py`, `marks.py` and `vinylrip.py`). Under **Options → Plugins →
Discogs Enrichment → Your copy and editions**:

| Option | Default | What it does |
| --- | --- | --- |
| **Edition in the Album tag** | Off | *Nightfall [2004 Remaster]*, *25 [2015 Vinyl Rip]*, *Brave [1999 SACD]*, *[HD]*. SACD, DVD-Audio, Blu-ray and vinyl or tape rips always; a CD or download only as a newer remaster or reissue (its date later than the first release's) or by the name it calls itself (*[2023 Deluxe Edition]*). The original CD or download has none; a bootleg is no remaster. A *(Remastered)* the title carries gives way. "Edition" alone: *[Remaster]*. A vinyl rip names the rip whatever this option says, as TagMender does (VIN-12): *Jet Lag [1977 Vinyl Rip AlfredoCatalani 7E-1101]* - the pressing's year, the ripper, the pressing's catalogue number, "ripped YEAR" when known; *[Vinyl Rip AlfredoCatalani]* while the pressing is not proven yours |
| **ALBUMVERSION and RELEASECOMMENT** | On | With the edition: ALBUMVERSION holds it, RELEASECOMMENT MusicBrainz's disambiguation — for LMS and other media servers |
| **Mark HD audio, vinyl and tape rips in Grouping** | On | *HD Audio* (above 16 bits or 44.1 kHz, DSD too), *Vinyl Rip*, *Tape Rip* — only where your files have no Grouping of their own on disk. *Vinyl Rip* when the release is on vinyl, the folder name says so, or your copy does (a needle-drop picture, the ripper's notes, an album tag "[Vinyl Rip 24bit 96khz]"; never over a CD rip log). A mark follows the copy: *HD Audio* becomes *Vinyl Rip* when Discogs shows an LP |
| **A vinyl rip's details in the comment** | On | *Vinyl rip: PBTHAL · 24-bit/96 kHz · ripped 2012 · turntable*, from the folder name and its notes, beside what the comment says |
| **Remove the files' comments** | Off | A ripper's or shop's note is taken off (the vinyl rip line stays) |
| **Single-artist compilations** | Off | A best-of (release type Compilation) is flagged COMPILATION too |
| **ITUNESCOMPILATION and COMP** | Off | In FLAC, Ogg, Opus, APE and WavPack files of a compilation (ID3 and MP4 have their own flag) |
| **Grouping "Compilation"** | Off | Where your files have no Grouping of their own; it comes before a copy's mark |
| **Genres: at most** | 5 | Per album; 0 for no limit. With **your own genre names** (`funeral doom metal = Doom Metal`) |
| **Time-synced lyrics as .lrc** | Off | `01 Track.lrc` beside the track when it is saved, never over one that is there |

**What your copy was made from** decides, never the format of the release
Picard matched (`discogs_kind.py`): a record (TagMender's VIN-10: the folder
name, the ripper's notes, sides), a CD (a rip log with the disc's table of
contents), a tape (the folder name) or a shop's download (*[WEB]* or a shop in
the folder name, or UPC, ISRC and the explicit flag in every file's tags, as
deemix, streamrip and the shops' apps write them). A download matched to the
only release MusicBrainz has, a cassette, is no *Tape Rip*; and a Discogs
release of another format than your copy is never written to it unless your
copy proves it (barcode, disc ID): not the CD MusicBrainz links when your
folder is a vinyl rip, not even at load.

The files are measured (bit depth, rate) and the folder's rip notes read off
Picard's main thread, and everything is written again when Discogs writes its
tags or a file joins its track, so the edition follows the release finally
chosen. Picard's own **Various artists** name (Options → Metadata) stays
Picard's.

## Album artist

The album artist is filed as TagMender files it (its `album_artist.py`,
copied as `tm_album_artist.py`); the **Artist** tags always keep the credit
as it is. Under **Options → Plugins → Discogs Enrichment → Album artist**:

| Option | What it does |
| --- | --- |
| **Lead artist only** (on) | A joint credit's first artist is the album artist: *Thomas Strønen & Time Is a Blind Guide* → *Thomas Strønen*. A collaboration of equals (*Calexico and Iron & Wine*), various artists and classical albums are kept whole |
| **Bands named after a member** (on) | *The Jimi Hendrix Experience*, *Pat Metheny Group*, *Steve Morse Band*, *Tom Petty and the Heartbreakers* → that member — only when MusicBrainz (else Discogs) lists that person as a member. *Deep Purple* and *The Marshall Tucker Band* stay |
| **Your own album artists** | `Credit = Album artist` lines over both rules (`Dregs = Dixie Dregs`); `Ben Folds Five = Ben Folds Five` keeps one as credited |

The album artist's sort name and MusicBrainz ID follow the member's; one not
known is removed rather than left naming the band. The band's members are
asked of MusicBrainz once a session; when MusicBrainz cannot be reached the
album artist is left as it is. It is chosen when MusicBrainz matches the
album and again after Discogs writes its own credit, so your file-naming
script (`%albumartist%`) files the album under the member.

## Web sources

Off by default: **Options → Plugins → Discogs Enrichment → Web sources**.
They are TagMender's (`web_tag`), plus VGMdb and LRCLIB:

| Source | Through | What it is good for |
| --- | --- | --- |
| Deezer, iTunes | their public catalogue APIs | genres, front covers (iTunes up to 3000 px) |
| Bandcamp | Bandcamp's own search, and the album data its pages publish for search engines | independent releases, their tags as genres |
| Wikipedia | the MediaWiki API (infobox and track listing) | genres of older and well-known albums |
| VGMdb | [vgmdb.info](https://vgmdb.info)'s JSON | game and anime soundtracks, Japanese releases: composer, arranger and lyricist credits, scans |
| LRCLIB | [lrclib.net](https://lrclib.net)'s API | lyrics |

**The proof.** A web album is used only when TagMender's matcher is sure of
it: artist, title, track count and every track's length fit your files (or,
before the files are attached, the matched MusicBrainz release). The sources
are asked in the order you list them, and the first that proves the album is
used.

**What it fills.** On an album MusicBrainz matched: only tags nothing else
gave — the genre, and VGMdb's composer, arranger and lyricist. Never a
pressing's label, barcode or catalogue number (a shop's album is the album,
not your pressing). When Discogs later supplies a tag the web filled, Discogs'
value replaces it.

**Cover art.** A provider named **"Web (Deezer, iTunes, Bandcamp, VGMdb)"**
offers the proven album's front cover (VGMdb's back and booklet scans too,
with the art scope set to more than the front). Enable it, and place it,
under **Options → Cover Art**; like every provider it runs only while no
earlier one found a front cover.

**Lyrics** ("Lyrics from LRCLIB, where a track has none"): LRCLIB's lyrics
for that very track — its artist and title, and its length within two seconds
of yours (a live version is another recording). Plain lyrics, or LRC
time-synced ones with "Prefer time-synced lyrics".

**Albums no database has.** Right-click a cluster MusicBrainz finds nothing
for → **Tag from the web…**: the first source that proves the album gives
album, album artist, track artists, titles, numbers, date and genre (a shop's
barcode only when your copy is that download), after you confirm. Save in
Picard to keep them.

No search engine's page is read, nor any site whose terms forbid automated
reading; every request goes through Picard's web service, one a second per
site. *vgmdb.info* depends on VGMdb.net, which now sits behind Cloudflare, so
it may be unreachable; it is then skipped and the troubleshooting log says so.

---

## Troubleshooting

**"Failed to update the plugin … has uncommitted changes".** Files in the
installed copy were edited or replaced by hand. Run `./install.sh --repair`
(it backs the edits up first), or in Picard choose Update and accept
"Discard changes" if `picard-cli` asks. `./install.sh --status` shows what was
changed.

**The plugin does not appear in Options → Plugins.** Install it again through
Picard (Option 1) or `./install.sh`, then enable it and restart Picard.

**No Discogs data appears.** Check the token is set, and that the tag source
is not "MusicBrainz only".

**No cover art.** Discogs serves images only to authenticated requests, so a
token is required. Also check **Options → Cover Art**: newly registered
providers are added disabled, at the bottom of the list.

**Anything else.** Turn the log up to detailed in the plugin settings,
reproduce the problem, then save the log from the same page. The token is
redacted from it.

---

## Development

Install from your working copy once, then commit and update; never edit the
installed copy:

```bash
./install.sh --local      # Picard now tracks this folder's git history
# edit, then:
git commit -am "…"
./install.sh --update     # Picard fast-forwards to your commit; restart Picard
git push                  # when you are happy with it
```

Only committed work is installed. `./install.sh` (without `--local`) switches
back to the GitHub source; settings are kept either way.

Pure logic lives in `discogs_mapping.py`, `discogs_evidence.py` and
`discogs_decide.py` with no Qt
or Picard imports, so it can be tested directly (`python3 tests/test_*.py`).

`tm_match_core.py`, `tm_readers.py`, `tm_ocr.py`, `tm_web.py`, `tm_album_artist.py`, `tm_album_artist_deps.py`, `tm_editions.py`, `tm_marks.py`, `tm_vinylrip.py`, `tm_credits_map.py` and `tm_ocr_order.json` are
**generated** from a
[TagMender](https://github.com/herculepirate/tagmender) checkout by
`tools/vendor_tagmender.py`: its pressing scorer verbatim, and the folder
reader (`read_album`) with every reader it reaches, and its scan reading
(run by the OCR helper, outside Picard). Never edit them; change
TagMender and run the tool again. `tests/test_vendored.py` fails when they are
behind TagMender. `tools/library_check.py ~/Music [--ocr] [--decide]` shows, outside Picard,
what the plugin reads of every album in a folder and (with `--decide`, over
the network, cached) what it would decide; nothing is changed or tagged.
`discogs_runtime.py` holds the late-bound `api`
object: `enable(api)` binds it once and the rest of the plugin imports `log`
and `settings` from there, rather than threading the api through every call.

```
MANIFEST.toml            plugin metadata (uuid, name, api version)
__init__.py              enable()/disable(), actions, options page
discogs_runtime.py       late-bound api: settings + logging
discogs_mapping.py       pure logic — field mapping, merge modes, scoring
discogs_evidence.py      pure logic — your copy's evidence from the album folder
discogs_decide.py        pure logic — TagMender's verdict on the Discogs release
discogs_http_bridge.py   TagMender's synchronous http over Picard's web service
tm_match_core.py         generated from TagMender: pressing scorer, code rules
tm_readers.py            generated from TagMender: folder, rip log, cue readers
tm_ocr.py, tm_ocr_order.json  generated from TagMender: scan and document reading
discogs_ocr_helper.py    reads the scans on your system's Python; prints JSON
discogs_ocr_bridge.py    starts the helper (flatpak-spawn --host in a Flatpak)
discogs_ocr.py           pure logic — what the scans read, added as TagMender adds it
tm_web.py                generated from TagMender: web sources (web_tag)
tm_album_artist*.py      generated from TagMender: album_artist.py, as it is
tm_editions.py           generated from TagMender: naming.edition (ED-1..7)
tm_marks.py, tm_vinylrip.py  generated from TagMender: marks.py, vinylrip.py
tm_credits_map.py        generated from TagMender: credits_map.py, the credit role tables
                         (`tools/vendor_tagmender.py --only tm_credits_map.py`)
discogs_mb_credits.py    the MusicBrainz credits Picard leaves out, added (tm_credits_map)
discogs_web.py           pure logic — web sources, VGMdb, LRCLIB, the proof
discogs_webenrich.py     web sources in Picard: fills, lyrics, cover art, cluster action
discogs_albumartist.py   the album artist as TagMender files it (tm_album_artist.py)
discogs_copy.py          edition, Grouping marks, vinyl rip comment, compilations, genres, .lrc
tools/vendor_tagmender.py  regenerates the tm_* files
tools/library_check.py   what the plugin reads and decides, over a music folder
discogs_client.py        Discogs API over Picard's web service
discogs_*_dialog.py      release picker, search, disc mapping, preview
discogs_coverart.py      cover art provider
discogs_logging.py       size-capped troubleshooting log
```

## Licence

GPL-2.0-or-later. See `MANIFEST.toml`.
