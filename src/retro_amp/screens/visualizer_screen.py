"""Vollbild: Titel, grosser Visualizer und Transportleiste, sonst nichts."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.binding import Binding
from textual.content import Content
from textual.events import Click
from textual.screen import Screen
from textual.widgets import Static

from ..domain.models import PlayerState, VisualizerMode
from ..i18n import t
from ..widgets.fullscreen_visualizer import FullscreenVisualizer
from ..widgets.player_menu import PlayerMenuRequested
from ..widgets.transport_bar import TransportBar


class VisualizerScreen(Screen[None]):
    """Zeigt nur an. Tasten, Spektrum und Zustand kommen von der App."""

    DEFAULT_CSS = """
    VisualizerScreen #fullscreen-title {
        height: 3;
        width: 100%;
        content-align: center middle;
        text-style: bold;
        color: $accent;
    }
    VisualizerScreen #fullscreen-transport {
        height: 3;
        width: 100%;
        margin-top: 1;
    }
    VisualizerScreen #fullscreen-hint {
        height: 1;
        width: 100%;
        content-align: center middle;
        color: $text-muted;
    }
    """

    BINDINGS = [Binding("escape", "app.toggle_fullscreen", "ESC")]

    def __init__(self, mode: VisualizerMode, rainbow: bool) -> None:
        super().__init__()
        self.visualizer = FullscreenVisualizer(mode=mode, rainbow=rainbow, id="fullscreen-visualizer")

    def compose(self) -> ComposeResult:
        yield Static("", id="fullscreen-title")
        yield self.visualizer
        yield TransportBar(id="fullscreen-transport")
        yield Static(t("fullscreen.hint"), id="fullscreen-hint")

    def update_state(self, state: PlayerState, queue_long: str, queue_short: str) -> None:
        """Zieht Titelzeile und Transportleiste nach."""
        if not self.is_mounted:
            return
        track = state.current_track
        parts = (track.artist, track.display_name) if track else ()
        self.query_one("#fullscreen-title", Static).update(Content(" - ".join(part for part in parts if part)))
        self.query_one("#fullscreen-transport", TransportBar).update_state(state, queue_long, queue_short)

    def on_click(self, event: Click) -> None:
        """Rechtsklick neben den Anzeigen oeffnet das Menue des Players."""
        if (
            event.button == 3
            and event.widget is not None
            and event.widget.id in ("fullscreen-title", "fullscreen-hint")
        ):
            self.post_message(PlayerMenuRequested((event.screen_x, event.screen_y)))
