"""Fertige Layouts des Hauptfensters und was der Benutzer daran geaendert hat.

Jedes Layout merkt sich seine eigenen Aenderungen: wer in ``compact`` eine Linie
verschiebt und dann zu ``standard`` wechselt, findet beide wieder, wie er sie
verlassen hat. Zurueckgesetzt wird immer nur das aktive.

In den Einstellungen:
    - ``layout``: Name des aktiven Layouts
    - ``layouts``: geaenderte Teilungsbaeume nach Name
    - ``pane_sizes``: Groessen aus Versionen bis 0.38, gelten als Vorgabe weiter
"""

from __future__ import annotations

from typing import Any

from textual_widgets import DockNode, DockSplit, layout_from_dict, layout_to_dict

FILES = "pane-files"
LIST = "pane-list"
DETAILS = "pane-details"
VISUALIZER = "pane-visualizer"
CONTROLS = "pane-controls"
TRANSPORT = "pane-transport"

PANES = (FILES, LIST, DETAILS, VISUALIZER, CONTROLS, TRANSPORT)

STANDARD = "standard"
LAYOUTS = (STANDARD, "files_right", "big_visualizer", "compact")

VISUALIZER_WIDTH = 37
CONTROLS_WIDTH = 56
BAR_HEIGHT = 3

# In schmalen Fenstern gibt der Visualizer zuerst nach. Das Bedienfeld braucht
# seine volle Breite, sonst fehlen Tasten.
VISUALIZER_MIN = 16
TRANSPORT_MIN = 20


def preset(name: str, settings: dict[str, Any] | None = None) -> DockNode:
    """Vorgabe eines Layouts, unbekannte Namen ergeben das Standard-Layout."""
    player = DockSplit.row(CONTROLS, TRANSPORT, first_size=CONTROLS_WIDTH)
    bar = DockSplit.row(VISUALIZER, player, first_size=VISUALIZER_WIDTH)
    if name == "files_right":
        top = DockSplit.row(DockSplit.column(LIST, DETAILS), FILES, 0.7)
        return DockSplit.column(top, bar, second_size=BAR_HEIGHT)
    if name == "big_visualizer":
        right = DockSplit.column(VISUALIZER, DockSplit.row(LIST, DETAILS), 0.55)
        return DockSplit.column(DockSplit.row(FILES, right, 0.3), player, second_size=BAR_HEIGHT)
    if name == "compact":
        return DockSplit.column(DockSplit.row(FILES, LIST, 0.4), player, second_size=BAR_HEIGHT)
    sizes = _old_sizes(settings or {})
    top = DockSplit.row(
        FILES,
        DockSplit.column(LIST, DETAILS, first_size=sizes.get("file-table")),
        0.3,
        first_size=sizes.get("left-panel"),
    )
    return DockSplit.column(top, bar, second_size=BAR_HEIGHT)


def active_name(settings: dict[str, Any]) -> str:
    """Name des aktiven Layouts."""
    name = settings.get("layout")
    return name if isinstance(name, str) and name in LAYOUTS else STANDARD


def is_changed(settings: dict[str, Any], name: str) -> bool:
    """Ob der Benutzer dieses Layout angepasst hat."""
    return _saved(settings, name) is not None


def load(settings: dict[str, Any]) -> DockNode:
    """Das aktive Layout, samt Aenderungen."""
    name = active_name(settings)
    return _saved(settings, name) or preset(name, settings)


def with_change(settings: dict[str, Any], tree: DockNode) -> dict[str, Any]:
    """Einstellungen, in denen das aktive Layout so aussieht."""
    return {**settings, "layouts": {**_all_saved(settings), active_name(settings): layout_to_dict(tree)}}


def with_reset(settings: dict[str, Any]) -> dict[str, Any]:
    """Einstellungen, in denen das aktive Layout wieder seiner Vorgabe entspricht."""
    name = active_name(settings)
    result = {**settings, "layouts": {key: value for key, value in _all_saved(settings).items() if key != name}}
    if name == STANDARD:
        result.pop("pane_sizes", None)
    return result


def _all_saved(settings: dict[str, Any]) -> dict[str, Any]:
    saved = settings.get("layouts")
    return saved if isinstance(saved, dict) else {}


def _saved(settings: dict[str, Any], name: str) -> DockNode | None:
    return layout_from_dict(_all_saved(settings).get(name), PANES)


def _old_sizes(settings: dict[str, Any]) -> dict[str, int]:
    sizes = settings.get("pane_sizes")
    if not isinstance(sizes, dict):
        return {}
    return {key: value for key, value in sizes.items() if type(value) is int and 0 < value < 1000}
