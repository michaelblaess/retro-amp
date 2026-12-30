"""Fragt nach dem Namen eines eigenen Layouts."""

from __future__ import annotations

from collections.abc import Iterable

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Static

from .. import layouts
from ..i18n import t


class LayoutNameScreen(ModalScreen[str | None]):
    """Gibt den Namen zurueck oder None bei Abbruch."""

    DEFAULT_CSS = """
    LayoutNameScreen {
        align: center middle;
    }
    LayoutNameScreen #dialog {
        width: 60;
        height: auto;
        border: solid $accent;
        background: $surface;
        padding: 1 2;
    }
    LayoutNameScreen #dialog-title {
        text-style: bold;
        width: 100%;
        content-align: center middle;
        padding-bottom: 1;
    }
    LayoutNameScreen #name-hint {
        height: 2;
        padding: 0 1;
        color: $text-warning;
    }
    LayoutNameScreen #button-row {
        height: 3;
        align: center middle;
    }
    LayoutNameScreen #btn-save {
        margin-right: 2;
    }
    """

    BINDINGS = [
        Binding("escape", "close", show=False),
        Binding("ctrl+s", "save", show=False, priority=True),
    ]

    def __init__(self, title: str, name: str, taken: Iterable[str], *, may_replace: bool) -> None:
        """
        Args:
            title: Ueberschrift.
            name: Vorschlag im Eingabefeld.
            taken: Namen der vorhandenen Layouts.
            may_replace: Ob ein vergebener Name das andere Layout ersetzen darf.
        """
        super().__init__()
        self._title_text = title
        self._name = name
        self._taken = {other.casefold() for other in taken}
        self._may_replace = may_replace

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label(self._title_text, id="dialog-title", markup=False)
            yield Input(
                self._name,
                placeholder=t("layout.name_placeholder"),
                max_length=layouts.MAX_NAME,
                id="layout-name",
            )
            yield Static("", id="name-hint", markup=False)
            with Horizontal(id="button-row"):
                yield Button(t("layout.btn_save"), id="btn-save", variant="primary")
                yield Button(t("rename.btn_cancel"), id="btn-close")

    @property
    def _entered(self) -> str:
        return layouts.clean_name(self.query_one("#layout-name", Input).value)

    def on_mount(self) -> None:
        self._check()

    @on(Input.Changed, "#layout-name")
    def _check(self) -> None:
        """Sagt schon beim Tippen, wenn der Name vergeben ist."""
        taken = self._entered.casefold() in self._taken
        key = "layout.name_replaces" if self._may_replace else "layout.name_taken"
        self.query_one("#name-hint", Static).update(t(key) if taken else "")
        self.query_one("#btn-save", Button).disabled = not self._entered or (taken and not self._may_replace)

    @on(Input.Submitted, "#layout-name")
    @on(Button.Pressed, "#btn-save")
    def action_save(self) -> None:
        name = self._entered
        if name and (self._may_replace or name.casefold() not in self._taken):
            self.dismiss(name)

    @on(Button.Pressed, "#btn-close")
    def action_close(self) -> None:
        self.dismiss(None)
