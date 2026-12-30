"""Settings-Screen — Modal-Dialog fuer Einstellungen.

Erbt von ``BaseSettingsScreen`` (textual-widgets): liefert Titel, Sprach-Tab,
Speicherort-Tab, Save/Cancel-Leiste und die Standard-Bindings. Die App-Tabs
(Cover, Visualizer, Datenbank, Verlauf) ergaenzt diese Klasse ueber den
``app_tabs()``-Hook; die Werte sammelt ``collect_app_settings()`` ein.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from pathlib import Path

from rich.table import Table
from textual import on
from textual.app import ComposeResult
from textual.containers import Horizontal, VerticalScroll
from textual.content import Content
from textual.widgets import Button, Checkbox, Input, Label, Select, Static, TabPane
from textual_widgets import BaseSettingsScreen
from textual_widgets.keymap import KeymapStyle

from .. import layouts
from ..domain.models import VisualizerMode, VolumeLeveling
from ..i18n import t
from ..layout_labels import layout_label
from ..services.lyrics_service import TARGET_LANGUAGES, target_or_default
from .library_picker_screen import LibraryPickerScreen

_JOURNAL_MODES: tuple[str, ...] = ("DELETE", "WAL", "TRUNCATE", "PERSIST", "MEMORY", "OFF")

# Der leere Wert heisst "nach Betriebssystem" - siehe keymap.style_from_settings.
_KEYMAP_STYLES: tuple[str, ...] = ("", KeymapStyle.CLASSIC.value, KeymapStyle.FUNCTION_KEYS.value)
_VISUALIZER_MODES: tuple[VisualizerMode, ...] = tuple(VisualizerMode)

# Verzeichnis, in dem retro-amp alle Nutzerdaten ablegt.
_DATA_DIR = Path.home() / ".retro-amp"


class SettingsScreen(BaseSettingsScreen):
    """retro-amp Settings-Dialog auf Basis von ``BaseSettingsScreen``.

    Das uebergebene ``settings``-Dict (settings.json) wird mit den
    ``db_settings`` zu einem flachen Dict gemerged — die DB-Schluessel
    (``db_journal_mode``, ``history_enabled``, ``history_limit``) kollidieren
    nicht mit den settings.json-Schluesseln. Die App trennt das Ergebnis im
    Callback wieder auf und speichert in den jeweiligen Stores.
    """

    DEFAULT_CSS = """
    SettingsScreen .credit {
        color: $text-muted;
        padding: 0 2;
        margin-top: 1;
        text-align: center;
    }
    SettingsScreen #library-path {
        color: $accent;
        text-style: bold;
        padding: 0 1;
    }
    SettingsScreen #btn-change-library {
        margin: 1 0;
    }
    """

    def __init__(
        self,
        settings: dict[str, object],
        db_settings: dict[str, object] | None = None,
        on_clear_history: Callable[[], int] | None = None,
        lang: str = "de",
    ) -> None:
        merged = dict(settings)
        merged.update(db_settings or {})
        super().__init__(merged, lang=lang)
        self._on_clear_history = on_clear_history

        self._cover_renderer = str(merged.get("cover_renderer", "halfblock"))
        try:
            self._visualizer_mode = VisualizerMode(
                str(merged.get("visualizer_mode", VisualizerMode.BARS.value)),
            )
        except ValueError:
            self._visualizer_mode = VisualizerMode.BARS
        self._visualizer_rainbow = bool(merged.get("visualizer_rainbow", False))
        self._journal_mode = str(merged.get("db_journal_mode", "DELETE")).upper()
        if self._journal_mode not in _JOURNAL_MODES:
            self._journal_mode = "DELETE"
        self._history_enabled = bool(merged.get("history_enabled", False))
        try:
            self._history_limit = int(str(merged.get("history_limit", 1000)))
        except (TypeError, ValueError):
            self._history_limit = 1000

        # Default-Musik-Verzeichnis (settings.music_library). Wird im
        # Bibliothek-Tab als aktueller Pfad angezeigt und kann ueber den
        # "Verzeichnis wechseln..."-Button via LibraryPickerScreen geaendert
        # werden. Aenderungen landen beim Save in result["music_library"].
        self._music_library = str(merged.get("music_library", "") or "")

        self._resume_on_start = bool(merged.get("resume_on_start", False))
        self._layout = layouts.active_name(merged)
        self._layout_names = layouts.names(merged)
        leveling = str(merged.get("volume_leveling", ""))
        self._volume_leveling = leveling if leveling in {mode.value for mode in VolumeLeveling} else "off"
        self._translation_target = target_or_default(merged.get("translation_target"))

        # Tastenbelegung: Stil, Vim-Ebene. Die eigenen Belegungen bleiben der
        # Datei vorbehalten - eine Tastenfang-Oberflaeche waere ein eigenes
        # Vorhaben, und der Hinweis nennt den Ort.
        self._keymap_style = str(merged.get("keymap_style", "") or "")
        if self._keymap_style not in _KEYMAP_STYLES:
            self._keymap_style = ""
        self._keymap_vim = bool(merged.get("keymap_vim", False))

        # Auto-Titel (Titel ergaenzen): Quellen + AcoustID-API-Key.
        self._auto_title_musicbrainz = bool(merged.get("auto_title_musicbrainz", True))
        self._auto_title_from_filename = bool(merged.get("auto_title_from_filename", True))
        self._auto_title_acoustid = bool(merged.get("auto_title_acoustid", False))
        self._auto_title_acoustid_key = str(merged.get("auto_title_acoustid_key", "") or "")

        self._translation_email = str(merged.get("translation_email", "") or "")

    # --- Hooks von BaseSettingsScreen ---

    def app_tabs(self) -> ComposeResult:
        """App-spezifische Tabs: Bibliothek, Wiedergabe, Cover, Visualizer, Datenbank, Verlauf."""
        with TabPane(t("settings.tab_library"), id="tab-library"), VerticalScroll():
            yield from self._library_fields()
        with TabPane(t("settings.tab_playback"), id="tab-playback"), VerticalScroll():
            yield from self._playback_fields()
        with TabPane(t("settings.tab_cover"), id="tab-cover"), VerticalScroll():
            yield from self._cover_fields()
        with TabPane(t("settings.tab_visualizer"), id="tab-visualizer"), VerticalScroll():
            yield from self._visualizer_fields()
        with TabPane(t("settings.tab_database"), id="tab-database"), VerticalScroll():
            yield from self._database_fields()
        with TabPane(t("settings.tab_history"), id="tab-history"), VerticalScroll():
            yield from self._history_fields()
        with TabPane(t("settings.tab_autotitle"), id="tab-autotitle"), VerticalScroll():
            yield from self._autotitle_fields()
        with TabPane(t("settings.tab_translation"), id="tab-translation"), VerticalScroll():
            yield from self._translation_fields()
        with TabPane(t("settings.tab_keymap"), id="tab-keymap"), VerticalScroll():
            yield from self._keymap_fields()

    def collect_app_settings(self, settings: dict[str, object]) -> None:
        """Sammelt die Werte der App-Tabs ins Ergebnis-Dict."""
        graphics_enabled = self._get_checkbox("check-cover-graphics")
        settings["cover_renderer"] = "graphics" if graphics_enabled else "halfblock"

        visualizer_mode = self._get_select_value(
            "select-visualizer-mode",
            self._visualizer_mode.value,
        )
        try:
            VisualizerMode(visualizer_mode)
        except ValueError:
            visualizer_mode = VisualizerMode.BARS.value
        settings["layout"] = self._get_select_value("select-layout", self._layout)
        settings["visualizer_mode"] = visualizer_mode
        settings["visualizer_rainbow"] = self._get_checkbox("check-visualizer-rainbow")

        journal_mode = self._get_select_value("select-journal-mode", self._journal_mode)
        if journal_mode not in _JOURNAL_MODES:
            journal_mode = "DELETE"
        settings["db_journal_mode"] = journal_mode

        settings["history_enabled"] = self._get_checkbox("check-history-enabled")
        settings["history_limit"] = self._get_int_input(
            "input-history-limit",
            self._history_limit,
            minimum=10,
            maximum=1_000_000,
        )

        settings["music_library"] = self._music_library
        settings["resume_on_start"] = self._get_checkbox("check-resume")
        settings["volume_leveling"] = self._get_select_value("select-leveling", self._volume_leveling)
        settings["translation_target"] = self._get_select_value("select-target", self._translation_target)

        settings["auto_title_musicbrainz"] = self._get_checkbox("check-autotitle-mb")
        settings["auto_title_from_filename"] = self._get_checkbox("check-autotitle-filename")
        settings["auto_title_acoustid"] = self._get_checkbox("check-autotitle-acoustid")
        settings["auto_title_acoustid_key"] = self._get_text_input(
            "input-autotitle-acoustid-key",
            self._auto_title_acoustid_key,
        )

        settings["translation_email"] = self._get_text_input(
            "input-translation-email",
            self._translation_email,
        )

        stil = self._get_select_value("select-keymap-style", self._keymap_style)
        settings["keymap_style"] = stil if stil in _KEYMAP_STYLES else ""
        settings["keymap_vim"] = self._get_checkbox("check-keymap-vim")

    def storage_paths(self) -> list[tuple[str, Path]]:
        """Speicherorte fuer den Speicherort-Tab."""
        return [
            (t("settings.storage_settings"), _DATA_DIR / "settings.json"),
            (t("settings.storage_database"), _DATA_DIR / "retro-amp.db"),
            (t("settings.storage_disclaimer"), _DATA_DIR / "disclaimer.json"),
            (t("settings.storage_lyrics"), _DATA_DIR / "lyrics"),
            (t("settings.storage_notes"), _DATA_DIR / "notes"),
        ]

    # --- Feld-Builder ---

    def _keymap_fields(self) -> ComposeResult:
        """Felder fuer den Tastatur-Tab."""
        optionen: list[tuple[str, str]] = [
            (t("settings.keymap_style_auto"), ""),
            (t("settings.keymap_style_classic"), KeymapStyle.CLASSIC.value),
            (t("settings.keymap_style_function_keys"), KeymapStyle.FUNCTION_KEYS.value),
        ]
        with Horizontal(classes="settings-row"):
            yield Label(t("settings.keymap_style"))
            yield Select[str](
                options=optionen,
                value=self._keymap_style,
                allow_blank=False,
                id="select-keymap-style",
            )
        yield Static(t("settings.keymap_style_hint"), classes="settings-hint")
        with Horizontal(classes="settings-row"):
            yield Label(t("settings.keymap_vim"))
            yield Checkbox(
                t("settings.keymap_vim_checkbox"),
                value=self._keymap_vim,
                id="check-keymap-vim",
            )
        yield Static(self._vim_tabelle(), classes="settings-hint")
        yield Static(t("settings.keymap_vim_hint"), classes="settings-hint")
        yield Static(t("settings.keymap_custom_hint"), classes="settings-hint")

    def _vim_tabelle(self) -> Table:
        """Baut die Tastentabelle der Vim-Ebene.

        Als Absatz ist die Aufzaehlung schwer zu lesen - vier Zeilen mit
        ausgerichteten Spalten sind auf einen Blick zu erfassen. Ohne Rahmen,
        damit sie neben den anderen Hinweisen nicht wie ein eigener Kasten
        wirkt.

        Returns:
            Die Tabelle, fertig zum Anzeigen in einem `Static`.
        """

        # Nur die Zeile mit der Steuerungstaste braucht Uebersetzung, die
        # Buchstaben heissen in jeder Sprache gleich. Dateiliste und Baum
        # stehen als eigene Spalten da: nur h und l unterscheiden sich, und
        # genau das sieht man so auf einen Blick.
        zeilen: tuple[tuple[str, str, str], ...] = (
            ("j / k", t("settings.keymap_vim_line"), t("settings.keymap_vim_line")),
            (
                t("settings.keymap_vim_key_page"),
                t("settings.keymap_vim_page"),
                t("settings.keymap_vim_page"),
            ),
            ("g / G", t("settings.keymap_vim_ends"), t("settings.keymap_vim_ends")),
            ("h / l", t("settings.keymap_vim_column"), t("settings.keymap_vim_node")),
        )
        tabelle = Table(box=None, pad_edge=False, padding=(0, 2, 0, 0), show_edge=False)
        tabelle.add_column(t("settings.keymap_vim_col_key"), style="bold")
        tabelle.add_column(t("settings.keymap_vim_col_table"))
        tabelle.add_column(t("settings.keymap_vim_col_tree"))
        for taste, tabellenwirkung, baumwirkung in zeilen:
            tabelle.add_row(taste, tabellenwirkung, baumwirkung)
        return tabelle

    def _library_fields(self) -> ComposeResult:
        """Felder fuer den Bibliothek-Tab."""
        yield Label(t("settings.library_path_label"))
        yield Static(self._music_library or "—", id="library-path", markup=False)
        yield Button(
            t("settings.library_change_button"),
            id="btn-change-library",
            variant="primary",
        )
        yield Static(t("settings.library_hint"), classes="settings-hint")

    def _playback_fields(self) -> ComposeResult:
        """Felder fuer den Wiedergabe-Tab."""
        with Horizontal(classes="settings-row"):
            yield Label(t("settings.resume_label"))
            yield Checkbox(t("settings.resume_checkbox"), value=self._resume_on_start, id="check-resume")
        yield Static(t("settings.resume_hint"), classes="settings-hint")
        with Horizontal(classes="settings-row"):
            yield Label(t("settings.leveling_label"))
            yield Select[str](
                options=[(t(f"leveling.{mode.value}"), mode.value) for mode in VolumeLeveling],
                value=self._volume_leveling,
                allow_blank=False,
                id="select-leveling",
            )
        yield Static(t("settings.leveling_hint"), classes="settings-hint")

    def _cover_fields(self) -> ComposeResult:
        """Felder fuer den Cover-Tab."""
        with Horizontal(classes="settings-row"):
            yield Label(t("settings.cover_graphics_label"))
            yield Checkbox(
                t("settings.cover_graphics_checkbox"),
                value=(self._cover_renderer == "graphics"),
                id="check-cover-graphics",
            )
        yield Static(t("settings.cover_graphics_hint"), classes="settings-hint")
        yield Static(
            t("settings.cover_graphics_credit"),
            classes="credit",
            markup=True,
        )

    def _visualizer_fields(self) -> ComposeResult:
        """Felder fuer den Visualizer-Tab."""
        with Horizontal(classes="settings-row"):
            yield Label(t("settings.layout_label"))
            yield Select[str](
                options=[(Content(layout_label(name)), name) for name in self._layout_names],
                value=self._layout,
                allow_blank=False,
                id="select-layout",
            )
        yield Static(t("settings.layout_hint"), classes="settings-hint")
        options: list[tuple[str, str]] = [
            (t(f"visualizer.mode_{mode.value}"), mode.value) for mode in _VISUALIZER_MODES
        ]
        with Horizontal(classes="settings-row"):
            yield Label(t("settings.visualizer_mode_label"))
            yield Select[str](
                options=options,
                value=self._visualizer_mode.value,
                allow_blank=False,
                id="select-visualizer-mode",
            )
        yield Static(t("settings.visualizer_mode_hint"), classes="settings-hint")
        with Horizontal(classes="settings-row"):
            yield Label(t("settings.visualizer_rainbow_label"))
            yield Checkbox(
                t("settings.visualizer_rainbow_checkbox"),
                value=self._visualizer_rainbow,
                id="check-visualizer-rainbow",
            )
        yield Static(t("settings.visualizer_rainbow_hint"), classes="settings-hint")

    def _database_fields(self) -> ComposeResult:
        """Felder fuer den Datenbank-Tab."""
        with Horizontal(classes="settings-row"):
            yield Label(t("settings.db_journal_label"))
            yield Select[str](
                options=[(mode, mode) for mode in _JOURNAL_MODES],
                value=self._journal_mode,
                allow_blank=False,
                id="select-journal-mode",
            )
        yield Static(t("settings.db_journal_hint"), classes="settings-hint")

    def _history_fields(self) -> ComposeResult:
        """Felder fuer den Verlauf-Tab."""
        with Horizontal(classes="settings-row"):
            yield Label(t("settings.history_enable_label"))
            yield Checkbox(
                t("settings.history_enable_checkbox"),
                value=self._history_enabled,
                id="check-history-enabled",
            )
        with Horizontal(classes="settings-row"):
            yield Label(t("settings.history_limit_label"))
            yield Input(
                value=str(self._history_limit),
                type="integer",
                id="input-history-limit",
            )
        with Horizontal(classes="settings-row"):
            yield Label("")
            yield Button(
                t("settings.history_clear_button"),
                variant="warning",
                id="btn-clear-history",
            )
        yield Static(t("settings.history_hint"), classes="settings-hint")

    def _autotitle_fields(self) -> ComposeResult:
        """Felder fuer den Auto-Titel-Tab (Quellen + AcoustID-API-Key)."""
        with Horizontal(classes="settings-row"):
            yield Label(t("settings.autotitle_mb_label"))
            yield Checkbox(
                t("settings.autotitle_mb_checkbox"),
                value=self._auto_title_musicbrainz,
                id="check-autotitle-mb",
            )
        yield Static(t("settings.autotitle_mb_hint"), classes="settings-hint")
        with Horizontal(classes="settings-row"):
            yield Label(t("settings.autotitle_filename_label"))
            yield Checkbox(
                t("settings.autotitle_filename_checkbox"),
                value=self._auto_title_from_filename,
                id="check-autotitle-filename",
            )
        yield Static(t("settings.autotitle_filename_hint"), classes="settings-hint")
        with Horizontal(classes="settings-row"):
            yield Label(t("settings.autotitle_acoustid_label"))
            yield Checkbox(
                t("settings.autotitle_acoustid_checkbox"),
                value=self._auto_title_acoustid,
                id="check-autotitle-acoustid",
            )
        with Horizontal(classes="settings-row"):
            yield Label(t("settings.autotitle_acoustid_key_label"))
            yield Input(
                value=self._auto_title_acoustid_key,
                password=True,
                placeholder=t("settings.autotitle_acoustid_key_placeholder"),
                id="input-autotitle-acoustid-key",
            )
        yield Static(t("settings.autotitle_acoustid_hint"), classes="settings-hint")

    def _translation_fields(self) -> ComposeResult:
        """Felder fuer den Uebersetzungs-Tab."""
        with Horizontal(classes="settings-row"):
            yield Label(t("settings.target_label"))
            yield Select[str](
                options=[(name, code) for code, name in TARGET_LANGUAGES.items()],
                value=self._translation_target,
                allow_blank=False,
                id="select-target",
            )
        with Horizontal(classes="settings-row"):
            yield Label(t("settings.translation_email_label"))
            yield Input(
                value=self._translation_email,
                placeholder=t("settings.translation_email_placeholder"),
                id="input-translation-email",
            )
        yield Static(t("settings.translation_email_hint"), classes="settings-hint")

    # --- Button-Handling ---

    @on(Button.Pressed, "#btn-change-library")
    def _on_change_library_pressed(self) -> None:
        """Oeffnet den LibraryPickerScreen und uebernimmt den gewaehlten Pfad.

        Aenderung wird erst beim Speichern (Ctrl+S) persistiert; bis dahin
        sieht der Nutzer den neuen Pfad nur im Label.
        """
        from pathlib import Path as _Path

        candidates: list[_Path] = []
        if self._music_library:
            current = _Path(self._music_library)
            if current.is_dir():
                candidates.append(current)
        music_dir = _Path.home() / "Music"
        if music_dir.is_dir() and music_dir not in candidates:
            candidates.append(music_dir)
        self.app.push_screen(
            LibraryPickerScreen(candidates),
            callback=self._on_library_picker_result,
        )

    def _on_library_picker_result(self, chosen: object) -> None:
        """Callback vom LibraryPicker — Pfad ins Label uebernehmen."""
        from pathlib import Path as _Path

        if not isinstance(chosen, _Path):
            return
        self._music_library = str(chosen)
        with contextlib.suppress(Exception):
            self.query_one("#library-path", Static).update(self._music_library)

    @on(Button.Pressed, "#btn-clear-history")
    def _on_clear_history_pressed(self) -> None:
        """Verlauf sofort loeschen (ohne Dialog zu schliessen).

        Eigener `@on`-Handler statt eines `on_button_pressed`-Overrides:
        Textual ruft `on_button_pressed` ueber die gesamte MRO auf, ein
        Override duerfte daher kein `super()` rufen. Die Basis ignoriert
        unbekannte Button-IDs (ab textual-widgets 0.25.0), sodass dieser
        Klick den Dialog nicht schliesst.
        """
        if self._on_clear_history is None:
            return
        try:
            count = self._on_clear_history()
        except Exception:
            count = 0
        self.app.notify(
            t("settings.history_cleared", count=count),
            severity="information",
        )

    # --- Widget-Wert-Helfer ---

    def _get_checkbox(self, checkbox_id: str) -> bool:
        try:
            return bool(self.query_one(f"#{checkbox_id}", Checkbox).value)
        except Exception:
            return False

    def _get_text_input(self, input_id: str, fallback: str) -> str:
        try:
            return str(self.query_one(f"#{input_id}", Input).value).strip()
        except Exception:
            return fallback

    def _get_select_value(self, select_id: str, fallback: str) -> str:
        try:
            value = self.query_one(f"#{select_id}", Select).value
            return str(value) if value is not Select.BLANK else fallback
        except Exception:
            return fallback

    def _get_int_input(
        self,
        input_id: str,
        fallback: int,
        minimum: int,
        maximum: int,
    ) -> int:
        try:
            raw = self.query_one(f"#{input_id}", Input).value.strip()
            if not raw:
                return fallback
            value = int(raw)
        except (ValueError, Exception):
            return fallback
        return max(minimum, min(maximum, value))
