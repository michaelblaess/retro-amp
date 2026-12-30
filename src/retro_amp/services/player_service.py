"""Player-Service — Play/Pause/Next/Prev Logik."""

from __future__ import annotations

import contextlib
from collections.abc import Callable

from ..domain.models import AudioTrack, PlaybackState, PlayerState, VolumeLeveling
from ..domain.protocols import (
    AudioPlayer,
    OnErrorCallback,
    OnFinishedCallback,
    OnOutputRecoveredCallback,
    OnTrackStartedCallback,
)


class PlayerService:
    """Steuert die Audio-Wiedergabe.

    Kennt nur domain/, nie infrastructure/.
    Bekommt AudioPlayer via Protocol-Typ im Konstruktor (DI).
    """

    def __init__(self, audio_player: AudioPlayer) -> None:
        self._player = audio_player
        self._state = PlayerState()
        self._leveling = VolumeLeveling.OFF
        self._idle_ticks = 0
        self._start_unreported = False  # Start noch nicht gemeldet, der Titel wird vorbereitet
        self._on_start_failed: Callable[[], None] | None = None
        self._on_finished: OnFinishedCallback | None = None
        self._on_error: OnErrorCallback | None = None
        self._on_started: OnTrackStartedCallback | None = None
        self._on_output_recovered: OnOutputRecoveredCallback | None = None

    @property
    def state(self) -> PlayerState:
        return self._state

    def set_callbacks(
        self,
        on_finished: OnFinishedCallback | None = None,
        on_error: OnErrorCallback | None = None,
        on_started: OnTrackStartedCallback | None = None,
        on_output_recovered: OnOutputRecoveredCallback | None = None,
        on_start_failed: Callable[[], None] | None = None,
    ) -> None:
        """Setzt Callbacks fuer Events.

        ``on_start_failed`` kommt nur, wenn ein Titel erst nach play_file()
        gescheitert ist. Vorher steht es schon in ``state.start_failed``.
        """
        self._on_start_failed = on_start_failed
        self._on_finished = on_finished
        self._on_error = on_error
        self._on_started = on_started
        self._on_output_recovered = on_output_recovered

    def load_tracks(self, tracks: list[AudioTrack]) -> None:
        """Laedt eine Liste von Tracks in den Player."""
        self._state.track_list = tracks
        self._state.current_index = -1
        self._state.current_track = None

    def play_track(self, index: int) -> None:
        """Spielt einen bestimmten Track ab."""
        if index < 0 or index >= len(self._state.track_list):
            return

        self._state.current_index = index
        self.play_file(self._state.track_list[index])

    def play_file(self, track: AudioTrack) -> None:
        """Spielt einen einzelnen Track ab (ohne Tracklist-Kontext).

        Der Track gilt auch dann als aktueller, wenn er sich nicht starten laesst.
        Sonst bliebe "naechster Titel" vor einer defekten Datei fuer immer stehen.
        """
        self._state.current_track = track
        self._state.position_seconds = 0.0
        self._idle_ticks = 0
        self._apply_volume()
        try:
            self._player.play(track.path)
        except Exception as e:
            self._state.state = PlaybackState.STOPPED
            self._state.start_failed = True
            # Scheitert das Laden, laeuft der vorige Titel im Mixer sonst weiter
            with contextlib.suppress(Exception):
                self._player.stop()
            if self._on_error:
                self._on_error(str(e))
            return
        self._state.state = PlaybackState.PLAYING
        self._state.start_failed = False
        self._start_unreported = True
        self._report_start()

    def resume_file(self, track: AudioTrack, position: float, paused: bool = False) -> None:
        """Startet einen Track an einer gemerkten Stelle, auf Wunsch gleich pausiert."""
        self.play_file(track)
        if not self._state.is_playing:
            return
        if position > 0:
            self.seek_to(position)
        if paused:
            self.toggle_pause()

    def _report_start(self) -> None:
        """Benachrichtigt Listener (z.B. History), sobald der Titel wirklich begonnen hat."""
        track = self._state.current_track
        if not self._start_unreported or self._player.is_loading() or track is None:
            return
        self._start_unreported = False
        if self._on_started is None:
            return
        with contextlib.suppress(Exception):
            self._on_started(track)

    def toggle_pause(self) -> None:
        """Wechselt zwischen Play und Pause."""
        if self._state.is_playing:
            self._player.pause()
            self._state.state = PlaybackState.PAUSED
        elif self._state.is_paused:
            self._recover_output()
            self._player.unpause()
            self._state.state = PlaybackState.PLAYING

    def _recover_output(self) -> None:
        """Laesst eine verlorene Tonausgabe neu verbinden und meldet den Erfolg."""
        if self._player.recover_output() and self._on_output_recovered:
            self._on_output_recovered()

    def stop(self) -> None:
        """Stoppt die Wiedergabe."""
        self._player.stop()
        self._state.state = PlaybackState.STOPPED
        self._state.position_seconds = 0.0

    def unload(self) -> None:
        """Entlaedt die aktuelle Datei und gibt den File-Handle frei."""
        self._player.unload()
        self._state.state = PlaybackState.STOPPED
        self._state.position_seconds = 0.0

    def next_track(self) -> None:
        """Spielt den naechsten Track."""
        if self._state.has_next:
            self.play_track(self._state.current_index + 1)

    def previous_track(self) -> None:
        """Spielt den vorherigen Track."""
        if self._state.has_previous:
            self.play_track(self._state.current_index - 1)

    def set_volume(self, volume: float) -> None:
        """Setzt die Lautstaerke (0.0 bis 1.0)."""
        self._state.volume = max(0.0, min(1.0, volume))
        self._apply_volume()

    def set_leveling(self, leveling: VolumeLeveling) -> None:
        """Stellt den Lautstaerkeangleich um, auch fuer den laufenden Titel."""
        self._leveling = leveling
        self._apply_volume()

    def _apply_volume(self) -> None:
        """Gibt die Lautstaerke samt Angleich an den Player.

        Lauter als voll geht nicht: ein leiser Titel laesst sich nur anheben,
        solange der Regler noch Luft hat. Uebersteuern kann dafuer nichts.
        """
        track = self._state.current_track
        factor = track.replay_gain.factor(self._leveling) if track else 1.0
        self._player.set_volume(min(1.0, self._state.volume * factor))

    def seek_to(self, position: float) -> None:
        """Springt zu einer absoluten Position in Sekunden."""
        if self._state.current_track and not self._state.is_stopped:
            new_pos = self._clamp_position(position)
            self._player.seek(new_pos)
            self._state.position_seconds = new_pos

    def _clamp_position(self, position: float) -> float:
        """Begrenzt eine Position auf den Titel - nach oben nur bei bekannter Dauer.

        Tracker-Module und SID haben keine Dauer (0). Dort darf die 0 nicht als
        Titelende gelten, sonst springt "vor" an den Anfang.
        """
        duration = self._state.current_track.duration_seconds if self._state.current_track else 0.0
        if duration > 0:
            position = min(position, duration)
        return max(0.0, position)

    def seek_forward(self, seconds: float = 5.0) -> None:
        """Springt vorwaerts."""
        if self._state.current_track and not self._state.is_stopped:
            new_pos = self._clamp_position(self._state.position_seconds + seconds)
            self._player.seek(new_pos)
            self._state.position_seconds = new_pos

    def seek_backward(self, seconds: float = 5.0) -> None:
        """Springt zurueck."""
        if self._state.current_track and not self._state.is_stopped:
            new_pos = max(self._state.position_seconds - seconds, 0.0)
            self._player.seek(new_pos)
            self._state.position_seconds = new_pos

    def volume_up(self, step: float = 0.05) -> None:
        """Erhoet die Lautstaerke."""
        self.set_volume(self._state.volume + step)

    def volume_down(self, step: float = 0.05) -> None:
        """Verringert die Lautstaerke."""
        self.set_volume(self._state.volume - step)

    def _handle_late_error(self, error: str) -> None:
        """Ein Titel, der schon als laufend galt, liess sich nicht umwandeln."""
        self._state.state = PlaybackState.STOPPED
        self._state.start_failed = True
        self._start_unreported = False
        if self._on_error:
            self._on_error(error)
        if self._on_start_failed:
            self._on_start_failed()

    def update_position(self) -> None:
        """Aktualisiert die Position vom Player. Aufgerufen per Timer."""
        error = self._player.take_error()
        if error is not None:
            self._handle_late_error(error)
            return
        self._report_start()
        if self._state.is_playing:
            self._recover_output()
            pos = self._player.get_position()
            # Nur aktualisieren wenn valide (>0), sonst alten Wert behalten
            if pos > 0:
                self._state.position_seconds = pos

            # Fertig ist der Track, wenn der Player nichts mehr ausgibt. Direkt nach
            # dem Start zaehlt eine einzelne Luecke noch nicht, erst die zweite in
            # Folge - sonst bliebe ein Titel unter einer Sekunde fuer immer stehen.
            self._idle_ticks = 0 if self._player.is_busy() else self._idle_ticks + 1
            if self._idle_ticks and (self._state.position_seconds >= 1.0 or self._idle_ticks > 1):
                self._state.state = PlaybackState.STOPPED
                if self._on_finished:
                    self._on_finished()

    def check_auto_next(self) -> None:
        """Prueft ob automatisch zum naechsten Track gewechselt werden soll."""
        if self._state.is_stopped and self._state.has_next:
            self.next_track()
