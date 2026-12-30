"""Audio-Metadaten lesen via mutagen.

Tracker-Formate (MOD, S3M, XM) und SID-Dateien werden nicht von mutagen
unterstuetzt. Deren Metadaten werden direkt aus dem Datei-Header gelesen.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from ..domain.models import AudioTrack
from .replay_gain import read_replay_gain

logger = logging.getLogger(__name__)

# Formate mit Header-Metadaten (kein mutagen-Support)
_TRACKER_EXTENSIONS = {".mod", ".s3m", ".xm"}
_HEADER_EXTENSIONS = {".mod", ".s3m", ".xm", ".sid"}

# Trennzeichen fuer "Artist — Title" in Metadaten-Titeln
_TITLE_SEPARATORS = re.compile(r"\s*[\u2014\u2013]\s*|\s+[-–—]+\s+")

# Dateiname-Patterns: {NUM}. {ARTIST} - {TITLE}  /  {NUM} - {ARTIST} - {TITLE}
_FN_NUMBERED_DOT = re.compile(r"^\d{1,3}\.\s*(.+?)\s+-\s+(.+)$")
_FN_NUMBERED_DASH = re.compile(r"^\d{1,3}\s+-\s+(.+?)\s+-\s+(.+)$")
# {ARTIST} - {TITLE}
_FN_ARTIST_TITLE = re.compile(r"^(.+?)\s+-\s+(.+)$")
# lowercase-dash: {num}-{artist}-{title}[-{suffix}]  (z.B. 101-2pac-white_mans_world-cms)
_FN_LOWER_DASH = re.compile(r"^\d+-([^-]+)-(.+?)(?:-[a-z]{2,4})?$", re.IGNORECASE)


def _parse_title_tag(title: str) -> tuple[str, str]:
    """Versucht Artist und Titel aus einem kombinierten Title-Tag zu extrahieren.

    Manche Dateien haben den Title-Tag im Format "Artist — Title".
    Returns: (artist, title) oder ("", "") wenn kein Muster erkannt.
    """
    parts = _TITLE_SEPARATORS.split(title, maxsplit=1)
    if len(parts) == 2 and parts[0].strip() and parts[1].strip():
        return parts[0].strip(), parts[1].strip()
    return "", ""


def _parse_filename(path: Path) -> tuple[str, str]:
    """Extrahiert Artist und Titel aus dem Dateinamen (Fallback).

    Erkennt Muster wie:
    - "001. Geto Boys - Mind Playin' Tricks.mp3"
    - "13 - Colin Blunstone - I Don't Believe In Miracles.mp3"
    - "2Pac - Can't c me.mp3"
    - "101-2pac-white_mans_world-cms"
    - "the-association-never-my-love.mp3"

    Als letzten Fallback: Ordnername als Artist, Dateiname als Titel.
    """
    stem = path.stem

    # Pattern 1: "001. Artist - Title"
    m = _FN_NUMBERED_DOT.match(stem)
    if m:
        return m.group(1).strip(), m.group(2).strip()

    # Pattern 2: "13 - Artist - Title"
    m = _FN_NUMBERED_DASH.match(stem)
    if m:
        return m.group(1).strip(), m.group(2).strip()

    # Pattern 3: "Artist - Title"
    m = _FN_ARTIST_TITLE.match(stem)
    if m:
        return m.group(1).strip(), m.group(2).strip()

    # Pattern 4: lowercase-dash "101-2pac-white_mans_world-cms"
    m = _FN_LOWER_DASH.match(stem)
    if m:
        artist = m.group(1).replace("_", " ").replace("-", " ").title()
        title = m.group(2).replace("_", " ").replace("-", " ").title()
        return artist, title

    # Fallback: Ordnername als Artist-Hint
    parent_name = path.parent.name
    if parent_name and parent_name != path.anchor:
        return parent_name, stem.replace("_", " ").replace("-", " ").strip()

    return "", stem


def _read_header_title(path: Path) -> str:
    """Liest den Song-Titel aus dem Header einer Tracker-/SID-Datei."""
    try:
        ext = path.suffix.lower()
        with open(path, "rb") as f:
            if ext == ".mod":
                # MOD: Bytes 0-19 = Song-Titel (ASCII, null-padded)
                raw = f.read(20)
            elif ext == ".s3m":
                # S3M: Bytes 0-27 = Song-Name (ASCII, null-padded)
                raw = f.read(28)
            elif ext == ".xm":
                # XM: Bytes 17-36 = Modul-Name (nach "Extended Module: " Header)
                header = f.read(37)
                raw = header[17:37] if len(header) >= 37 else b""
            elif ext == ".sid":
                # PSID/RSID: Bytes 0x16-0x35 = Name (32 Bytes, ASCII)
                header = f.read(0x36)
                raw = header[0x16:0x36] if len(header) >= 0x36 else b""
            else:
                return ""
            return _decode_header(raw)
    except Exception:
        return ""


def _decode_header(raw: bytes) -> str:
    """Text aus einem Header-Feld fester Laenge.

    Hinter dem ersten Nullbyte steht bei alten Modulen Speichermuell. Die Felder
    sind Latin-1 (SID-Spezifikation), ASCII machte aus jedem Umlaut ein Fragezeichen.
    """
    text = raw.split(b"\x00", 1)[0].decode("latin-1")
    return "".join(char for char in text if char.isprintable()).strip()


def _read_sid_artist(path: Path) -> str:
    """Liest den Artist aus dem SID-Header."""
    try:
        with open(path, "rb") as f:
            header = f.read(0x56)
            # PSID/RSID: Bytes 0x36-0x55 = Author (32 Bytes, ASCII)
            if len(header) >= 0x56:
                return _decode_header(header[0x36:0x56])
    except Exception:
        pass
    return ""


class MutagenMetadataReader:
    """MetadataReader-Implementation mit mutagen.

    Implementiert das MetadataReader-Protocol aus domain/protocols.py.
    Tracker-Formate (MOD/S3M/XM) liest es direkt aus dem Header.
    """

    def read(self, path: Path) -> AudioTrack:
        """Liest Metadaten einer Audio-Datei."""
        track = AudioTrack(path=path)

        # Dateigroesse und Aenderungsdatum lesen
        try:
            stat = path.stat()
            track.file_size_bytes = stat.st_size
            track.modified_date = datetime.fromtimestamp(
                stat.st_mtime,
                tz=UTC,
            ).isoformat()
        except OSError:
            pass

        # Tracker/SID-Formate: mutagen unterstuetzt diese nicht
        if path.suffix.lower() in _HEADER_EXTENSIONS:
            title = _read_header_title(path)
            if title:
                track.title = title
            if path.suffix.lower() == ".sid":
                artist = _read_sid_artist(path)
                if artist:
                    track.artist = artist
            return track

        try:
            from .mutagen_file import open_audio_file

            audio = open_audio_file(str(path))
            if audio is None:
                return track

            # Dauer
            if hasattr(audio, "info") and hasattr(audio.info, "length"):
                track.duration_seconds = audio.info.length or 0.0

            # Bitrate
            if hasattr(audio, "info") and hasattr(audio.info, "bitrate"):
                bitrate = audio.info.bitrate or 0
                track.bitrate_kbps = bitrate // 1000 if bitrate > 1000 else bitrate

            # Sample Rate
            if hasattr(audio, "info") and hasattr(audio.info, "sample_rate"):
                track.sample_rate = audio.info.sample_rate or 0

            track.replay_gain = read_replay_gain(audio)

            # Tags lesen (verschiedene Formate: Vorbis/FLAC, ID3, MP4/M4A)
            track.title = self._read_tag(audio, "title", "TIT2", "\u00a9nam")
            track.artist = self._read_tag(audio, "artist", "TPE1", "\u00a9ART")
            track.album = self._read_tag(audio, "album", "TALB", "\u00a9alb")

        except Exception:
            logger.debug("Metadaten konnten nicht gelesen werden: %s", path)

        # Fallback 1: Title-Tag enthaelt "Artist — Title" → aufteilen
        if track.title and not track.artist:
            parsed_artist, parsed_title = _parse_title_tag(track.title)
            if parsed_artist:
                track.artist = parsed_artist
                track.title = parsed_title

        # Fallback 2: Dateiname parsen wenn Artist oder Title fehlt
        if not track.artist or not track.title:
            fn_artist, fn_title = _parse_filename(path)
            if not track.artist and fn_artist:
                track.artist = fn_artist
            if not track.title and fn_title:
                track.title = fn_title

        return track

    def extract_cover_art(self, path: Path) -> bytes | None:
        """Extrahiert Cover-Art aus Audio-Datei oder Ordner.

        Reihenfolge: 1) Eingebettetes Cover aus Tags,
        2) Bilddatei im selben Ordner (cover.jpg, folder.jpg, front.jpg, ...).
        """
        # 1) Eingebettetes Cover aus Audio-Tags
        embedded = self._extract_embedded_cover(path)
        if embedded:
            return embedded

        # 2) Fallback: Bilddatei im Ordner
        return self._find_folder_cover(path.parent)

    def _extract_embedded_cover(self, path: Path) -> bytes | None:
        """Extrahiert Cover-Art aus Audio-Tags (ID3 APIC, FLAC Picture, MP4)."""
        if path.suffix.lower() in _HEADER_EXTENSIONS:
            return None
        try:
            from .mutagen_file import open_audio_file

            audio = open_audio_file(str(path))
            if audio is None:
                return None

            # ID3v2 (MP3): APIC Frames
            if hasattr(audio, "tags") and audio.tags is not None:
                for key in audio.tags:
                    if key.startswith("APIC"):
                        tag = audio.tags[key]
                        if hasattr(tag, "data") and tag.data:
                            return cast(bytes, tag.data)

            # FLAC: eingebettete Pictures
            if hasattr(audio, "pictures"):
                for pic in audio.pictures:
                    if pic.data:
                        return cast(bytes, pic.data)

            # MP4/M4A: covr-Tag
            if hasattr(audio, "get"):
                covr = audio.get("covr")
                if covr and isinstance(covr, list) and covr[0]:
                    return bytes(covr[0])

            # Vorbis/Opus: metadata_block_picture
            if hasattr(audio, "get"):
                import base64

                from mutagen.flac import Picture

                pics = audio.get("metadata_block_picture")
                if pics and isinstance(pics, list):
                    # mutagen.flac.Picture ist nicht annotiert
                    pic = cast("Callable[..., Any]", Picture)(base64.b64decode(pics[0]))
                    if pic.data:
                        return cast(bytes, pic.data)

        except Exception:
            logger.debug("Cover-Art konnte nicht gelesen werden: %s", path)
        return None

    def _find_folder_cover(self, directory: Path) -> bytes | None:
        """Sucht nach Cover-Bilddateien im Ordner.

        Prueft bekannte Dateinamen (cover.jpg, folder.jpg, front.jpg, etc.)
        und faellt auf die erste Bilddatei im Ordner zurueck.
        """
        _COVER_NAMES = {
            "cover",
            "folder",
            "front",
            "album",
            "albumart",
            "album_art",
            "albumartsmall",
            "thumb",
            "artwork",
        }
        _IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp"}

        try:
            # Bekannte Dateinamen pruefen
            for name in _COVER_NAMES:
                for ext in (".jpg", ".jpeg", ".png"):
                    candidate = directory / f"{name}{ext}"
                    if candidate.is_file():
                        return candidate.read_bytes()

            # Fallback: erste Bilddatei im Ordner
            for child in sorted(directory.iterdir()):
                if child.is_file() and child.suffix.lower() in _IMAGE_EXTENSIONS:
                    return child.read_bytes()

        except Exception:
            logger.debug("Ordner-Cover konnte nicht gelesen werden: %s", directory)
        return None

    def _read_tag(self, audio: object, *tag_names: str) -> str:
        """Versucht einen Tag unter verschiedenen Namen zu lesen."""
        # Versuch ueber get() (Vorbis, FLAC, MP4)
        if hasattr(audio, "get"):
            for name in tag_names:
                value = audio.get(name)
                if value:
                    if isinstance(value, list):
                        return str(value[0]) if value else ""
                    # ID3 verbindet mehrere Interpreten mit einem Nullbyte
                    return str(value).split("\x00")[0]

        # Versuch ueber tags (ID3)
        if hasattr(audio, "tags") and audio.tags is not None:
            for name in tag_names:
                tag = audio.tags.get(name)
                if tag:
                    if hasattr(tag, "text") and tag.text:
                        return str(tag.text[0])
                    return str(tag)

        return ""
