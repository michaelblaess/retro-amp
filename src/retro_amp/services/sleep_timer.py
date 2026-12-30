"""Einschlaf-Timer: haelt die Wiedergabe nach Minuten oder nach dem laufenden Titel an."""

from __future__ import annotations

import math
import time
from collections.abc import Callable

SLEEP_MINUTES = (15, 30, 45, 60, 90)


class SleepTimer:
    """Merkt sich nur, wann Schluss ist. Angehalten wird in der App."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._ends_at: float | None = None
        self._after_track = False

    @property
    def is_active(self) -> bool:
        return self._after_track or self._ends_at is not None

    @property
    def after_track(self) -> bool:
        """True, wenn nach dem laufenden Titel Schluss ist."""
        return self._after_track

    @property
    def minutes_left(self) -> int:
        """Angefangene Minuten bis zum Ende, 0 ohne laufende Zeit."""
        if self._ends_at is None:
            return 0
        return max(0, math.ceil((self._ends_at - self._clock()) / 60))

    def start(self, minutes: int) -> None:
        self._after_track = False
        self._ends_at = self._clock() + minutes * 60

    def stop_after_track(self) -> None:
        self._after_track = True
        self._ends_at = None

    def cancel(self) -> None:
        self._after_track = False
        self._ends_at = None

    def is_due(self) -> bool:
        return self._ends_at is not None and self._clock() >= self._ends_at
