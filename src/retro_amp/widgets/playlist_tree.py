"""Playlist-Tree Widget — Baum mit allen Playlists und deren Tracks."""

from __future__ import annotations

from pathlib import Path

from rich.text import Text
from textual.binding import Binding
from textual.message import Message
from textual.widgets import Tree
from textual.widgets.tree import TreeNode

from ..i18n import t
from ..services.playlist_service import display_playlist_name
from .path_context_tree import PathContextTree
from .playing_marker import PlayingMarkerMixin


class PlaylistTree(PlayingMarkerMixin, PathContextTree[Path | str | None]):
    """Baum-Ansicht fuer Playlists, gruppiert nach Playlist-Name."""

    DEFAULT_CSS = """
    PlaylistTree {
        width: 100%;
        height: 100%;
    }
    """

    BINDINGS = [
        Binding("delete", "remove_track", "DEL", key_display="DEL"),
    ]

    ICON_PLAYLIST = "\U0001f3b5 "

    class TrackSelected(Message):
        """Track in einer Playlist ausgewaehlt."""

        def __init__(self, path: Path, playlist_name: str) -> None:
            super().__init__()
            self.path = path
            self.playlist_name = playlist_name

    class TrackRemoveRequested(Message):
        """Track soll aus Playlist entfernt werden."""

        def __init__(self, path: Path, playlist_name: str) -> None:
            super().__init__()
            self.path = path
            self.playlist_name = playlist_name

    class ContextMenuRequested(PathContextTree.ContextMenuRequested):
        """Rechtsklick im Playlist-Baum — eigener Handler-Name pro Baum."""

    def __init__(self, **kwargs: object) -> None:
        super().__init__(t("playlists.title"), **kwargs)

    @property
    def menu_playlist_name(self) -> str:
        """Playlist des zuletzt per Rechtsklick getroffenen Knotens.

        Bei einem Playlist-Knoten dessen eigener Name, bei einem Track der
        Name des Elternknotens. Leer, wenn beides nicht zutrifft (Wurzel).
        """
        return self.playlist_name_of(self._menu_node)

    @staticmethod
    def playlist_name_of(node: TreeNode[Path | str | None] | None) -> str:
        """Playlist, zu der ein Knoten gehoert, leer an der Wurzel."""
        if node is None:
            return ""
        if isinstance(node.data, str):
            return node.data
        parent = node.parent
        if parent is not None and isinstance(parent.data, str):
            return parent.data
        return ""

    def load_playlists(
        self,
        playlists: dict[str, list[Path]],
    ) -> None:
        """Laedt alle Playlists in den Baum."""
        self.clear()

        count = len(playlists)
        self.root.set_label(t("playlists.title_count", count=count) if count else t("playlists.title"))

        if not playlists:
            self.root.add_leaf(t("playlists.empty"), data=None)
            self.root.expand()
            return

        for name in sorted(playlists.keys()):
            tracks = playlists[name]
            track_count = len(tracks)
            label = Text(f"{self.ICON_PLAYLIST}{display_playlist_name(name)} ({track_count})")
            playlist_node = self.root.add(label, data=name)
            for track in tracks:
                playlist_node.add_leaf(self.track_label(track), data=track)
            playlist_node.expand()

        self.root.expand()

    def track_paths(self, playlist_name: str) -> list[Path]:
        """Titel einer Playlist in der angezeigten Reihenfolge."""
        return [
            path for leaf, path in self.track_leaves() if leaf.parent is not None and leaf.parent.data == playlist_name
        ]

    def highlight_path(self, target: Path, playlist_name: str) -> bool:
        """Setzt den Cursor auf einen Titel der genannten Playlist und scrollt dorthin.

        ``move_cursor`` statt ``select_node``, damit kein ``TrackSelected``
        entsteht - sonst wuerde das Markieren den Titel neu starten. Der Name
        gehoert dazu, weil derselbe Titel in mehreren Playlists stehen kann.

        Returns:
            True wenn der Titel in dieser Playlist steht.
        """
        for leaf, path in self.track_leaves():
            parent = leaf.parent
            if path == target and parent is not None and parent.data == playlist_name:
                # Eingeklappte Playlist oeffnen, sonst gaebe es keine Zeile zum Markieren
                parent.expand()
                self.move_cursor(leaf)
                self.scroll_to_node(leaf)
                return True
        return False

    def on_tree_node_selected(self, event: Tree.NodeSelected[Path | str | None]) -> None:
        """Track-Node ausgewaehlt — abspielen."""
        node = event.node
        if node.data and isinstance(node.data, Path):
            parent = node.parent
            playlist_name = parent.data if parent and isinstance(parent.data, str) else ""
            self.post_message(self.TrackSelected(node.data, playlist_name))

    def action_remove_track(self) -> None:
        """Ausgewaehlten Track aus Playlist entfernen."""
        node = self.cursor_node
        if node and node.data and isinstance(node.data, Path):
            parent = node.parent
            playlist_name = parent.data if parent and isinstance(parent.data, str) else ""
            if playlist_name:
                self.post_message(self.TrackRemoveRequested(node.data, playlist_name))
