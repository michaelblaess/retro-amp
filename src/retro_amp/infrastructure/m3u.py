"""M3U-Playlists lesen und schreiben, fuer den Austausch mit anderen Playern."""

from __future__ import annotations

import os
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path

from ..domain.models import AudioFormat, AudioTrack
from .atomic_file import write_text_atomic

M3U_EXTENSIONS = (".m3u", ".m3u8")

# Eine Playlist mit hunderttausend Titeln liegt noch darunter
_MAX_BYTES = 32 * 1024 * 1024


@dataclass
class M3uContent:
    """Ergebnis eines Imports."""

    paths: list[Path] = field(default_factory=list)
    skipped: int = 0
    """Eintraege, die fehlen, keine Musik sind oder nicht auf diesem Rechner liegen."""


def read_m3u(source: Path) -> M3uContent:
    """Liest die Titel einer M3U-Datei, relative Angaben gelten ab ihrem Ordner.

    Raises:
        OSError: wenn sich die Datei nicht lesen laesst
        ValueError: wenn sie fuer eine Playlist viel zu gross ist
    """
    if source.stat().st_size > _MAX_BYTES:
        raise ValueError(source.name)
    raw = source.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        # Aeltere Player schreiben .m3u in der Windows-Codepage
        text = raw.decode("cp1252", errors="replace")

    content = M3uContent()
    folder = Path(os.path.abspath(source.parent))
    extensions = AudioFormat.supported_extensions()
    for line in text.splitlines():
        entry = line.strip()
        if not entry or entry.startswith("#"):
            continue
        path = _resolve(entry, folder)
        if path is None or path.suffix.lower() not in extensions or not _is_file(path):
            content.skipped += 1
        else:
            content.paths.append(path)
    return content


def write_m3u(target: Path, tracks: list[AudioTrack]) -> None:
    """Schreibt eine erweiterte M3U in UTF-8.

    Titel unterhalb des Zielordners stehen relativ darin, dann laesst sich der
    Ordner samt Playlist umziehen.

    Raises:
        OSError: wenn sich die Datei nicht schreiben laesst
    """
    folder = Path(os.path.abspath(target.parent))
    lines = ["#EXTM3U"]
    for track in tracks:
        label = " - ".join(part for part in (track.artist, track.display_name) if part)
        # Ein Zeilenumbruch im Tag ergaebe eine eigene Zeile und damit einen Eintrag
        seconds = round(track.duration_seconds) or -1
        lines.append(f"#EXTINF:{seconds},{' '.join(label.split())}")
        inside = track.path.is_relative_to(folder)
        entry = str(track.path.relative_to(folder)) if inside else str(track.path)
        lines.append(f".{os.sep}{entry}" if entry.startswith("#") else entry)
    write_text_atomic(target, "\n".join(lines) + "\n")


def _resolve(entry: str, folder: Path) -> Path | None:
    """Pfad zu einem Eintrag, None fuer Streams und fremde Netzwerkfreigaben."""
    if "://" in entry:
        try:
            parts = urllib.parse.urlsplit(entry)
        except ValueError:
            # Kaputte Adresse, etwa "http://[x" - nur dieser Eintrag faellt weg
            return None
        if parts.scheme.lower() != "file" or parts.netloc not in ("", "localhost"):
            return None
        entry = urllib.parse.unquote(parts.path)
        if os.name == "nt":
            entry = entry.lstrip("/")
    if os.name != "nt" and "\\" in entry and "/" not in entry:
        entry = entry.replace("\\", "/")
    path = Path(os.path.normpath(folder / entry))
    # Schon die Frage, ob es die Datei gibt, meldet Windows mit den Zugangsdaten
    # des Benutzers an der Freigabe an. Eine fremde Playlist darf das nicht ausloesen.
    if str(path).startswith("\\\\") and path.drive.lower() != folder.drive.lower():
        return None
    return path


def _is_file(path: Path) -> bool:
    try:
        return path.is_file()
    except (OSError, ValueError):
        return False
