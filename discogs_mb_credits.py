"""CRD-5: every MusicBrainz credit of a release and its recordings, as TagMender writes it.

Picard writes the credits of its own role table (producer, engineer, composer, performers ...)
and leaves the rest out: recording and mastering engineers, liner notes, design, photography,
art direction, (P) and (C), a work's publisher, its ISWC (kept hidden as ~iswc), a work's
movement, where and when a recording was made. This module adds those from the relationships
Picard has already fetched for the album - no request of its own - with TagMender's own table
(tm_credits_map, vendored from TagMender's credits_map.py), so the plugin and TagMender write
the same tags.

The track relationships come only when Picard asks for them: Options > Metadata > "Use track
and release relationships" (track_ars, off in Picard by default) and "Use release
relationships" (release_ars). relationship_warning() says what is missing when one is off.
Where a recording was recorded, mixed or mastered needs place relationships, which Picard does
not ask for: those credits come where Picard's answer holds them (TagMender asks for them).
"""
from __future__ import annotations

try:                                   # inside Picard: part of the plugin package
    from . import tm_credits_map as cm
except ImportError:                    # loaded on its own (tests)
    import tm_credits_map as cm


def picard_name_of(config=None):
    """An artist relationship's (name, sort name) as Picard names it (its translation and
    "standardize artist names" settings), else the artist's own name (outside Picard)."""
    try:
        from picard.mbjson import (_select_sort_name_from_aliases, _translate_artist_node,
                                   should_standardize_artist_name)
    except Exception:
        return cm.plain_name

    def name_of(rel):
        artist = rel.get('artist') or {}
        try:
            alias = _translate_artist_node(artist, config=config)
            name, sort = alias.name, alias.sort_name
            credited = rel.get('target-credit')
            if name == artist.get('name') and credited and credited != artist.get('name'):
                mode = config.setting['standardize_artist_names'] if config is not None else None
                if mode is not None and not should_standardize_artist_name(mode, credited, artist):
                    name, sort = credited, _select_sort_name_from_aliases(artist, credited, config=config)
            return name or artist.get('name') or '', sort or name or ''
        except Exception:
            return cm.plain_name(rel)
    return name_of


def release_extras(release_node, name_of=cm.plain_name) -> dict:
    """The credits of a release (and its release group) Picard leaves out: {tag: [values]}."""
    if not isinstance(release_node, dict):
        return {}
    m: dict = {}
    cm.walk((release_node.get('release-group') or {}).get('relations'), m, name_of=name_of, only_extra=True)
    cm.walk(release_node.get('relations'), m, name_of=name_of, only_extra=True)
    return {k: v for k, v in m.items() if v and not k.startswith('~')}


def track_extras(track_node, name_of=cm.plain_name) -> dict:
    """The credits of a track's recording and its works Picard leaves out: {tag: [values]}."""
    rec = (track_node or {}).get('recording') if isinstance(track_node, dict) else None
    if not isinstance(rec, dict):
        return {}
    return cm.credit_tags(rec.get('relations'), name_of=name_of, only_extra=True)


def release_credits(rels, name_of=cm.plain_name) -> dict:
    """Every credit of a relationship list - Picard's roles and the rest - as TagMender maps it
    (another release's credits, added to the album: _apply_mb_pool)."""
    return cm.credit_tags(rels, name_of=name_of)


def add_to(metadata, tags: dict) -> list:
    """Each value added to Picard's Metadata where it is not there yet; the tags added to."""
    added = []
    for k, values in (tags or {}).items():
        before = list(metadata.getall(k))
        for v in values:
            if v not in before:
                metadata.add_unique(k, v)
        if list(metadata.getall(k)) != before:
            added.append(k)
    return added


def relationship_warning(release_ars, track_ars) -> str:
    """What Picard's relationship settings keep from the album's credits, or ""."""
    if release_ars and track_ars:
        return ''
    off = []
    if not release_ars:
        off.append('"Use release relationships" is off: the album\'s producer, engineers, liner notes, '
                   'design, photography, (P) and (C) are not written')
    if not track_ars:
        off.append('"Use track relationships" is off: the tracks\' performers, composer, lyricist, '
                   'arranger, conductor, work, ISWC and publisher are not written')
    return ('Picard\'s Options > Metadata: ' + '; '.join(off) +
            '. Turn them on for every credit of the release and its recordings (TagMender reads them).')
