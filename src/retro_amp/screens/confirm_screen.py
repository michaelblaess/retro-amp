"""Confirm-Screen — Modal fuer Bestaetigungsdialoge."""

from __future__ import annotations

import logging
from pathlib import Path

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Label

from ..i18n import t
from ..infrastructure.trash import delete_permanently, move_to_trash

logger = logging.getLogger(__name__)


class ConfirmScreen(ModalScreen[Path | None]):
    """Modal-Dialog fuer Loeschbestaetigung.

    Gibt den geloeschten Path zurueck oder None bei Abbruch. Verschiebt in den
    Papierkorb, ausser ``permanent`` ist gesetzt.
    """

    DEFAULT_CSS = """
    ConfirmScreen {
        align: center middle;
    }
    ConfirmScreen #dialog {
        width: 60;
        height: auto;
        border: solid $error;
        background: $surface;
        padding: 1 2;
    }
    ConfirmScreen #dialog-title {
        text-style: bold;
        color: $error;
        width: 100%;
        content-align: center middle;
        padding-bottom: 1;
    }
    ConfirmScreen #message {
        width: 100%;
        padding-bottom: 1;
    }
    ConfirmScreen #destination {
        width: 100%;
        padding-bottom: 1;
    }
    ConfirmScreen #button-row {
        layout: horizontal;
        height: 3;
        align: center middle;
    }
    ConfirmScreen #btn-confirm {
        margin-right: 2;
    }
    """

    BINDINGS = [
        Binding("escape,q", "close", "ESC"),
        Binding("j", "confirm", "j"),
    ]

    def __init__(self, message: str, file_path: Path, permanent: bool = False) -> None:
        super().__init__()
        self._message = message
        self._file_path = file_path
        self._is_dir = file_path.is_dir()
        self._permanent = permanent

    def compose(self) -> ComposeResult:
        title = t("confirm.title_dir") if self._is_dir else t("confirm.title_file")
        with Vertical(id="dialog"):
            yield Label(title, id="dialog-title")
            yield Label(self._message, id="message", markup=False)
            yield Label(t("confirm.permanent" if self._permanent else "confirm.trash"), id="destination")
            with Horizontal(id="button-row"):
                yield Button(t("confirm.btn_yes"), id="btn-confirm", variant="error")
                yield Button(t("confirm.btn_cancel"), id="btn-close", variant="default")

    @on(Button.Pressed, "#btn-confirm")
    def _on_confirm(self) -> None:
        self._delete()

    @on(Button.Pressed, "#btn-close")
    def _on_close(self) -> None:
        self.dismiss(None)

    def _delete(self) -> None:
        """Datei oder Ordner in den Papierkorb verschieben oder endgueltig loeschen."""
        try:
            if self._permanent:
                delete_permanently(self._file_path)
            else:
                move_to_trash(self._file_path)
            self.dismiss(self._file_path)
        except OSError as e:
            logger.exception("Fehler beim Loeschen")
            self.notify(t("confirm.error", error=e), severity="error")

    def action_close(self) -> None:
        self.dismiss(None)

    def action_confirm(self) -> None:
        self._delete()
