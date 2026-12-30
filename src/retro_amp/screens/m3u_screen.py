"""Dialog fuer den Pfad einer M3U-Datei, zum Oeffnen und zum Speichern."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, DirectoryTree, Input, Label

from ..i18n import t
from ..infrastructure.m3u import M3U_EXTENSIONS


class _M3uTree(DirectoryTree):
    """Zeigt nur Ordner und M3U-Dateien."""

    def filter_paths(self, paths: Iterable[Path]) -> Iterable[Path]:
        return [path for path in paths if path.suffix.lower() in M3U_EXTENSIONS or self._safe_is_dir(path)]


class M3uScreen(ModalScreen[Path | None]):
    """Gibt den gewaehlten Pfad zurueck, None bei Abbruch.

    Beim Oeffnen gibt es die Datei, beim Speichern gibt es sie noch nicht:
    ueberschrieben wird nie.
    """

    DEFAULT_CSS = """
    M3uScreen {
        align: center middle;
    }
    M3uScreen #dialog {
        width: 80;
        max-width: 95%;
        height: 26;
        max-height: 95%;
        border: solid $accent;
        background: $surface;
        padding: 1 2;
    }
    M3uScreen #dialog-title {
        text-style: bold;
        width: 100%;
        content-align: center middle;
        padding-bottom: 1;
    }
    M3uScreen #m3u-tree {
        height: 1fr;
        margin-bottom: 1;
    }
    M3uScreen #m3u-error {
        color: $error;
        height: auto;
    }
    M3uScreen #button-row {
        height: 3;
        align: center middle;
    }
    M3uScreen #btn-ok {
        margin-right: 2;
    }
    """

    BINDINGS = [Binding("escape", "cancel", "ESC")]

    def __init__(self, folder: Path, save_name: str = "") -> None:
        """Erstellt den Dialog.

        Args:
            folder: Ordner, in dem die Auswahl beginnt
            save_name: vorgeschlagener Dateiname. Leer heisst: eine Datei oeffnen
        """
        super().__init__()
        self._folder = folder
        self._save_name = save_name

    def compose(self) -> ComposeResult:
        saving = bool(self._save_name)
        with Vertical(id="dialog"):
            yield Label(t("m3u.title_export" if saving else "m3u.title_import"), id="dialog-title")
            yield _M3uTree(self._folder, id="m3u-tree")
            yield Input(
                value=str(self._folder / self._save_name) if saving else "",
                placeholder=t("m3u.placeholder"),
                id="m3u-path",
            )
            yield Label("", id="m3u-error", markup=False)
            with Horizontal(id="button-row"):
                yield Button(t("m3u.btn_export" if saving else "m3u.btn_import"), id="btn-ok", variant="primary")
                yield Button(t("m3u.btn_cancel"), id="btn-cancel")

    def on_mount(self) -> None:
        self.query_one("#m3u-path" if self._save_name else "#m3u-tree").focus()

    def on_directory_tree_file_selected(self, event: DirectoryTree.FileSelected) -> None:
        self.query_one("#m3u-path", Input).value = str(event.path)

    def on_directory_tree_directory_selected(self, event: DirectoryTree.DirectorySelected) -> None:
        """Beim Speichern wechselt der Ordner, der Dateiname bleibt."""
        if self._save_name:
            field = self.query_one("#m3u-path", Input)
            field.value = str(event.path / (Path(field.value).name or self._save_name))

    @on(Input.Submitted, "#m3u-path")
    @on(Button.Pressed, "#btn-ok")
    def _accept(self) -> None:
        raw = self.query_one("#m3u-path", Input).value.strip().strip('"')
        path = Path(raw).expanduser()
        problem = self._problem(raw, path)
        if problem:
            self.query_one("#m3u-error", Label).update(problem)
            return
        if self._save_name and path.suffix.lower() not in M3U_EXTENSIONS:
            path = path.with_name(f"{path.name}.m3u8")
            if path.exists():
                self.query_one("#m3u-error", Label).update(t("m3u.exists", name=path.name))
                return
        self.dismiss(path)

    def _problem(self, raw: str, path: Path) -> str:
        """Warum der Pfad nicht geht, leer wenn er passt."""
        if not raw:
            return t("m3u.empty")
        if not self._save_name:
            if path.suffix.lower() not in M3U_EXTENSIONS:
                return t("m3u.wrong_type")
            return "" if path.is_file() else t("m3u.not_found", name=path.name)
        if not path.is_absolute() or not path.parent.is_dir():
            return t("m3u.no_folder", path=path.parent)
        return t("m3u.exists", name=path.name) if path.exists() else ""

    @on(Button.Pressed, "#btn-cancel")
    def action_cancel(self) -> None:
        self.dismiss(None)
