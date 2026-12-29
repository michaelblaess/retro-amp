"""Favorites-Tree Widget — Baum mit Favoriten-Tracks."""

from __future__ import annotations

from pathlib import Path

from rich.text import Text
from textual.binding import Binding
from textual.message import Message
from textual.widgets import Tree

from ..i18n import t
from .path_context_tree import PathContextTree
from .playing_marker import PlayingMarkerMixin


class FavoritesTree(PlayingMarkerMixin, PathContextTree[Path | None]):
    """Baum-Ansicht fuer Favoriten, gruppiert nach Ordner."""

    DEFAULT_CSS = """
    FavoritesTree {
        width: 100%;
        height: 100%;
    }
    """

    BINDINGS = [
        Binding("delete", "remove_favorite", "DEL", key_display="DEL"),
    ]

    ICON_FOLDER = "\U0001f4c1 "

    class TrackSelected(Message):
        """Track im Favoriten-Baum ausgewaehlt."""

        def __init__(self, path: Path) -> None:
            super().__init__()
            self.path = path

    class TrackRemoveRequested(Message):
        """Track soll aus Favoriten entfernt werden."""

        def __init__(self, path: Path) -> None:
            super().__init__()
            self.path = path

    class ContextMenuRequested(PathContextTree.ContextMenuRequested):
        """Rechtsklick im Favoriten-Baum — eigener Handler-Name pro Baum."""

    def __init__(self, **kwargs: object) -> None:
        super().__init__(t("favorites.title"), **kwargs)
        self._music_root: Path | None = None

    def load_favorites(
        self,
        paths: list[Path],
        music_root: Path | None = None,
    ) -> None:
        """Laedt Favoriten-Eintraege in den Baum."""
        self._music_root = music_root
        self.clear()

        count = len(paths)
        self.root.set_label(t("favorites.title_count", count=count) if count else t("favorites.title"))

        if not paths:
            self.root.add_leaf(t("favorites.empty"), data=None)
            self.root.expand()
            return

        # Nach Ordner gruppieren
        groups: dict[str, list[Path]] = {}
        for path in paths:
            parent = path.parent
            if music_root:
                try:
                    rel_parent = str(parent.relative_to(music_root))
                except ValueError:
                    rel_parent = str(parent)
            else:
                rel_parent = str(parent)
            if rel_parent not in groups:
                groups[rel_parent] = []
            groups[rel_parent].append(path)

        # Baum aufbauen
        for folder_name in sorted(groups.keys()):
            tracks = groups[folder_name]
            folder_node = self.root.add(
                Text(f"{self.ICON_FOLDER}{folder_name}"),
                data=None,
            )
            for track in sorted(tracks, key=lambda p: p.name.lower()):
                folder_node.add_leaf(self.track_label(track), data=track)
            folder_node.expand()

        self.root.expand()

    def track_paths(self, folder: Path | None = None) -> list[Path]:
        """Favoriten in der angezeigten Reihenfolge, von oben nach unten.

        Mit ``folder`` nur die Favoriten dieser Gruppe, also dieses Ordners.
        """
        return [path for _, path in self.track_leaves() if folder is None or path.parent == folder]

    @property
    def menu_node_is_root(self) -> bool:
        """True wenn der letzte Rechtsklick die Wurzel traf."""
        return self._menu_node is self.root

    def menu_node_tracks(self) -> list[Path]:
        """Favoriten unter dem zuletzt per Rechtsklick getroffenen Knoten.

        Wurzel: alle. Gruppe: die Titel dieses Ordners. Sonst leer.
        """
        node = self._menu_node
        if node is None:
            return []
        if node is self.root:
            return self.track_paths()
        return [leaf.data for leaf in node.children if isinstance(leaf.data, Path)]

    def highlight_path(self, target: Path) -> bool:
        """Setzt den Cursor auf einen Favoriten und scrollt dorthin.

        ``move_cursor`` statt ``select_node``, damit kein ``TrackSelected``
        entsteht - sonst wuerde das Markieren den Titel neu starten.

        Returns:
            True wenn der Pfad unter den Favoriten steht.
        """
        for leaf, path in self.track_leaves():
            if path == target:
                # Eingeklappte Gruppe oeffnen, sonst gaebe es keine Zeile zum Markieren
                if leaf.parent is not None:
                    leaf.parent.expand()
                self.move_cursor(leaf)
                self.scroll_to_node(leaf)
                return True
        return False

    def on_tree_node_selected(self, event: Tree.NodeSelected[Path | None]) -> None:
        """Track-Node ausgewaehlt — abspielen."""
        if event.node.data and isinstance(event.node.data, Path):
            self.post_message(self.TrackSelected(event.node.data))

    def action_remove_favorite(self) -> None:
        """Ausgewaehlten Track aus Favoriten entfernen."""
        node = self.cursor_node
        if node and node.data and isinstance(node.data, Path):
            self.post_message(self.TrackRemoveRequested(node.data))
