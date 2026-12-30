"""Bewegte Bilder fuer den Visualizer, ohne Oberflaeche.

Ein Effekt bekommt je Bild die 32 Bandpegel und liefert ein Raster aus
Farbstufen. 0 heisst leer, 1 bis ``SHADES`` sind Plaetze in der Farbleiter, die
der Visualizer aus dem Theme baut. Ein Zeichen fasst entweder zwei Bildpunkte
uebereinander (``DOTS`` ist falsch) oder acht Braille-Punkte.
"""

from __future__ import annotations

import math
import random
from abc import ABC, abstractmethod
from collections import deque
from collections.abc import Sequence

SHADES = 32

Grid = list[list[int]]

# So lange blendet ein Bild nach dem Anhalten aus
_FADE_SECONDS = 1.5


def spread(levels: Sequence[float], width: int) -> list[float]:
    """Verteilt die Bandpegel auf ``width`` Spalten, dazwischen wird gemischt."""
    if width <= 1 or len(levels) < 2:
        return [levels[0] if levels else 0.0] * max(width, 0)
    result = []
    for x in range(width):
        place = x / (width - 1) * (len(levels) - 1)
        low = min(int(place), len(levels) - 2)
        result.append(levels[low] + (levels[low + 1] - levels[low]) * (place - low))
    return result


def shade(value: float) -> int:
    """Farbstufe zu einem Wert von 0.0 bis 1.0."""
    return max(0, min(SHADES, round(value * SHADES)))


class Effect(ABC):
    """Ein bewegtes Bild, das sich seinen Zustand selbst merkt."""

    DOTS = False
    """Braille-Punkte statt halber Zeichen."""

    def __init__(self, columns: int, rows: int) -> None:
        self.columns = columns
        self.rows = rows
        self.width = columns * (2 if self.DOTS else 1)
        self.height = rows * (4 if self.DOTS else 2)
        self.fade = 0.0
        self.grid: Grid = self._blank()

    def _blank(self) -> Grid:
        return [[0] * self.width for _ in range(self.height)]

    @property
    def is_quiet(self) -> bool:
        """Wahr, wenn nach dem Anhalten nichts mehr zu sehen ist."""
        return self.fade <= 0.0

    def advance(self, levels: Sequence[float], seconds: float, active: bool, wave: Sequence[float] = ()) -> None:
        """Rechnet das naechste Bild.

        Args:
            levels: Bandpegel von 0.0 bis 1.0
            seconds: Zeit seit dem vorigen Bild
            active: False, sobald die Wiedergabe steht
            wave: Ausschnitt der Wellenform von -1.0 bis 1.0, leer ohne Daten
        """
        change = seconds / _FADE_SECONDS
        self.fade = min(1.0, self.fade + change * 4) if active else max(0.0, self.fade - change)
        self._draw(levels, seconds, wave)

    @abstractmethod
    def _draw(self, levels: Sequence[float], seconds: float, wave: Sequence[float]) -> None:
        """Fuellt ``self.grid``."""


class Waterfall(Effect):
    """Das Spektrum im Zeitverlauf: oben das Neueste, darunter die letzten Sekunden."""

    def __init__(self, columns: int, rows: int) -> None:
        super().__init__(columns, rows)
        self._lines: deque[list[int]] = deque(self.grid, maxlen=self.height)
        # In wenigen Zeilen waere alles nach einer halben Sekunde vorbei
        self._hold = 3 if self.height < 12 else 1
        self._count = 0

    @property
    def is_quiet(self) -> bool:
        return self.fade <= 0.0 and not any(map(any, self._lines))

    def _draw(self, levels: Sequence[float], seconds: float, wave: Sequence[float]) -> None:
        line = [shade(value) for value in spread(levels, self.width)]
        if self._count % self._hold == 0:
            self._lines.appendleft(line)
        else:
            self._lines[0] = [max(pair) for pair in zip(self._lines[0], line, strict=True)]
        self._count += 1
        self.grid = list(self._lines)


class Oscilloscope(Effect):
    """Die Wellenform als durchgehende Linie."""

    DOTS = True

    def __init__(self, columns: int, rows: int) -> None:
        super().__init__(columns, rows)
        self._wave: list[float] = [0.0] * self.width
        self._peak = 0.2

    def _draw(self, levels: Sequence[float], seconds: float, wave: Sequence[float]) -> None:
        if len(wave) == self.width:
            self._wave = list(wave)
        elif self.fade >= 1.0:
            self._wave = [0.0] * self.width
        # Leise Stuecke fuellen den Schirm auch, eine laute Stelle zieht ihn sofort auf
        self._peak = max(0.1, self._peak * (1.0 - min(1.0, seconds * 0.5)), max(map(abs, self._wave)))
        self.grid = self._blank()
        middle = (self.height - 1) / 2
        previous: int | None = None
        for x, value in enumerate(self._wave):
            y = round(middle - value / self._peak * middle * 0.95 * self.fade)
            first, last = (y, y) if previous is None else sorted((previous, y))
            for between in range(first, last + 1):
                self.grid[between][x] = SHADES
            previous = y


class Fire(Effect):
    """Flammen, die aus den Frequenzbaendern steigen."""

    def __init__(self, columns: int, rows: int) -> None:
        super().__init__(columns, rows)
        self._random = random.Random()
        # Ein hohes Bild steigt in groesseren Schritten, sonst kaeme die Flamme
        # erst Sekunden nach dem Ton oben an
        self._step = max(1, self.height // 14)
        self._heat = [[0.0] * self.width for _ in range(self.height)]

    @property
    def is_quiet(self) -> bool:
        return not any(map(any, self.grid))

    def _draw(self, levels: Sequence[float], seconds: float, wave: Sequence[float]) -> None:
        chance = self._random.random
        width, step = self.width, self._step
        cooling = 1.5 * step / self.height
        burning = []
        for y in range(self.height - step):
            below = self._heat[y + step]
            burning.append(
                [
                    max(0.0, below[min(width - 1, max(0, x + int(chance() * 3) - 1))] - chance() * cooling)
                    for x in range(width)
                ]
            )
        # Der Bass heizt der ganzen Breite ein
        bass = sum(levels[:6]) / 6 if len(levels) >= 6 else 0.0
        fuel = [min(1.0, 1.2 * value + 0.5 * bass * value) for value in spread(levels, width)]
        burning += [[value * (0.75 + 0.25 * chance()) for value in fuel] for _ in range(step)]
        self._heat = burning
        self.grid = [[shade(value) for value in line] for line in burning]


class Starfield(Effect):
    """Flug durch die Sterne, der Bass gibt das Tempo vor."""

    DOTS = True

    def __init__(self, columns: int, rows: int) -> None:
        super().__init__(columns, rows)
        self._random = random.Random()
        count = max(14, min(260, columns * rows // 18))
        self._stars = [self._star(self._random.uniform(0.05, 1.0)) for _ in range(count)]

    def _star(self, distance: float) -> tuple[float, float, float]:
        return self._random.uniform(-1, 1), self._random.uniform(-1, 1), distance

    def _draw(self, levels: Sequence[float], seconds: float, wave: Sequence[float]) -> None:
        bass = sum(levels[:6]) / 6 if len(levels) >= 6 else 0.0
        travel = min(0.3, seconds * (0.08 + 1.1 * bass * bass))
        self.grid = self._blank()
        stars = []
        for x, y, distance in self._stars:
            distance -= travel
            column = round(self.width / 2 * (1 + x / max(distance, 0.01) * 0.5))
            row = round(self.height / 2 * (1 + y / max(distance, 0.01) * 0.5))
            if distance <= 0.02 or not (0 <= column < self.width and 0 <= row < self.height):
                stars.append(self._star(1.0))
                continue
            stars.append((x, y, distance))
            size = 2 if distance < 0.35 and self.height >= 24 else 1
            for line in self.grid[row : row + size]:
                line[column : column + size] = [shade((1.05 - distance) * self.fade)] * len(
                    line[column : column + size]
                )
        self._stars = stars


class Mirror(Effect):
    """Balken, die von der Mitte nach oben und unten wachsen, der Bass sitzt innen."""

    def _draw(self, levels: Sequence[float], seconds: float, wave: Sequence[float]) -> None:
        bars = len(levels) // 2
        size = max(1, self.width // (2 * bars))
        half = self.height // 2
        self.grid = self._blank()
        for x in range(self.width):
            outward = abs(2 * x + 1 - self.width) // 2
            bar = outward // size
            if bar >= bars or (size > 2 and outward % size == size - 1):
                continue
            length = round((levels[2 * bar] + levels[2 * bar + 1]) / 2 * half)
            for y in range(half - length, half + length):
                self.grid[y][x] = 2 * bar + 1


class Plasma(Effect):
    """Wabernde Farbflaechen, die Musik steuert Tempo und Helligkeit."""

    def __init__(self, columns: int, rows: int) -> None:
        super().__init__(columns, rows)
        self._phase = random.uniform(0, 100)

    def _draw(self, levels: Sequence[float], seconds: float, wave: Sequence[float]) -> None:
        energy = sum(levels) / len(levels) if levels else 0.0
        self._phase += seconds * (0.5 + 4.0 * energy)
        phase = self._phase
        across = [math.sin(x / self.width * 9 + phase) for x in range(self.width)]
        down = [math.sin(y / self.height * 6 - phase * 0.7) for y in range(self.height)]
        slope = self.width / self.height
        diagonal = [math.sin(d / self.width * 7 + phase * 0.5) for d in range(2 * self.width + 1)]
        bright = self.fade * (0.6 + 0.8 * energy) * SHADES / 5
        self.grid = []
        for y in range(self.height):
            offset = int(y * slope)
            base = down[y] + 2
            self.grid.append(
                [
                    min(SHADES, max(0, int((wave_x + base + slant) * bright)))
                    for wave_x, slant in zip(across, diagonal[offset : offset + self.width], strict=True)
                ]
            )
