"""Anzeigename eines Layouts, gemeinsam fuer Menue und Einstellungen."""

from __future__ import annotations

from . import layouts
from .i18n import t


def layout_label(layout: str) -> str:
    """Eigener Name oder die Uebersetzung einer Vorlage."""
    name = layouts.own_name(layout)
    return t(f"layout.{layout}") if name is None else name
