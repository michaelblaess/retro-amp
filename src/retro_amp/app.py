"""retro-amp — Textual App (Composition Root)."""

from __future__ import annotations

import contextlib
import dataclasses
import logging
import os
import random
import re
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any, cast

logger = logging.getLogger(__name__)

# Shuffle-Gedaechtnis der Liste, aus der gerade gespielt wird. Kein Ordnerpfad,
# damit es sich nicht mit dem Gedaechtnis eines Ordners mischt.
_QUEUE_SHUFFLE_KEY = "<queue>"

# Zeichen vor dem Listennamen in der Transportleiste. Einfach breit, wie alles dort.
_ICON_FAVORITES = "\u2605"
_ICON_PLAYLIST = "\u266b"
_ICON_UP_NEXT = "\u00bb"


@dataclasses.dataclass(frozen=True)
class PlayQueue:
    """Liste, aus der gerade gespielt wird (Favoriten, eine Playlist).

    Beides als Funktion statt als fester Wert: der Baum wird neu aufgebaut,
    wenn ein Eintrag dazukommt oder verschwindet, und die Liste soll dem folgen.
    """

    paths: Callable[[], list[Path]]
    """Liefert die Titel in der angezeigten Reihenfolge."""

    highlight: Callable[[Path], object]
    """Zieht den Cursor im zugehoerigen Baum auf den laufenden Titel nach."""

    label: str
    """Name fuer die Transportleiste, etwa ``★ Favoriten``. Ohne breite Zeichen."""

    icon: str
    """Zeichen allein, fuer die Kurzform in einem schmalen Fenster."""


@dataclasses.dataclass(frozen=True)
class InterruptedPlayback:
    """Wiedergabe, die ein Dialog unterbrochen hat, weil er die Datei braucht."""

    track: AudioTrack
    position: float
    paused: bool


@dataclasses.dataclass(frozen=True)
class Detour:
    """Merkt sich, wo es nach der Warteschlange weitergeht."""

    track: AudioTrack | None
    """Titel vor dem ersten eingereihten. None, wenn vorher nichts lief."""

    queue: PlayQueue | None
    """Liste, aus der er kam. None heisst: der Ordner bestimmt die Reihenfolge."""


from rich.errors import MarkupError
from rich.markup import escape
from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.containers import Vertical
from textual.events import Click
from textual.widgets import (
    DirectoryTree,
    Footer,
    Header,
    Input,
    RichLog,
    Static,
    TabbedContent,
    TabPane,
)
from textual_widgets import (
    DISCLAIMER_VERSION,
    DROP_LABELS,
    ContextMenuItem,
    ContextMenuScreen,
    CrashGuard,
    DisclaimerScreen,
    DisclaimerStore,
    DockArea,
    DockPane,
    DockSide,
    HorizontalSplitter,
    SearchInputWithHistory,
    pane_ids,
    set_terminal_title,
)
from textual_widgets.keymap import KeyBinding, KeymapProblem

from . import __author__, __version__, __year__, keymap, layouts
from .domain.models import (
    AudioFormat,
    AudioTrack,
    PlaybackState,
    RepeatMode,
    TitleProposal,
    VisualizerMode,
    VolumeLeveling,
)
from .domain.search_text import matches
from .i18n import current_language, t
from .infrastructure.acoustid_client import AcoustIDClient
from .infrastructure.audio_player import PygameAudioPlayer
from .infrastructure.database import Database
from .infrastructure.m3u import M3uContent, read_m3u, write_m3u
from .infrastructure.metadata_reader import MutagenMetadataReader
from .infrastructure.musicbrainz_client import MusicBrainzClient
from .infrastructure.playlist_migration import migrate_markdown_playlists
from .infrastructure.remote_bridge import RemoteBridge, status_from_state
from .infrastructure.session import clear_session, load_session, save_session
from .infrastructure.settings import JsonSettingsStore
from .infrastructure.single_instance import acquire_lock, read_play_request, release_lock
from .infrastructure.spectrum import NO_SPECTRUM_EXTENSIONS, SpectrumAnalyzer
from .infrastructure.sqlite_history_repository import SqliteHistoryRepository
from .infrastructure.sqlite_playlist_repository import SqlitePlaylistRepository
from .infrastructure.sqlite_search_history_repository import SqliteSearchHistoryRepository
from .infrastructure.tag_io import MutagenTagIO
from .infrastructure.trash import fits_in_trash
from .layout_labels import layout_label
from .screens.layout_name_screen import LayoutNameScreen
from .screens.library_picker_screen import LibraryPickerScreen
from .screens.m3u_screen import M3uScreen
from .screens.visualizer_screen import VisualizerScreen
from .services.details_service import DetailsResult, DetailsService
from .services.history_service import DEFAULT_HISTORY_LIMIT, HistoryService
from .services.liner_notes_service import LinerNotesService
from .services.lyrics_service import TARGET_LANGUAGES, LyricsService, target_or_default
from .services.metadata_service import MetadataService
from .services.player_service import PlayerService
from .services.playlist_service import FAVORITES_NAME, PlaylistService, display_playlist_name
from .services.sleep_timer import SLEEP_MINUTES, SleepTimer
from .services.tagging_service import TaggingService
from .services.up_next_service import UpNextService
from .themes import (
    DEFAULT_THEME,
    RETRO_THEME_NAMES,
    RETRO_THEMES,
    THEME_DISPLAY_NAMES,
    css_variables,
    migrate_theme_name,
    surface_palette,
)
from .widgets.control_panel import ControlPanel
from .widgets.cover_art_panel import CoverArtPanel
from .widgets.details_panel import DetailsPanel
from .widgets.favorites_tree import FavoritesTree
from .widgets.file_table import FileTable
from .widgets.folder_browser import FolderBrowser
from .widgets.fullscreen_visualizer import FullscreenVisualizer
from .widgets.history_tree import HistoryTree
from .widgets.info_panel import InfoPanel
from .widgets.lyrics_panel import LyricLine, LyricsPanel
from .widgets.path_context_tree import PathContextTree
from .widgets.player_menu import PlayerMenuRequested
from .widgets.playlist_tree import PlaylistTree
from .widgets.quick_jump_sidebar import QuickJumpHeader, QuickJumpSidebar
from .widgets.search_tree import SearchTree
from .widgets.translation_panel import TranslationPanel
from .widgets.transport_bar import TransportBar
from .widgets.visualizer import Visualizer
from .widgets.youtube_panel import YoutubePanel


def _sanitize_filename(name: str) -> str:
    """Erzeugt einen sicheren Dateinamen (keine Pfad-/Wildcard-Zeichen)."""
    safe = re.sub(r'[<>:"/\\|?*]', "_", name).strip(". ")
    return safe[:120]


def _as_float(value: object, default: float) -> float:
    """Zahl aus einer JSON-Datei, bei unbrauchbarem Inhalt der Vorgabewert."""
    try:
        return float(cast("str | float", value))
    except (TypeError, ValueError):
        return default


# So viele Titel werden nacheinander uebersprungen, wenn sie sich nicht starten
# lassen. Begrenzt, damit ein Ordner voller defekter Dateien nicht durchrauscht.
_MAX_FAILED_STARTS = 3


# Aktionen, deren Taste ein fokussiertes Eingabefeld selbst braucht. Eine
# priority-Bindung der App faengt die Taste sonst ab, bevor das Feld sie sieht.
# Gemessen an Textual 8.2.6 (tests/test_input_keys.py): betroffen sind "-", "+"
# und "/" - Buchstaben, Komma, Punkt und Leerzeichen reicht Textual von sich aus
# an das Feld durch, dort ist der Schutz also nicht noetig.
# Was im Vollbild weiter geht: alles, was die Wiedergabe steuert. Der Rest braucht
# Listen, die dort nicht zu sehen sind.
VOLLBILD_AKTIONEN: frozenset[str] = frozenset(
    {
        "toggle_fullscreen",
        "toggle_pause",
        "stop",
        "previous_track",
        "next_track",
        "seek_backward",
        "seek_forward",
        "volume_up",
        "volume_down",
        "toggle_shuffle",
        "cycle_repeat",
        "toggle_favorite",
        "show_queue",
        "sleep_timer",
        "cycle_theme",
    }
)

DOCK_SIDES: tuple[DockSide, ...] = ("left", "right", "top", "bottom")
PANE_STEP = 2

INPUT_EIGENE_TASTEN: frozenset[str] = frozenset(
    {
        "delete_file",
        "volume_up",
        "volume_down",
        "focus_search",
    }
)


class RetroAmpApp(CrashGuard, App[object]):
    """retro-amp — Terminal-Musikplayer mit Retro-Charme."""

    CSS_PATH = "app.tcss"
    TITLE = f"retro-amp v{__version__}"

    def __init__(self, start_path: str = "", play_file: str = "") -> None:
        super().__init__()

        # Crash-Guard: Fehlerdialog statt Total-Absturz, Sprache aus i18n
        self.crash_guard_lang = current_language()

        # Die Tastenbelegung braucht die Einstellungen und wird deshalb erst
        # weiter unten gebunden, sobald der Einstellungsspeicher steht.
        self._action_keymap: dict[str, KeyBinding] = {}
        self._keymap_problems: tuple[KeymapProblem, ...] = ()

        # Retro-Themes registrieren
        for retro_theme in RETRO_THEMES:
            self.register_theme(retro_theme)

        # Infrastructure (Composition Root — hier wird verdrahtet)
        self._audio_player = PygameAudioPlayer()
        self._metadata_reader = MutagenMetadataReader()
        self._tag_io = MutagenTagIO()
        self._settings_store = JsonSettingsStore()
        self._database = Database()
        self._database.open()
        self._playlist_store = SqlitePlaylistRepository(self._database.connection)
        # Einmalige Migration der alten ~/.retro-amp/playlists/*.md-Dateien.
        # Entfernt MD-Dateien nach erfolgreichem Import; spaetere Starts sind No-Ops.
        migrate_markdown_playlists(
            Path.home() / ".retro-amp" / "playlists",
            self._playlist_store,
        )
        self._spectrum_analyzer = SpectrumAnalyzer()

        # Services
        self._player_service = PlayerService(self._audio_player)
        self._metadata_service = MetadataService(self._metadata_reader)
        self._musicbrainz_client = MusicBrainzClient(__version__, on_log=self._log_from_thread)
        self._remote_bridge = RemoteBridge(__version__)
        self._acoustid_client = AcoustIDClient(
            key_provider=self._acoustid_api_key,
            on_log=self._log_from_thread,
        )
        self._tagging_service = TaggingService(
            self._tag_io,
            self._musicbrainz_client,
            self._acoustid_client,
        )
        self._playlist_service = PlaylistService(self._playlist_store)
        self._history_repo = SqliteHistoryRepository(self._database.connection)
        self._search_history_repo = SqliteSearchHistoryRepository(self._database.connection)
        # Auf 100 Eintraege begrenzen — verhindert unbegrenztes Wachstum.
        self._search_history_repo.trim(100)
        self._history_service = HistoryService(
            self._history_repo,
            is_enabled=lambda: self._database.get_bool_setting("history_enabled", False),
            get_limit=lambda: self._database.get_int_setting(
                "history_limit",
                DEFAULT_HISTORY_LIMIT,
            ),
        )
        self._liner_notes_service = LinerNotesService()
        self._lyrics_service = LyricsService(
            on_log=self._log_from_thread,
            email_provider=self._translation_email,
            target_provider=self._translation_target,
        )
        self._details_service = DetailsService()

        # Generations-Counter fuer Lyrics-Thread-Cancellation
        self._lyrics_generation: int = 0
        # Generations-Counter fuer Details-Thread-Cancellation
        self._details_generation: int = 0

        # Settings laden
        settings = self._settings_store.load()
        # JSON-Wert: float() wirft bei ungueltigem Typ wie bisher
        self._player_service.set_volume(_as_float(settings.get("volume"), 0.8))
        self._player_service.set_leveling(self._load_leveling())

        # Tastenbelegung binden. Erst hier, weil Stil, Vim-Schalter und eigene
        # Belegungen aus den Einstellungen kommen.
        self._apply_keymap(settings)

        # Gespeichertes Theme anwenden — alte Slugs migrieren
        # (textual-themes 0.5 hat die meisten Themes umbenannt).
        saved_theme = str(settings.get("theme", DEFAULT_THEME))
        migrated = migrate_theme_name(saved_theme)
        if migrated != saved_theme:
            settings["theme"] = migrated
            self._settings_store.save(settings)
            saved_theme = migrated
        if saved_theme in RETRO_THEME_NAMES:
            self.theme = saved_theme
        else:
            self.theme = DEFAULT_THEME

        # Baumwurzel bestimmen (immer der Musik-Root, nicht der letzte Ordner)
        self._needs_library_picker = False
        saved_library = str(settings.get("music_library", ""))
        library = Path(saved_library) if saved_library and Path(saved_library).is_dir() else None

        if start_path:
            self._tree_root = Path(start_path).expanduser().resolve()
            # Ein CLI-Pfad ist ein Ausflug, KEINE neue Bibliothek — er darf die
            # persistierte music_library nicht kapern (sonst macht ein einmaliges
            # "retro-amp <temp-ordner>" den Temp-Ordner dauerhaft zur Library und
            # die globale Suche findet die eigene Sammlung nicht mehr).
            # Nur wenn noch gar keine Bibliothek gesetzt ist, dient er als
            # Erstbelegung.
            if library is None:
                library = self._tree_root
                settings["music_library"] = str(library)
                self._settings_store.save(settings)
        elif library is not None:
            self._tree_root = library
        else:
            # Kein gespeicherter Pfad — Picker beim Start zeigen
            self._needs_library_picker = True
            self._tree_root = Path.home() / "Music" if (Path.home() / "Music").is_dir() else Path.home()

        if not self._tree_root.is_dir():
            self._tree_root = Path.home()

        # Persistierte Musik-Bibliothek separat tracken — die Sidebar-"Musik"-Taste
        # und die globale Suche gehen immer hierhin, auch wenn _tree_root
        # tempotaer auf einem anderen Ordner (Downloads, Drive, CLI-Pfad) steht.
        self._music_library = library if library is not None else self._tree_root

        # Autoplay-Datei (z.B. Doppelklick auf MP3)
        self._autoplay_file: Path | None = None
        if play_file:
            pf = Path(play_file).expanduser().resolve()
            if pf.is_file():
                self._autoplay_file = pf
                parent = pf.parent
                self._needs_library_picker = False
                # Datei ausserhalb der Library: Tree-Root temporaer anpassen
                try:
                    parent.relative_to(self._tree_root)
                except ValueError:
                    self._tree_root = parent

        # Letzter besuchter Ordner (fuer rechte Tabelle beim Start)
        if self._autoplay_file:
            self._initial_scan_path = self._autoplay_file.parent
        else:
            last_path_str = str(settings.get("last_path", ""))
            self._initial_scan_path = Path(last_path_str) if last_path_str else self._tree_root
            if not self._initial_scan_path.is_dir():
                self._initial_scan_path = self._tree_root

        # Log-Zeilen fuer Copy-Funktion
        self._log_lines: list[str] = []

        # Timer-Handle fuer Position-Updates
        self._position_timer: object | None = None

        # Aktuelle Tracks im rechten Panel
        self._current_tracks: list[AudioTrack] = []

        # Liste, aus der gerade gespielt wird (Favoriten, Playlist). Solange sie gesetzt ist,
        # bestimmt sie den naechsten Titel - nicht der Ordner des laufenden Titels.
        # Als Funktion, damit ein inzwischen entfernter Favorit nicht mehr drankommt.
        self._queue_source: PlayQueue | None = None

        # Eingereihte Titel kommen vor allem anderen dran. Solange einer davon laeuft,
        # steht in _detour, wohin es danach zurueckgeht.
        self._up_next = UpNextService()
        self._player_menu_at: tuple[int, int] = (0, 0)
        self._m3u_playlist: str = ""
        self._detour: Detour | None = None

        # Defekte Dateien beim Weiterspielen: wie viele in Folge, und ob der laufende
        # Titel von selbst drankam oder gewaehlt wurde
        self._failed_starts: int = 0
        self._advancing: bool = False
        self._started_by_advance: bool = False

        # Nach dem Einschlaf-Timer geht die Leertaste beim naechsten Titel weiter
        self._sleep_timer = SleepTimer()
        self._resume_with_next: bool = False

        # Shuffle-Modus
        self._shuffle_mode: bool = False
        # Shuffle-History pro Ordner: dir_path -> (gespielte Pfade, letzter Zugriff)
        self._shuffle_history: dict[str, tuple[set[str], float]] = {}

        # Repeat-Modus
        self._repeat_mode: RepeatMode = RepeatMode.OFF

        # Session-Save Throttling (alle 10 Ticks = 5 Sekunden)
        self._session_tick_counter: int = 0

        # Letztes Cover-Art-Ergebnis fuer Now-Playing-Screen
        self._last_cover: tuple[str, str, bytes | None] | None = None

        # Dedup-Fenster: verhindert, dass derselbe Track innerhalb kurzer
        # Zeit zweimal gestartet wird (eine Mausinteraktion kann ueber
        # mehrere Pfade _play_track triggern, z.B. Tree-Select + spaeter
        # eintreffender Scan-Apply).
        self._last_play_path: str | None = None
        self._last_play_time: float = 0.0

        # Kontextmenue im Ordner-Baum: Ziel des zuletzt geoeffneten Menues.
        # Der ContextMenuScreen liefert im Callback nur die Action-Id zurueck.
        self._tree_menu_path: Path | None = None
        self._tree_menu_is_dir: bool = False

        # Kontextmenue in Favoriten-/Verlaufs-/Such-Baum: Pfad des Menue-Ziels
        # (None bei Gruppenknoten). Den Knoten selbst haelt das Widget.
        self._list_menu_path: Path | None = None
        # Playlist des zuletzt geoeffneten Playlist-Kontextmenues
        self._menu_playlist_name: str = ""

        # Pfade, die nach der Playlist-Auswahl hinzugefuegt werden sollen
        self._pending_playlist_paths: list[Path] = []

        self._disclaimer = DisclaimerStore(Path.home() / ".retro-amp" / "disclaimer.json")

        # Ordner ueber das Kontextmenue abspielen: der Scan laeuft im Thread,
        # gespielt wird erst wenn das Ergebnis fuer genau diesen Ordner da ist.
        self._play_after_scan: Path | None = None

        # Thread-Worker lassen sich nicht abbrechen. Nur das Ergebnis des
        # juengsten Laufs zaehlt, aeltere erkennen sich an ihrer Nummer.
        self._scan_generation: int = 0
        self._search_generation: int = 0

        # Titel, dessen Spektrum geladen ist oder gerade geladen wird
        self._spectrum_path: Path | None = None

        # Titel und Stelle fuer "Play" aus dem Stillstand: nach Stop der
        # gestoppte Titel, nach einem Absturz der wiederhergestellte.
        self._restart: tuple[AudioTrack, float] | None = None

    @property
    def vim_navigation(self) -> bool:
        """Ob die Vim-Ebene der navigierbaren Widgets aktiv ist.

        Die Widgets fragen das in ihrem `_on_mount`, weil die Ebene an ihnen
        haengt und nicht an der App - sie soll nur gelten, solange das Widget
        den Fokus hat.

        Returns:
            True, wenn der Anwender die Vim-Navigation eingeschaltet hat.
        """

        return bool(self._settings_store.load().get("keymap_vim", False))

    def _apply_keymap(self, settings: dict[str, object]) -> None:
        """Bindet die Tasten der aktiven Belegung.

        Ein `BINDINGS` auf Klassenebene scheidet aus zwei Gruenden aus: Es kann
        kein `t()` benutzen, und welcher Stil gilt, steht erst fest, wenn die
        Einstellungen gelesen sind. Welche Taste welche Aktion ausloest, steht
        in `retro_amp.keymap`, die Mechanik dahinter in
        `textual_widgets.keymap`.

        Args:
            settings: Die geladenen Einstellungen.
        """

        aufgeloest = keymap.resolve(settings)
        self._keymap_problems = aufgeloest.problems
        self._action_keymap = dict(aufgeloest.bindings)

        for action, binding in aufgeloest.bindings.items():
            self._bindings.bind(
                ",".join(binding.keys),
                action,
                t(keymap.LABEL_KEYS.get(action, action)),
                key_display=keymap.key_display(binding.keys[0]),
                show=binding.show,
                priority=binding.priority,
            )
        self._bindings.bind("escape", "leave_layout_editing", show=False, priority=True)
        self._apply_binding_tooltips()

    def _log_keymap_problems(self) -> None:
        """Meldet, was beim Zusammenbau der Tastenbelegung auffiel.

        Typische Faelle: eine eigene Belegung nennt eine Aktion, die es nicht
        gibt, oder die Vim-Ebene verdeckt eine Aktion der Anwendung. Beides
        waere sonst unsichtbar - die Taste tut dann einfach nichts.
        """

        for problem in self._keymap_problems:
            self._write_log(f"[!] {problem.message}")

    def _apply_binding_tooltips(self) -> None:
        """Setzt fuer jedes App-Binding einen erklaerenden Footer-Tooltip.

        Der Footer zeigt den Tooltip beim Maus-Hover ueber der Taste. Da
        `BindingsMap.bind()` keinen tooltip-Parameter kennt und `Binding`
        frozen ist, wird der Tooltip nach dem Binden per `dataclasses.replace`
        gesetzt. Welche Aktion welchen Text bekommt, steht in
        `keymap.TOOLTIP_KEYS`.
        """
        tooltips = {action: t(schluessel) for action, schluessel in keymap.TOOLTIP_KEYS.items()}
        for key, bindings in self._bindings.key_to_bindings.items():
            for i, binding in enumerate(bindings):
                tooltip = tooltips.get(binding.action)
                if tooltip:
                    self._bindings.key_to_bindings[key][i] = dataclasses.replace(binding, tooltip=tooltip)

    def compose(self) -> ComposeResult:
        yield Header()
        yield SearchInputWithHistory(
            icon="🔍",
            placeholder=t("search.placeholder"),
            entries=self._search_history_repo.list_recent(20),
            max_visible=10,
            input_id="global-search",
            dropdown_id="global-search-dropdown",
            id="global-search-wrapper",
        )
        with DockArea(
            layout=layouts.load(self._settings_store.load()),
            drop_labels={key: t(f"layout.drop_{key}", target="{target}") for key in DROP_LABELS},
            id="main-container",
        ):
            with (
                DockPane(id=layouts.FILES, title=t("pane.files"), min_width=20, min_height=5),
                TabbedContent(id="left-tabs"),
            ):
                with TabPane(t("tab.browser"), id="tab-browser"), Vertical(id="browser-pane"):
                    yield QuickJumpHeader(id="quick-jump-header")
                    yield QuickJumpSidebar(self._music_library, id="quick-jump")
                    yield HorizontalSplitter(id="quick-jump-splitter", target_id="quick-jump", min_size=3, max_size=20)
                    yield FolderBrowser(str(self._tree_root), id="folder-browser")
                with TabPane(t("tab.favorites"), id="tab-favorites"):
                    yield FavoritesTree(id="favorites-tree")
                with TabPane(t("tab.playlists"), id="tab-playlists"):
                    yield PlaylistTree(id="playlist-tree")
                with TabPane(t("tab.history"), id="tab-history"):
                    yield HistoryTree(id="history-tree")
                with TabPane(t("tab.search"), id="tab-search"):
                    yield SearchTree(id="search-tree")
            with DockPane(id=layouts.LIST, title=t("pane.list"), min_width=20, min_height=5):
                yield FileTable(id="file-table")
            with (
                DockPane(id=layouts.DETAILS, title=t("pane.details"), min_width=20, min_height=5),
                TabbedContent(id="content-tabs"),
            ):
                with TabPane(t("tab.lyrics"), id="tab-lyrics"):
                    yield LyricsPanel(id="lyrics-panel")
                with TabPane(t("tab.translation"), id="tab-translation"):
                    yield TranslationPanel(id="translation-panel")
                with TabPane(t("tab.info"), id="tab-info"):
                    yield InfoPanel(id="info-panel")
                with TabPane(t("tab.cover"), id="tab-cover"):
                    yield CoverArtPanel(
                        renderer=str(self._settings_store.load().get("cover_renderer", "halfblock")),
                        id="cover-panel",
                    )
                with TabPane(t("tab.youtube"), id="tab-youtube"):
                    yield YoutubePanel(id="youtube-panel")
                with TabPane(t("tab.details"), id="tab-details"):
                    yield DetailsPanel(id="details-panel")
            with DockPane(id=layouts.VISUALIZER, title=t("pane.visualizer"), min_width=layouts.VISUALIZER_MIN):
                yield FullscreenVisualizer(
                    mode=self._load_visualizer_mode(),
                    rainbow=self._load_visualizer_rainbow(),
                    id="visualizer",
                )
            with DockPane(
                id=layouts.CONTROLS,
                title=t("pane.controls"),
                min_width=layouts.CONTROLS_WIDTH,
                preferred_width=layouts.CONTROLS_WIDTH,
                preferred_height=layouts.BAR_HEIGHT,
            ):
                yield ControlPanel(id="control-panel")
            with DockPane(
                id=layouts.TRANSPORT,
                title=t("pane.transport"),
                min_width=layouts.TRANSPORT_MIN,
                preferred_height=layouts.BAR_HEIGHT,
            ):
                yield TransportBar(id="transport")
        yield Static(t("layout.hint"), id="layout-hint", markup=False)
        yield HorizontalSplitter(
            target_id="main-container",
            min_size=10,
            id="log-splitter",
            title=t("binding.log"),
            show_collapse=True,
            show_close=True,
        )
        yield RichLog(id="app-log", highlight=True, markup=True)
        yield Footer()

    def on_mount(self) -> None:
        """App ist bereit — Timer starten, Callbacks setzen."""
        acquire_lock()
        self._position_timer = self.set_interval(0.5, self._tick_position)
        self._player_service.set_callbacks(
            on_finished=self._on_track_finished,
            on_error=self._on_playback_error,
            on_started=self._on_track_started,
            on_output_recovered=self._on_output_recovered,
            on_start_failed=self._on_start_failed_late,
        )
        # Theme-Name in Titelleiste (Idle-Anzeige bis ein Track laeuft)
        self.sub_title = self._idle_subtitle()
        self._log_theme()
        self._log_keymap_problems()

        # Gespeicherte Splitter-Groessen anwenden (linkes Panel + File-Table)
        self._apply_quick_jump_collapsed(bool(self._settings_store.load().get("quick_jump_collapsed", True)))

        # Fokus auf Verzeichnisbaum statt Suchfeld (zeigt alle Bindings im Footer)
        self.query_one("#folder-browser", FolderBrowser).focus()

        if self._disclaimer.accepted_version == DISCLAIMER_VERSION:
            self._open_library()
        else:
            self._ask_disclaimer()

    def _ask_disclaimer(self) -> None:
        """Holt den Haftungshinweis ein, vorher wird nichts abgespielt und nichts abgefragt."""
        self.push_screen(
            DisclaimerScreen(
                app_name=f"retro-amp {__version__}",
                lang=current_language(),
                author=__author__,
                # Der Standardtext des Widgets beschreibt Scanner, die Last auf
                # fremden Servern erzeugen - hier geht es um Dateien und Dienste
                title=t("disclaimer.title"),
                intro=t("disclaimer.intro"),
                duties=(t("disclaimer.duty_rights"), t("disclaimer.duty_backup"), t("disclaimer.duty_services")),
                footer=f"© {__year__} {__author__} · github.com/michaelblaess/retro-amp",
            ),
            callback=self._on_disclaimer,
        )

    def _on_disclaimer(self, accepted: bool | None) -> None:
        """Ohne Zustimmung endet das Programm - der Hinweis ist nicht optional."""
        if not accepted:
            self.exit()
            return
        self._disclaimer.record()
        self._open_library()

    def _open_library(self) -> None:
        """Zeigt den letzten Ordner und setzt eine abgebrochene Sitzung fort."""
        # Erst hier: vor der Zustimmung soll auch von aussen nichts abgespielt werden
        self.set_interval(0.5, self._check_play_request)
        self.set_interval(0.5, self._sync_remote_bridge)
        if self._needs_library_picker:
            self._show_library_picker()
        else:
            # Initial: letzten Ordner in Tabelle laden
            self._scan_directory(self._initial_scan_path)
            # Baum zum letzten Verzeichnis aufklappen
            if self._initial_scan_path != self._tree_root:
                self._expand_tree_to_last_path()
            # Auto-Play: Datei per CLI uebergeben (z.B. Doppelklick auf MP3)
            if self._autoplay_file and self._autoplay_file.is_file():
                track = self._metadata_service.read_track(self._autoplay_file)
                self._play_track(track)
            else:
                # Session-Recovery: nach Crash letzten Track wiederherstellen
                self._restore_session()

    def _show_library_picker(self) -> None:
        """Zeigt den Library-Picker-Dialog."""
        candidates: list[Path] = []
        music_dir = Path.home() / "Music"
        if music_dir.is_dir():
            candidates.append(music_dir)
        cwd = Path.cwd().resolve()
        if cwd != Path.home() and cwd not in candidates:
            candidates.append(cwd)
        self.push_screen(
            LibraryPickerScreen(candidates),
            callback=self._on_library_picked,
        )

    def _on_library_picked(self, chosen: Path | None) -> None:
        """Callback vom Library-Picker — Pfad speichern und Baum aktualisieren."""
        if chosen is None:
            return
        self._tree_root = chosen
        self._music_library = chosen
        self._initial_scan_path = chosen
        # Pfad persistieren
        settings = self._settings_store.load()
        settings["music_library"] = str(chosen)
        self._settings_store.save(settings)
        # Baum und Tabelle mit neuem Root aktualisieren — bei einer echten
        # Library-Aenderung wollen wir wieder den Default-Label (Pfadname),
        # also den Sidebar-Override loeschen.
        browser = self.query_one("#folder-browser", FolderBrowser)
        browser.set_root_label(None)
        browser.path = str(chosen)
        browser.reload()
        self._scan_directory(chosen)
        # Sidebar-"Musik"-Eintrag aktualisieren
        with contextlib.suppress(Exception):
            self.query_one("#quick-jump", QuickJumpSidebar).set_music_library(chosen)
        self.notify(t("notify.library_changed", path=chosen))
        self._write_log(t("log.library_changed", path=chosen))

    def on_quick_jump_sidebar_path_chosen(
        self,
        event: QuickJumpSidebar.PathChosen,
    ) -> None:
        """Sidebar-Klick → Tree-Root tempotaer auf den gewaehlten Pfad setzen.

        Aendert NICHT die persistierte Musik-Library (settings.music_library);
        der naechste Start landet wieder im Default-Verzeichnis. Wer den Default
        umstellen will, nutzt den Settings-Tab "Bibliothek".

        Das Sidebar-Label (z.B. "📁 Downloads", "💾 C:\\") wird als
        Beschriftung der Tree-Wurzel uebernommen, damit oben im Baum die
        freundliche Bezeichnung statt des Vollpfads steht.
        """
        chosen = event.path
        if not chosen.is_dir():
            self.notify(t("library.error_not_found", path=chosen), severity="warning")
            return
        self._tree_root = chosen
        self._initial_scan_path = chosen
        browser = self.query_one("#folder-browser", FolderBrowser)
        # Erst Override setzen, dann Pfad — so greift der Override auch im
        # initialen reset_node() durch Textual's internen Reload-Worker.
        browser.set_root_label(event.label)
        browser.path = str(chosen)
        browser.reload()
        self._scan_directory(chosen)
        self.notify(t("notify.tree_root_changed", path=chosen))
        self._write_log(t("log.tree_root_changed", path=chosen))

    @work
    async def _expand_tree_to_last_path(self) -> None:
        """Klappt den Baum zum zuletzt besuchten Verzeichnis auf."""
        browser = self.query_one("#folder-browser", FolderBrowser)
        # Warten bis der Root-Knoten geladen ist
        await browser._add_to_load_queue(browser.root)
        await browser.expand_to_path(self._initial_scan_path)

    # --- Event-Handler fuer Widget-Messages ---

    def on_directory_tree_directory_selected(self, event: DirectoryTree.DirectorySelected) -> None:
        """Ordner im Baum ausgewaehlt — rechtes Panel aktualisieren."""
        self._scan_directory(event.path)
        self._save_last_path(event.path)
        self._write_log(t("log.folder", path=event.path))

    def on_directory_tree_file_selected(self, event: DirectoryTree.FileSelected) -> None:
        """Datei im Baum ausgewaehlt — Ordner aktualisieren und abspielen."""
        self._play_path(event.path)

    def on_file_table_track_selected(self, event: FileTable.TrackSelected) -> None:
        """Track per Enter ausgewaehlt — abspielen."""
        self._play_track(event.track)

    def on_file_table_order_changed(self, event: FileTable.OrderChanged) -> None:
        """Tabelle wurde umsortiert — Abspiel-Reihenfolge nachziehen."""
        self._current_tracks = event.tracks
        self._sync_player_track_list(highlight=False)

    # --- Actions (Keybindings) ---

    def action_toggle_pause(self) -> None:
        """Play/Pause umschalten."""
        state = self._player_service.state
        if not state.is_stopped:
            self._player_service.toggle_pause()
            self._sync_visualizer()
            self._update_transport()
            return
        if self._resume_with_next:
            self._resume_with_next = False
            self._continue_after_finish()
            if not state.is_stopped:
                return
        restart = self._restart
        if restart is not None and restart[0].path.is_file():
            track, position = restart
            self._last_play_path = None
            if self._detour is not None:
                self._start_queued(track)
            else:
                self._play_track(track, queue=self._queue_source)
            if position > 0 and state.is_playing:
                self._player_service.seek_to(position)
                self._update_transport()
        elif self._play_next_queued():
            pass
        elif self._current_tracks:
            # Nichts laeuft — ersten Track starten
            self._last_play_path = None
            self._play_track(self._current_tracks[0])

    def action_stop(self) -> None:
        """Wiedergabe stoppen und Position auf 0:00 zuruecksetzen."""
        state = self._player_service.state
        if state.is_playing or state.is_paused:
            self._player_service.stop()
            if state.current_track is not None:
                self._restart = (state.current_track, 0.0)
            self._sync_visualizer()
            self._update_transport()
            self._write_log(t("log.stop"))

    def on_control_panel_button_clicked(
        self,
        event: ControlPanel.ButtonClicked,
    ) -> None:
        """Control-Panel Button geklickt — Action dispatchen."""
        actions = {
            "prev": self.action_previous_track,
            "seek_back": self.action_seek_backward,
            "play_pause": self.action_toggle_pause,
            "seek_fwd": self.action_seek_forward,
            "next": self.action_next_track,
            "stop": self.action_stop,
            "shuffle": self.action_toggle_shuffle,
            "repeat": self.action_cycle_repeat,
            "favorite": self.action_toggle_favorite,
        }
        handler = actions.get(event.action)
        if handler:
            handler()

    def action_next_track(self) -> None:
        """Naechster Track - eingereihte zuerst, dann die laufende Liste."""
        if self._play_next_queued():
            return
        detour = self._detour
        if detour is None:
            self._step_forward()
            return
        state = self._player_service.state
        playing = state.current_track
        self._leave_detour()
        self._step_forward()
        if state.current_track is detour.track:
            # Liste zu Ende: es gibt keinen naechsten, der eingereihte laeuft weiter
            state.current_track = playing
            self._queue_source = None
            self._detour = detour

    def _step_forward(self) -> None:
        """Naechster Titel der laufenden Liste oder des Ordners (Shuffle-aware)."""
        if self._step_in_queue(1):
            return
        if self._shuffle_mode:
            next_track = self._pick_shuffle_next()
            if next_track:
                self._play_track(next_track)
                self._write_log(t("log.shuffle_play", name=next_track.display_name))
            return
        if self._player_service.state.has_next:
            self._player_service.next_track()
            self._announce_track()

    def action_previous_track(self) -> None:
        """Vorheriger Track - aus der Warteschlange zurueck zum Titel davor."""
        detour = self._detour
        if detour is not None:
            if detour.track is not None:
                self._last_play_path = None
                self._play_track(detour.track, queue=detour.queue)
            return
        if self._step_in_queue(-1):
            return
        if self._player_service.state.has_previous:
            self._player_service.previous_track()
            self._announce_track()

    def _set_binding_label(self, action: str, label: str) -> None:
        """Setzt die Footer-Beschriftung einer Aktion, egal auf welcher Taste sie liegt."""
        for bindings in self._bindings.key_to_bindings.values():
            for i, binding in enumerate(bindings):
                if binding.action == action:
                    # Binding ist frozen
                    bindings[i] = dataclasses.replace(binding, description=label)
        self.refresh_bindings()

    def action_toggle_shuffle(self) -> None:
        """Shuffle-Modus umschalten."""
        self._shuffle_mode = not self._shuffle_mode

        self._set_binding_label(
            "toggle_shuffle",
            t("binding.shuffle_on") if self._shuffle_mode else t("binding.shuffle"),
        )

        if self._shuffle_mode:
            self.notify(t("notify.shuffle_on"))
            self._write_log(t("log.shuffle_on"))
        else:
            self.notify(t("notify.shuffle_off"))
            self._write_log(t("log.shuffle_off"))
        self._update_control_panel()

    def action_cycle_repeat(self) -> None:
        """Repeat-Modus durchschalten: Off → All → One → Off."""
        cycle = {
            RepeatMode.OFF: RepeatMode.ALL,
            RepeatMode.ALL: RepeatMode.ONE,
            RepeatMode.ONE: RepeatMode.OFF,
        }
        self._repeat_mode = cycle[self._repeat_mode]

        # Binding-Label aktualisieren
        labels = {
            RepeatMode.OFF: t("binding.repeat"),
            RepeatMode.ALL: t("binding.repeat_all"),
            RepeatMode.ONE: t("binding.repeat_one"),
        }
        self._set_binding_label("cycle_repeat", labels[self._repeat_mode])

        notifications = {
            RepeatMode.OFF: t("notify.repeat_off"),
            RepeatMode.ALL: t("notify.repeat_all"),
            RepeatMode.ONE: t("notify.repeat_one"),
        }
        logs = {
            RepeatMode.OFF: t("log.repeat_off"),
            RepeatMode.ALL: t("log.repeat_all"),
            RepeatMode.ONE: t("log.repeat_one"),
        }
        self.notify(notifications[self._repeat_mode])
        self._write_log(logs[self._repeat_mode])
        self._update_control_panel()

    def action_seek_forward(self) -> None:
        """5 Sekunden vorwaerts springen."""
        self._player_service.seek_forward(5.0)
        self._update_transport()

    def action_seek_backward(self) -> None:
        """5 Sekunden zurueck springen."""
        self._player_service.seek_backward(5.0)
        self._update_transport()

    def action_volume_up(self) -> None:
        """Lautstaerke erhoehen."""
        self._player_service.volume_up()
        self._update_transport()
        self._save_volume()

    def action_volume_down(self) -> None:
        """Lautstaerke verringern."""
        self._player_service.volume_down()
        self._update_transport()
        self._save_volume()

    def action_toggle_favorite(self) -> None:
        """Aktuellen Track als Favorit toggeln."""
        track = self._player_service.state.current_track
        if not track:
            self.notify(t("notify.no_track"), severity="warning")
            return

        is_fav = self._playlist_service.toggle_favorite(track.path)
        if is_fav:
            self.notify(t("notify.favorite_added", name=track.display_name))
        else:
            self.notify(t("notify.favorite_removed", name=track.display_name))

        # Immer neu laden, auch wenn der Tab gerade nicht sichtbar ist: der Baum
        # ist die Abspiel-Reihenfolge, wenn aus den Favoriten gespielt wird.
        self._refresh_favorites_tree()
        self._update_control_panel()

    def action_show_playlists(self) -> None:
        """Playlist-Dialog oeffnen."""
        from .screens.playlist_screen import PlaylistScreen  # Lazy import

        track = self._player_service.state.current_track
        track_name = track.display_name if track else ""
        playlists = self._playlist_service.list_playlists()

        self.push_screen(
            PlaylistScreen(playlists, current_track_name=track_name),
            callback=self._on_playlist_selected,
        )

    def action_cycle_theme(self) -> None:
        """Wechselt zum naechsten Retro-Theme."""
        current = self.theme
        try:
            idx = RETRO_THEME_NAMES.index(current)
        except ValueError:
            idx = -1
        next_idx = (idx + 1) % len(RETRO_THEME_NAMES)
        next_theme = RETRO_THEME_NAMES[next_idx]
        self.theme = next_theme
        display = THEME_DISPLAY_NAMES.get(next_theme, next_theme)
        self.notify(t("notify.theme", name=display))

    def action_keymap_overview(self) -> None:
        """Zeigt die Uebersicht der geltenden Tastenbelegung.

        Sie wird bei jedem Aufruf frisch aufgeloest und nicht aus `self._action_keymap`
        gelesen: so stimmt sie auch dann, wenn der Anwender den Stil in den
        Einstellungen gerade umgestellt hat.
        """

        from .screens.keymap_screen import KeymapScreen

        settings = self._settings_store.load()
        self.push_screen(
            KeymapScreen(
                keymap.resolve(settings),
                keymap.style_from_settings(settings),
                bool(settings.get("keymap_vim", False)),
            )
        )

    def action_show_about(self) -> None:
        """About-Dialog anzeigen (standardisierter AboutScreen aus textual-widgets)."""
        from textual_widgets import AboutScreen

        from .i18n import current_language

        description = t("about.description") + t("about.subtitle") + "MP3 · OGG · FLAC · WAV · MOD · XM · S3M · SID"
        self.push_screen(
            AboutScreen(
                app_name="retro-amp",
                version=__version__,
                author=__author__,
                release=__year__,
                description=description,
                lang=current_language(),
                url="https://github.com/michaelblaess/retro-amp",
            )
        )

    def action_show_settings(self) -> None:
        """Settings-Dialog anzeigen."""
        from .screens.settings_screen import SettingsScreen  # Lazy import

        current = self._settings_store.load()
        db_settings: dict[str, object] = {
            "db_journal_mode": self._database.get_setting("db_journal_mode", "DELETE"),
            "history_enabled": self._database.get_bool_setting("history_enabled", False),
            "history_limit": self._database.get_int_setting(
                "history_limit",
                DEFAULT_HISTORY_LIMIT,
            ),
        }
        self.push_screen(
            SettingsScreen(
                current,
                db_settings,
                on_clear_history=self._clear_history,
                lang=current_language(),
            ),
            callback=self._on_settings_closed,
        )

    def _clear_history(self) -> int:
        """Callback fuer den "Verlauf loeschen"-Button im Settings-Dialog."""
        count = sum(len(g.entries) for g in self._history_service.list_grouped())
        self._history_service.clear_all()
        with contextlib.suppress(Exception):
            self._refresh_history_tree()
        return count

    # DB-Settings-Schluessel — beim Schliessen aus dem flachen Ergebnis-Dict
    # von BaseSettingsScreen herausgetrennt und in der DB statt settings.json
    # gespeichert.
    _DB_SETTING_KEYS = ("db_journal_mode", "history_enabled", "history_limit")

    def _on_settings_closed(
        self,
        result: dict[str, object] | None,
    ) -> None:
        """Callback nach Schliessen des Settings-Dialogs.

        BaseSettingsScreen liefert ein einzelnes flaches Dict. Die
        DB-Settings werden anhand von ``_DB_SETTING_KEYS`` herausgetrennt,
        der Rest landet in settings.json.
        """
        if result is None:
            return
        db_keys = set(self._DB_SETTING_KEYS)
        new_settings = {k: v for k, v in result.items() if k not in db_keys}
        new_db_settings = {k: result[k] for k in self._DB_SETTING_KEYS if k in result}

        current = self._settings_store.load()
        changed_renderer = current.get("cover_renderer") != new_settings.get("cover_renderer")
        changed_visualizer = current.get("visualizer_mode") != new_settings.get("visualizer_mode")
        old_target = self._translation_target()
        changed_rainbow = bool(current.get("visualizer_rainbow", False)) != bool(
            new_settings.get("visualizer_rainbow", False)
        )
        old_lang = str(current.get("language", current_language()))
        new_lang = str(new_settings.get("language", old_lang))
        changed_language = old_lang != new_lang
        old_library = str(current.get("music_library", "") or "")
        new_library = str(new_settings.get("music_library", "") or "")
        changed_library = bool(new_library) and new_library != old_library
        current.update(new_settings)
        self._settings_store.save(current)

        self._apply_layout()
        self._player_service.set_leveling(self._load_leveling())
        if self._translation_target() != old_target:
            self._refresh_translation()

        # Library-Wechsel: Tree-Root, persistierten Anker und Sidebar nachziehen.
        if changed_library:
            chosen = Path(new_library)
            if chosen.is_dir():
                self._music_library = chosen
                self._tree_root = chosen
                self._initial_scan_path = chosen
                with contextlib.suppress(Exception):
                    browser = self.query_one("#folder-browser", FolderBrowser)
                    browser.set_root_label(None)
                    browser.path = str(chosen)
                    browser.reload()
                with contextlib.suppress(Exception):
                    self.query_one("#quick-jump", QuickJumpSidebar).set_music_library(chosen)
                self._scan_directory(chosen)
                self._write_log(t("log.library_changed", path=chosen))

        # Visualizer-Modus und Farbwahl live anwenden (kein Neustart noetig)
        if changed_visualizer:
            try:
                new_mode = VisualizerMode(str(new_settings.get("visualizer_mode")))
                self.query_one("#visualizer", Visualizer).set_mode(new_mode)
            except (ValueError, Exception):
                pass
        if changed_rainbow:
            with contextlib.suppress(Exception):
                self.query_one("#visualizer", Visualizer).set_rainbow(
                    bool(new_settings.get("visualizer_rainbow", False))
                )

        # DB-Settings persistieren — journal_mode greift erst nach Neustart
        old_journal = self._database.get_setting("db_journal_mode", "DELETE")
        new_journal = str(new_db_settings.get("db_journal_mode", old_journal))
        changed_journal = old_journal.upper() != new_journal.upper()
        if changed_journal:
            self._database.set_setting("db_journal_mode", new_journal)

        # History-Settings: live wirksam, kein Neustart noetig
        if "history_enabled" in new_db_settings:
            self._database.set_bool_setting(
                "history_enabled",
                bool(new_db_settings["history_enabled"]),
            )
        if "history_limit" in new_db_settings:
            with contextlib.suppress(TypeError, ValueError):
                self._database.set_int_setting(
                    "history_limit",
                    int(cast("str | float", new_db_settings["history_limit"])),
                )
        # Tab neu rendern (Hinweis/Eintraege umschalten)
        with contextlib.suppress(Exception):
            self._refresh_history_tree()

        needs_restart = changed_renderer or changed_journal or changed_language
        if needs_restart:
            self.notify(
                f"{t('settings.saved')} — {t('settings.restart_hint')}",
                severity="information",
            )
        else:
            self.notify(t("settings.saved"), severity="information")

    def action_focus_search(self) -> None:
        """Fokus auf Suchleiste setzen."""
        search_input = self.query_one("#global-search", Input)
        search_input.focus()

    def action_cycle_view(self) -> None:
        """Wechselt zwischen Dateien, Favoriten, Playlists, Verlauf und Suche."""
        tabs = self.query_one("#left-tabs", TabbedContent)
        tab_ids = [
            "tab-browser",
            "tab-favorites",
            "tab-playlists",
            "tab-history",
            "tab-search",
        ]
        try:
            idx = tab_ids.index(tabs.active)
        except ValueError:
            idx = 0
        next_idx = (idx + 1) % len(tab_ids)
        tabs.active = tab_ids[next_idx]

    def on_tabbed_content_tab_activated(
        self,
        event: TabbedContent.TabActivated,
    ) -> None:
        """Reagiert auf Tab-Wechsel (links UND rechts)."""
        if event.tabbed_content.id == "content-tabs":
            if event.pane.id == "tab-details":
                # Lazy: Details erst beim ersten Aktivieren laden.
                panel = self.query_one("#details-panel", DetailsPanel)
                pending = panel.pending_path()
                if pending is not None:
                    self._trigger_details_load(pending)
                elif self._player_service.state.current_track is None:
                    panel.show_no_track()
            return
        if event.tabbed_content.id != "left-tabs":
            return
        # Ueberholter Wechsel: den Fokus dorthin zu setzen, holte den alten Reiter
        # zurueck, und zwei schnelle Wechsel naehmen sich endlos den Fokus weg
        if event.tabbed_content.active != event.pane.id:
            return
        if event.pane.id == "tab-browser":
            self.query_one("#folder-browser", FolderBrowser).focus()
            self._write_log(t("log.view_explorer"))
        elif event.pane.id == "tab-favorites":
            self._refresh_favorites_tree()
            self.query_one("#favorites-tree", FavoritesTree).focus()
            self._write_log(t("log.view_favorites"))
        elif event.pane.id == "tab-playlists":
            self._refresh_playlist_tree()
            self.query_one("#playlist-tree", PlaylistTree).focus()
            self._write_log(t("log.view_playlists"))
        elif event.pane.id == "tab-history":
            self._refresh_history_tree()
            self.query_one("#history-tree", HistoryTree).focus()
            self._write_log(t("log.view_history"))

    def action_toggle_quick_jump(self) -> None:
        """Schnellzugriff im Dateien-Tab auf-/zuklappen und den Zustand merken."""
        settings = self._settings_store.load()
        collapsed = not bool(settings.get("quick_jump_collapsed", True))
        settings["quick_jump_collapsed"] = collapsed
        self._settings_store.save(settings)
        self._apply_quick_jump_collapsed(collapsed)

    def on_quick_jump_header_toggle_requested(self, event: QuickJumpHeader.ToggleRequested) -> None:
        """Klick auf die Kopfzeile des Schnellzugriffs."""
        self.action_toggle_quick_jump()

    def _apply_quick_jump_collapsed(self, collapsed: bool) -> None:
        """Blendet Liste und Splitter aus - die Kopfzeile bleibt als eine Zeile stehen."""
        self.query_one("#quick-jump-header", QuickJumpHeader).set_collapsed(collapsed)
        self.query_one("#quick-jump", QuickJumpSidebar).display = not collapsed
        self.query_one("#quick-jump-splitter", HorizontalSplitter).display = not collapsed

    def action_toggle_log(self) -> None:
        """Debug-Log ein-/ausblenden."""
        log_widget = self.query_one("#app-log", RichLog)
        splitter = self.query_one("#log-splitter", HorizontalSplitter)
        was_visible = log_widget.has_class("visible")
        log_widget.toggle_class("visible")
        splitter.toggle_class("visible")
        if was_visible:
            # Splitter-Drag setzt eine konkrete Hoehe auf main-container —
            # beim Ausblenden auf 4fr zuruecksetzen, sonst bleibt der
            # Hauptbereich klein und ein leerer Streifen entsteht.
            self.query_one("#main-container").styles.height = "4fr"
        else:
            # Beim Einblenden immer expandiert starten: Collapse-Zustand aus
            # einer frueheren Session/Aktion zuruecksetzen (Body + Glyph).
            log_widget.remove_class("collapsed")
            splitter.set_collapsed(False)

    def action_copy_log(self) -> None:
        """Gesamten Log-Inhalt in die Zwischenablage kopieren."""
        if not self._log_lines:
            self.notify(t("notify.log_empty"), severity="warning")
            return
        text = "\n".join(self._log_lines)
        self.copy_to_clipboard(text)
        self.notify(t("notify.log_copied", count=len(self._log_lines)))

    def _export_log(self) -> None:
        """Speichert den Log-Inhalt als Textdatei im Home-Verzeichnis."""
        if not self._log_lines:
            self.notify(t("notify.log_empty"), severity="warning")
            return
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        out_path = Path.home() / f"retro-amp-log-{timestamp}.txt"
        try:
            out_path.write_text("\n".join(self._log_lines) + "\n", encoding="utf-8")
        except OSError as exc:
            self.notify(t("notify.log_export_error", error=str(exc)), severity="error")
            return
        self.notify(t("notify.log_exported", path=str(out_path)))

    def on_click(self, event: Click) -> None:
        """Rechtsklick auf Log- oder Lyrics-Panel oeffnet das Kontextmenue."""
        if event.button != 3:
            return

        # Lyrics-Panel hat Vorrang (liegt ueber Log-Panel im Layout)
        try:
            lyrics_widget = self.query_one("#lyrics-panel", LyricsPanel)
        except Exception:
            lyrics_widget = None
        if (
            lyrics_widget is not None
            and lyrics_widget.display
            and lyrics_widget.region.contains(event.screen_x, event.screen_y)
        ):
            has_lyrics = lyrics_widget.has_lyrics()
            items = [
                ContextMenuItem("copy", t("lyricsmenu.copy"), enabled=has_lyrics),
                ContextMenuItem("save", t("lyricsmenu.save"), enabled=has_lyrics),
                ContextMenuItem.separator(),
                ContextMenuItem("reload", t("lyricsmenu.reload")),
                ContextMenuItem.separator(),
                ContextMenuItem("open_lrclib", t("lyricsmenu.open_lrclib")),
                ContextMenuItem("search_google", t("lyricsmenu.search_google")),
            ]
            self.push_screen(
                ContextMenuScreen(items, at=(event.screen_x, event.screen_y)),
                callback=self._on_lyrics_menu_action,
            )
            return

        # Translation-Panel: nur Copy + Save
        try:
            translation_widget = self.query_one("#translation-panel", TranslationPanel)
        except Exception:
            translation_widget = None
        if (
            translation_widget is not None
            and translation_widget.display
            and translation_widget.region.contains(event.screen_x, event.screen_y)
        ):
            has_text = translation_widget.has_translation()
            items = [
                ContextMenuItem("copy", t("translationmenu.copy"), enabled=has_text),
                ContextMenuItem("save", t("translationmenu.save"), enabled=has_text),
                ContextMenuItem.separator(),
                ContextMenuItem(
                    "target", t("translationmenu.target", name=TARGET_LANGUAGES[self._translation_target()])
                ),
            ]
            self.push_screen(
                ContextMenuScreen(items, at=(event.screen_x, event.screen_y)),
                callback=self._on_translation_menu_action,
            )
            return

        log_widget = self.query_one("#app-log", RichLog)
        if not log_widget.has_class("visible"):
            return
        if not log_widget.region.contains(event.screen_x, event.screen_y):
            return
        items = [
            ContextMenuItem("copy", t("logmenu.copy")),
            ContextMenuItem("export", t("logmenu.export")),
            ContextMenuItem.separator(),
            ContextMenuItem("hide", t("logmenu.hide")),
        ]
        self.push_screen(
            ContextMenuScreen(items, at=(event.screen_x, event.screen_y)),
            callback=self._on_log_menu_action,
        )

    def _on_log_menu_action(self, action_id: str | None) -> None:
        """Verarbeitet die im Log-Kontextmenue gewaehlte Aktion."""
        if action_id == "copy":
            self.action_copy_log()
        elif action_id == "export":
            self._export_log()
        elif action_id == "hide":
            self.action_toggle_log()

    def _on_lyrics_menu_action(self, action_id: str | None) -> None:
        """Verarbeitet die im Lyrics-Kontextmenue gewaehlte Aktion."""
        if action_id == "copy":
            self._copy_lyrics()
        elif action_id == "save":
            self._save_lyrics()
        elif action_id == "reload":
            self._reload_lyrics()
        elif action_id == "open_lrclib":
            self._open_lyrics_at_lrclib()
        elif action_id == "search_google":
            self._search_lyrics_at_google()

    def _copy_lyrics(self) -> None:
        """Kopiert die aktuell angezeigten Lyrics in die Zwischenablage."""
        panel = self.query_one("#lyrics-panel", LyricsPanel)
        text = panel.get_lyrics_text().strip()
        if not text:
            self.notify(t("notify.lyrics_empty"), severity="warning")
            return
        self.copy_to_clipboard(text)
        line_count = text.count("\n") + 1
        self.notify(t("notify.lyrics_copied", count=line_count))

    def _save_lyrics(self) -> None:
        """Speichert die aktuell angezeigten Lyrics als .txt im Home-Verzeichnis."""
        panel = self.query_one("#lyrics-panel", LyricsPanel)
        text = panel.get_lyrics_text().strip()
        if not text:
            self.notify(t("notify.lyrics_empty"), severity="warning")
            return
        artist = _sanitize_filename(panel.artist) or "Unknown"
        title = _sanitize_filename(panel.title) or "Untitled"
        out_path = Path.home() / f"{artist} - {title}.txt"
        try:
            out_path.write_text(text + "\n", encoding="utf-8")
        except OSError as exc:
            self.notify(t("notify.lyrics_save_error", error=str(exc)), severity="error")
            return
        self.notify(t("notify.lyrics_saved", path=str(out_path)))

    def _reload_lyrics(self) -> None:
        """Loescht den Lyrics-Cache und holt die Lyrics neu."""
        panel = self.query_one("#lyrics-panel", LyricsPanel)
        artist = panel.artist
        title = panel.title
        if not artist or not title:
            self.notify(t("notify.lyrics_no_track"), severity="warning")
            return
        self._lyrics_service.invalidate_cache(artist, title)
        panel.show_loading(artist, title)
        self._refresh_translation()
        self.notify(t("notify.lyrics_reloading"))

    def _refresh_translation(self) -> None:
        """Holt die Uebersetzung des angezeigten Titels neu, den Text aus dem Cache."""
        panel = self.query_one("#lyrics-panel", LyricsPanel)
        artist, title = panel.artist, panel.title
        if not artist or not title:
            return
        self._lyrics_generation += 1
        self.query_one("#translation-panel", TranslationPanel).show_loading(artist, title)
        self._fetch_lyrics_async(artist, title, self._lyrics_generation)

    def _lyrics_search_terms(self) -> tuple[str, str] | None:
        """Liefert (artist, title) fuer Lyrics-Websuchen mit aufgeraeumten Werten.

        Schneidet Track-Nummer-Prefixe ab ('01. ', '01 - ', '01-', '01 ').
        Gibt None zurueck wenn keine Lyrics geladen sind.
        """
        panel = self.query_one("#lyrics-panel", LyricsPanel)
        artist = panel.artist.strip()
        title = panel.title.strip()
        if not artist or not title:
            return None
        clean_title = re.sub(r"^\d+\s*[.\-]\s*", "", title).strip() or title
        return artist, clean_title

    def _open_lyrics_at_lrclib(self) -> None:
        """Oeffnet die lrclib.net-Suche fuer den aktuellen Track im Browser."""
        terms = self._lyrics_search_terms()
        if terms is None:
            self.notify(t("notify.lyrics_no_track"), severity="warning")
            return
        import urllib.parse
        import webbrowser

        artist, title = terms
        query = urllib.parse.quote(f"{artist} {title}")
        webbrowser.open(f"https://lrclib.net/search/{query}")

    def _search_lyrics_at_google(self) -> None:
        """Sucht den aktuellen Track bei Google im Browser."""
        terms = self._lyrics_search_terms()
        if terms is None:
            self.notify(t("notify.lyrics_no_track"), severity="warning")
            return
        import urllib.parse
        import webbrowser

        artist, title = terms
        query = urllib.parse.quote_plus(f"{artist} {title} lyrics")
        webbrowser.open(f"https://www.google.com/search?q={query}")

    def _on_translation_menu_action(self, action_id: str | None) -> None:
        """Verarbeitet die im Translation-Kontextmenue gewaehlte Aktion."""
        if action_id == "copy":
            self._copy_translation()
        elif action_id == "save":
            self._save_translation()
        elif action_id == "target":
            current = self._translation_target()
            items = [
                ContextMenuItem(code, name, icon="\u2713" if code == current else " ")
                for code, name in TARGET_LANGUAGES.items()
            ]
            self.push_screen(ContextMenuScreen(items, at=self._menu_center()), callback=self._on_target_chosen)

    def _on_target_chosen(self, code: str | None) -> None:
        """Merkt sich die Zielsprache und uebersetzt den laufenden Titel neu."""
        if code is None or code == self._translation_target():
            return
        self._settings_store.save({**self._settings_store.load(), "translation_target": code})
        self.notify(t("translationmenu.target", name=TARGET_LANGUAGES[code]))
        self._refresh_translation()

    # --- Kontextmenue im Ordner-Baum ---

    def on_folder_browser_context_menu_requested(
        self,
        event: FolderBrowser.ContextMenuRequested,
    ) -> None:
        """Rechtsklick im Ordner-Baum — passendes Menue bauen und zeigen."""
        self._tree_menu_path = event.path
        self._tree_menu_is_dir = event.is_dir
        is_root = event.path == self._tree_root

        if event.is_dir:
            has_audio = self._folder_has_audio(event.path)
            items = [
                ContextMenuItem("play", t("treemenu.play"), enabled=has_audio),
                *self._queue_items(has_audio),
                ContextMenuItem.separator(),
                # Nur der Eintrag, der gerade Sinn ergibt — statt zwei Eintraege,
                # von denen einer immer ausgegraut waere.
                ContextMenuItem("collapse", t("treemenu.collapse"))
                if event.is_expanded
                else ContextMenuItem("expand", t("treemenu.expand")),
                ContextMenuItem("collapse_all", t("treemenu.collapse_all")),
                ContextMenuItem.separator(),
                ContextMenuItem("playlist", t("treemenu.add_to_playlist"), enabled=has_audio),
                ContextMenuItem("library", t("treemenu.set_library")),
                ContextMenuItem.separator(),
                ContextMenuItem("rename", t("treemenu.rename"), shortcut="u", enabled=not is_root),
                ContextMenuItem("delete", t("treemenu.delete"), shortcut="DEL", enabled=not is_root),
            ]
        else:
            is_fav = self._playlist_service.is_favorite(event.path)
            fav_label = t("treemenu.favorite_remove") if is_fav else t("treemenu.favorite_add")
            items = [
                ContextMenuItem("play", t("treemenu.play")),
                *self._queue_items(),
                ContextMenuItem.separator(),
                ContextMenuItem("favorite", fav_label, shortcut="f"),
                ContextMenuItem("playlist", t("treemenu.add_to_playlist"), shortcut="p"),
                ContextMenuItem.separator(),
                ContextMenuItem("auto_title", t("treemenu.auto_title"), shortcut="g"),
                ContextMenuItem("rename", t("treemenu.rename"), shortcut="u"),
                ContextMenuItem("delete", t("treemenu.delete"), shortcut="DEL"),
            ]

        self.push_screen(
            ContextMenuScreen(items, at=event.at),
            callback=self._on_tree_menu_action,
        )

    def _on_tree_menu_action(self, action_id: str | None) -> None:
        """Verarbeitet die im Baum-Kontextmenue gewaehlte Aktion."""
        path = self._tree_menu_path
        if action_id is None or path is None:
            return
        is_dir = self._tree_menu_is_dir
        folder_browser = self.query_one("#folder-browser", FolderBrowser)

        if action_id == "collapse_all":
            folder_browser.collapse_all()
        elif action_id == "expand":
            folder_browser.set_node_expanded(path, True)
        elif action_id == "collapse":
            folder_browser.set_node_expanded(path, False)
        elif action_id == "play":
            if is_dir:
                self._play_folder(path)
            else:
                self._play_path(path)
        elif action_id == "enqueue":
            self._enqueue_paths([path])
        elif action_id == "show_queue":
            self.action_show_queue()
        elif action_id == "playlist":
            self._add_paths_to_playlist(path, is_dir)
        elif action_id == "library":
            self._on_library_picked(path)
        elif action_id == "favorite":
            self._toggle_favorite_path(path)
        elif action_id == "auto_title":
            self._auto_title_for_path(path)
        elif action_id == "rename":
            self._rename_with_unload(path)
        elif action_id == "delete":
            self._delete_target(path)

    def _folder_has_audio(self, folder: Path) -> bool:
        """True wenn der Ordner direkt Audio-Dateien enthaelt (nicht rekursiv).

        Nicht rekursiv, weil "Abspielen" genau die Titel meint, die die
        Datei-Tabelle fuer diesen Ordner zeigt.
        """
        try:
            return any(entry.is_file() and self._metadata_service.is_audio_file(entry) for entry in folder.iterdir())
        except OSError:
            return False

    def _folder_audio_files(self, folder: Path) -> list[Path]:
        """Audio-Dateien direkt im Ordner, alphabetisch (nicht rekursiv)."""
        try:
            return sorted(
                entry for entry in folder.iterdir() if entry.is_file() and self._metadata_service.is_audio_file(entry)
            )
        except OSError:
            return []

    def _play_folder(self, folder: Path) -> None:
        """Scannt einen Ordner und startet danach den ersten Titel."""
        self._play_after_scan = folder
        self._save_last_path(folder)
        self._scan_directory(folder)

    def _play_path(self, path: Path, queue: PlayQueue | None = None) -> None:
        """Spielt eine Datei ab und aktualisiert die Tabelle auf ihren Ordner.

        ``queue`` liefert die Liste, in der danach weitergespielt wird. Ohne sie
        geht es im Ordner der Datei weiter.
        """
        if not self._metadata_service.is_audio_file(path):
            return
        self._scan_directory(path.parent)
        self._save_last_path(path.parent)
        self._play_track(self._metadata_service.read_track(path), queue=queue)

    def _toggle_favorite_path(self, path: Path) -> None:
        """Favoriten-Status eines Pfades umschalten (Kontextmenue)."""
        track = self._metadata_service.read_track(path)
        if self._playlist_service.toggle_favorite(path):
            self.notify(t("notify.favorite_added", name=track.display_name))
        else:
            self.notify(t("notify.favorite_removed", name=track.display_name))
        self._refresh_favorites_tree()
        self._update_control_panel()

    def _auto_title_for_path(self, path: Path) -> None:
        """Auto-Titel fuer genau eine Datei (Kontextmenue)."""
        self.notify(t("notify.auto_title_scanning"))
        self._build_title_proposals([self._metadata_service.read_track(path)])

    def _add_paths_to_playlist(self, path: Path, is_dir: bool) -> None:
        """Playlist-Dialog oeffnen und danach Datei bzw. Ordnerinhalt eintragen."""
        from .screens.playlist_screen import PlaylistScreen  # Lazy import

        paths = self._folder_audio_files(path) if is_dir else [path]
        if not paths:
            self.notify(t("notify.folder_no_audio", name=path.name), severity="warning")
            return
        self._pending_playlist_paths = paths
        title = (
            t("playlist_screen.folder_title", name=path.name)
            if is_dir
            else t("playlist_screen.track_title", name=self._metadata_service.read_track(path).display_name)
        )
        self.push_screen(
            PlaylistScreen(self._playlist_service.list_playlists(), title_text=title),
            callback=self._on_playlist_target_selected,
        )

    # --- Kontextmenues in Favoriten, Verlauf und Suche ---

    @staticmethod
    def _tree_group_items(is_expanded: bool) -> list[ContextMenuItem]:
        """Aus-/Einklappen-Eintraege, die jeder Gruppenknoten bekommt."""
        return [
            ContextMenuItem("collapse", t("treemenu.collapse"))
            if is_expanded
            else ContextMenuItem("expand", t("treemenu.expand")),
            ContextMenuItem("collapse_all", t("treemenu.collapse_all")),
        ]

    def _handle_common_tree_action(
        self,
        action_id: str,
        tree: PathContextTree[Any],
        path: Path | None,
        queue: PlayQueue | None = None,
    ) -> bool:
        """Aktionen, die alle Listen-Baeume teilen.

        ``queue`` ist die Liste, in der nach "Abspielen" weitergespielt wird.

        Returns:
            True wenn die Aktion hier behandelt wurde.
        """
        if action_id == "collapse_all":
            tree.collapse_all()
        elif action_id == "expand":
            tree.set_menu_node_expanded(True)
        elif action_id == "collapse":
            tree.set_menu_node_expanded(False)
        elif action_id == "enqueue":
            self._enqueue_paths(tree.menu_node_paths())
        elif action_id == "show_queue":
            self.action_show_queue()
        elif path is None:
            return False
        elif action_id == "play":
            self._play_existing_path(path, queue=queue)
        elif action_id == "playlist":
            self._add_paths_to_playlist(path, is_dir=False)
        elif action_id == "reveal":
            self._reveal_in_tree(path)
        elif action_id == "favorite":
            self._toggle_favorite_path(path)
        else:
            return False
        return True

    def _play_existing_path(self, path: Path, queue: PlayQueue | None = None) -> None:
        """Spielt eine Datei ab — meldet fehlende Dateien, statt still zu scheitern."""
        if not path.is_file():
            self.notify(t("notify.file_not_found"), severity="warning")
            return
        self._play_path(path, queue=queue)

    # --- Weiterspielen in einer Liste statt im Ordner ---

    def _favorites_queue(self, folder: Path | None = None) -> PlayQueue:
        """Favoriten in der Reihenfolge des Baums - mit ``folder`` nur dessen Gruppe."""
        tree = self.query_one("#favorites-tree", FavoritesTree)
        return PlayQueue(
            paths=lambda: tree.track_paths(folder),
            highlight=tree.highlight_path,
            label=t("favorites.title") if folder is None else f"{_ICON_FAVORITES} {folder.name}",
            icon=_ICON_FAVORITES,
        )

    def _playlist_queue(self, playlist_name: str) -> PlayQueue | None:
        """Titel einer Playlist in der Reihenfolge des Baums."""
        if not playlist_name:
            return None
        tree = self.query_one("#playlist-tree", PlaylistTree)
        return PlayQueue(
            paths=lambda: tree.track_paths(playlist_name),
            highlight=lambda path: tree.highlight_path(path, playlist_name),
            label=f"{_ICON_PLAYLIST} {playlist_name}",
            icon=_ICON_PLAYLIST,
        )

    def _queue_hint(self) -> tuple[str, str]:
        """Hinweis fuer die Transportleiste, wartende Titel haengen hinten dran."""
        long, short = self._list_hint()
        waiting = f"{_ICON_UP_NEXT} {len(self._up_next)}" if len(self._up_next) else ""
        if self._detour is not None:
            long, short = f"{_ICON_UP_NEXT} {t('queue.title')} {len(self._up_next)}", waiting or _ICON_UP_NEXT
            waiting = ""
        sleep_long, sleep_short = self._sleep_hint()
        return "  ".join(filter(None, [long, waiting, sleep_long])), " ".join(
            filter(None, [short, waiting, sleep_short])
        )

    def _sleep_hint(self) -> tuple[str, str]:
        """Einschlaf-Timer in langer und kurzer Form, beide leer ohne Timer."""
        timer = self._sleep_timer
        if timer.after_track:
            return t("sleep.hint_track"), "zZ"
        if not timer.is_active:
            return "", ""
        return t("sleep.hint_minutes", minutes=timer.minutes_left), f"zZ{timer.minutes_left}"

    def _list_hint(self) -> tuple[str, str]:
        """Liste und Stelle darin.

        Lange und kurze Form, etwa ``★ Favoriten 3/19`` und ``★ 3/19``. Beide
        leer, wenn der Ordner die Reihenfolge bestimmt. Laeuft jede halbe
        Sekunde mit dem Positions-Timer und veraendert deshalb nichts - das
        Beenden einer Liste bleibt bei ``_active_queue``.
        """
        queue = self._queue_source
        current = self._player_service.state.current_track
        if queue is None or current is None:
            return "", ""
        paths = queue.paths()
        if current.path not in paths:
            return "", ""
        place = f"{paths.index(current.path) + 1}/{len(paths)}"
        return f"{queue.label} {place}", f"{queue.icon} {place}"

    def _play_favorites_group(self) -> None:
        """Spielt die Favoriten unter dem Menue-Knoten ab: Wurzel alle, Gruppe ihren Ordner."""
        tree = self.query_one("#favorites-tree", FavoritesTree)
        tracks = tree.menu_node_tracks()
        start = next((path for path in tracks if path.is_file()), None)
        if start is None:
            self.notify(t("notify.file_not_found"), severity="warning")
            return
        folder = None if tree.menu_node_is_root else tracks[0].parent
        self._play_path(start, queue=self._favorites_queue(folder))

    def _active_queue(self) -> list[Path] | None:
        """Liste, aus der gerade gespielt wird - None, wenn keine gilt.

        Gehoert der laufende Titel nicht mehr dazu (Favorit entfernt), endet
        die Liste hier, und es geht wie gewohnt im Ordner weiter.
        """
        if self._queue_source is None:
            return None
        current = self._player_service.state.current_track
        paths = self._queue_source.paths()
        if current is None or current.path not in paths:
            self._queue_source = None
            return None
        return paths

    def _queue_target(self, queue: list[Path], step: int) -> Path | None:
        """Nachbar des laufenden Titels in der Liste, None am Ende.

        Verschwundene Dateien werden uebersprungen. Shuffle gilt nur vorwaerts,
        wie im Ordner auch.
        """
        current = self._player_service.state.current_track
        if current is None:
            return None
        candidates = [path for path in queue if path == current.path or path.is_file()]
        repeat_all = self._repeat_mode == RepeatMode.ALL
        if self._shuffle_mode and step > 0:
            picked = self._pick_unplayed(_QUEUE_SHUFFLE_KEY, current.path, candidates)
            if picked is None and repeat_all:
                # Shuffle + Repeat All: neuer Durchlauf
                self._shuffle_history.pop(_QUEUE_SHUFFLE_KEY, None)
                picked = self._pick_unplayed(_QUEUE_SHUFFLE_KEY, current.path, candidates)
            return picked
        index = candidates.index(current.path) + step
        if 0 <= index < len(candidates):
            return candidates[index]
        return candidates[0] if repeat_all and step > 0 else None

    def _step_in_queue(self, step: int) -> bool:
        """Springt in der aktiven Liste weiter oder zurueck.

        Returns:
            True wenn eine Liste gilt - auch an ihrem Ende, dann passiert nichts
            und der Titel laeuft weiter. False heisst: der Ordner ist zustaendig.
        """
        queue = self._active_queue()
        if queue is None:
            return False
        target = self._queue_target(queue, step)
        if target is not None:
            self._write_log(t("log.queue_next", name=target.name))
            self._play_path(target, queue=self._queue_source)
        return True

    def on_player_menu_requested(self, event: PlayerMenuRequested) -> None:
        """Rechtsklick auf Transportleiste oder Bedienfeld."""
        leveling = t(f"leveling.{self._load_leveling().value}")
        items = [
            ContextMenuItem("show_queue", t("treemenu.show_queue", count=len(self._up_next)), shortcut="A"),
            ContextMenuItem("sleep_timer", t("treemenu.sleep_timer"), shortcut="e"),
            ContextMenuItem("leveling", t("treemenu.leveling", value=leveling)),
            ContextMenuItem.separator(),
            ContextMenuItem("fullscreen", t("treemenu.fullscreen"), shortcut="V"),
            ContextMenuItem("layout", t("treemenu.layout"), shortcut="L"),
        ]
        self._player_menu_at = event.at
        self.push_screen(ContextMenuScreen(items, at=event.at), callback=self._on_player_menu_action)

    def _on_player_menu_action(self, action_id: str | None) -> None:
        if action_id == "show_queue":
            self.action_show_queue()
        elif action_id == "sleep_timer":
            self._show_sleep_menu(self._player_menu_at)
        elif action_id == "leveling":
            self._show_leveling_menu(self._player_menu_at)
        elif action_id == "fullscreen":
            self.action_toggle_fullscreen()
        elif action_id == "layout":
            self._show_layout_menu(self._player_menu_at)

    def _menu_center(self) -> tuple[int, int]:
        """Platz fuer ein Menue, das eine Taste geoeffnet hat."""
        return max(0, self.size.width // 2 - 15), max(0, self.size.height // 2 - 6)

    # --- Lautstaerkeangleich ---

    def _load_leveling(self) -> VolumeLeveling:
        try:
            return VolumeLeveling(str(self._settings_store.load().get("volume_leveling", "off")))
        except ValueError:
            return VolumeLeveling.OFF

    def _show_leveling_menu(self, at: tuple[int, int]) -> None:
        current = self._load_leveling()
        items = [
            ContextMenuItem(mode.value, t(f"leveling.{mode.value}"), icon="\u2713" if mode is current else " ")
            for mode in VolumeLeveling
        ]
        self.push_screen(ContextMenuScreen(items, at=at), callback=self._on_leveling_chosen)

    def _on_leveling_chosen(self, value: str | None) -> None:
        if value is None:
            return
        self._settings_store.save({**self._settings_store.load(), "volume_leveling": value})
        self._player_service.set_leveling(self._load_leveling())
        self.notify(t("treemenu.leveling", value=t(f"leveling.{value}")))

    # --- Layout ---

    @property
    def _dock(self) -> DockArea:
        return self.query_one("#main-container", DockArea)

    def action_show_layout(self) -> None:
        """Layouts zur Auswahl, dazu alles, womit sich das aktive anpassen laesst."""
        self._show_layout_menu(self._menu_center())

    def on_visualizer_layout_requested(self, event: Visualizer.LayoutRequested) -> None:
        self._show_layout_menu(event.at)

    def _show_layout_menu(self, at: tuple[int, int]) -> None:
        settings = self._settings_store.load()
        active = layouts.active_name(settings)
        own = layouts.own_names(settings)
        active_own = layouts.own_name(active)

        def mark(condition: bool) -> str:
            return "\u2713" if condition else " "

        items = []
        for name in layouts.LAYOUTS:
            label = layout_label(name)
            if layouts.is_changed(settings, name):
                label = t("layout.changed", name=label)
            items.append(ContextMenuItem(f"use:{name}", label, icon=mark(name == active)))
        if own:
            label = t("layout.own") if active_own is None else t("layout.own_active", name=active_own)
            items.append(ContextMenuItem("own", label, icon=mark(active_own is not None)))
        if layouts.DRAFT in layouts.names(settings):
            items.append(
                ContextMenuItem(f"use:{layouts.DRAFT}", layout_label(layouts.DRAFT), icon=mark(active == layouts.DRAFT))
            )
        items.append(ContextMenuItem.separator())
        base = layouts.own_name(layouts.draft_of(settings)) if active == layouts.DRAFT else None
        if base is not None:
            items.append(ContextMenuItem("save", t("layout.save", name=base), icon=" "))
        items.append(ContextMenuItem("save_as", t("layout.save_as"), icon=" "))
        if active == layouts.DRAFT:
            items.append(ContextMenuItem("reset", t("layout.discard"), icon=" "))
        elif active_own is None:
            changed = layouts.is_changed(settings, active)
            items.append(ContextMenuItem("reset", t("layout.reset"), icon=" ", enabled=changed))
        items += [
            ContextMenuItem.separator(),
            ContextMenuItem("edit", t("layout.edit"), icon=mark(self._dock.editing)),
            ContextMenuItem("panes", t("layout.panes"), icon=" "),
        ]

        def chosen(action_id: str | None) -> None:
            if action_id is None:
                return
            if action_id == "edit":
                self._set_layout_editing(not self._dock.editing)
            elif action_id == "panes":
                self._show_panes_menu(at)
            elif action_id == "own":
                self._show_own_layouts_menu(at)
            elif action_id == "save" and base is not None:
                self._save_layout(base)
            elif action_id == "save_as":
                self._save_layout_as()
            elif action_id == "reset":
                self._settings_store.save(layouts.with_reset(self._settings_store.load()))
                self._apply_layout()
            else:
                self._use_layout(action_id.removeprefix("use:"))

        self.push_screen(ContextMenuScreen(items, at=at), callback=chosen)

    def _show_own_layouts_menu(self, at: tuple[int, int]) -> None:
        """Untermenue mit den gespeicherten Layouts."""
        settings = self._settings_store.load()
        active = layouts.own_name(layouts.active_name(settings))
        items = [
            ContextMenuItem(f"use:{layouts.own_id(name)}", name, icon="\u2713" if name == active else " ")
            for name in layouts.own_names(settings)
        ]
        if active is not None:
            items += [
                ContextMenuItem.separator(),
                ContextMenuItem("rename", t("layout.rename", name=active), icon=" "),
                ContextMenuItem("delete", t("layout.delete", name=active), icon=" "),
            ]

        def chosen(action_id: str | None) -> None:
            if action_id == "rename":
                self._rename_layout()
            elif action_id == "delete" and active is not None:
                self._delete_layout(active, at)
            elif action_id is not None:
                self._use_layout(action_id.removeprefix("use:"))

        self.push_screen(ContextMenuScreen(items, at=at), callback=chosen)

    def _save_layout(self, name: str) -> None:
        self._settings_store.save(layouts.with_saved(self._settings_store.load(), name))
        self._set_layout_editing(False)
        self.notify(t("notify.layout_saved", name=name), timeout=3)

    def _save_layout_as(self) -> None:
        own = layouts.own_names(self._settings_store.load())
        self.push_screen(
            LayoutNameScreen(t("layout.save_as_title"), "", own, may_replace=True),
            callback=lambda name: self._save_layout(name) if name else None,
        )

    def _rename_layout(self) -> None:
        settings = self._settings_store.load()
        active = layouts.own_name(layouts.active_name(settings)) or ""

        def named(name: str | None) -> None:
            if name:
                self._settings_store.save(layouts.with_renamed(self._settings_store.load(), name))

        others = [name for name in layouts.own_names(settings) if name != active]
        title = t("layout.rename_title")
        self.push_screen(LayoutNameScreen(title, active, others, may_replace=False), callback=named)

    def _delete_layout(self, name: str, at: tuple[int, int]) -> None:
        """Fragt nach, denn Loeschen laesst sich nicht zuruecknehmen."""

        def confirmed(action_id: str | None) -> None:
            if action_id == "yes":
                self._settings_store.save(layouts.with_deleted(self._settings_store.load()))
                self._apply_layout()
                self.notify(t("notify.layout_deleted", name=name), timeout=3)

        items = [
            ContextMenuItem("no", t("rename.btn_cancel")),
            ContextMenuItem("yes", t("layout.delete_yes", name=name)),
        ]
        self.push_screen(ContextMenuScreen(items, at=at), callback=confirmed)

    def _use_layout(self, name: str) -> None:
        self._settings_store.save({**self._settings_store.load(), "layout": name})
        self._apply_layout()
        self.notify(t("notify.layout", name=layout_label(name)), timeout=2)

    def _apply_layout(self) -> None:
        """Ordnet die Bereiche nach den Einstellungen an."""
        self._dock.dock_layout = layouts.load(self._settings_store.load())
        self._leave_hidden_pane()

    def _leave_hidden_pane(self) -> None:
        """Ein ausgeblendeter Bereich darf die Tasten nicht behalten."""
        if self.focused is not None and any(pane in self.focused.ancestors for pane in self._dock.hidden_panes):
            self.set_focus(None)

    def on_dock_area_layout_changed(self, event: DockArea.LayoutChanged) -> None:
        before = self._settings_store.load()
        after = layouts.with_change(before, event.layout)
        self._settings_store.save(after)
        name = layouts.active_name(after)
        if name != layouts.active_name(before):
            self.notify(t("notify.layout_draft"), timeout=4)
        self._leave_hidden_pane()

    def _set_layout_editing(self, editing: bool) -> None:
        self._dock.editing = editing
        self.query_one("#layout-hint", Static).display = editing
        self.refresh_bindings()

    def action_leave_layout_editing(self) -> None:
        """ESC: erst das Ziehen abbrechen, dann das Anpassen beenden."""
        if self._dock.dragging:
            self._dock.cancel_drag()
        else:
            self._set_layout_editing(False)

    def on_dock_area_pane_menu_requested(self, event: DockArea.PaneMenuRequested) -> None:
        self._show_pane_menu(str(event.pane.id), event.at)

    def _show_panes_menu(self, at: tuple[int, int]) -> None:
        """Alle Bereiche, die sichtbaren mit Haken."""
        shown = pane_ids(self._dock.dock_layout)
        items = [
            ContextMenuItem(name, pane.title, icon="\u2713" if name in shown else " ")
            for name, pane in self._dock.panes.items()
        ]
        self.push_screen(
            ContextMenuScreen(items, at=at),
            callback=lambda name: self._show_pane_menu(name, at) if name else None,
        )

    def _show_pane_menu(self, name: str, at: tuple[int, int]) -> None:
        """Verschieben, Groesse und Ausblenden eines Bereichs ohne Ziehen."""
        shown = pane_ids(self._dock.dock_layout)
        if name not in shown:
            self._dock.show_pane(name)
            return
        several = len(shown) > 1
        items = [
            ContextMenuItem("swap", t("layout.swap"), enabled=several),
            *(ContextMenuItem(f"to:{side}", t(f"layout.to_{side}"), enabled=several) for side in DOCK_SIDES),
            ContextMenuItem.separator(),
            ContextMenuItem("grow", t("layout.grow"), enabled=several),
            ContextMenuItem("shrink", t("layout.shrink"), enabled=several),
            ContextMenuItem.separator(),
            ContextMenuItem("hide", t("layout.hide"), enabled=several),
        ]

        def chosen(action_id: str | None) -> None:
            if action_id == "swap":
                self._show_swap_menu(name, at)
            elif action_id == "hide":
                self._dock.hide_pane(name)
            elif action_id in ("grow", "shrink"):
                self._dock.grow_pane(name, PANE_STEP if action_id == "grow" else -PANE_STEP)
                # Das Menue bleibt offen, ein Schritt reicht selten
                self._show_pane_menu(name, at)
            for side in DOCK_SIDES:
                if action_id == f"to:{side}":
                    self._dock.move_pane(name, side)

        self.push_screen(ContextMenuScreen(items, at=at), callback=chosen)

    def _show_swap_menu(self, name: str, at: tuple[int, int]) -> None:
        panes = self._dock.panes
        items = [
            ContextMenuItem(other, panes[other].title) for other in pane_ids(self._dock.dock_layout) if other != name
        ]
        self.push_screen(
            ContextMenuScreen(items, at=at),
            callback=lambda other: self._dock.swap_panes(name, other) if other else None,
        )

    # --- Einschlaf-Timer ---

    def action_sleep_timer(self) -> None:
        """Fragt, wann die Wiedergabe anhalten soll."""
        self._show_sleep_menu(self._menu_center())

    def _show_sleep_menu(self, at: tuple[int, int]) -> None:
        items = [ContextMenuItem(str(minutes), t("sleep.minutes", minutes=minutes)) for minutes in SLEEP_MINUTES]
        items += [
            ContextMenuItem("track", t("sleep.after_track")),
            ContextMenuItem.separator(),
            ContextMenuItem("off", t("sleep.off"), enabled=self._sleep_timer.is_active),
        ]
        self.push_screen(ContextMenuScreen(items, at=at), callback=self._on_sleep_chosen)

    def _on_sleep_chosen(self, choice: str | None) -> None:
        if choice is None:
            return
        if choice == "off":
            self._sleep_timer.cancel()
            self.notify(t("notify.sleep_off"))
        elif choice == "track":
            self._sleep_timer.stop_after_track()
            self.notify(t("notify.sleep_track"))
        else:
            self._sleep_timer.start(int(choice))
            self.notify(t("notify.sleep_minutes", minutes=choice))
        self._update_transport()

    # --- Vollbild ---

    @property
    def _fullscreen(self) -> VisualizerScreen | None:
        """Das Vollbild, auch wenn gerade ein Menue darueber liegt."""
        return next((screen for screen in self.screen_stack if isinstance(screen, VisualizerScreen)), None)

    def _visualizers(self) -> list[Visualizer]:
        """Alle Anzeigen, die denselben Titel zeigen."""
        small = self.query_one("#visualizer", Visualizer)
        return [small] if self._fullscreen is None else [small, self._fullscreen.visualizer]

    def action_toggle_fullscreen(self) -> None:
        """Oeffnet oder schliesst den Visualizer im Vollbild."""
        if self._fullscreen is not None:
            self.pop_screen()
            return
        self.push_screen(VisualizerScreen(self._load_visualizer_mode(), self._load_visualizer_rainbow()))
        self.call_after_refresh(self._fill_fullscreen)

    def _fill_fullscreen(self) -> None:
        self._sync_visualizer()
        self._update_transport()

    def on_visualizer_fullscreen_requested(self) -> None:
        self.action_toggle_fullscreen()

    # --- M3U ---

    def _m3u_items(self, exportable: bool) -> list[ContextMenuItem]:
        return [
            ContextMenuItem("m3u_import", t("treemenu.m3u_import"), shortcut="m"),
            ContextMenuItem("m3u_export", t("treemenu.m3u_export"), shortcut="m", enabled=exportable),
        ]

    def action_m3u(self) -> None:
        """Import und Export. Exportiert wird die Liste, die gerade markiert ist."""
        name = ""
        focused = self.focused
        if isinstance(focused, PlaylistTree):
            name = focused.playlist_name_of(focused.cursor_node)
        elif isinstance(focused, FavoritesTree):
            name = FAVORITES_NAME
        self._m3u_playlist = name
        exportable = bool(name and self._playlist_service.load_playlist_tracks(name))
        self.push_screen(
            ContextMenuScreen(self._m3u_items(exportable), at=self._menu_center()),
            callback=self._on_m3u_menu_action,
        )

    def _on_m3u_menu_action(self, action_id: str | None) -> None:
        self._on_m3u_action(action_id)

    def _on_m3u_action(self, action_id: str | None) -> bool:
        """Behandelt die beiden M3U-Eintraege. False, wenn es ein anderer war."""
        folder = self._search_root()
        if action_id == "m3u_import":
            self.push_screen(M3uScreen(folder), callback=self._on_m3u_import)
        elif action_id == "m3u_export":
            name = _sanitize_filename(display_playlist_name(self._m3u_playlist)) or "playlist"
            self.push_screen(M3uScreen(folder, f"{name}.m3u8"), callback=self._on_m3u_export)
        else:
            return False
        return True

    def _on_m3u_import(self, source: Path | None) -> None:
        if source is not None:
            self._read_m3u(source)

    @work(thread=True, group="m3u")
    def _read_m3u(self, source: Path) -> None:
        """Liest die Datei im Hintergrund, bei jedem Titel wird nachgesehen, ob es ihn gibt."""
        try:
            content = read_m3u(source)
        except (OSError, ValueError) as error:
            self.call_from_thread(self.notify, t("notify.m3u_error", error=error), severity="error")
            return
        self.call_from_thread(self._apply_m3u, source.stem, content)

    def _apply_m3u(self, name: str, content: M3uContent) -> None:
        if not content.paths:
            self.notify(t("notify.m3u_empty", skipped=content.skipped), severity="warning")
            return
        stored = self._playlist_service.import_playlist(name, content.paths)
        self._refresh_playlist_tree()
        self.query_one("#left-tabs", TabbedContent).active = "tab-playlists"
        self.notify(t("notify.m3u_imported", name=stored.name, count=len(stored.entries), skipped=content.skipped))
        self._write_log(t("notify.m3u_imported", name=stored.name, count=len(stored.entries), skipped=content.skipped))

    def _on_m3u_export(self, target: Path | None) -> None:
        if target is not None:
            self._write_m3u(target, self._playlist_service.load_playlist_tracks(self._m3u_playlist))

    @work(thread=True, group="m3u")
    def _write_m3u(self, target: Path, paths: list[Path]) -> None:
        """Schreibt die Datei im Hintergrund, fuer Titel und Dauer werden die Tags gelesen."""
        try:
            write_m3u(target, [self._metadata_service.read_track(path) for path in paths])
        except OSError as error:
            self.call_from_thread(self.notify, t("notify.m3u_error", error=error), severity="error")
            return
        self.call_from_thread(self.notify, t("notify.m3u_exported", count=len(paths), path=target))

    # --- Warteschlange ---

    def _queue_items(self, enabled: bool = True) -> list[ContextMenuItem]:
        """Eintraege zur Warteschlange, die jedes Kontextmenue mit Titeln bekommt."""
        return [
            ContextMenuItem("enqueue", t("treemenu.enqueue"), shortcut="a", enabled=enabled),
            ContextMenuItem("show_queue", t("treemenu.show_queue", count=len(self._up_next)), shortcut="A"),
        ]

    def action_enqueue(self) -> None:
        """Reiht ein, was gerade markiert ist - Titel, Ordner oder ganze Gruppe."""
        focused = self.focused
        if isinstance(focused, FolderBrowser):
            node = focused.cursor_node
            paths = [node.data.path] if node is not None and node.data else []
        elif isinstance(focused, PathContextTree):
            paths = focused.paths_below(focused.cursor_node)
        else:
            track = self.query_one("#file-table", FileTable).highlighted_track
            paths = [track.path] if track else []
        self._enqueue_paths(paths)

    def _enqueue_paths(self, paths: list[Path]) -> None:
        """Haengt Dateien hinten an die Warteschlange, Ordner mit ihren Titeln."""
        files: list[Path] = []
        for path in paths:
            if path.is_dir():
                files += self._folder_audio_files(path)
            elif path.is_file() and self._metadata_service.is_audio_file(path):
                files.append(path)
        if not files:
            self.notify(t("notify.nothing_to_enqueue"), severity="warning")
        elif len(files) == 1:
            self._enqueue_tracks([self._metadata_service.read_track(files[0])])
        else:
            self._read_and_enqueue(files)

    @work(thread=True, group="enqueue")
    def _read_and_enqueue(self, files: list[Path]) -> None:
        """Liest die Tags vieler Dateien im Hintergrund und reiht sie dann ein."""
        tracks = [self._metadata_service.read_track(path) for path in files]
        self.call_from_thread(self._enqueue_tracks, tracks)

    def _enqueue_tracks(self, tracks: list[AudioTrack]) -> None:
        self._up_next.add(tracks)
        if len(tracks) == 1:
            self.notify(t("notify.enqueued", name=tracks[0].display_name))
        else:
            self.notify(t("notify.enqueued_count", count=len(tracks)))
        self._update_transport()

    def action_show_queue(self) -> None:
        """Oeffnet die Warteschlange zum Ansehen und Umsortieren."""
        from .screens.queue_screen import QueueScreen  # Lazy import

        self.push_screen(QueueScreen(self._up_next), callback=self._on_queue_closed)

    def _on_queue_closed(self, chosen: AudioTrack | None) -> None:
        """Spielt den im Dialog gewaehlten Titel, danach geht die Warteschlange weiter."""
        if chosen is not None and chosen.path.is_file():
            self._start_queued(chosen)
        self._update_transport()

    def _play_next_queued(self) -> bool:
        """Startet den naechsten eingereihten Titel. False, wenn keiner wartet."""
        track = self._up_next.take_next()
        if track is None:
            return False
        self._start_queued(track)
        return True

    def _start_queued(self, track: AudioTrack) -> None:
        """Spielt einen eingereihten Titel und merkt sich beim ersten die Rueckkehrstelle.

        Bewusst ohne Ordner-Scan und ohne neue Titelliste: Tabelle, Liste und
        Stelle bleiben, wie sie sind, dort geht es danach weiter.
        """
        if self._detour is None:
            self._detour = Detour(self._player_service.state.current_track, self._queue_source)
            self._queue_source = None
        self._last_play_path = None
        self._write_log(t("log.up_next", name=track.display_name))
        self._player_service.play_file(track)
        self._announce_track()

    def _leave_detour(self) -> None:
        """Kehrt an die Stelle zurueck, an der die Warteschlange begann."""
        detour, self._detour = self._detour, None
        if detour is not None:
            self._player_service.state.current_track = detour.track
            self._queue_source = detour.queue

    @work
    async def _reveal_in_tree(self, path: Path) -> None:
        """Wechselt in den Dateien-Tab und markiert den Pfad im Ordner-Baum."""
        target = path if path.is_dir() else path.parent
        self.query_one("#left-tabs", TabbedContent).active = "tab-browser"
        browser = self.query_one("#folder-browser", FolderBrowser)
        await browser._add_to_load_queue(browser.root)
        if not await browser.reveal_path(path):
            self.notify(t("notify.reveal_not_in_tree", name=path.name), severity="warning")
            return
        self._scan_directory(target)
        self._save_last_path(target)

    def on_favorites_tree_context_menu_requested(
        self,
        event: FavoritesTree.ContextMenuRequested,
    ) -> None:
        """Rechtsklick im Favoriten-Baum."""
        self._list_menu_path = event.path
        if event.path is None:
            items = self._tree_group_items(event.is_expanded)
            tracks = self.query_one("#favorites-tree", FavoritesTree).menu_node_tracks()
            if tracks:
                # Wurzel: alle Favoriten, Gruppe: die Titel dieses Ordners
                playable = any(path.is_file() for path in tracks)
                items = [
                    ContextMenuItem("play", t("treemenu.play"), enabled=playable),
                    *self._queue_items(playable),
                    ContextMenuItem.separator(),
                    *items,
                    ContextMenuItem.separator(),
                    *self._m3u_items(True),
                ]
        else:
            exists = event.path.is_file()
            items = [
                ContextMenuItem("play", t("treemenu.play"), enabled=exists),
                *self._queue_items(exists),
                ContextMenuItem.separator(),
                ContextMenuItem("remove_favorite", t("treemenu.remove_favorite"), shortcut="DEL"),
                ContextMenuItem("playlist", t("treemenu.add_to_playlist"), enabled=exists),
                ContextMenuItem.separator(),
                ContextMenuItem("reveal", t("treemenu.reveal"), enabled=exists),
            ]
        self.push_screen(
            ContextMenuScreen(items, at=event.at),
            callback=self._on_favorites_menu_action,
        )

    def _on_favorites_menu_action(self, action_id: str | None) -> None:
        """Verarbeitet die im Favoriten-Kontextmenue gewaehlte Aktion."""
        if action_id is None:
            return
        tree = self.query_one("#favorites-tree", FavoritesTree)
        path = self._list_menu_path
        self._m3u_playlist = FAVORITES_NAME
        if self._on_m3u_action(action_id):
            return
        if self._handle_common_tree_action(action_id, tree, path, queue=self._favorites_queue()):
            return
        if action_id == "play" and path is None:
            self._play_favorites_group()
        elif action_id == "remove_favorite" and path is not None:
            self._remove_favorite(path)

    def on_history_tree_context_menu_requested(
        self,
        event: HistoryTree.ContextMenuRequested,
    ) -> None:
        """Rechtsklick im Verlauf-Baum."""
        self._list_menu_path = event.path
        clear_item = ContextMenuItem("clear_history", t("treemenu.clear_history"), shortcut="DEL")
        if event.path is None:
            items = [*self._tree_group_items(event.is_expanded), ContextMenuItem.separator(), clear_item]
        else:
            exists = event.path.is_file()
            is_fav = self._playlist_service.is_favorite(event.path)
            fav_label = t("treemenu.favorite_remove") if is_fav else t("treemenu.favorite_add")
            items = [
                ContextMenuItem("play", t("treemenu.play"), enabled=exists),
                *self._queue_items(exists),
                ContextMenuItem.separator(),
                ContextMenuItem("favorite", fav_label, shortcut="f", enabled=exists),
                ContextMenuItem("playlist", t("treemenu.add_to_playlist"), enabled=exists),
                ContextMenuItem.separator(),
                ContextMenuItem("reveal", t("treemenu.reveal"), enabled=exists),
                ContextMenuItem.separator(),
                clear_item,
            ]
        self.push_screen(
            ContextMenuScreen(items, at=event.at),
            callback=self._on_history_menu_action,
        )

    def _on_history_menu_action(self, action_id: str | None) -> None:
        """Verarbeitet die im Verlauf-Kontextmenue gewaehlte Aktion."""
        if action_id is None:
            return
        tree = self.query_one("#history-tree", HistoryTree)
        if self._handle_common_tree_action(action_id, tree, self._list_menu_path):
            return
        if action_id == "clear_history":
            self._clear_history_and_notify()

    def on_search_tree_context_menu_requested(
        self,
        event: SearchTree.ContextMenuRequested,
    ) -> None:
        """Rechtsklick im Such-Baum — Treffer sind Dateien ODER Ordner."""
        self._list_menu_path = event.path
        if event.path is None:
            items = self._tree_group_items(event.is_expanded)
        elif event.path.is_dir():
            items = [
                ContextMenuItem("open_folder", t("treemenu.open_folder")),
                *self._queue_items(self._folder_has_audio(event.path)),
                ContextMenuItem.separator(),
                ContextMenuItem("reveal", t("treemenu.reveal")),
            ]
        else:
            exists = event.path.is_file()
            is_fav = self._playlist_service.is_favorite(event.path)
            fav_label = t("treemenu.favorite_remove") if is_fav else t("treemenu.favorite_add")
            items = [
                ContextMenuItem("play", t("treemenu.play"), enabled=exists),
                *self._queue_items(exists),
                ContextMenuItem.separator(),
                ContextMenuItem("favorite", fav_label, shortcut="f", enabled=exists),
                ContextMenuItem("playlist", t("treemenu.add_to_playlist"), enabled=exists),
                ContextMenuItem.separator(),
                ContextMenuItem("reveal", t("treemenu.reveal"), enabled=exists),
            ]
        self.push_screen(
            ContextMenuScreen(items, at=event.at),
            callback=self._on_search_menu_action,
        )

    def _on_search_menu_action(self, action_id: str | None) -> None:
        """Verarbeitet die im Such-Kontextmenue gewaehlte Aktion."""
        if action_id is None:
            return
        tree = self.query_one("#search-tree", SearchTree)
        path = self._list_menu_path
        if self._handle_common_tree_action(action_id, tree, path):
            return
        if action_id == "open_folder" and path is not None:
            self._open_folder(path)

    def on_playlist_tree_context_menu_requested(
        self,
        event: PlaylistTree.ContextMenuRequested,
    ) -> None:
        """Rechtsklick im Playlist-Baum — Playlist-Knoten oder Track."""
        self._list_menu_path = event.path
        tree = self.query_one("#playlist-tree", PlaylistTree)
        self._menu_playlist_name = tree.menu_playlist_name

        if event.path is None:
            items = list(self._tree_group_items(event.is_expanded))
            if self._menu_playlist_name:
                items = [
                    ContextMenuItem("play_playlist", t("treemenu.play_playlist")),
                    *self._queue_items(),
                    ContextMenuItem.separator(),
                    *items,
                ]
            exportable = bool(self._menu_playlist_name)
            items += [ContextMenuItem.separator(), *self._m3u_items(exportable)]
        else:
            exists = event.path.is_file()
            is_fav = self._playlist_service.is_favorite(event.path)
            fav_label = t("treemenu.favorite_remove") if is_fav else t("treemenu.favorite_add")
            items = [
                ContextMenuItem("play", t("treemenu.play"), enabled=exists),
                *self._queue_items(exists),
                ContextMenuItem.separator(),
                ContextMenuItem("remove_from_playlist", t("treemenu.remove_from_playlist"), shortcut="DEL"),
                ContextMenuItem("favorite", fav_label, shortcut="f", enabled=exists),
                ContextMenuItem.separator(),
                ContextMenuItem("reveal", t("treemenu.reveal"), enabled=exists),
            ]
        self.push_screen(
            ContextMenuScreen(items, at=event.at),
            callback=self._on_playlist_tree_menu_action,
        )

    def _on_playlist_tree_menu_action(self, action_id: str | None) -> None:
        """Verarbeitet die im Playlist-Kontextmenue gewaehlte Aktion."""
        if action_id is None:
            return
        tree = self.query_one("#playlist-tree", PlaylistTree)
        path = self._list_menu_path
        name = self._menu_playlist_name
        if self._handle_common_tree_action(action_id, tree, path, queue=self._playlist_queue(name)):
            return
        self._m3u_playlist = name
        if self._on_m3u_action(action_id):
            return
        if action_id == "play_playlist" and name:
            self._play_playlist(name)
        elif action_id == "remove_from_playlist" and path is not None and name:
            self._remove_from_playlist(name, path)

    def _remove_from_playlist(self, playlist_name: str, path: Path) -> None:
        """Entfernt einen Track aus einer Playlist und aktualisiert den Baum."""
        if not self._playlist_service.remove_from_playlist(playlist_name, path):
            return
        self.notify(t("notify.playlist_track_removed", playlist=playlist_name, name=path.name))
        self._refresh_playlist_tree()
        self._write_log(t("log.playlist_track_removed", playlist=playlist_name, name=path.name))

    def on_file_table_context_menu_requested(
        self,
        event: FileTable.ContextMenuRequested,
    ) -> None:
        """Rechtsklick in der Datei-Tabelle."""
        path = event.track.path
        self._list_menu_path = path
        is_fav = self._playlist_service.is_favorite(path)
        fav_label = t("treemenu.favorite_remove") if is_fav else t("treemenu.favorite_add")
        items = [
            ContextMenuItem("play", t("treemenu.play")),
            *self._queue_items(),
            ContextMenuItem.separator(),
            ContextMenuItem("favorite", fav_label, shortcut="f"),
            ContextMenuItem("playlist", t("treemenu.add_to_playlist"), shortcut="p"),
            ContextMenuItem.separator(),
            ContextMenuItem("auto_title", t("treemenu.auto_title"), shortcut="g"),
            ContextMenuItem("rename", t("treemenu.rename"), shortcut="u"),
            ContextMenuItem("delete", t("treemenu.delete"), shortcut="DEL"),
            ContextMenuItem.separator(),
            ContextMenuItem("reveal", t("treemenu.reveal")),
        ]
        self.push_screen(
            ContextMenuScreen(items, at=event.at),
            callback=self._on_file_table_menu_action,
        )

    def _on_file_table_menu_action(self, action_id: str | None) -> None:
        """Verarbeitet die im Tabellen-Kontextmenue gewaehlte Aktion."""
        path = self._list_menu_path
        if action_id is None or path is None:
            return
        if action_id == "play":
            self._play_existing_path(path)
        elif action_id == "enqueue":
            self._enqueue_paths([path])
        elif action_id == "show_queue":
            self.action_show_queue()
        elif action_id == "favorite":
            self._toggle_favorite_path(path)
        elif action_id == "playlist":
            self._add_paths_to_playlist(path, is_dir=False)
        elif action_id == "auto_title":
            self._auto_title_for_path(path)
        elif action_id == "rename":
            self._rename_with_unload(path)
        elif action_id == "delete":
            self._delete_target(path)
        elif action_id == "reveal":
            self._reveal_in_tree(path)

    def _on_playlist_target_selected(self, playlist_name: str | None) -> None:
        """Callback: gewaehlte Playlist um die vorgemerkten Pfade ergaenzen."""
        paths = self._pending_playlist_paths
        self._pending_playlist_paths = []
        if not playlist_name or not paths:
            return
        added = sum(1 for path in paths if self._playlist_service.add_to_playlist(playlist_name, path))
        if added:
            # Der Baum ist die Abspiel-Reihenfolge, wenn aus der Playlist gespielt wird
            self._refresh_playlist_tree()
        if added == 0:
            self.notify(t("notify.already_in_playlist", playlist=playlist_name), severity="information")
        elif len(paths) == 1:
            track_name = self._metadata_service.read_track(paths[0]).display_name
            self.notify(t("notify.added_to_playlist", track=track_name, playlist=playlist_name))
        else:
            self.notify(t("notify.added_to_playlist_count", count=added, playlist=playlist_name))

    def _copy_translation(self) -> None:
        """Kopiert die uebersetzten Lyrics in die Zwischenablage."""
        panel = self.query_one("#translation-panel", TranslationPanel)
        text = panel.get_translation_text().strip()
        if not text:
            self.notify(t("notify.lyrics_empty"), severity="warning")
            return
        self.copy_to_clipboard(text)
        line_count = text.count("\n") + 1
        self.notify(t("notify.translation_copied", count=line_count))

    def _save_translation(self) -> None:
        """Speichert die uebersetzten Lyrics als .txt im Home-Verzeichnis."""
        panel = self.query_one("#translation-panel", TranslationPanel)
        text = panel.get_translation_text().strip()
        if not text:
            self.notify(t("notify.lyrics_empty"), severity="warning")
            return
        artist = _sanitize_filename(panel.artist) or "Unknown"
        title = _sanitize_filename(panel.title) or "Untitled"
        lang = self._translation_target()
        out_path = Path.home() / f"{artist} - {title} ({lang}).txt"
        try:
            out_path.write_text(text + "\n", encoding="utf-8")
        except OSError as exc:
            self.notify(t("notify.lyrics_save_error", error=str(exc)), severity="error")
            return
        self.notify(t("notify.lyrics_saved", path=str(out_path)))

    def on_input_submitted(self, event: Input.Submitted) -> None:
        """Suchleiste: Enter gedrueckt → Suche starten."""
        if event.input.id != "global-search":
            return
        query = event.value.strip()
        if not query:
            return
        # Such-Verlauf aktualisieren (UPSERT) und Dropdown neu befuellen.
        self._search_history_repo.add(query)
        try:
            wrapper = self.query_one("#global-search-wrapper", SearchInputWithHistory)
            wrapper.set_entries(self._search_history_repo.list_recent(20))
            wrapper.hide_dropdown()
        except Exception:
            pass
        # Loading-Hinweis im Suchbaum, Tab links aktivieren
        search_tree = self.query_one("#search-tree", SearchTree)
        search_tree.show_loading(query)
        left_tabs = self.query_one("#left-tabs", TabbedContent)
        left_tabs.active = "tab-search"
        # Suche im Background-Thread starten
        self._write_log(t("log.search_start", query=query, path=self._search_root()))
        self._search_generation += 1
        self._run_global_search(query, self._search_generation)

    def on_search_input_with_history_history_entry_delete_requested(
        self,
        event: SearchInputWithHistory.HistoryEntryDeleteRequested,
    ) -> None:
        """Eintrag aus Such-Verlauf loeschen (Delete-Taste im Dropdown)."""
        self._search_history_repo.delete(event.entry)
        try:
            wrapper = self.query_one("#global-search-wrapper", SearchInputWithHistory)
            wrapper.set_entries(self._search_history_repo.list_recent(20))
        except Exception:
            pass

    @work(exclusive=True, group="search", thread=True)
    def _run_global_search(self, query: str, generation: int) -> None:
        """Globale Dateisuche im Background-Thread."""
        root = self._search_root()
        found = self._do_file_search(query, root)
        results = found[: self._MAX_SEARCH_RESULTS]
        self.call_from_thread(self._apply_search_results, query, results, root, len(found), generation)

    def _search_root(self) -> Path:
        """Wurzel der globalen Suche.

        Immer die persistierte Musik-Bibliothek — NICHT ``_tree_root``. Der
        Tree-Root wandert bei Sidebar-Spruengen (Downloads, Laufwerke) oder beim
        Start per Doppelklick auf eine Datei ausserhalb der Library mit; eine
        Suche wuerde sonst still nur diesen Ausflugs-Ordner durchsuchen.
        """
        library = self._music_library
        return library if library.is_dir() else self._tree_root

    _MAX_SEARCH_RESULTS = 200

    def _do_file_search(
        self,
        query: str,
        root: Path,
    ) -> list[tuple[Path, bool]]:
        """Fuehrt die Dateisuche durch (Thread-safe, kein Widget-Zugriff).

        Returns:
            Liste von ``(absoluter Pfad, is_dir)``-Tuples — der SearchTree
            generiert daraus selbst die Anzeige (gruppiert nach Parent).
        """
        results: list[tuple[Path, bool]] = []
        audio_exts = AudioFormat.supported_extensions()
        pending = [str(root)]
        while pending:
            try:
                with os.scandir(pending.pop()) as entries:
                    for entry in entries:
                        # Ein Ordner ohne Leserecht kostet nur sich selbst, nicht die Suche
                        with contextlib.suppress(OSError):
                            is_dir = entry.is_dir()
                            if is_dir and not entry.is_symlink():
                                pending.append(entry.path)
                            is_hit = is_dir or os.path.splitext(entry.name)[1].lower() in audio_exts
                            if is_hit and matches(entry.name, query):
                                results.append((Path(entry.path), is_dir))
            except OSError:
                logger.debug("Ordner bei der Suche nicht lesbar", exc_info=True)
        return sorted(results)

    def _apply_search_results(
        self,
        query: str,
        results: list[tuple[Path, bool]],
        root: Path,
        total: int,
        generation: int,
    ) -> None:
        """Zeigt Suchergebnisse im Suchbaum an (Main-Thread)."""
        if generation != self._search_generation:
            return
        search_tree = self.query_one("#search-tree", SearchTree)
        search_tree.load_results(query, results, root)
        self._write_log(t("log.search_results", query=query, count=len(results)))
        if total > len(results):
            self._write_log(t("log.search_truncated", total=total, shown=len(results)))

    def on_search_tree_track_selected(
        self,
        event: SearchTree.TrackSelected,
    ) -> None:
        """Track im Suchbaum ausgewaehlt → abspielen."""
        if event.path.is_file():
            self._play_path(event.path)

    def on_search_tree_folder_selected(
        self,
        event: SearchTree.FolderSelected,
    ) -> None:
        """Ordner im Suchbaum ausgewaehlt → in der Datei-Tabelle oeffnen."""
        self._open_folder(event.path)

    def _open_folder(self, path: Path) -> None:
        """Zeigt einen Ordner in der Datei-Tabelle."""
        if not path.is_dir():
            return
        self._scan_directory(path)
        self._save_last_path(path)
        self.notify(t("notify.folder", name=path.name))

    @work(exclusive=True, group="liner-notes", thread=True)
    def _fetch_and_show_info(self, artist: str, generation: int) -> None:
        """Holt Liner Notes im Background-Thread."""
        note = self._liner_notes_service.get_note(artist)
        self.call_from_thread(self._apply_info, artist, note, generation)

    def _apply_info(self, artist: str, note: str, generation: int) -> None:
        """Zeigt Info im InfoPanel (Main-Thread)."""
        if generation != self._lyrics_generation:
            return
        info_panel = self.query_one("#info-panel", InfoPanel)
        info_panel.show_info(artist, note)

    def action_rename_file(self) -> None:
        """Datei oder Ordner umbenennen — Dialog oeffnen."""

        # Kontextabhaengig: Fokus auf Baum → Element im Baum umbenennen
        folder_browser = self.query_one("#folder-browser", FolderBrowser)
        if folder_browser.has_focus or folder_browser.has_focus_within:
            node = folder_browser.cursor_node
            if node and node.data:
                target = node.data.path
                if target == self._tree_root:
                    self.notify(
                        t("notify.cannot_rename_root"),
                        severity="warning",
                    )
                    return
                self._rename_with_unload(target)
                return

        # Fallback: markierte Datei in der Tabelle
        file_table = self.query_one("#file-table", FileTable)
        track = file_table.highlighted_track
        if not track:
            self.notify(t("notify.no_track"), severity="warning")
            return

        self._rename_with_unload(track.path)

    def _rename_with_unload(self, target: Path) -> None:
        """Player entladen falls noetig, dann Rename-Dialog oeffnen."""
        from .screens.rename_screen import RenameScreen  # Lazy import

        interrupted = self._unload_if_inside([target])
        self.push_screen(
            RenameScreen(target),
            callback=lambda new_path: self._on_rename_result(new_path, target, interrupted),
        )

    def _unload_if_inside(self, targets: list[Path]) -> InterruptedPlayback | None:
        """Gibt die laufende Datei frei, wenn sie eines der Ziele ist oder darin liegt.

        Returns:
            Titel, Stelle und Pausenzustand zum Fortsetzen, None wenn nichts betroffen ist
        """
        state = self._player_service.state
        playing = state.current_track
        if playing is None or state.is_stopped:
            return None
        if not any(playing.path.is_relative_to(target) for target in targets):
            return None
        interrupted = InterruptedPlayback(playing, state.position_seconds, state.is_paused)
        self._player_service.unload()
        return interrupted

    def _resume_interrupted(self, interrupted: InterruptedPlayback | None, path: Path | None = None) -> None:
        """Setzt die Wiedergabe nach einem Dialog fort, auf Wunsch unter neuem Pfad."""
        if interrupted is None:
            return
        track = interrupted.track if path is None else self._metadata_service.read_track(path)
        self._player_service.resume_file(track, interrupted.position, interrupted.paused)
        self._highlight_current_track()
        self._update_transport()

    def _follow_rename(self, old: Path, new: Path) -> None:
        """Zieht Playlists, Favoriten und Verlauf auf den neuen Pfad nach (Datei oder Ordner)."""
        self._playlist_store.update_path(old, new)
        self._history_repo.update_path(old, new)

        def moved(track: AudioTrack) -> AudioTrack:
            if not track.path.is_relative_to(old):
                return track
            path = new / track.path.relative_to(old)
            return dataclasses.replace(track, path=path, name=path.name)

        # Auch die laufende Titelliste, sonst sucht "naechster Titel" am alten Ort
        for tracks in (self._current_tracks, self._player_service.state.track_list):
            tracks[:] = [moved(track) for track in tracks]
        self._up_next.replace_tracks(moved)
        if self._detour is not None and self._detour.track is not None:
            self._detour = dataclasses.replace(self._detour, track=moved(self._detour.track))
        if self._restart is not None:
            self._restart = (moved(self._restart[0]), self._restart[1])

    def _on_rename_result(
        self,
        new_path: Path | None,
        target: Path,
        interrupted: InterruptedPlayback | None,
    ) -> None:
        """Callback nach Umbenennen-Dialog."""
        if not new_path:
            # Abbruch — falls Player entladen wurde, weiterspielen
            self._resume_interrupted(interrupted)
            return

        self._follow_rename(target, new_path)
        self._refresh_list_trees()

        # Verzeichnis neu scannen
        directory = new_path.parent
        self._scan_directory(directory)

        # Baum aktualisieren (noetig bei Ordner-Umbenennung)
        folder_browser = self.query_one("#folder-browser", FolderBrowser)
        folder_browser.reload()

        # Track mit neuem Pfad weiterspielen
        if interrupted is not None:
            # Bei einem Ordner kann der Titel auch tiefer liegen
            self._resume_interrupted(interrupted, new_path / interrupted.track.path.relative_to(target))

        self.notify(t("notify.renamed", name=new_path.name))
        self._write_log(t("log.renamed", path=new_path))

    def action_auto_title(self) -> None:
        """Auto-Titel: fehlende Titel im aktuellen Ordner ergaenzen (Vorschau)."""
        tracks = list(self._current_tracks)
        if not tracks:
            self.notify(t("notify.no_files"), severity="warning")
            return
        self.notify(t("notify.auto_title_scanning"))
        self._build_title_proposals(tracks)

    @work(exclusive=True, group="auto-title", thread=True)
    def _build_title_proposals(self, tracks: list[AudioTrack]) -> None:
        """Baut die Titel-Vorschlaege im Background-Thread."""
        settings = self._settings_store.load()
        enable_acoustid = bool(settings.get("auto_title_acoustid", False))
        enable_musicbrainz = bool(settings.get("auto_title_musicbrainz", True))
        enable_filename = bool(settings.get("auto_title_from_filename", True))
        if enable_acoustid and not self._acoustid_client.available():
            self._log_from_thread(t("log.auto_title_acoustid_unavailable"))
        proposals = self._tagging_service.build_proposals(
            tracks,
            enable_acoustid=enable_acoustid,
            enable_musicbrainz=enable_musicbrainz,
            enable_filename_fallback=enable_filename,
        )
        self.call_from_thread(self._open_tag_preview, proposals)

    def _open_tag_preview(self, proposals: list[TitleProposal]) -> None:
        """Oeffnet den Vorschau-Dialog (im Main-Thread)."""
        matched = sum(1 for proposal in proposals if proposal.has_match)
        if matched == 0:
            self.notify(t("notify.auto_title_none"), severity="warning")
            self._write_log(t("log.auto_title_none"))
            return
        from .screens.tag_preview_screen import TagPreviewScreen  # Lazy import

        self.push_screen(TagPreviewScreen(proposals), callback=self._on_tag_preview_result)

    def _on_tag_preview_result(self, accepted: list[TitleProposal] | None) -> None:
        """Callback nach dem Vorschau-Dialog."""
        if not accepted:
            return
        self._apply_title_proposals(accepted)

    def _apply_title_proposals(self, accepted: list[TitleProposal]) -> None:
        """Wendet die akzeptierten Vorschlaege an: Tag schreiben + umbenennen.

        Die gerade spielende Datei haelt einen File-Handle - ist sie betroffen,
        wird der Player entladen, umbenannt und mit Resume-Position auf dem
        neuen Pfad fortgesetzt.
        """
        interrupted = self._unload_if_inside([proposal.track.path for proposal in accepted])
        playing_path = interrupted.track.path if interrupted else None

        renames: list[tuple[Path, Path]] = []
        tagged_only = 0
        skipped = 0
        for proposal in accepted:
            old = proposal.track.path
            # 1) Titel-Tag schreiben (immer - auch bei "nur Tag"). Fehler nicht fatal.
            tag_ok = True
            try:
                self._tag_io.write_title(old, proposal.title)
            except Exception:
                tag_ok = False
                logger.debug("Titel-Tag konnte nicht geschrieben werden: %s", old)

            # 2) Umbenennen nur, wenn ein neuer Name vorgeschlagen ist. Ist der
            # Dateiname schon gut (nur Tag fehlte), bleibt er unveraendert.
            new = old.parent / proposal.proposed_name if proposal.renames else old
            if not proposal.renames or new == old:
                if tag_ok:
                    tagged_only += 1
                else:
                    skipped += 1
                continue
            if new.exists():
                skipped += 1
                self._write_log(t("log.auto_title_skip_exists", name=new.name))
                continue
            try:
                old.rename(new)
            except OSError:
                skipped += 1
                logger.exception("Umbenennen fehlgeschlagen: %s", old)
                self._write_log(t("log.auto_title_error", name=old.name))
                continue
            renames.append((old, new))
            if old == playing_path:
                playing_path = new

        # Playlist-/Verlauf-Pfade auf die neuen Namen nachziehen
        for old, new in renames:
            self._follow_rename(old, new)
        if renames:
            self._refresh_list_trees()

        # Ordner neu einlesen (rechte Tabelle zeigt die neuen Titel) + bei
        # Umbenennungen zusaetzlich den linken Baum-Knoten aktualisieren.
        album_dir = renames[0][1].parent if renames else (accepted[0].track.path.parent if accepted else None)
        if album_dir is not None and (renames or tagged_only):
            self._scan_directory(album_dir)
            if renames:
                with contextlib.suppress(Exception):
                    self.query_one("#folder-browser", FolderBrowser).reload_dir(album_dir)

        # Betroffenen Track weiterspielen
        if playing_path is not None and playing_path.exists():
            self._resume_interrupted(interrupted, playing_path)

        self.notify(t("notify.auto_title_done", renamed=len(renames), tagged=tagged_only, skipped=skipped))
        self._write_log(t("log.auto_title_done", renamed=len(renames), tagged=tagged_only, skipped=skipped))

    def action_delete_file(self) -> None:
        """Datei oder Ordner loeschen — Bestaetigungsdialog oeffnen."""

        # Kontextabhaengig: Fokus auf Baum → Ordner/Datei im Baum loeschen
        folder_browser = self.query_one("#folder-browser", FolderBrowser)
        if folder_browser.has_focus or folder_browser.has_focus_within:
            node = folder_browser.cursor_node
            if node and node.data:
                self._delete_target(node.data.path)
                return

        # Fallback: markierte Datei in der Tabelle
        file_table = self.query_one("#file-table", FileTable)
        track = file_table.highlighted_track
        if not track:
            self.notify(t("notify.no_track"), severity="warning")
            return

        self._delete_with_unload(
            t("confirm.delete_file_message", name=track.name),
            track.path,
        )

    def _delete_target(self, target: Path) -> None:
        """Baut die passende Rueckfrage fuer Datei bzw. Ordner und fragt nach."""
        if target == self._tree_root:
            self.notify(t("notify.cannot_delete_root"), severity="warning")
            return
        if target.is_dir():
            count = self._folder_content(target)[0]
            msg = t("confirm.delete_folder_message", name=target.name, count=count)
        else:
            msg = t("confirm.delete_file_message", name=target.name)
        self._delete_with_unload(msg, target)

    @staticmethod
    def _folder_content(folder: Path) -> tuple[int, int]:
        """Anzahl und Gesamtgroesse der Dateien in einem Ordner, samt Unterordnern."""
        count = size = 0
        try:
            for entry in folder.rglob("*"):
                if entry.is_file():
                    count += 1
                    size += entry.stat().st_size
        except OSError:
            logger.debug("Ordner nicht vollstaendig lesbar: %s", folder)
        return count, size

    def _delete_with_unload(self, msg: str, target: Path) -> None:
        """Player entladen falls noetig, dann Loeschen-Dialog oeffnen."""
        from .screens.confirm_screen import ConfirmScreen  # Lazy import

        # Nach dem Loeschen laesst sich Datei und Ordner nicht mehr unterscheiden
        is_dir = target.is_dir()
        size = self._folder_content(target)[1] if is_dir else target.stat().st_size if target.is_file() else 0
        interrupted = self._unload_if_inside([target])
        self.push_screen(
            ConfirmScreen(msg, file_path=target, permanent=not fits_in_trash(target, size)),
            callback=lambda deleted_path: self._on_delete_result(deleted_path, is_dir, interrupted),
        )

    def _on_delete_result(
        self,
        deleted_path: Path | None,
        was_dir: bool,
        interrupted: InterruptedPlayback | None,
    ) -> None:
        """Callback nach Loeschen-Bestaetigung."""
        if not deleted_path:
            # Abbruch — falls Player entladen wurde, weiterspielen
            self._resume_interrupted(interrupted)
            return

        # Lief der Titel gerade: weiter zum naechsten. Bei einem Ordner sind die
        # uebrigen Titel mit weg, dort ist Schluss.
        if interrupted is not None:
            if not was_dir:
                self.action_next_track()
            if self._player_service.state.is_stopped:
                self._show_idle()
                self._highlight_current_track()
            self._sync_visualizer()
            self._update_transport()

        # Verzeichnis neu scannen
        directory = deleted_path.parent
        self._scan_directory(directory)

        # Baum aktualisieren
        folder_browser = self.query_one("#folder-browser", FolderBrowser)
        folder_browser.reload()

        self.notify(t("notify.deleted_dir" if was_dir else "notify.deleted_file", name=deleted_path.name))
        self._write_log(t("log.deleted", path=deleted_path))

    def _on_playlist_selected(self, playlist_name: str | None) -> None:
        """Callback wenn eine Playlist im Dialog gewaehlt wurde."""
        if not playlist_name:
            return

        track = self._player_service.state.current_track
        if track:
            # Track zur gewaehlten Playlist hinzufuegen
            added = self._playlist_service.add_to_playlist(playlist_name, track.path)
            if added:
                # Der Baum ist die Abspiel-Reihenfolge, wenn aus der Playlist gespielt wird
                self._refresh_playlist_tree()
                self.notify(t("notify.added_to_playlist", track=track.display_name, playlist=playlist_name))
            else:
                self.notify(t("notify.already_in_playlist", playlist=playlist_name), severity="information")
        else:
            # Keine Wiedergabe — Playlist laden und abspielen
            self._play_playlist(playlist_name)

    def _play_playlist(self, playlist_name: str) -> None:
        """Laedt eine Playlist in die Tabelle und startet den ersten Titel."""
        track_paths = self._playlist_service.load_playlist_tracks(playlist_name)
        if not track_paths:
            self.notify(t("notify.playlist_empty", name=playlist_name), severity="information")
            return
        tracks = [self._metadata_service.read_track(p) for p in track_paths if p.is_file()]
        if not tracks:
            self.notify(t("notify.playlist_empty_files"), severity="warning")
            return
        file_table = self.query_one("#file-table", FileTable)
        file_table.update_tracks(tracks)
        # Sichtbare Reihenfolge (ggf. sortiert) ist die Abspiel-Reihenfolge
        self._current_tracks = file_table.ordered_tracks
        self._last_play_path = None
        self._play_track(self._current_tracks[0], queue=self._playlist_queue(playlist_name))
        self.notify(t("notify.playlist_loaded", name=playlist_name, count=len(tracks)))

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Bindings bedingt ein-/ausblenden."""
        # Textual: None graut eine Taste im Footer aus, False blendet sie aus.
        # ModalScreen aktiv → alle App-Bindings deaktivieren
        if len(self.screen_stack) > 1:
            in_fullscreen = self.screen is self._fullscreen and action in VOLLBILD_AKTIONEN
            if not in_fullscreen:
                return None

        if action == "leave_layout_editing":
            return self._dock.editing

        # Input-Widget fokussiert → Tasten freigeben, die das Feld selbst braucht.
        # None statt False: der Eintrag bleibt ausgegraut im Footer stehen. Mit
        # False verschwaende er, und der Footer springt, sobald man ins
        # Suchfeld klickt.
        if isinstance(self.focused, Input) and action in INPUT_EIGENE_TASTEN:
            return None

        state = self._player_service.state
        has_track = state.current_track is not None

        if action == "toggle_favorite":
            return True if has_track else None
        if action == "copy_log":
            log_widget = self.query_one("#app-log", RichLog)
            return True if log_widget.has_class("visible") else None
        if action in ("rename_file", "delete_file"):
            # In Favoriten/Playlist-Ansicht: App-Delete/Rename ausblenden
            # (Tree-Widgets haben eigene DEL-Bindings zum Entfernen)
            left_tabs = self.query_one("#left-tabs", TabbedContent)
            if left_tabs.active != "tab-browser":
                return None
            folder_browser = self.query_one("#folder-browser", FolderBrowser)
            if folder_browser.has_focus or folder_browser.has_focus_within:
                node = folder_browser.cursor_node
                return True if (node and node.data) else None
            file_table = self.query_one("#file-table", FileTable)
            return True if file_table.highlighted_track else None
        return True

    def on_favorites_tree_track_selected(
        self,
        event: FavoritesTree.TrackSelected,
    ) -> None:
        """Favoriten-Track ausgewaehlt — abspielen, danach geht es in den Favoriten weiter."""
        self._play_existing_path(event.path, queue=self._favorites_queue())

    def on_favorites_tree_track_remove_requested(
        self,
        event: FavoritesTree.TrackRemoveRequested,
    ) -> None:
        """Track aus Favoriten entfernen."""
        self._remove_favorite(event.path)

    def _remove_favorite(self, path: Path) -> None:
        """Entfernt einen Track aus den Favoriten und aktualisiert den Baum."""
        if not self._playlist_service.remove_from_favorites(path):
            return
        self.notify(t("notify.favorite_tree_removed", name=path.name))
        self._refresh_favorites_tree()
        self._write_log(t("log.favorite_removed", name=path.name))

    def on_history_tree_track_selected(
        self,
        event: HistoryTree.TrackSelected,
    ) -> None:
        """Verlauf-Track ausgewaehlt — navigieren und abspielen."""
        self._play_existing_path(event.path)

    def on_history_tree_clear_requested(
        self,
        event: HistoryTree.ClearRequested,
    ) -> None:
        """Verlauf auf Wunsch komplett loeschen."""
        self._clear_history_and_notify()

    def _clear_history_and_notify(self) -> None:
        """Loescht den kompletten Wiedergabeverlauf, mit Meldung und Log-Eintrag.

        Nicht zu verwechseln mit ``_clear_history`` — das ist der Callback des
        Settings-Dialogs und liefert nur die Anzahl zurueck.
        """
        self._history_service.clear_all()
        self._refresh_history_tree()
        self.notify(t("notify.history_cleared"))
        self._write_log(t("log.history_cleared"))

    def on_playlist_tree_track_selected(
        self,
        event: PlaylistTree.TrackSelected,
    ) -> None:
        """Playlist-Track ausgewaehlt — abspielen, danach geht es in der Playlist weiter."""
        self._play_existing_path(event.path, queue=self._playlist_queue(event.playlist_name))

    def on_playlist_tree_track_remove_requested(
        self,
        event: PlaylistTree.TrackRemoveRequested,
    ) -> None:
        """Track aus Playlist entfernen."""
        self._remove_from_playlist(event.playlist_name, event.path)

    def on_transport_bar_volume_clicked(
        self,
        event: TransportBar.VolumeClicked,
    ) -> None:
        """Lautstaerke per Mausklick aendern."""
        self._player_service.set_volume(event.volume)
        self._update_transport()
        self._save_volume()
        self._write_log(t("log.volume", pct=int(event.volume * 100)))

    def on_transport_bar_seek_clicked(
        self,
        event: TransportBar.SeekClicked,
    ) -> None:
        """Position per Mausklick im Fortschrittsbalken aendern."""
        self._player_service.seek_to(event.position)
        self._update_transport()

    def on_lyric_line_clicked(
        self,
        event: LyricLine.Clicked,
    ) -> None:
        """Position per Klick auf Lyrics-Zeile aendern."""
        self._player_service.seek_to(event.timestamp)
        self._update_transport()

    # --- Interne Methoden ---

    def _scan_directory(self, directory: Path) -> None:
        """Zeigt einen Ordner in der Tabelle, gelesen wird im Hintergrund."""
        self._scan_generation += 1
        self._scan_in_thread(directory, self._scan_generation)

    @work(exclusive=True, group="scan", thread=True)
    def _scan_in_thread(self, directory: Path, generation: int) -> None:
        """Scannt ein Verzeichnis im Background-Thread."""
        tracks = self._metadata_service.scan_directory(directory)
        self.call_from_thread(self._accept_scan_result, tracks, directory, generation)

    def _accept_scan_result(self, tracks: list[AudioTrack], directory: Path, generation: int) -> None:
        """Verwirft das Ergebnis, wenn inzwischen ein anderer Ordner gewaehlt ist."""
        if generation == self._scan_generation:
            self._apply_scan_result(tracks, directory)

    def _apply_scan_result(self, tracks: list[AudioTrack], directory: Path) -> None:
        """Wendet Scan-Ergebnis auf die UI an (im Main-Thread)."""
        file_table = self.query_one("#file-table", FileTable)
        file_table.set_path(directory)
        file_table.update_tracks(tracks)
        # Sichtbare Reihenfolge (ggf. sortiert) ist die Abspiel-Reihenfolge
        self._current_tracks = file_table.ordered_tracks
        self._write_log(t("log.directory", path=directory, count=len(tracks)))

        # Tracklist im Player synchronisieren wenn der aktuelle Track enthalten ist
        self._sync_player_track_list()

        # "Ordner abspielen" aus dem Kontextmenue: der Scan laeuft im Thread,
        # erst hier steht die Titelliste fest.
        play_folder, self._play_after_scan = self._play_after_scan, None
        if play_folder == directory:
            if self._current_tracks:
                self._play_track(self._current_tracks[0])
            else:
                self.notify(t("notify.folder_no_audio", name=directory.name), severity="warning")

    def _sync_player_track_list(self, highlight: bool = True) -> None:
        """Uebernimmt die sichtbare Reihenfolge als Abspiel-Reihenfolge.

        Nur wenn der laufende Track in der Liste vorkommt - sonst spielt
        gerade etwas aus einem anderen Ordner und bleibt unangetastet.
        ``highlight=False`` laesst den Cursor stehen (beim Sortieren, damit
        die Auswahl des Benutzers nicht wegspringt).
        """
        state = self._player_service.state
        # Laeuft ein eingereihter Titel, zaehlt der, zu dem es danach zurueckgeht
        playing = self._detour.track if self._detour is not None else state.current_track
        if not playing or not self._current_tracks:
            return
        for idx, candidate in enumerate(self._current_tracks):
            if candidate.path == playing.path:
                state.track_list = self._current_tracks
                state.current_index = idx
                if self._detour is not None:
                    self._detour = dataclasses.replace(self._detour, track=candidate)
                else:
                    state.current_track = candidate
                if highlight:
                    self._highlight_current_track()
                break

    def _pick_shuffle_next(self) -> AudioTrack | None:
        """Waehlt einen zufaelligen ungespielten Track aus dem aktuellen Ordner."""
        state = self._player_service.state
        tracks = state.track_list
        if not tracks:
            return None

        current_track = state.current_track
        if not current_track:
            return None

        picked = self._pick_unplayed(
            str(current_track.path.parent),
            current_track.path,
            [t_.path for t_ in tracks],
        )
        return next((t_ for t_ in tracks if t_.path == picked), None)

    def _pick_unplayed(self, key: str, current: Path, candidates: list[Path]) -> Path | None:
        """Waehlt zufaellig einen noch nicht gespielten Pfad.

        ``key`` trennt die Gedaechtnisse: je Ordner eines, dazu eines fuer die
        Liste, aus der gerade gespielt wird.
        """
        now = time.monotonic()

        # History laden oder erstellen, abgelaufen nach 20 Minuten
        if key in self._shuffle_history:
            played, last_access = self._shuffle_history[key]
            if now - last_access > 20 * 60:
                played = set()
        else:
            played = set()

        # Aktuellen Track als gespielt markieren
        played.add(str(current))

        # Ungespielte Tracks finden
        unplayed = [path for path in candidates if str(path) not in played]

        if not unplayed:
            # Alles gespielt — History leeren, stoppen
            self._shuffle_history[key] = (set(), now)
            return None

        picked = random.choice(unplayed)
        played.add(str(picked))
        self._shuffle_history[key] = (played, now)
        return picked

    def _check_play_request(self) -> None:
        """Timer: prueft ob eine andere Instanz eine Datei gesendet hat."""
        path_str = read_play_request()
        if not path_str:
            return
        path = Path(path_str)
        if not path.is_file() or not self._metadata_service.is_audio_file(path):
            return
        parent = path.parent
        self._scan_directory(parent)
        self._save_last_path(parent)
        track = self._metadata_service.read_track(path)
        self._play_track(track)

    def _sync_remote_bridge(self) -> None:
        """Timer: Befehl von aussen ausfuehren, dann den Status fuer Leser schreiben."""
        command = self._remote_bridge.take_command()
        if command is not None:
            self._run_remote_command(command)
        self._remote_bridge.publish(status_from_state(self._player_service.state))

    def _run_remote_command(self, command: str) -> None:
        """Fuehrt einen Befehl aus der Steuer-Datei aus, wie der passende Knopf."""
        state = self._player_service.state
        if command == "play" and state.is_playing:
            return
        if command == "pause" and not state.is_playing:
            return
        actions = {
            "play_pause": self.action_toggle_pause,
            "play": self.action_toggle_pause,
            "pause": self.action_toggle_pause,
            "next": self.action_next_track,
            "previous": self.action_previous_track,
            "stop": self.action_stop,
        }
        self._write_log(t("log.remote_command", command=command))
        actions[command]()

    def _play_track(self, track: AudioTrack, queue: PlayQueue | None = None) -> None:
        """Spielt einen Track ab und aktualisiert UI.

        ``queue`` ist die Liste, in der danach weitergespielt wird. Jeder Start
        ohne sie (Datei-Tabelle, Ordner-Baum, Suche) beendet eine laufende Liste.
        """
        # Dedup: gleicher Track innerhalb 2 s → Zweitaufruf ignorieren.
        path_key = str(track.path)
        now = time.monotonic()
        if self._last_play_path == path_key and (now - self._last_play_time) < 2.0:
            return
        self._last_play_path = path_key
        self._last_play_time = now
        # Erst nach dem Dedup: ein ignorierter Zweitaufruf darf die Liste nicht kippen.
        self._queue_source = queue
        self._detour = None

        # Tracklist laden falls noetig
        if track in self._current_tracks:
            idx = self._current_tracks.index(track)
            self._player_service.load_tracks(self._current_tracks)
            self._player_service.play_track(idx)
        else:
            self._player_service.play_file(track)
        self._announce_track()

    def _announce_track(self) -> None:
        """Zieht die ganze Oberflaeche auf den gerade gestarteten Titel nach.

        Jeder Start laeuft hier durch, auch "naechster Titel" - sonst zeigen
        Titelzeile, Lyrics und Cover weiter den vorigen.
        """
        self._restart = None
        self._resume_with_next = False
        self._started_by_advance = self._advancing
        self._sync_visualizer()
        self._update_transport()
        self._highlight_current_track()
        state = self._player_service.state
        track = state.current_track
        if track is None or not state.is_playing:
            # Start gescheitert - der Fehler steht schon im Log. Kein "▶" und keine
            # Lyrics-Suche fuer einen Titel, der gar nicht laeuft. Der vorige ist
            # gestoppt und darf auch nicht mehr dastehen.
            self._show_idle()
            return
        self.sub_title = track.display_name
        log_name = f"{track.artist} – {track.title}" if track.artist and track.title else track.display_name
        self._write_log(t("log.play", name=f"{log_name} ({track.path.parent})"))

        # Alle Tabs asynchron laden
        self._load_tabs_for_track(track)

    def _highlight_current_track(self) -> None:
        """Markiert den aktuellen Track in der Tabelle und im Baum."""
        state = self._player_service.state
        track = state.current_track
        playing = track.path if track and not state.is_stopped else None
        file_table = self.query_one("#file-table", FileTable)
        file_table.mark_playing(playing)
        if track:
            file_table.highlight_track(track)
            folder_browser = self.query_one("#folder-browser", FolderBrowser)
            folder_browser.highlight_path(track.path)
            self._highlight_in_queue_tree()
        # Das Zeichen am laufenden Titel gilt immer, auch bei Wiedergabe aus einem Ordner
        self.query_one("#favorites-tree", FavoritesTree).mark_playing(playing)
        self.query_one("#playlist-tree", PlaylistTree).mark_playing(playing)

    def _highlight_in_queue_tree(self) -> None:
        """Zieht den Cursor im Baum der aktiven Liste auf den laufenden Titel nach.

        Nur solange aus einer Liste gespielt wird. Laeuft etwas aus einem
        Ordner, bleibt der Cursor dort, wo der Benutzer ihn hingesetzt hat.
        """
        track = self._player_service.state.current_track
        if track is None or self._queue_source is None:
            return
        self._queue_source.highlight(track.path)

    def _tick_position(self) -> None:
        """Timer-Callback: Position aktualisieren."""
        self._player_service.update_position()
        if self._sleep_timer.is_due():
            self._sleep_timer.cancel()
            self._write_log(t("log.sleep_done"))
            if self._player_service.state.is_playing:
                self._player_service.toggle_pause()
                self._sync_visualizer()
        self._update_transport()
        # Synced Lyrics aktualisieren
        state = self._player_service.state
        if state.is_playing:
            self.query_one("#lyrics-panel", LyricsPanel).update_position(
                state.position_seconds,
            )
            # Session-State periodisch speichern (alle 5 Sekunden)
            self._session_tick_counter += 1
            if self._session_tick_counter >= 10 and state.current_track:
                self._session_tick_counter = 0
                save_session(
                    track_path=str(state.current_track.path),
                    position_seconds=state.position_seconds,
                    volume=state.volume,
                )

    def _load_visualizer_rainbow(self) -> bool:
        """Liest, ob BARS und SCOPE den Regenbogen statt der Theme-Farben nutzen."""
        return bool(self._settings_store.load().get("visualizer_rainbow", False))

    def _load_visualizer_mode(self) -> VisualizerMode:
        """Liest den gespeicherten Visualizer-Modus aus den Settings."""
        raw = str(self._settings_store.load().get("visualizer_mode", VisualizerMode.BARS.value))
        try:
            return VisualizerMode(raw)
        except ValueError:
            return VisualizerMode.BARS

    def on_horizontal_splitter_close_requested(
        self,
        event: HorizontalSplitter.CloseRequested,
    ) -> None:
        """Close-Icon in der Log-Titelzeile — Log komplett ausblenden (wie 'l')."""
        if self.query_one("#app-log", RichLog).has_class("visible"):
            self.action_toggle_log()

    def on_horizontal_splitter_collapse_requested(
        self,
        event: HorizontalSplitter.CollapseRequested,
    ) -> None:
        """Collapse-Icon in der Log-Titelzeile — nur den Log-Body ein-/ausklappen.

        Die Titelzeile (Splitter) bleibt als schmale Leiste sichtbar; der freie
        Platz geht an den Hauptbereich zurueck, damit kein leerer Streifen bleibt.
        """
        log_widget = self.query_one("#app-log", RichLog)
        log_widget.set_class(event.collapsed, "collapsed")
        self.query_one("#main-container").styles.height = "4fr"

    def on_visualizer_mode_change_requested(
        self,
        event: Visualizer.ModeChangeRequested,
    ) -> None:
        """Visualizer-Modus per Kontextmenue gewechselt — anwenden + persistieren."""
        settings = self._settings_store.load()
        if settings.get("visualizer_mode") == event.mode.value:
            return  # Kein Change → kein unnoetiger Disk-Write
        settings["visualizer_mode"] = event.mode.value
        self._settings_store.save(settings)
        for visualizer in self._visualizers():
            visualizer.set_mode(event.mode)
        self.notify(
            t("notify.visualizer_mode", name=t(f"visualizer.mode_{event.mode.value}")),
            severity="information",
            timeout=2,
        )

    def _sync_visualizer(self) -> None:
        """Synchronisiert die Visualizer mit dem Player-State."""
        state = self._player_service.state
        track = state.current_track
        # Nach einer Pause sind die Daten noch da
        if state.is_playing and track and track.path != self._spectrum_path:
            self._spectrum_path = track.path
            self._load_spectrum(track.path)
        for visualizer in self._visualizers():
            if state.is_playing:
                if track:
                    visualizer.set_spectrum_source(
                        lambda: self._spectrum_analyzer.get_bands(self._player_service.state.position_seconds)
                    )
                    visualizer.set_wave_source(
                        lambda count: self._spectrum_analyzer.get_waveform(
                            self._player_service.state.position_seconds, count
                        )
                    )
                visualizer.start()
                continue
            visualizer.set_spectrum_source(None)
            visualizer.set_wave_source(None)
            if track is None:
                # Kein Titel geladen - da gibt es nichts zum Ausklingen.
                visualizer.reset()
            else:
                # Pausiert oder angehalten: die Anzeige faellt ab, statt
                # einzufrieren. Der Takt haelt sich danach selbst an.
                visualizer.stop()

    @work(exclusive=True, group="spectrum", thread=True)
    def _load_spectrum(self, path: Path) -> None:
        """Laedt Spektrum-Daten im Hintergrund-Thread.

        Scheitert das Laden, faellt der Visualizer auf Zufallswerte zurueck.
        Das sieht aus wie eine Anzeige, die der Musik hinterherhinkt, und war
        vorher nirgends zu sehen - also ab ins Log.
        """
        if self._spectrum_analyzer.load(path):
            return
        if path.suffix.lower() in NO_SPECTRUM_EXTENSIONS:
            return
        self.call_from_thread(self._write_log, t("log.spectrum_failed", name=path.name))

    def _update_transport(self) -> None:
        """Transport-Leiste und Control-Panel mit aktuellem State aktualisieren."""
        transport = self.query_one("#transport", TransportBar)
        transport.update_state(self._player_service.state, *self._queue_hint())
        if self._fullscreen is not None:
            self._fullscreen.update_state(self._player_service.state, *self._queue_hint())
        self._update_control_panel()

    def _update_control_panel(self) -> None:
        """Control-Panel mit aktuellem State aktualisieren."""
        try:
            panel = self.query_one("#control-panel", ControlPanel)
        except Exception:
            return
        state = self._player_service.state
        track = state.current_track
        is_fav = self._playlist_service.is_favorite(track.path) if track else False
        panel.update_state(
            is_playing=state.is_playing,
            is_paused=state.is_paused,
            shuffle_on=self._shuffle_mode,
            repeat_mode=self._repeat_mode,
            is_favorite=is_fav,
            has_track=track is not None,
        )

    def _on_playback_error(self, error: str) -> None:
        """Callback bei Playback-Fehlern."""
        self._write_log(f"[bold red]{escape(error)}[/bold red]", markup=True)
        self.notify(error, severity="warning", timeout=8)

    def _on_track_started(self, track: AudioTrack) -> None:
        """Callback wenn ein Track startet — Verlauf schreiben (wenn aktiviert)."""
        try:
            self._history_service.record_play(track.path)
        except Exception:
            logger.debug("Verlauf konnte nicht aktualisiert werden", exc_info=True)

    def _on_output_recovered(self) -> None:
        """Callback wenn die Tonausgabe nach einem Geraeteverlust wieder laeuft."""
        self._write_log(t("log.output_recovered"))

    def _on_track_finished(self) -> None:
        """Callback wenn ein Track fertig ist."""
        state = self._player_service.state
        finished_track = state.current_track
        if finished_track:
            self._write_log(t("log.track_finished", name=finished_track.display_name))
        else:
            self._write_log(t("log.track_finished_unknown"))

        # Das Dedup-Fenster gilt Doppelklicks, nicht einem Titel, der zu Ende ist
        self._last_play_path = None

        if self._sleep_timer.after_track:
            self._sleep_timer.cancel()
            self._resume_with_next = True
            self._write_log(t("log.sleep_done"))
            self._sync_visualizer()
            return
        self._continue_after_finish()

    def _continue_after_finish(self) -> None:
        """Startet, was nach dem zu Ende gespielten Titel an der Reihe ist."""
        state = self._player_service.state
        # Repeat One: gleichen Track nochmal abspielen. Eingereihte Titel gehen vor,
        # danach wiederholt sich der Titel von vorher, nicht der letzte eingereihte.
        if self._repeat_mode == RepeatMode.ONE and not len(self._up_next):
            self._leave_detour()
            if state.current_track is not None:
                self._play_track(state.current_track, queue=self._queue_source)
                return

        self._failed_starts = 0
        self._advance_over_failures()

    def _advance_over_failures(self) -> None:
        """Startet den naechsten Titel - eine defekte Datei beendet die Wiedergabe nicht."""
        state = self._player_service.state
        self._advancing = True
        try:
            while self._failed_starts < _MAX_FAILED_STARTS:
                state.start_failed = False
                self._advance_after_finish()
                if not state.start_failed:
                    return
                self._failed_starts += 1
        finally:
            self._advancing = False
        self._show_idle()

    def _on_start_failed_late(self) -> None:
        """Ein Titel ist erst beim Umwandeln gescheitert, da galt er schon als laufend.

        Kam er im Weiterspielen dran, geht es zum naechsten. Hat ihn der Benutzer
        gewaehlt, bleibt es bei der Meldung, wie bei jeder anderen defekten Datei.
        """
        self._failed_starts += 1
        self._last_play_path = None
        if self._started_by_advance and self._failed_starts < _MAX_FAILED_STARTS:
            self._advance_over_failures()
            return
        self._show_idle()
        self._highlight_current_track()
        self._sync_visualizer()
        self._update_transport()

    def _show_idle(self) -> None:
        """Titelzeile und Tabs in den Ruhezustand, wenn nichts mehr laeuft."""
        self.sub_title = self._idle_subtitle()
        self._clear_all_tabs()
        self._lyrics_generation += 1

    def _advance_after_finish(self) -> None:
        """Startet nach dem Titelende den naechsten Titel, falls es einen gibt."""
        state = self._player_service.state
        if self._play_next_queued():
            return
        self._leave_detour()

        # Aus einer Liste gespielt (Favoriten): dort weiter, nicht im Ordner
        queue = self._active_queue()
        if queue is not None:
            target = self._queue_target(queue, 1)
            if target is not None:
                self._write_log(t("log.queue_next", name=target.name))
                self._play_path(target, queue=self._queue_source)
            else:
                self._write_log(t("log.queue_finished"))
                self._show_idle()
            self._sync_visualizer()
            self._update_transport()
            return

        # Shuffle: zufaelligen naechsten Track waehlen
        if self._shuffle_mode:
            next_track = self._pick_shuffle_next()
            if next_track:
                self._play_track(next_track)
                self._write_log(t("log.shuffle_play", name=next_track.display_name))
            elif self._repeat_mode == RepeatMode.ALL:
                # Shuffle + Repeat All: History zuruecksetzen, neuer Durchlauf
                self._shuffle_history.clear()
                next_track = self._pick_shuffle_next()
                if next_track:
                    self._play_track(next_track)
                    self._write_log(t("log.shuffle_play", name=next_track.display_name))
            else:
                self._write_log(t("log.shuffle_all_played"))
                self._show_idle()
            self._sync_visualizer()
            self._update_transport()
            return

        # Normal: sequenziell naechsten Track
        if state.has_next:
            self._player_service.next_track()
        elif self._repeat_mode == RepeatMode.ALL and state.track_list:
            # Repeat All: zurueck zum ersten Track
            self._player_service.play_track(0)
        else:
            # Kein naechster Track, kein Repeat
            self._player_service.state.state = PlaybackState.STOPPED

        track = state.current_track
        if state.is_stopped or track is None:
            self._show_idle()
            self._sync_visualizer()
            self._update_transport()
            return
        # Rechte Tabelle synchronisieren wenn Track in anderem Verzeichnis
        file_table = self.query_one("#file-table", FileTable)
        if file_table._current_path != track.path.parent:
            self._scan_directory(track.path.parent)
            self._save_last_path(track.path.parent)
        self._announce_track()

    def _restore_session(self) -> None:
        """Stellt den letzten Track wieder her (ohne Auto-Play): nach einem Absturz oder wenn eingestellt."""
        session = load_session()
        if not session:
            return

        track_path = Path(str(session.get("track_path", "")))
        if not track_path.is_file():
            clear_session()
            return

        position = _as_float(session.get("position_seconds"), 0.0)
        track = self._metadata_service.read_track(track_path)

        # Ordner laden und Baum aufklappen
        parent = track_path.parent
        self._scan_directory(parent)
        self._save_last_path(parent)

        # Track in UI anzeigen (NICHT abspielen) - Play setzt an der alten Stelle fort
        state = self._player_service.state
        state.current_track = track
        state.position_seconds = position
        self._restart = (track, position)
        self.sub_title = track.display_name
        self._update_transport()
        self._load_tabs_for_track(track)
        self._highlight_current_track()

        # Notification
        self.notify(
            t("notify.session_restored", name=track.display_name),
            timeout=5,
        )
        self._write_log(
            t("log.session_restored", name=track.display_name, pos=int(position)),
        )

        # Session aufraemen (einmalig restauriert)
        clear_session()

    def _save_last_path(self, path: Path) -> None:
        """Speichert den letzten Ordner in Settings."""
        settings = self._settings_store.load()
        settings["last_path"] = str(path)
        self._settings_store.save(settings)

    def _save_volume(self) -> None:
        """Speichert die Lautstaerke in Settings."""
        settings = self._settings_store.load()
        settings["volume"] = self._player_service.state.volume
        self._settings_store.save(settings)

    def get_css_variables(self) -> dict[str, str]:
        """Ergaenzt die abgeleiteten Flaechenfarben um Textuals CSS-Variablen.

        Textual stellt die elf Grundfarben des Themes bereit ($accent, $panel,
        $text-muted und so weiter). Alles, was daraus abgeleitet ist, kannte
        bisher nur der Malcode der selbstgezeichneten Widgets. Hier kommt es
        zusaetzlich in die Stylesheets - unter dem Praefix `ra-`, damit die
        Herkunft im Stylesheet ablesbar bleibt und nichts mit Textuals eigenen
        Namen kollidiert.

        Textual ruft diese Methode bei jedem Themewechsel erneut auf, die
        Werte ziehen also von selbst nach.
        """
        variablen = super().get_css_variables()
        try:
            flaechen = surface_palette(str(self.theme))
        except Exception:
            return variablen
        return {**variablen, **css_variables(flaechen)}

    def watch_theme(self, theme_name: str) -> None:
        """Persistiert jede Theme-Aenderung und aktualisiert die Titelzeile.

        Wenn gerade kein Track laeuft, zeigt sub_title den Theme-Namen
        an (Idle-Anzeige). Bei laufendem Track bleibt der Track-Name
        stehen — die Notification beim Theme-Wechsel reicht hier.
        """
        if not hasattr(self, "_settings_store"):
            return
        settings = self._settings_store.load()
        if settings.get("theme") != theme_name:
            settings["theme"] = theme_name
            self._settings_store.save(settings)
        self._log_theme()
        # Idle-Anzeige aktualisieren wenn kein Track aktiv
        if not hasattr(self, "_player_service"):
            return
        if self._player_service.state.current_track is None:
            self.sub_title = self._idle_subtitle(theme_name)

    def _log_theme(self) -> None:
        """Schreibt das aktive Theme ins Log.

        Der Name steht zwar auch in der Titelzeile (Idle-Anzeige), aber nur
        solange kein Track laeuft - im Log bleibt er dauerhaft nachlesbar.
        Der technische Name steht mit dabei, weil genau der in den
        Einstellungen und in der Befehlspalette auftaucht.
        """
        with contextlib.suppress(Exception):
            from textual_themes import THEME_DISPLAY_NAMES

            name = self.theme or ""
            anzeige = THEME_DISPLAY_NAMES.get(name, name)
            beschriftung = f"{anzeige} ({name})" if anzeige != name else name
            self._write_log(t("log.theme_active", name=beschriftung))

    def watch_sub_title(self, sub_title: str) -> None:
        """Spiegelt den sub_title in den Terminal-Tab-Titel.

        Textual ruft watch_sub_title bei jeder Aenderung des sub_title-
        Reactives auf. Laeuft ein Track, zeigt der Tab dessen Namen, sonst
        die Versionsnummer.
        """
        if not hasattr(self, "_player_service"):
            return
        track = self._player_service.state.current_track
        if track is not None:
            set_terminal_title(f"♬ retro-amp - {track.display_name}")
        else:
            set_terminal_title(f"♬ retro-amp v{__version__}")

    def _idle_subtitle(self, theme_name: str | None = None) -> str:
        """Liefert den Idle-sub_title (Theme-Anzeige, kein Track aktiv)."""
        name = theme_name if theme_name is not None else self.theme
        display = THEME_DISPLAY_NAMES.get(name, name)
        return f"♪ {display}"

    def _load_tabs_for_track(self, track: AudioTrack) -> None:
        """Laedt Inhalte fuer alle Tabs asynchron."""
        artist = track.artist
        title = track.title or track.path.stem

        # Generation erhoehen → alte Threads ignorieren ihr Ergebnis
        self._lyrics_generation += 1
        generation = self._lyrics_generation

        if artist:
            # Lyrics + Uebersetzung laden
            self.query_one("#lyrics-panel", LyricsPanel).show_loading(artist, title)
            self.query_one("#translation-panel", TranslationPanel).show_loading(
                artist,
                title,
            )
            self._fetch_lyrics_async(artist, title, generation)

            # Info (Wikipedia) laden
            self.query_one("#info-panel", InfoPanel).show_loading(artist)
            self._fetch_and_show_info(artist, generation)

            # YouTube-Links
            self.query_one("#youtube-panel", YoutubePanel).show_links(artist, title)

        # Cover-Art (unabhaengig von Artist — direkt aus Datei)
        self.query_one("#cover-panel", CoverArtPanel).show_loading(
            artist or track.path.parent.name,
            title,
        )
        self._fetch_cover_art_async(track, artist or track.path.parent.name, title, generation)

        # Details-Panel: NUR anmelden — Laden erst beim Tab-Aktivieren.
        details_panel = self.query_one("#details-panel", DetailsPanel)
        details_panel.set_pending(track.path)
        if self._is_details_tab_active():
            self._trigger_details_load(track.path)

        if not artist:
            # Nur die artist-abhaengigen Tabs leeren — Cover + Details laufen
            # auch ohne Artist (Datei-/Embed-Info).
            self.query_one("#lyrics-panel", LyricsPanel).clear()
            self.query_one("#translation-panel", TranslationPanel).clear()
            self.query_one("#info-panel", InfoPanel).clear()
            self.query_one("#youtube-panel", YoutubePanel).clear()

    def _clear_all_tabs(self) -> None:
        """Leert alle Tab-Panels."""
        self.query_one("#lyrics-panel", LyricsPanel).clear()
        self.query_one("#translation-panel", TranslationPanel).clear()
        self.query_one("#info-panel", InfoPanel).clear()
        self.query_one("#cover-panel", CoverArtPanel).clear()
        self.query_one("#youtube-panel", YoutubePanel).clear()
        self.query_one("#details-panel", DetailsPanel).show_no_track()
        self._details_generation += 1

    def _is_details_tab_active(self) -> bool:
        """True wenn der Details-Tab gerade sichtbar ist."""
        try:
            tabs = self.query_one("#content-tabs", TabbedContent)
            return tabs.active == "tab-details"
        except Exception:
            return False

    def _trigger_details_load(self, path: Path) -> None:
        """Startet (falls noetig) den Details-Worker fuer den uebergebenen Track."""
        panel = self.query_one("#details-panel", DetailsPanel)
        if not panel.is_load_needed():
            return
        self._details_generation += 1
        generation = self._details_generation
        panel.show_loading(path)
        self._load_details_async(path, generation)

    @work(exclusive=True, group="details", thread=True)
    def _load_details_async(self, path: Path, generation: int) -> None:
        """Liest Details im Background-Thread (mutagen ist blocking)."""
        result = self._details_service.read_details(path)
        if generation != self._details_generation:
            return
        self.call_from_thread(self._apply_details, path, result, generation)

    def _apply_details(
        self,
        path: Path,
        result: DetailsResult,
        generation: int,
    ) -> None:
        """Schreibt das Details-Ergebnis ins Panel (Main-Thread)."""
        if generation != self._details_generation:
            return
        self.query_one("#details-panel", DetailsPanel).show_details(path, result)

    @work(exclusive=True, group="lyrics", thread=True)
    def _fetch_lyrics_async(
        self,
        artist: str,
        title: str,
        generation: int,
    ) -> None:
        """Holt Lyrics im Background-Thread."""
        original, translated, synced_lines = self._lyrics_service.get_lyrics(
            artist,
            title,
        )

        if generation != self._lyrics_generation:
            return

        self.call_from_thread(
            self._apply_lyrics,
            artist,
            title,
            original,
            translated,
            synced_lines,
            generation,
        )

    def _apply_lyrics(
        self,
        artist: str,
        title: str,
        original: str,
        translated: str,
        synced_lines: list[tuple[float, str]],
        generation: int,
    ) -> None:
        """Wendet Lyrics auf die UI an (Main-Thread)."""
        if generation != self._lyrics_generation:
            return

        self.query_one("#lyrics-panel", LyricsPanel).show_lyrics(
            artist,
            title,
            original,
            synced_lines,
        )
        self.query_one("#translation-panel", TranslationPanel).show_translation(
            artist,
            title,
            translated,
        )

    @work(exclusive=True, group="cover", thread=True)
    def _fetch_cover_art_async(
        self,
        track: AudioTrack,
        artist: str,
        title: str,
        generation: int,
    ) -> None:
        """Extrahiert Cover-Art im Background-Thread."""
        image_data = self._metadata_reader.extract_cover_art(track.path)
        self.call_from_thread(
            self._apply_cover_art,
            artist,
            title,
            image_data,
            generation,
        )

    def _apply_cover_art(
        self,
        artist: str,
        title: str,
        image_data: bytes | None,
        generation: int,
    ) -> None:
        """Zeigt Cover-Art in der UI an (Main-Thread)."""
        if generation != self._lyrics_generation:
            return
        self._last_cover = (artist, title, image_data)
        self.query_one("#cover-panel", CoverArtPanel).show_cover(
            artist,
            title,
            image_data,
        )

    def _refresh_favorites_tree(self) -> None:
        """Aktualisiert den Favoriten-Baum mit aktuellen Daten."""
        fav_tree = self.query_one("#favorites-tree", FavoritesTree)
        favorites = self._playlist_service.get_favorites()
        paths = [entry.path for entry in favorites.entries]
        fav_tree.load_favorites(paths, self._tree_root)
        # Neu laden setzt den Cursor zurueck - den laufenden Titel wieder markieren.
        # Erst nach dem Refresh: vorher hat der neue Baum noch keine Zeilen.
        self.call_after_refresh(self._highlight_in_queue_tree)

    def _refresh_playlist_tree(self) -> None:
        """Aktualisiert den Playlist-Baum mit allen Playlists."""
        pl_tree = self.query_one("#playlist-tree", PlaylistTree)
        names = self._playlist_service.list_playlists()
        playlists: dict[str, list[Path]] = {}
        for name in names:
            tracks = self._playlist_service.load_playlist_tracks(name)
            playlists[name] = tracks
        pl_tree.load_playlists(playlists)
        # Neu laden setzt den Cursor zurueck - den laufenden Titel wieder markieren.
        # Erst nach dem Refresh: vorher hat der neue Baum noch keine Zeilen.
        self.call_after_refresh(self._highlight_in_queue_tree)

    def _refresh_list_trees(self) -> None:
        """Laedt Favoriten, Playlists und Verlauf neu, nachdem sich Pfade geaendert haben."""
        self._refresh_favorites_tree()
        self._refresh_playlist_tree()
        self._refresh_history_tree()

    def _refresh_history_tree(self) -> None:
        """Aktualisiert den Verlauf-Baum mit aktuellen Daten."""
        history_tree = self.query_one("#history-tree", HistoryTree)
        enabled = self._database.get_bool_setting("history_enabled", False)
        groups = self._history_service.list_grouped() if enabled else []
        history_tree.load_groups(groups, enabled)

    def notify(self, message: str, *, markup: bool = False, **kwargs: Any) -> None:
        """Wie in Textual, aber immer ohne Markup.

        Meldungen nennen Namen, Titel und Pfade. Ein ``markup=True`` wird bewusst
        uebergangen: Screens und Widgets reichen es als Vorgabe von Textual durch.
        """
        super().notify(message, markup=False, **kwargs)

    def call_from_thread(self, callback: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """Wie in Textual, aber beim Beenden ohne Wirkung.

        Wird ein Scan oder Download erst fertig, waehrend die Oberflaeche schon
        abgebaut wird, faende der Aufruf seine Widgets nicht mehr. Diese Ausnahme
        im Worker erschiene dem Benutzer als Absturz.
        """

        def while_running() -> Any:
            return callback(*args, **kwargs) if self.is_running else None

        return super().call_from_thread(while_running)

    def _write_log(self, message: str, markup: bool = False) -> None:
        """Schreibt eine Nachricht ins Debug-Log, Markup nur auf ausdruecklichen Wunsch."""
        if not markup:
            message = escape(message)
        timestamp = datetime.now().strftime("%H:%M:%S")
        try:
            log_widget = self.query_one("#app-log", RichLog)
            log_widget.write(f"[dim]{timestamp}[/dim] {message}")
            # Kopieren und Speichern sollen Klartext liefern, kein "[bold red]".
            with contextlib.suppress(MarkupError):
                message = Text.from_markup(message).plain
            self._log_lines.append(f"{timestamp} {message}")
        except Exception:
            pass

    def _translation_target(self) -> str:
        """Sprache, in die Songtexte uebersetzt werden."""
        return target_or_default(self._settings_store.load().get("translation_target"))

    def _translation_email(self) -> str:
        """Liest die Adresse fuer den Uebersetzungsdienst aus den Settings."""
        return str(self._settings_store.load().get("translation_email", "") or "")

    def _acoustid_api_key(self) -> str:
        """Liest den AcoustID-API-Key aus den Settings (Provider fuer den Client)."""
        return str(self._settings_store.load().get("auto_title_acoustid_key", "") or "")

    def _log_from_thread(self, message: str) -> None:
        """Thread-sicheres Routen einer Log-Nachricht ins LogPanel."""
        import threading

        if threading.current_thread() is threading.main_thread():
            self._write_log(message)
            return
        with contextlib.suppress(Exception):
            self.call_from_thread(self._write_log, message)

    def _keep_or_clear_session(self) -> None:
        """Merkt sich beim Beenden Titel und Stelle, wenn das eingestellt ist.

        Sonst verschwindet die Datei: sie steht dann nur nach einem Absturz noch da.
        """
        state = self._player_service.state
        track = state.current_track
        if track is None or not self._settings_store.load().get("resume_on_start", False):
            clear_session()
            return
        position = state.position_seconds
        if state.is_stopped:
            # Zu Ende gespielt oder gestoppt: von vorn. Wiederhergestellt und nie
            # gestartet: dieselbe Stelle wie beim letzten Mal.
            position = self._restart[1] if self._restart is not None else 0.0
        save_session(str(track.path), position, state.volume)

    def on_unmount(self) -> None:
        """Cleanup beim Beenden."""
        self._lyrics_generation += 1  # Offene Lyrics-Threads ignorieren
        self._spectrum_analyzer.unload()
        self._audio_player.cleanup()
        with contextlib.suppress(Exception):
            self._database.close()
        self._keep_or_clear_session()
        self._remote_bridge.shutdown()
        release_lock()
