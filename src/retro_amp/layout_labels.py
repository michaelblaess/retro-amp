"""Anzeigename eines Layouts, gemeinsam fuer Menue und Einstellungen."""

from __future__ import annotations

from . import layouts
from .i18n import t


def layout_label(name: str) -> str:
    """Name einer Vorlage oder ``Eigenes 1`` fuer ein eigenes Layout."""
    number = layouts.own_number(name)
    return t(f"layout.{name}") if number is None else t("layout.own", number=number)
