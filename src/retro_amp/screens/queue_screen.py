"""Queue-Screen — Modal zum Ansehen und Umsortieren der Warteschlange."""

from __future__ import annotations

from rich.markup import escape
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Label, Static
from textual_widgets import ContextMenuItem, ContextMenuScreen

from ..domain.models import AudioTrack
from ..i18n import t
from ..services.up_next_service import UpNextService
from ..widgets.file_table import FileDataTable


class QueueScreen(ModalScreen[AudioTrack | None]):
    """Zeigt die Warteschlange.

    Aenderungen wirken sofort. Zurueck kommt der Titel, der jetzt gespielt
    werden soll, oder None.
    """

    DEFAULT_CSS = """
    QueueScreen {
        align: center middle;
    }
    QueueScreen #dialog {
        width: 90;
        max-width: 95%;
        height: auto;
        max-height: 85%;
        border: solid $accent;
        background: $surface;
        padding: 1 2;
    }
    QueueScreen #dialog-title {
        text-style: bold;
        width: 100%;
        content-align: center middle;
        padding-bottom: 1;
    }
    QueueScreen DataTable {
        height: auto;
        max-height: 18;
    }
    QueueScreen #queue-hint {
        color: $text-muted;
        margin: 1 0;
    }
    QueueScreen #button-row {
        height: 3;
        align: center middle;
    }
    QueueScreen Button {
        margin-right: 1;
    }
    """

    BINDINGS = [
        Binding("escape,q,A", "close", "ESC"),
        Binding("delete", "remove", "DEL"),
        # Textual kennt shift+up schon als Blaettern im Scrollbereich, deshalb priority
        Binding("shift+up", "move(-1)", priority=True),
        Binding("shift+down", "move(1)", priority=True),
    ]

    def __init__(self, up_next: UpNextService) -> None:
        super().__init__()
        self._up_next = up_next
        self._shown: list[AudioTrack] = []

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label(t("queue.title"), id="dialog-title")
            yield FileDataTable(id="queue-table", cursor_type="row", zebra_stripes=True)
            yield Static(t("queue.hint"), id="queue-hint")
            with Horizontal(id="button-row"):
                yield Button(t("queue.btn_up"), id="btn-up")
                yield Button(t("queue.btn_down"), id="btn-down")
                yield Button(t("queue.btn_remove"), id="btn-remove")
                yield Button(t("queue.btn_clear"), id="btn-clear", variant="warning")
                yield Button(t("queue.btn_close"), id="btn-close", variant="primary")

    def on_mount(self) -> None:
        """Baut die Tabelle auf und haelt sie aktuell, waehrend Titel zu Ende gehen."""
        table = self.query_one("#queue-table", FileDataTable)
        table.add_columns("#", t("queue.column_title"), t("queue.column_artist"), t("queue.column_duration"))
        self._reload()
        table.focus()
        self.set_interval(0.5, self._reload_if_changed)

    def _reload_if_changed(self) -> None:
        current = self._up_next.tracks
        if len(current) != len(self._shown) or any(a is not b for a, b in zip(current, self._shown, strict=True)):
            self._reload()

    def _reload(self, keep: AudioTrack | None = None) -> None:
        """Fuellt die Tabelle neu, der Zeiger bleibt auf ``keep`` oder seiner Zeile."""
        table = self.query_one("#queue-table", FileDataTable)
        row = table.cursor_row
        if keep is None and 0 <= row < len(self._shown):
            keep = self._shown[row]
        self._shown = self._up_next.tracks
        table.clear()
        for number, track in enumerate(self._shown, start=1):
            table.add_row(str(number), escape(track.display_name), escape(track.artist), track.duration_display)
            if track is keep:
                row = number - 1
        if self._shown:
            table.move_cursor(row=min(row, len(self._shown) - 1))
        self.query_one("#queue-hint", Static).update(t("queue.hint") if self._shown else t("queue.empty"))

    @property
    def _selected(self) -> AudioTrack | None:
        row = self.query_one("#queue-table", FileDataTable).cursor_row
        return self._shown[row] if 0 <= row < len(self._shown) else None

    @on(DataTable.RowSelected, "#queue-table")
    def _on_row_selected(self, event: DataTable.RowSelected) -> None:
        self._play_selected()

    @on(FileDataTable.RightClicked)
    def _on_right_clicked(self, event: FileDataTable.RightClicked) -> None:
        """Rechtsklick auf eine Zeile oeffnet das Menue fuer diesen Titel."""
        event.stop()
        if not 0 <= event.row_index < len(self._shown):
            return
        event.table.move_cursor(row=event.row_index)
        last = len(self._shown) - 1
        items = [
            ContextMenuItem("play", t("queue.menu_play"), shortcut="ENTER"),
            ContextMenuItem.separator(),
            ContextMenuItem("up", t("queue.btn_up"), shortcut="SHIFT+↑", enabled=event.row_index > 0),
            ContextMenuItem("down", t("queue.btn_down"), shortcut="SHIFT+↓", enabled=event.row_index < last),
            ContextMenuItem.separator(),
            ContextMenuItem("remove", t("queue.btn_remove"), shortcut="DEL"),
            ContextMenuItem("clear", t("queue.btn_clear")),
        ]
        self.app.push_screen(ContextMenuScreen(items, at=event.at), callback=self._run)

    @on(Button.Pressed)
    def _on_button(self, event: Button.Pressed) -> None:
        event.stop()
        self._run((event.button.id or "").removeprefix("btn-"))

    def _run(self, action_id: str | None) -> None:
        """Fuehrt eine Aktion aus Menue oder Knopfleiste aus."""
        if action_id == "play":
            self._play_selected()
        elif action_id == "up":
            self.action_move(-1)
        elif action_id == "down":
            self.action_move(1)
        elif action_id == "remove":
            self.action_remove()
        elif action_id == "clear":
            self._up_next.clear()
            self._reload()
        elif action_id == "close":
            self.action_close()

    def _play_selected(self) -> None:
        track = self._selected
        if track is None:
            return
        self._up_next.remove(track)
        self.dismiss(track)

    def action_move(self, step: int) -> None:
        """Verschiebt den markierten Titel um einen Platz."""
        track = self._selected
        if track is not None:
            self._up_next.move(track, step)
            self._reload(keep=track)

    def action_remove(self) -> None:
        """Nimmt den markierten Titel aus der Warteschlange."""
        track = self._selected
        if track is not None:
            self._up_next.remove(track)
            self._reload()

    def action_close(self) -> None:
        """ESC, q oder erneut A."""
        self.dismiss(None)
