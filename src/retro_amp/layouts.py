"""Fertige Layouts des Hauptfensters und was der Benutzer daran geaendert hat.

Vorlagen und gespeicherte Layouts behalten ihre Anordnung und merken sich nur
verstellte Groessen. Wer einen Bereich verschiebt oder ausblendet, arbeitet danach
in einem ungespeicherten Layout (``DRAFT``). Es ueberlebt Wechsel und Neustart und
bekommt erst beim Speichern einen Namen.

In den Einstellungen:
    - ``layout``: aktives Layout, Name einer Vorlage, ``DRAFT`` oder ``own:<Name>``
    - ``layouts``: Teilungsbaeume der verstellten Vorlagen und des ungespeicherten
    - ``own_layouts``: Teilungsbaeume der gespeicherten Layouts nach Name
    - ``layout_draft_of``: Layout, aus dem das ungespeicherte entstand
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

DRAFT = "draft"
_OWN = "own:"

MAX_NAME = 40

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


def clean_name(text: str) -> str:
    """Name ohne Steuerzeichen und ueberzaehlige Leerzeichen."""
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())[:MAX_NAME].strip()


def own_id(name: str) -> str:
    """Kennung des gespeicherten Layouts mit diesem Namen."""
    return f"{_OWN}{name}"


def own_name(layout: str) -> str | None:
    """Name eines gespeicherten Layouts, None bei Vorlagen und dem ungespeicherten."""
    return layout.removeprefix(_OWN) if layout.startswith(_OWN) else None


def own_names(settings: dict[str, Any]) -> list[str]:
    """Namen der gespeicherten Layouts, alphabetisch."""
    return sorted(_own(settings), key=str.casefold)


def names(settings: dict[str, Any]) -> list[str]:
    """Alle waehlbaren Layouts: Vorlagen, gespeicherte, das ungespeicherte."""
    draft = [DRAFT] if _saved(settings, DRAFT) else []
    return [*LAYOUTS, *map(own_id, own_names(settings)), *draft]


def active_name(settings: dict[str, Any]) -> str:
    """Das aktive Layout."""
    name = settings.get("layout")
    return name if isinstance(name, str) and name in names(settings) else STANDARD


def draft_of(settings: dict[str, Any]) -> str:
    """Layout, aus dem das ungespeicherte entstand."""
    name = settings.get("layout_draft_of")
    return name if isinstance(name, str) and name != DRAFT and name in names(settings) else STANDARD


def is_changed(settings: dict[str, Any], name: str) -> bool:
    """Ob in dieser Vorlage Groessen verstellt sind."""
    return name in LAYOUTS and _saved(settings, name) is not None


def load(settings: dict[str, Any]) -> DockNode:
    """Das aktive Layout, samt Aenderungen."""
    name = active_name(settings)
    return _saved(settings, name) or preset(name, settings)


def with_change(settings: dict[str, Any], tree: DockNode) -> dict[str, Any]:
    """Einstellungen, in denen das Hauptfenster so aussieht.

    Neue Groessen merkt sich das aktive Layout, eine neue Anordnung wird zum
    ungespeicherten Layout.
    """
    name = active_name(settings)
    if name != DRAFT and not _same_arrangement(tree, load(settings)):
        settings = {**settings, "layout": DRAFT, "layout_draft_of": name}
        name = DRAFT
    return _with_tree(settings, name, tree)


def with_saved(settings: dict[str, Any], name: str) -> dict[str, Any]:
    """Speichert die aktuelle Anordnung unter diesem Namen und macht sie aktiv.

    Ein vorhandenes Layout gleichen Namens wird ersetzt, auch bei anderer
    Gross- und Kleinschreibung.
    """
    tree = load(settings)
    if active_name(settings) == DRAFT:
        settings = _without_draft(settings)
    others = {key: value for key, value in _own(settings).items() if key.casefold() != name.casefold()}
    return {**settings, "layout": own_id(name), "own_layouts": {**others, name: layout_to_dict(tree)}}


def with_renamed(settings: dict[str, Any], name: str) -> dict[str, Any]:
    """Gibt dem aktiven gespeicherten Layout einen anderen Namen."""
    active = active_name(settings)
    renamed = {(name if own_id(key) == active else key): value for key, value in _own(settings).items()}
    result = {**settings, "layout": own_id(name), "own_layouts": renamed}
    if settings.get("layout_draft_of") == active:
        result["layout_draft_of"] = own_id(name)
    return result


def with_deleted(settings: dict[str, Any]) -> dict[str, Any]:
    """Loescht das aktive gespeicherte Layout und wechselt zum Standardlayout."""
    active = active_name(settings)
    return {
        **settings,
        "layout": STANDARD,
        "own_layouts": {key: value for key, value in _own(settings).items() if own_id(key) != active},
    }


def with_reset(settings: dict[str, Any]) -> dict[str, Any]:
    """Verwirft das ungespeicherte Layout oder die Groessen der aktiven Vorlage."""
    name = active_name(settings)
    if name == DRAFT:
        return {**_without_draft(settings), "layout": draft_of(settings)}
    result = {**settings, "layouts": {key: value for key, value in _all_saved(settings).items() if key != name}}
    if name == STANDARD:
        result.pop("pane_sizes", None)
    return result


def _without_draft(settings: dict[str, Any]) -> dict[str, Any]:
    result = {**settings, "layouts": {key: value for key, value in _all_saved(settings).items() if key != DRAFT}}
    result.pop("layout_draft_of", None)
    return result


def _with_tree(settings: dict[str, Any], layout: str, tree: DockNode) -> dict[str, Any]:
    name = own_name(layout)
    if name is not None:
        return {**settings, "own_layouts": {**_own(settings), name: layout_to_dict(tree)}}
    return {**settings, "layouts": {**_all_saved(settings), layout: layout_to_dict(tree)}}


def _all_saved(settings: dict[str, Any]) -> dict[str, Any]:
    saved = settings.get("layouts")
    return saved if isinstance(saved, dict) else {}


def _own(settings: dict[str, Any]) -> dict[str, Any]:
    """Gespeicherte Layouts, unlesbare entfallen."""
    own = settings.get("own_layouts")
    if not isinstance(own, dict):
        # Vor den Namen hiessen eigene Layouts own-1, own-2, ... und standen bei den Vorlagen
        saved = _all_saved(settings).items()
        own = {f"Layout {key[4:]}": tree for key, tree in saved if key.startswith("own-")}
    return {
        name: tree
        for name, tree in own.items()
        if name and clean_name(name) == name and layout_from_dict(tree, PANES) is not None
    }


def _saved(settings: dict[str, Any], layout: str) -> DockNode | None:
    name = own_name(layout)
    if name is not None:
        return layout_from_dict(_own(settings).get(name), PANES)
    tree = layout_from_dict(_all_saved(settings).get(layout), PANES)
    if tree is not None and layout in LAYOUTS and not _same_arrangement(tree, preset(layout)):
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
