"""Transport-Leiste Widget — Play/Pause, Fortschritt, Lautstaerke."""

from __future__ import annotations

from typing import Any

from rich.text import Text
from textual.events import Click
from textual.message import Message
from textual.widget import Widget

from ..domain.models import PlayerState
from ..i18n import t
from ..palette import SurfacePalette
from .palette_source import PaletteSource
from .player_menu import PlayerMenuRequested

# Zeichen der Leisten. Alle einfach breit, damit das Spaltenraster und die
# Klick-Zuordnung stimmen.
BLOCK = chr(0x2588)  # gefuellt
SHADE = chr(0x2591)  # Laufschiene
HANDLE = chr(0x2590)  # Griff an der Abspielstelle

_VOL_BAR_WIDTH = 10
_PADDING_LEFT = 2
# So viel Titel muss neben dem Listen-Hinweis uebrig bleiben. Reicht es fuer
# die lange Form nicht, kommt die kurze, reicht es auch dafuer nicht, keine.
_MIN_TITLE_WITH_HINT = 20


class TransportBar(PaletteSource, Widget):
    """Zeigt den aktuellen Player-Status mit Fortschrittsbalken."""

    DEFAULT_CSS = """
    TransportBar {
        height: 3;
        width: 1fr;
        padding: 0 2;
    }
    """

    class VolumeClicked(Message):
        """Wird gesendet wenn die Lautstaerke per Mausklick geaendert wird."""

        def __init__(self, volume: float) -> None:
            super().__init__()
            self.volume = volume

    class SeekClicked(Message):
        """Wird gesendet wenn per Mausklick im Fortschrittsbalken geseekt wird."""

        def __init__(self, position: float) -> None:
            super().__init__()
            self.position = position

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._state = PlayerState()
        self._queue_hint: str = ""
        self._queue_hint_short: str = ""
        self._vol_line: int = -1
        self._vol_col: int = -1
        self._bar_line: int = -1
        self._bar_col: int = 0
        self._bar_width: int = 30

    def update_state(self, state: PlayerState, queue_hint: str = "", queue_hint_short: str = "") -> None:
        """Aktualisiert den angezeigten Status.

        ``queue_hint`` sagt, aus welcher Liste gespielt wird, etwa
        ``★ Favoriten 3/19``, ``queue_hint_short`` dasselbe ohne Namen
        (``★ 3/19``) fuer schmale Fenster. Beide leer, wenn der Ordner die
        Reihenfolge bestimmt.
        """
        self._state = state
        self._queue_hint = queue_hint
        self._queue_hint_short = queue_hint_short
        self.refresh()

    def render(self) -> Text:
        """Rendert die Transport-Leiste."""
        # Innere Breite (ohne Padding) bestimmt, wie viel Platz fuer den Titel
        # bleibt. Sonst wrappt der Text auf Zeile 2 und der Klick-Handler trifft
        # Volume/Seek-Bar nicht mehr.
        outer = self.size.width if self.size.width else 60
        inner_width = max(20, outer - _PADDING_LEFT * 2)

        # no_wrap + overflow=ellipsis als Sicherheitsnetz, falls die Truncierung
        # die Breite leicht ueberschiesst (z.B. wegen Wide-Chars im Titel).
        text = Text(no_wrap=True, overflow="ellipsis")
        state = self._state
        colors = self.palette()

        # Zeile 1: Status-Icon + Track-Info
        if state.is_playing:
            icon = "▶ "
            icon_style = f"bold {colors.accent_on}"
        elif state.is_paused:
            icon = "▐▐"
            icon_style = f"bold {colors.accent_hold}"
        else:
            icon = "■ "
            icon_style = "dim"

        text.append(icon, style=icon_style)
        text.append(" ")

        if state.current_track:
            track = state.current_track
            display = f"{track.artist} – {track.title}" if track.artist and track.title else track.display_name

            info_parts: list[str] = []
            if track.format_display:
                info_parts.append(track.format_display)
            if track.bitrate_display:
                info_parts.append(track.bitrate_display)
            format_suffix = f"  [{' | '.join(info_parts)}]" if info_parts else ""

            # Der Hinweis auf die Liste weicht zuerst, wenn es eng wird: der Titel
            # ist wichtiger als die Angabe, woraus er kommt. Er steht in Zeile 1,
            # weil nur sie nie umbricht - in die dritte Zeile rutscht bei
            # schmalem Fenster die Lautstaerke.
            title_room = inner_width - 3 - len(format_suffix) - 1
            queue_suffix = ""
            for hint in (self._queue_hint, self._queue_hint_short):
                if hint and title_room - len(hint) - 2 >= _MIN_TITLE_WITH_HINT:
                    queue_suffix = f"  {hint}"
                    break

            # Verfuegbare Breite fuer den Titel: inner - icon (3) - format - Hinweis - 1 Puffer
            title_max = max(10, title_room - len(queue_suffix))
            if len(display) > title_max:
                display = display[: max(title_max - 3, 5)] + "..."

            text.append(display, style="bold")
            if format_suffix:
                text.append(format_suffix, style="dim")
            if queue_suffix:
                text.append(queue_suffix, style=colors.accent_on)

            text.append("\n")

            # Zeile 2: Fortschrittsbalken + Zeit + Lautstaerke
            self._bar_line = 1
            self._bar_col = 0
            self._bar_width = 30
            filled = int(state.progress * self._bar_width)
            self._append_bar(text, filled, self._bar_width, colors)

            time_str = f"  {state.position_display} / {track.duration_display}"
            text.append(time_str, style="dim")

            # Lautstaerke
            vol_prefix = "    Vol: "
            text.append(vol_prefix)
            self._vol_line = 1
            self._vol_col = self._bar_width + len(time_str) + len(vol_prefix)

            vol_pct = int(state.volume * 100)
            vol_bars = int(state.volume * _VOL_BAR_WIDTH)
            self._append_bar(text, vol_bars, _VOL_BAR_WIDTH, colors)
            text.append(f" {vol_pct}%", style="dim")
        else:
            text.append(t("transport.no_track"), style="dim")
            text.append("\n")

            # Lautstaerke
            vol_prefix = "Vol: "
            text.append(vol_prefix)
            self._vol_line = 1
            self._vol_col = len(vol_prefix)

            vol_pct = int(state.volume * 100)
            vol_bars = int(state.volume * _VOL_BAR_WIDTH)
            self._append_bar(text, vol_bars, _VOL_BAR_WIDTH, colors)
            text.append(f" {vol_pct}%", style="dim")

        return text

    def _append_bar(self, text: Text, filled: int, width: int, colors: SurfacePalette) -> None:
        """Haengt eine Leiste aus gespieltem Teil, Griff und Laufschiene an.

        Der Griff ist das erste ungespielte Zeichen: ein schmaler Strich in
        eigener Farbe an der Abspielstelle, wie die Marke auf einem Regler.
        Er ersetzt eine Zelle der Schiene und verbreitert die Leiste NICHT -
        die Zuordnung von Mausklick auf Position rechnet mit `width`.

        Am Anfang (nichts gespielt) und am Ende (alles gespielt) gibt es
        keinen Griff, weil dort keine Grenze zu zeigen ist.
        """
        rest = width - filled
        text.append(BLOCK * filled, style=colors.progress_played)
        if rest <= 0:
            return
        if filled > 0:
            text.append(HANDLE, style=colors.progress_handle)
            rest -= 1
        text.append(SHADE * rest, style=colors.progress_trough)

    def on_click(self, event: Click) -> None:
        """Linksklick auf Volume-Bar oder Fortschrittsbalken, Rechtsklick oeffnet das Menue."""
        if event.button == 3:
            self.post_message(PlayerMenuRequested((event.screen_x, event.screen_y)))
        if event.button != 1:
            return
        cx = event.offset.x - _PADDING_LEFT
        cy = event.offset.y

        # Volume-Bar
        if self._vol_line >= 0 and cy == self._vol_line and self._vol_col <= cx < self._vol_col + _VOL_BAR_WIDTH:
            vol = (cx - self._vol_col + 0.5) / _VOL_BAR_WIDTH
            vol = max(0.0, min(1.0, vol))
            self.post_message(self.VolumeClicked(vol))

        # Fortschrittsbalken (Seek)
        elif (
            self._bar_line >= 0
            and cy == self._bar_line
            and self._bar_col <= cx < self._bar_col + self._bar_width
            and self._state.current_track
            and self._state.current_track.duration_seconds > 0
        ):
            ratio = (cx - self._bar_col + 0.5) / self._bar_width
            ratio = max(0.0, min(1.0, ratio))
            position = ratio * self._state.current_track.duration_seconds
            self.post_message(self.SeekClicked(position))
