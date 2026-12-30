"""Rechtsklick auf die Player-Leiste, gemeinsam fuer alle ihre Teile."""

from __future__ import annotations

from textual.message import Message


class PlayerMenuRequested(Message):
    """Bittet die App, das Menue des Players an dieser Stelle zu oeffnen."""

    def __init__(self, at: tuple[int, int]) -> None:
        super().__init__()
        self.at = at
