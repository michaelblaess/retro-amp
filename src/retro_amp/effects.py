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
from collections.abc import Sequence

SHADES = 32

Grid = list[list[int]]

# Spalte, Zeile, Zug zur Seite, Steigen je Sekunde, Restzeit
_Spark = tuple[float, float, float, float, float]

# Spalte, Zeile, Groesse, Alter von 0.0 bis 1.0, Truemmer aus Winkel und Reichweite
_Blast = tuple[float, float, float, float, list[tuple[float, float]]]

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


class Groove:
    """Pegelt sich auf den laufenden Titel ein und erkennt Schlaege.

    Musik nutzt nur einen kleinen Teil der Dezibelskala: Bei einer Ballade liegt
    der Mittelwert aller Baender zwischen 0.05 und 0.24. Ein Effekt, der diesen
    Wert unmittelbar nimmt, bewegt sich deshalb fast gleichmaessig. Hier merkt
    sich jedes Band, wie leise und wie laut es zuletzt war, und wird auf diesen
    Bereich gestreckt.
    """

    # So lange (Sekunden) wirken laute und leise Stellen nach
    _LOUD_MEMORY = 8.0
    _QUIET_MEMORY = 4.0
    # Kleinster Bereich, auf den gestreckt wird - sonst wuerde Rauschen gross
    _MIN_RANGE = 0.15
    _RELEASE = 0.18
    _BEAT_RELEASE = 0.22
    _BEAT_GAP = 0.16

    def __init__(self) -> None:
        self.levels: list[float] = [0.0] * SHADES
        self.bass = 0.0
        self.energy = 0.0
        self.beat = 0.0
        """Springt bei einem Schlag hoch und klingt in rund 0,2 Sekunden ab."""
        self.hit = False
        """Wahr genau in dem Bild, in dem der Schlag kommt."""
        self._high: list[float] = []
        self._low: list[float] = []
        self._previous: list[float] = []
        self._top = 0.0
        self._rise_mean = 0.0
        self._rise_peak = 0.1
        self._since_hit = 1.0

    def update(self, bands: Sequence[float], seconds: float) -> None:
        """Nimmt die rohen Bandwerte eines Bildes entgegen."""
        count = len(bands)
        if len(self._high) != count:
            self._high, self._low = list(bands), [0.0] * count
            self._previous = list(bands)
            self._top = count - 1.0
        forget = min(1.0, seconds / self._LOUD_MEMORY)
        settle = min(1.0, seconds / self._QUIET_MEMORY)
        stretched = []
        for i, value in enumerate(bands):
            high = self._high[i] = max(value, self._high[i] + (value - self._high[i]) * forget)
            low = min(value, self._low[i] + (value - self._low[i]) * settle, high * 0.75)
            self._low[i] = low
            # Die Potenz trennt laut von sehr laut, in Dezibel liegt das dicht beisammen
            stretched.append(((value - low) / max(high - low, self._MIN_RANGE)) ** 1.8 if value > 0 else 0.0)

        # Leere Hoehen liessen sonst die rechte Haelfte jedes Bildes dunkel
        used = max((i for i in range(count) if self._high[i] > 0.05), default=count - 1)
        self._top += (max(used, count // 3) - self._top) * min(1.0, seconds * 2)
        shown = spread(stretched[: round(self._top) + 1], SHADES)
        fall = math.exp(-seconds / self._RELEASE)
        self.levels = [min(1.0, max(new, old * fall)) for new, old in zip(shown, self.levels, strict=True)]
        self.bass = sum(self.levels[:8]) / 8
        self.energy = sum(self.levels) / SHADES
        self._find_beat(bands, seconds)

    def _find_beat(self, bands: Sequence[float], seconds: float) -> None:
        """Ein Schlag ist ein Bild, in dem viele Baender auf einmal lauter werden."""
        rise = sum(max(0.0, new - old) for new, old in zip(bands, self._previous, strict=True))
        self._previous = list(bands)
        self._since_hit += seconds
        self._rise_peak = max(rise, 0.3, self._rise_peak * math.exp(-seconds / self._LOUD_MEMORY))
        self.hit = rise > max(0.25, 1.6 * self._rise_mean) and self._since_hit >= self._BEAT_GAP
        self._rise_mean += (rise - self._rise_mean) * min(1.0, seconds * 1.5)
        self.beat *= math.exp(-seconds / self._BEAT_RELEASE)
        if self.hit:
            self._since_hit = 0.0
            self.beat = max(self.beat, min(1.0, 0.35 + 0.65 * rise / self._rise_peak))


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
        self.groove = Groove()
        self.grid: Grid = self._blank()

    def _blank(self) -> Grid:
        return [[0] * self.width for _ in range(self.height)]

    @property
    def is_quiet(self) -> bool:
        """Wahr, wenn nach dem Anhalten nichts mehr zu sehen ist."""
        return self.fade <= 0.0

    def advance(self, bands: Sequence[float], seconds: float, active: bool, wave: Sequence[float] = ()) -> None:
        """Rechnet das naechste Bild.

        Args:
            bands: rohe Bandwerte von 0.0 bis 1.0, leer ohne Ton
            seconds: Zeit seit dem vorigen Bild
            active: False, sobald die Wiedergabe steht
            wave: Ausschnitt der Wellenform von -1.0 bis 1.0, leer ohne Daten
        """
        change = seconds / _FADE_SECONDS
        self.fade = min(1.0, self.fade + change * 4) if active else max(0.0, self.fade - change)
        self.groove.update(bands or [0.0] * SHADES, seconds)
        self._draw(seconds, wave)

    @abstractmethod
    def _draw(self, seconds: float, wave: Sequence[float]) -> None:
        """Fuellt ``self.grid``."""


class Ridges(Effect):
    """Das Spektrum als Gebirge: vorne der Klang von jetzt, dahinter der von eben."""

    DOTS = True

    # So lange (Sekunden) steht eine Linie vorne, bevor die naechste kommt
    _LINE_SECONDS = 0.16

    def __init__(self, columns: int, rows: int) -> None:
        super().__init__(columns, rows)
        self._gap = max(3, self.height // 18)
        self._peak = min(self.height - 2, max(8, self.height // 3))
        count = (self.height - self._peak) // self._gap + 2
        self._lines = [[0.0] * self.width for _ in range(count)]
        self._age = 0.0
        # Aussen flach, damit die Linien wie ein Berg in der Mitte stehen
        self._shape = [math.sin(math.pi * (x + 0.5) / self.width) ** 0.6 for x in range(self.width)]

    def _draw(self, seconds: float, wave: Sequence[float]) -> None:
        self._age += seconds
        while self._age >= self._LINE_SECONDS:
            self._age -= self._LINE_SECONDS
            self._lines = [self._lines[0], *self._lines[:-1]]
        # Der Bass sitzt in der Mitte, die Hoehen laufen nach beiden Seiten aus
        half = spread(self.groove.levels, self.width - self.width // 2)
        both = [*reversed(half), *half][: self.width]
        boost = 0.7 + 0.3 * self.groove.beat
        self._lines[0] = [value * shape * boost for value, shape in zip(both, self._shape, strict=True)]
        self.grid = self._blank()
        slide = self._age / self._LINE_SECONDS
        skyline = [self.height] * self.width
        for i, line in enumerate(self._lines):
            ground = self.height - 1 - (0 if i == 0 else (i - 1 + slide) * self._gap)
            far = self.fade * (1.0 - 0.55 * i / len(self._lines))
            previous: int | None = None
            for x, value in enumerate(line):
                y = round(ground - value * self._peak)
                first, last = (y, y) if previous is None else sorted((previous, y))
                previous = y
                color = shade((0.25 + 0.75 * value) * far)
                # Was hinter einer vorderen Linie liegt, bleibt verdeckt
                for between in range(max(0, first), min(last + 1, skyline[x], self.height)):
                    self.grid[between][x] = color
                skyline[x] = min(skyline[x], first)


class Oscilloscope(Effect):
    """Die Wellenform als Linie, laute Stellen gluehen."""

    DOTS = True

    def __init__(self, columns: int, rows: int) -> None:
        super().__init__(columns, rows)
        self._wave: list[float] = [0.0] * self.width
        self._peak = 0.2
        # Nachleuchten braucht Platz, in drei Zeilen wuerde es nur schmieren
        self._echo = 5 if self.height >= 24 else 0
        self._echoes: list[list[int]] = []

    def _draw(self, seconds: float, wave: Sequence[float]) -> None:
        if len(wave) == self.width:
            self._wave = list(wave)
        elif self.fade >= 1.0:
            self._wave = [0.0] * self.width
        # Leise Stuecke fuellen den Schirm auch, eine laute Stelle zieht ihn sofort auf
        self._peak = max(0.1, self._peak * (1.0 - min(1.0, seconds * 0.5)), max(map(abs, self._wave)))
        middle = (self.height - 1) / 2
        line = [round(middle - value / self._peak * middle * 0.95 * self.fade) for value in self._wave]
        self.grid = self._blank()
        for age, old in enumerate(self._echoes):
            self._trace(old, faint=0.1 + 0.25 * (age + 1) / len(self._echoes))
        self._trace(line)
        if self._echo:
            self._echoes = [*self._echoes, line][-self._echo :]

    def _trace(self, line: Sequence[int], faint: float = 0.0) -> None:
        """Zeichnet eine durchgehende Linie, ohne ``faint`` nach Ausschlag gefaerbt."""
        middle = (self.height - 1) / 2
        glow = 0.3 * self.groove.beat
        previous = line[0]
        for x, y in enumerate(line):
            for between in range(min(previous, y), max(previous, y) + 1):
                strength = faint or 0.35 + glow + 0.65 * abs(between - middle) / max(middle, 1)
                self.grid[between][x] = shade(strength * self.fade) or 1
            previous = y


class Fire(Effect):
    """Flammen, die aus den Frequenzbaendern steigen, bei jedem Schlag sprueht es."""

    def __init__(self, columns: int, rows: int) -> None:
        super().__init__(columns, rows)
        self._random = random.Random()
        # Ein hohes Bild steigt in groesseren Schritten, sonst kaeme die Flamme
        # erst Sekunden nach dem Ton oben an
        self._step = max(1, self.height // 14)
        self._heat = [[0.0] * self.width for _ in range(self.height)]
        self._fuel = [0.0] * self.width
        self._sparks: list[_Spark] = []

    @property
    def is_quiet(self) -> bool:
        return not any(map(any, self.grid))

    def _draw(self, seconds: float, wave: Sequence[float]) -> None:
        chance = self._random.random
        width, step = self.width, self._step
        cooling = 1.9 * step / self.height
        burning = []
        for y in range(self.height - step):
            below = self._heat[y + step]
            burning.append(
                [
                    max(0.0, below[min(width - 1, max(0, x + int(chance() * 3) - 1))] - chance() * cooling)
                    for x in range(width)
                ]
            )
        beat = self.groove.beat
        fuel = [min(1.0, 0.12 + value * (0.7 + 0.4 * beat)) * self.fade for value in spread(self.groove.levels, width)]
        for row in range(step):
            # Von der alten zur neuen Glut mischen, sonst stiegen harte Kanten auf
            mix = (row + 1) / step
            burning.append(
                [
                    (old + (new - old) * mix) * (0.55 + 0.45 * chance())
                    for old, new in zip(self._fuel, fuel, strict=True)
                ]
            )
        self._fuel = fuel
        self._heat = burning
        self.grid = [[shade(value) for value in line] for line in burning]
        self._fly_sparks(fuel, seconds)

    def _fly_sparks(self, fuel: Sequence[float], seconds: float) -> None:
        uniform = self._random.uniform
        if self.groove.hit:
            for _ in range(2 + int(self.width / 12 * self.groove.beat)):
                column = self._random.choices(range(self.width), [0.01 + value for value in fuel])[0]
                rise = self.height * uniform(0.9, 1.8)
                self._sparks.append((column, self.height * 0.7, uniform(-5, 5), rise, uniform(0.4, 0.9)))
        flying: list[_Spark] = []
        for old_x, old_y, drift, rise, old_left in self._sparks:
            x, y, left = old_x + drift * seconds, old_y - rise * seconds, old_left - seconds
            if left <= 0 or not (0 <= x < self.width and 0 <= y < self.height):
                continue
            flying.append((x, y, drift, rise, left))
            self.grid[int(y)][int(x)] = shade(0.6 + left * 0.5)
        self._sparks = flying


class Starfield(Effect):
    """Flug durch die Milchstrasse.

    In der Mitte dreht sich eine Spiralgalaxie, die mit dem Bass waechst. Jeder
    Schlag laesst einen Stern explodieren und reisst den Flug nach vorn, ein
    besonders lauter schickt einen Kometen quer durchs Bild.
    """

    DOTS = True

    _BLAST_SECONDS = 0.75
    _COMET_SECONDS = 0.8

    def __init__(self, columns: int, rows: int) -> None:
        super().__init__(columns, rows)
        self._random = random.Random()
        uniform = self._random.uniform
        count = max(30, min(260, columns * rows // 18))
        self._stars = [self._star(uniform(0.05, 1.0)) for _ in range(count)]
        # Galaxie: Abstand zur Mitte und Winkel, zwei Arme mit etwas Streuung
        self._disc = []
        for n in range(max(45, min(700, columns * rows // 7))):
            distance = uniform(0.02, 1.0) ** 0.8
            arm = math.pi * (n % 2) + 5.0 * distance + uniform(-0.45, 0.45) * (1.1 - distance)
            self._disc.append((distance, arm))
        self._turn = uniform(0, math.tau)
        self._blasts: list[_Blast] = []
        # Start, Weg je Sekunde, Alter
        self._comets: list[tuple[float, float, float, float, float]] = []

    def _star(self, distance: float) -> tuple[float, float, float]:
        return self._random.uniform(-1, 1), self._random.uniform(-1, 1), distance

    def _place(self, x: float, y: float, distance: float) -> tuple[int, int]:
        near = max(distance, 0.01) * 2
        return round(self.width / 2 * (1 + x / near)), round(self.height / 2 * (1 + y / near))

    def _dot(self, x: float, y: float, strength: float) -> None:
        column, row = round(x), round(y)
        if 0 <= column < self.width and 0 <= row < self.height:
            self.grid[row][column] = max(self.grid[row][column], shade(strength * self.fade))

    def _draw(self, seconds: float, wave: Sequence[float]) -> None:
        self.grid = self._blank()
        self._draw_galaxy(seconds)
        self._draw_stars(seconds)
        self._draw_comets(seconds)
        self._draw_blasts(seconds)

    def _draw_galaxy(self, seconds: float) -> None:
        groove = self.groove
        self._turn += seconds * (0.4 + 1.6 * groove.energy + 5.0 * groove.beat**2)
        wide = min(self.width * 0.42, self.height * 1.9) * (0.62 + 0.18 * groove.bass + 0.2 * groove.beat)
        # Von schraeg oben gesehen, in der kleinen Leiste flacher
        tall = min(wide * 0.42, self.height * 0.48)
        for distance, arm in self._disc:
            # Als Ganzes gedreht - schnellere Mitte wickelt die Arme bald zu Kreisen auf
            angle = arm - self._turn
            strength = 0.12 + (1.0 - distance) * (0.35 + 0.35 * groove.energy + 0.3 * groove.beat)
            self._dot(
                self.width / 2 + math.cos(angle) * distance * wide,
                self.height / 2 + math.sin(angle) * distance * tall,
                strength,
            )

    def _draw_stars(self, seconds: float) -> None:
        groove = self.groove
        # Zwischen den Schlaegen fast Stillstand, erst der Unterschied macht den Takt sichtbar
        speed = 0.05 + 0.4 * groove.energy**2 + 2.4 * groove.beat**2
        travel = min(0.2, seconds * speed)
        stars = []
        for x, y, distance in self._stars:
            before = self._place(x, y, distance + travel * 1.5)
            distance -= travel
            column, row = self._place(x, y, distance)
            if distance <= 0.02 or not (0 <= column < self.width and 0 <= row < self.height):
                stars.append(self._star(self._random.uniform(0.7, 1.0)))
                continue
            stars.append((x, y, distance))
            self._streak(before, (column, row), min(1.0, (0.85 - 0.6 * distance) + 0.5 * groove.beat))
        self._stars = stars

    def _streak(self, start: tuple[int, int], end: tuple[int, int], strength: float) -> None:
        """Ein Stern, bei hohem Tempo mit einem Schweif in Flugrichtung."""
        steps = max(abs(end[0] - start[0]), abs(end[1] - start[1]), 1)
        for i in range(max(1, steps - self.width // 4), steps + 1):
            part = i / steps
            x, y = start[0] + (end[0] - start[0]) * part, start[1] + (end[1] - start[1]) * part
            self._dot(x, y, strength * (0.3 + 0.7 * part))

    def _draw_comets(self, seconds: float) -> None:
        uniform = self._random.uniform
        if self.groove.hit and self.groove.beat > 0.8 and not self._comets:
            side = self._random.choice((-1, 1))
            x = 0.0 if side > 0 else float(self.width)
            path = side * self.width / self._COMET_SECONDS * 1.2
            self._comets.append((x, self.height * uniform(0.0, 0.5), path, self.height * uniform(0.2, 0.6), 0.0))
        flying = []
        for x, y, right, down, old in self._comets:
            age = old + seconds
            if age > self._COMET_SECONDS:
                continue
            flying.append((x, y, right, down, age))
            for i in range(tail := self.width // 5):
                at = age - i / tail * 0.22
                if at > 0:
                    self._dot(x + right * at, y + down * at, 1.0 - 0.85 * i / tail)
        self._comets = flying

    def _draw_blasts(self, seconds: float) -> None:
        """Supernovae: ein Blitz, dann eine Schale und Truemmer, die auseinanderfliegen."""
        uniform = self._random.uniform
        groove = self.groove
        if groove.hit:
            size = max(6.0, self.height * 0.42) * (0.5 + 0.7 * groove.beat)
            debris = [(uniform(0, math.tau), uniform(0.3, 1.35)) for _ in range(10 + int(size * 2.5))]
            # Neben der Galaxie, sonst geht die Explosion in ihr unter
            x = self.width * (0.5 + self._random.choice((-1, 1)) * uniform(0.14, 0.42))
            self._blasts = [*self._blasts, (x, self.height * uniform(0.25, 0.75), size, 0.0, debris)][-4:]
        burning: list[_Blast] = []
        for x, y, size, old, debris in self._blasts:
            age = old + seconds / self._BLAST_SECONDS
            if age >= 1.0:
                continue
            burning.append((x, y, size, age, debris))
            # Schnell heraus, dann abgebremst
            reach = size * (1.0 - (1.0 - age) ** 3)
            glow = 1.0 - age
            if age < 0.3:
                self._flash(x, y, size * 0.45 * (1.0 - age / 0.3))
            for _ in range(max(12, int(reach * 4))):
                # Ausgefranst, ein glatter Kreis saehe nach Seifenblase aus
                angle, edge = uniform(0, math.tau), reach * uniform(0.86, 1.04)
                self._dot(x + math.cos(angle) * edge, y + math.sin(angle) * edge, 0.9 * glow)
            for angle, far in debris:
                self._dot(x + math.cos(angle) * reach * far, y + math.sin(angle) * reach * far, 0.25 + 0.75 * glow)
        self._blasts = burning

    def _flash(self, x: float, y: float, radius: float) -> None:
        """Der Blitz der Explosion, zum Rand hin immer loechriger."""
        for row in range(int(y - radius), int(y + radius) + 1):
            for column in range(int(x - radius), int(x + radius) + 1):
                far = math.hypot(column - x, row - y) / max(radius, 0.1)
                if far <= 1.0 and self._random.random() > far**3:
                    self._dot(column, row, 1.0 - 0.4 * far)


class Mirror(Effect):
    """Die Lautstaerke entspringt in der Mitte und laeuft nach beiden Seiten davon."""

    DOTS = True

    # So lange (Sekunden) braucht ein Schlag von der Mitte bis zum Rand
    _TRAVEL_SECONDS = 1.6

    def __init__(self, columns: int, rows: int) -> None:
        super().__init__(columns, rows)
        self._half = [0.0] * (self.width - self.width // 2)
        self._due = 0.0

    @property
    def is_quiet(self) -> bool:
        return self.fade <= 0.0 and not any(map(any, self.grid))

    def _draw(self, seconds: float, wave: Sequence[float]) -> None:
        groove = self.groove
        now = min(1.0, 0.8 * (0.5 * groove.bass + 0.5 * groove.energy) ** 1.5 + 0.6 * groove.beat)
        self._due += seconds * len(self._half) / self._TRAVEL_SECONDS
        steps = min(int(self._due), len(self._half))
        self._due -= int(self._due)
        before = self._half[0]
        fresh = [now + (before - now) * i / steps for i in range(steps)]
        self._half = [*fresh, *self._half][: len(self._half)]
        middle = self.height / 2
        self.grid = self._blank()
        # Das ganze Bild atmet mit, sonst saehe man den Schlag nur in der Mitte
        breath = 0.6 + 0.4 * groove.beat
        # Das Spektrum rauht die Welle auf, der Bass innen, die Hoehen aussen
        rough = spread(groove.levels, len(self._half))
        for i, value in enumerate(self._half):
            # Nach aussen flacher, wie eine Welle, die auslaeuft
            value *= (1.0 - 0.4 * i / len(self._half)) * breath * (0.45 + 0.75 * rough[i])
            value = min(1.0, value)
            length = round(value * middle)
            if value > 0.01:
                length = max(1, length)
            right = self.width // 2 + i
            left = self.width - 1 - right
            for y in range(length):
                color = max(1, shade(0.15 + 1.1 * (y + 1) / middle))
                for row in (int(middle) - 1 - y, int(middle) + y):
                    self.grid[row][right] = self.grid[row][left] = color


class Plasma(Effect):
    """Wabernde Farbflaechen, jeder Schlag schickt einen Ring nach aussen."""

    # Ringe laufen in dieser Zeit von der Mitte bis zum Rand
    _RING_SECONDS = 0.9

    def __init__(self, columns: int, rows: int) -> None:
        super().__init__(columns, rows)
        self._phase = random.uniform(0, 100)
        self._rings: list[tuple[float, float]] = []
        # Abstand jedes Punkts zur Mitte, 1.0 in der Ecke
        self._radius = [
            [
                math.hypot(2 * (x + 0.5) / self.width - 1, 2 * (y + 0.5) / self.height - 1) / math.sqrt(2)
                for x in range(self.width)
            ]
            for y in range(self.height)
        ]

    def _draw(self, seconds: float, wave: Sequence[float]) -> None:
        groove = self.groove
        self._phase += seconds * (0.3 + 3.0 * groove.energy**2 + 7.0 * groove.beat**2)
        self._rings = [(age + seconds, force) for age, force in self._rings if age + seconds < self._RING_SECONDS]
        if groove.hit:
            self._rings = [*self._rings, (0.0, groove.beat)][-3:]
        phase = self._phase
        across = [math.sin(x / self.width * 9 + phase) for x in range(self.width)]
        down = [math.sin(y / self.height * 6 - phase * 0.7) for y in range(self.height)]
        # Helligkeit je Abstand zur Mitte: erst die Ringe, dann die Lautstaerke
        steps = 64
        glow = [0.0] * (steps + 1)
        for age, force in self._rings:
            place = age / self._RING_SECONDS
            for i in range(steps + 1):
                near = 1.0 - abs(i / steps - place) / 0.16
                if near > 0:
                    glow[i] = max(glow[i], near * force * (1.0 - 0.6 * place))
        bright = 0.08 + 0.5 * groove.energy + 0.45 * groove.beat
        base = [(bright * 0.25, 0.9 * extra) for extra in glow]
        scale = self.fade * SHADES
        self.grid = []
        for y in range(self.height):
            low = down[y] + 2
            self.grid.append(
                [
                    min(SHADES, int(((wave_x + low) * base[int(far * steps)][0] + base[int(far * steps)][1]) * scale))
                    for wave_x, far in zip(across, self._radius[y], strict=True)
                ]
            )
