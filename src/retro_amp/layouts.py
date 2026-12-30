"""Fertige Layouts des Hauptfensters und was der Benutzer daran geaendert hat.

Die Vorlagen behalten immer ihre Anordnung, sie merken sich nur verstellte Groessen.
Wer in einer Vorlage einen Bereich verschiebt oder ausblendet, bekommt daraus ein
eigenes Layout (``own-1``, ``own-2``, ...). Weitere Umbauten aendern dann dieses.

In den Einstellungen:
    - ``layout``: Name des aktiven Layouts
    - ``layouts``: Teilungsbaeume nach Name, geaenderte Vorlagen und eigene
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

_OWN = "own-"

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


def own_number(name: str) -> int | None:
    """Nummer eines eigenen Layouts, None bei einer Vorlage."""
    number = name.removeprefix(_OWN)
    return int(number) if name.startswith(_OWN) and number.isdecimal() else None


def names(settings: dict[str, Any]) -> list[str]:
    """Alle waehlbaren Layouts, erst die Vorlagen, dann die eigenen."""
    own = [name for name in _all_saved(settings) if own_number(name) is not None and _saved(settings, name)]
    return [*LAYOUTS, *sorted(own, key=lambda name: own_number(name) or 0)]


def active_name(settings: dict[str, Any]) -> str:
    """Name des aktiven Layouts."""
    name = settings.get("layout")
    return name if isinstance(name, str) and name in names(settings) else STANDARD


def is_changed(settings: dict[str, Any], name: str) -> bool:
    """Ob in dieser Vorlage Groessen verstellt sind."""
    return name in LAYOUTS and _saved(settings, name) is not None


def load(settings: dict[str, Any]) -> DockNode:
    """Das aktive Layout, samt Aenderungen."""
    name = active_name(settings)
    return _saved(settings, name) or preset(name, settings)


def with_change(settings: dict[str, Any], tree: DockNode) -> dict[str, Any]:
    """Einstellungen, in denen das aktive Layout so aussieht.

    Eine umgebaute Vorlage wird zu einem neuen eigenen Layout, das danach aktiv ist.
    """
    name = active_name(settings)
    saved = _all_saved(settings)
    if name in LAYOUTS and not _same_arrangement(tree, preset(name)):
        number = 1
        while f"{_OWN}{number}" in saved:
            number += 1
        name = f"{_OWN}{number}"
    return {**settings, "layout": name, "layouts": {**saved, name: layout_to_dict(tree)}}


def with_reset(settings: dict[str, Any]) -> dict[str, Any]:
    """Setzt die aktive Vorlage zurueck oder loescht das aktive eigene Layout."""
    name = active_name(settings)
    result = {**settings, "layouts": {key: value for key, value in _all_saved(settings).items() if key != name}}
    if own_number(name) is not None:
        result["layout"] = STANDARD
    elif name == STANDARD:
        result.pop("pane_sizes", None)
    return result


def _all_saved(settings: dict[str, Any]) -> dict[str, Any]:
    saved = settings.get("layouts")
    return saved if isinstance(saved, dict) else {}


def _saved(settings: dict[str, Any], name: str) -> DockNode | None:
    tree = layout_from_dict(_all_saved(settings).get(name), PANES)
    if tree is not None and name in LAYOUTS and not _same_arrangement(tree, preset(name)):
        return None
    return tree


def _same_arrangement(one: DockNode, other: DockNode) -> bool:
    """Ob sich zwei Layouts hoechstens in den Groessen unterscheiden."""
    if isinstance(one, str) or isinstance(other, str):
        return one == other
    return (
        one.horizontal == other.horizontal
        and _same_arrangement(one.first, other.first)
        and _same_arrangement(one.second, other.second)
    )


def _old_sizes(settings: dict[str, Any]) -> dict[str, int]:
    sizes = settings.get("pane_sizes")
    if not isinstance(sizes, dict):
        return {}
    return {key: value for key, value in sizes.items() if type(value) is int and 0 < value < 1000}
