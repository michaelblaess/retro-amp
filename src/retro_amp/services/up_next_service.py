"""Warteschlange: Titel, die vor der laufenden Liste drankommen."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from ..domain.models import AudioTrack


class UpNextService:
    """Haelt die eingereihten Titel, nur fuer die laufende Sitzung.

    Eintraege werden ueber das Objekt angesprochen, nicht ueber ihre Nummer:
    derselbe Titel darf mehrfach anstehen, und waehrend der Dialog offen ist,
    kann vorn ein Titel wegfallen.
    """

    def __init__(self) -> None:
        self._tracks: list[AudioTrack] = []

    def __len__(self) -> int:
        return len(self._tracks)

    @property
    def tracks(self) -> list[AudioTrack]:
        """Die wartenden Titel, der naechste zuerst (Kopie)."""
        return list(self._tracks)

    def add(self, tracks: Iterable[AudioTrack]) -> None:
        """Haengt Titel hinten an."""
        self._tracks.extend(tracks)

    def take_next(self) -> AudioTrack | None:
        """Nimmt den naechsten Titel heraus, verschwundene Dateien fallen dabei weg."""
        while self._tracks:
            track = self._tracks.pop(0)
            if track.path.is_file():
                return track
        return None

    def remove(self, track: AudioTrack) -> None:
        """Entfernt genau diesen Eintrag."""
        self._tracks = [entry for entry in self._tracks if entry is not track]

    def move(self, track: AudioTrack, step: int) -> None:
        """Verschiebt einen Eintrag um ``step`` Plaetze, am Rand bleibt er stehen."""
        index = next((i for i, entry in enumerate(self._tracks) if entry is track), None)
        if index is None:
            return
        target = max(0, min(len(self._tracks) - 1, index + step))
        self._tracks.insert(target, self._tracks.pop(index))

    def clear(self) -> None:
        """Leert die Warteschlange."""
        self._tracks.clear()

    def replace_tracks(self, change: Callable[[AudioTrack], AudioTrack]) -> None:
        """Wendet ``change`` auf jeden Eintrag an, etwa nach einem Umbenennen."""
        self._tracks = [change(track) for track in self._tracks]
