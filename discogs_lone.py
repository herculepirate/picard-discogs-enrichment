"""REC-10 in Picard: a file TagMender tagged that holds a MusicBrainz recording ID and no release
ID is never filed by Picard as a standalone recording. Picard places a loaded file by its IDs
(tagger._file_loaded: a recording ID alone sends it to "[standalone recordings]", whose name
saving would then write as its album) - after the plugins' file post-load processors. So the
lone recording ID is set aside there (Metadata.unset: never marked deleted - a deleted tag stays
deleted when the file later joins a release's track, File.copy_metadata, and the release's own
recording ID would be lost), before Picard places the file: it is clustered with its album as
an untagged one, and matched to a release it gets that release's IDs. Only files carrying
TagMender's mark (TAGMENDER: an ID3 TXXX keeps its upper case in Picard); any other file is
left as Picard has always loaded it. Picard reads the first value of each ID: so does this."""
from __future__ import annotations

import re

_MBID = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$', re.I)


def _values(metadata, name: str) -> list:
    try:
        return [str(v).strip() for v in metadata.getall(name) or () if str(v).strip()]
    except Exception:
        return []


def _first(metadata, name: str) -> str:
    try:
        got = metadata.getall(name) or ()
    except Exception:
        return ''
    return str(got[0]).strip() if got else ''


def lone_recording(metadata) -> bool:
    """Whether METADATA (a file's, as Picard loaded it) is TagMender's file whose first recording
    ID is valid and first release ID is not (as tagger._file_loaded reads them)."""
    if not (_values(metadata, 'tagmender') or _values(metadata, 'TAGMENDER')):
        return False
    if _MBID.match(_first(metadata, 'musicbrainz_albumid')):
        return False
    return bool(_MBID.match(_first(metadata, 'musicbrainz_recordingid')))


def drop_lone_recording(api, file) -> None:
    """Picard file post-load processor (see the module's note)."""
    try:
        metadata = file.metadata
        if lone_recording(metadata):
            metadata.unset('musicbrainz_recordingid')
            try:
                api.logger.info('Discogs Enrichment: %s has a recording ID and no release ID (TagMender); '
                                'not filed as a standalone recording - clustered with its album', getattr(file, 'filename', ''))
            except Exception:
                pass
    except Exception:            # (never stops a file loading)
        pass
