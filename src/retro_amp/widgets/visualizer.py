"""Equalizer-Visualizer Widget — Spektralanalyse mit Retro-Charme.

Alle Farben kommen aus der Palette des eingestellten Themes. Einzige Ausnahme
ist der abschaltbare Regenbogen fuer BARS, SCOPE, MIRROR und FIRE.

Mehrere Darstellungs-Modi (siehe VisualizerMode):
- BARS:   32-Band-Spektrum, Farbverlauf ueber die Baender + Peak-Hold (Default)
- BLOCKS: 16 breite Balken im Winamp-Stil - Pegelfarbe pro Zeile + Peaks
- SCOPE:  Punkt pro Band an der Pegel-Position (geglaettet)
- MATRIX: Binaer-Digits, Farbe nach Band-Intensitaet (cliamp-inspiriert)
- LCD:    2 horizontale Segment-VU-Meter im Kassettendeck-Look (Bass + Treble)

MIRROR, RIDGES, OSCILLOSCOPE, FIRE, STARFIELD und PLASMA rechnen ihr Bild in
`retro_amp.effects`, hier wird es nur noch gemalt.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from functools import lru_cache
from itertools import groupby, repeat
from typing import Any

from rich.segment import Segment
from rich.style import Style
from rich.text import Text
from textual.events import Click
from textual.message import Message
from textual.strip import Strip
from textual.widget import Widget
from textual_widgets import ContextMenuItem, ContextMenuScreen

from ..domain.models import VisualizerMode
from ..effects import SHADES, Effect, Fire, Mirror, Oscilloscope, Plasma, Ridges, Starfield
from ..i18n import t
from ..meter import LevelMeter, MeterConfig, PeakTracker
from ..palette import SurfacePalette, gradient
from .palette_source import PaletteSource

# Unicode-Blockzeichen fuer verschiedene Fuellhoehen (0=leer, 8=voll)
_BLOCKS = [" ", "▁", "▂", "▃", "▄", "▅", "▆", "▇", "█"]

# Peak-Marker (schwebendes Strichlein ueber dem Balken)
_PEAK_CHAR = "▔"

# Zeitverhalten der Anzeige. Die Werte stehen in Dezibel je Sekunde und
# Sekunden - NICHT in Stufen je Bild. Nur so bleibt das Bild gleich, wenn sich
# der Takt aendert. Die Vorgaben entsprechen dem frueheren Verhalten bei
# 12 Bildern je Sekunde (siehe meter.MeterConfig).
_TICK_SECONDS = 1 / 12
# Die Effekte sollen auf den Schlag reagieren, da faellt jedes Zehntel auf
_EFFECT_TICK_SECONDS = 1 / 20

# Die LCD-Anzeige haelt ihre Spitze laenger und laesst sie langsamer fallen
# als das Balkenspektrum - ein Kassettendeck-Zeiger schwingt traeger.
_LCD_PEAK_DECAY_DB_PER_S = 30.0
_LCD_PEAK_HOLD_S = 0.5

_EFFECTS: dict[VisualizerMode, type[Effect]] = {
    VisualizerMode.MIRROR: Mirror,
    VisualizerMode.RIDGES: Ridges,
    VisualizerMode.OSCILLOSCOPE: Oscilloscope,
    VisualizerMode.FIRE: Fire,
    VisualizerMode.STARFIELD: Starfield,
    VisualizerMode.PLASMA: Plasma,
}

# Feuer mit eingeschaltetem Regenbogen: das klassische Rot-Gelb-Weiss
_CLASSIC_FIRE = ("#300800", "#a01800", "#ff5000", "#ffb000", "#ffff90")

# Bit eines Braille-Punkts nach Zeile und Spalte im Zeichen
_BRAILLE = ((0x01, 0x08), (0x02, 0x10), (0x04, 0x20), (0x40, 0x80))

# Zeichen, Schriftfarbe, Grundfarbe (leer: der Grund des Widgets)
_Run = tuple[str, str, str]


@lru_cache(maxsize=4096)
def _run_style(ink: str, ground: str) -> Style:
    return Style(color=ink or None, bgcolor=ground or None)


# Render-Zeilen
_NUM_ROWS = 3
_STEPS_PER_ROW = len(_BLOCKS) - 1  # 8

# BLOCKS-Modus: 16 breitere Balken, je 2 Zellen, Farbe pro Zeile
_BLOCKS_NUM_BARS = 16
_BLOCKS_BAR_WIDTH = 2
# Farbe pro Zeile: oben laut, mittig mittel, unten leise - die drei Stufen
# kommen aus dem Theme (vis_high/vis_mid/vis_low), nicht aus dem Malcode.

# SCOPE-Modus: Punkt-Charakter
_SCOPE_DOT = "●"

# MATRIX-Modus: Farbschwellen pro Zeile (oben = hoehere Schwelle als unten)
_MATRIX_ROW_OFFSET = 0.18  # vorher 0.34 → top-row braucht jetzt weniger Pegel
_MATRIX_GAIN = 1.5  # Verstaerkung (analog LCD), damit Mitte/Top mehr zeigt

# LCD-Modus (Kassettendeck-VU): 2 horizontale Segment-Balken
# 14 Segmente, je 2 Zellen breit (Full-Block + Space) → klar diskrete LCD-Segmente.
_LCD_NUM_SEGMENTS = 14
_LCD_FILLED = "█"
_LCD_SEPARATOR = " "
# Die Farben der Segmente kommen aus dem Theme: der untere Bereich aus
# lcd_foreground, die beiden oberen aus vis_mid und vis_high, das
# unbeleuchtete Segment aus lcd_dim.
# Gain-Faktor: real existierende Musik erreicht selten den vollen Pegelausschlag.
# 1.6x Verstaerkung sorgt dafuer, dass auch normale Musik gelb/rot triggert.
_LCD_GAIN = 1.6
# Farbschwellen weiter nach unten verschoben, damit ueber den gesamten Pegelbereich
# Farbwechsel sichtbar werden — nicht nur bei voller Aussteuerung.
_LCD_THRESHOLD_YELLOW = 0.50
_LCD_THRESHOLD_RED = 0.75


def _spectral_color(band_index: int, num_bands: int) -> str:
    """Gibt eine RGB-Farbe fuer ein Frequenzband zurueck (Spektralverlauf).

    Niedrig (Bass) = Rot → Orange → Gelb → Gruen → Cyan → Blau (Hoehen).
    """
    t = band_index / max(num_bands - 1, 1)

    if t < 0.25:
        # Rot → Gelb
        r, g, b = 255, int(255 * (t / 0.25)), 0
    elif t < 0.5:
        # Gelb → Gruen
        r, g, b = int(255 * (1.0 - (t - 0.25) / 0.25)), 255, 0
    elif t < 0.75:
        # Gruen → Cyan
        r, g, b = 0, 255, int(255 * ((t - 0.5) / 0.25))
    else:
        # Cyan → Blau
        r, g, b = 0, int(255 * (1.0 - (t - 0.75) / 0.25)), 255

    return f"#{r:02x}{g:02x}{b:02x}"


def _lcd_segment_color(seg_idx: int, total: int, palette: SurfacePalette) -> str:
    """Farbe eines LCD-Segments nach seiner Position im Balken.

    Alle drei Zonen kommen aus dem Theme: der untere Bereich aus der
    beleuchteten LCD-Farbe, die Warnzone aus vis_mid, der Uebersteuerungs-
    bereich aus vis_high.
    """
    t = seg_idx / max(total - 1, 1)
    if t < _LCD_THRESHOLD_YELLOW:
        return palette.lcd_foreground
    if t < _LCD_THRESHOLD_RED:
        return palette.vis_mid
    return palette.vis_high


class Visualizer(PaletteSource, Widget):
    """Equalizer-Visualizer mit konfigurierbarem Darstellungs-Modus.

    Nutzt entweder echte FFT-Daten (via spectrum_source Callback)
    oder simulierte Zufallswerte als Fallback.
    """

    DEFAULT_CSS = """
    Visualizer {
        height: 3;
        width: 38;
        padding: 0 2;
        border-right: solid $accent;
    }
    """

    NUM_BARS = 32

    class ModeChangeRequested(Message):
        """Wird gesendet, wenn der User per Kontextmenue einen anderen Modus waehlt.

        Die App ist verantwortlich, den Modus tatsaechlich anzuwenden und in den
        Settings zu persistieren — der Visualizer kennt weder Storage noch Theme.
        """

        def __init__(self, mode: VisualizerMode) -> None:
            super().__init__()
            self.mode = mode

    class FullscreenRequested(Message):
        """Bittet die App, das Vollbild zu oeffnen oder zu schliessen."""

    class LayoutRequested(Message):
        """Bittet die App, das Layout-Menue an dieser Stelle zu oeffnen."""

        def __init__(self, at: tuple[int, int]) -> None:
            super().__init__()
            self.at = at

    def __init__(
        self,
        mode: VisualizerMode = VisualizerMode.BARS,
        rainbow: bool = False,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        # Anzeigewerte in Stufen 0..self.max_level - nur fuers Zeichnen. Das
        # Zeitverhalten selbst liegt im oberflaechenfreien LevelMeter.
        self._bars: list[int] = [0] * self.NUM_BARS
        self._peaks: list[int] = [0] * self.NUM_BARS
        self._active = False
        self._timer_handle: object | None = None
        self._spectrum_source: Callable[[], list[float]] | None = None
        self._wave_source: Callable[[int], list[float]] | None = None
        self._mode = mode
        self._effect: Effect | None = None
        self._effect_last: float | None = None
        self._effect_shades: list[str] | None = None

        self._meter = LevelMeter(self.NUM_BARS, MeterConfig())
        self._clock: Callable[[], float] = time.monotonic

        # Farbe je Band fuer BARS und SCOPE. Standard ist ein Verlauf aus den
        # drei Pegelstufen des Themes. Der Regenbogen ist die frueher fest
        # verdrahtete Variante und bleibt als Einstellung erreichbar.
        self._rainbow = rainbow
        self._colors: list[str] = []
        self._rebuild_band_colors()

        # LCD-Modus: getrennte Spitzen fuer Bass- und Treble-Haelfte
        self._lcd_peak_tracker_l = PeakTracker(_LCD_PEAK_DECAY_DB_PER_S, _LCD_PEAK_HOLD_S)
        self._lcd_peak_tracker_r = PeakTracker(_LCD_PEAK_DECAY_DB_PER_S, _LCD_PEAK_HOLD_S)
        self._lcd_peak_l: int = 0
        self._lcd_peak_r: int = 0
        self._lcd_last: float | None = None

    # Masse der Zeichnung. In der Leiste stehen sie fest, das Vollbild rechnet sie
    # aus seiner Groesse aus.

    @property
    def rows(self) -> int:
        """Zeilen, die ein voller Ausschlag hoch ist."""
        return _NUM_ROWS

    @property
    def cell(self) -> int:
        """Zeichen, die ein Frequenzband breit ist."""
        return 1

    @property
    def columns(self) -> int:
        """Zeichen, die ein Effekt breit ist."""
        return self.NUM_BARS * self.cell

    @property
    def max_level(self) -> int:
        """Hoechste Stufe, acht je Zeile."""
        return self.rows * _STEPS_PER_ROW

    def indent(self, width: int) -> str:
        """Einrueckung, die eine Zeichnung dieser Breite in die Mitte rueckt."""
        return ""

    @property
    def _bar_text(self) -> tuple[int, str]:
        """Zeichen eines Balkens und die Luecke danach. Breite Balken brauchen eine."""
        return (self.cell - 1, " ") if self.cell > 2 else (self.cell, "")

    @property
    def mode(self) -> VisualizerMode:
        return self._mode

    def set_mode(self, mode: VisualizerMode) -> None:
        """Wechselt den Darstellungs-Modus zur Laufzeit."""
        if mode == self._mode:
            return
        self._mode = mode
        self._effect = None
        if self._timer_handle is not None and self._active:
            # Neu starten, weil die Effekte schneller laufen als die Balken
            self._stop_timer()
            self.start()
        self.refresh()

    def on_click(self, event: Click) -> None:
        """Right-Click oeffnet ein Kontextmenue mit den verfuegbaren Modi."""
        if event.button != 3:  # nur Rechtsklick
            return
        items = [
            ContextMenuItem(
                id=mode.value,
                label=t(f"visualizer.mode_{mode.value}"),
                icon="✓" if mode == self._mode else " ",  # Space haelt Spalten ausgerichtet
            )
            for mode in VisualizerMode
        ]
        items += [
            ContextMenuItem.separator(),
            ContextMenuItem("fullscreen", t("treemenu.fullscreen"), icon=" ", shortcut="V"),
        ]
        at = (event.screen_x, event.screen_y)
        if len(self.app.screen_stack) == 1:
            # Im Vollbild gibt es keine Bereiche, die sich anordnen liessen
            items.append(ContextMenuItem("layout", t("treemenu.layout"), icon=" ", shortcut="L"))

        def chosen(action_id: str | None) -> None:
            if action_id == "layout":
                self.post_message(self.LayoutRequested(at))
            else:
                self._on_mode_picked(action_id)

        self.app.push_screen(ContextMenuScreen(items, at=at), callback=chosen)

    def _on_mode_picked(self, action_id: str | None) -> None:
        """Callback fuer das Kontextmenue — schickt die Auswahl an die App."""
        if action_id is None:
            return
        if action_id == "fullscreen":
            self.post_message(self.FullscreenRequested())
            return
        try:
            new_mode = VisualizerMode(action_id)
        except ValueError:
            return
        self.post_message(self.ModeChangeRequested(new_mode))

    def set_spectrum_source(
        self,
        source: Callable[[], list[float]] | None,
    ) -> None:
        """Setzt die Datenquelle fuer echte Spektraldaten.

        Die Callback-Funktion gibt eine Liste mit NUM_BARS float-Werten
        (0.0–1.0) zurueck. Wenn None, werden Zufallswerte verwendet.
        """
        self._spectrum_source = source

    def set_wave_source(self, source: Callable[[int], list[float]] | None) -> None:
        """Datenquelle fuer das Oszilloskop, sie bekommt die Zahl der Werte genannt."""
        self._wave_source = source

    def start(self) -> None:
        """Startet die Animation."""
        self._active = True
        if self._timer_handle is None:
            tick = _EFFECT_TICK_SECONDS if self._mode in _EFFECTS else _TICK_SECONDS
            self._timer_handle = self.set_interval(tick, self._tick)

    def stop(self) -> None:
        """Beendet die Zufuhr - die Anzeige klingt aus, statt einzufrieren.

        Der Zeitgeber laeuft absichtlich weiter, bis alles auf dem Boden liegt
        (`_tick` haelt ihn dann selbst an). Ein Pegel, der beim Pausieren
        abrupt auf Null springt, sieht nach Absturz aus statt nach Anhalten.
        """
        self._active = False

    def reset(self) -> None:
        """Setzt die Anzeige sofort auf Null - fuer einen Titelwechsel."""
        self._active = False
        self._meter.reset()
        self._lcd_peak_tracker_l.reset()
        self._lcd_peak_tracker_r.reset()
        self._lcd_last = None
        self._bars = [0] * self.NUM_BARS
        self._peaks = [0] * self.NUM_BARS
        self._lcd_peak_l = 0
        self._lcd_peak_r = 0
        self._effect = None
        self._stop_timer()
        self.refresh()

    def _stop_timer(self) -> None:
        """Haelt den Takt an, sofern einer laeuft."""
        handle = self._timer_handle
        self._timer_handle = None
        if handle is not None and hasattr(handle, "stop"):
            handle.stop()

    def _tick(self) -> None:
        """Ein Bild: neue Werte holen oder ausklingen lassen."""
        if self._is_covered:
            return
        now = self._clock()

        values = self._get_band_values() if self._active else []
        if self._active:
            self._meter.update(values, now)
        else:
            self._meter.advance(now)

        self._bars = [round(v * self.max_level) for v in self._meter.levels]
        self._peaks = [round(v * self.max_level) for v in self._meter.peaks]
        self._advance_lcd_peaks(now)
        self._advance_effect(now, values)
        self.refresh()

        # Erst wenn nichts mehr zu sehen ist, darf der Takt enden. Solange
        # gespielt wird, laeuft er ohnehin weiter.
        if self._is_settled:
            self._stop_timer()

    @property
    def _is_covered(self) -> bool:
        """Wahr, wenn ein ganzer Schirm darueber liegt - Menues und Dialoge zaehlen nicht."""
        if not self.is_attached:
            return False
        stack = self.app.screen_stack
        if self.screen not in stack:
            return False
        return any(not above.is_modal for above in stack[stack.index(self.screen) + 1 :])

    @property
    def _is_settled(self) -> bool:
        """Wahr, wenn nichts laeuft und auch nichts mehr nachklingt."""
        if self._active or not self._meter.is_idle:
            return False
        return self._effect is None or self._effect.is_quiet

    def _advance_effect(self, now: float, values: list[float]) -> None:
        """Rechnet das naechste Bild des Effekts, falls der Modus einer ist."""
        kind = _EFFECTS.get(self._mode)
        elapsed = 0.0 if self._effect_last is None else min(0.25, max(0.0, now - self._effect_last))
        self._effect_last = now
        if kind is None:
            return
        effect = self._effect
        if effect is None or (effect.columns, effect.rows) != (self.columns, self.rows):
            effect = self._effect = kind(self.columns, self.rows)
        wave = self._wave_source(effect.width) if self._wave_source and kind is Oscilloscope else []
        effect.advance(values, elapsed, self._active, wave)

    def _advance_lcd_peaks(self, now: float) -> None:
        """Fuehrt die beiden Spitzen der LCD-Anzeige nach.

        Bass und Treble sind Mittelwerte ueber je eine Haelfte der Baender.
        Sie bekommen eigene Spitzenverfolger, weil ein Kassettendeck-Zeiger
        traeger schwingt als ein Balkenspektrum.
        """
        vergangen = 0.0 if self._lcd_last is None else max(0.0, now - self._lcd_last)
        self._lcd_last = now

        pegel = self._meter.levels
        half = self.NUM_BARS // 2
        bass = sum(pegel[:half]) / half if half else 0.0
        treble = sum(pegel[half:]) / (self.NUM_BARS - half) if half < self.NUM_BARS else 0.0

        for verfolger, wert in (
            (self._lcd_peak_tracker_l, bass),
            (self._lcd_peak_tracker_r, treble),
        ):
            verfolger.advance(now, vergangen)
            verfolger.bump(wert, now)

        self._lcd_peak_l = round(self._lcd_peak_tracker_l.value * self.max_level)
        self._lcd_peak_r = round(self._lcd_peak_tracker_r.value * self.max_level)

    def _get_band_values(self) -> list[float]:
        """Holt Band-Werte aus der Datenquelle oder generiert Fake-Werte."""
        if self._spectrum_source:
            try:
                bands = self._spectrum_source()
                if bands and len(bands) >= self.NUM_BARS:
                    return bands[: self.NUM_BARS]
            except Exception:
                pass

        return self._fake_bands()

    def _fake_bands(self) -> list[float]:
        """Generiert simulierte Zufalls-Band-Werte."""
        values: list[float] = []
        for i in range(self.NUM_BARS):
            if random.random() > 0.5:
                # Niedrige Frequenzen staerker
                weight = 1.0 - (i / self.NUM_BARS) * 0.4
                values.append(random.random() * weight)
            else:
                values.append(0.0)
        return values

    def render(self) -> Text:
        """Rendert die Multi-Row Equalizer-Balken im aktuellen Modus."""
        # Die Ruhezeile erst zeigen, wenn wirklich nichts mehr da ist. Beim
        # Anhalten laeuft der Pegel noch aus - dieser Abfall soll auch zu
        # sehen sein und nicht hinter dem Platzhalter verschwinden.
        if self._is_settled:
            bar_str = "▁" * (self.NUM_BARS * self.cell)
            text = Text("\n" * (self.rows - _NUM_ROWS) + self.indent(len(bar_str) + 4))
            text.append("  " + bar_str + "  ", style="dim")
            return text

        if self._mode in _EFFECTS:
            return self._render_effect()
        if self._mode == VisualizerMode.BLOCKS:
            return self._render_blocks()
        if self._mode == VisualizerMode.SCOPE:
            return self._render_scope()
        if self._mode == VisualizerMode.MATRIX:
            return self._render_matrix()
        if self._mode == VisualizerMode.LCD:
            return self._render_lcd()
        return self._render_bars()

    def _render_effect(self) -> Text:
        """Malt das Raster des laufenden Effekts."""
        effect = self._effect
        if effect is None or effect.rows != self.rows:
            # Vor dem ersten Bild und direkt nach einer Groessenaenderung
            return Text("\n" * (self.rows - 1))
        shades = self._shades()
        return self._join_lines(
            [
                Text.assemble(*[(text, f"{ink} on {ground}" if ground else ink) for text, ink, ground in runs])
                for runs in (self._paint(effect, row, shades) for row in range(effect.rows))
            ]
        )

    def render_line(self, y: int) -> Strip:
        """Eine Bildzeile, Effekte gehen ohne den Umweg ueber ``Text`` hinaus.

        Ein Effekt faerbt fast jedes Zeichen anders. Textual braucht im Vollbild
        fuer die Umwandlung eines solchen Textes ein Vielfaches der Rechenzeit
        des Bildes selbst.
        """
        effect = self._effect
        if self._is_settled or effect is None or effect.rows != self.rows:
            return super().render_line(y)
        base = self.visual_style.rich_style
        width = self.content_size.width
        if y >= effect.rows:
            return Strip.blank(width, base)
        if y == 0 or self._effect_shades is None:
            self._effect_shades = self._shades()
        segments = [
            Segment(text, base + _run_style(ink, ground))
            for text, ink, ground in self._paint(effect, y, self._effect_shades)
        ]
        return Strip(segments, effect.columns).adjust_cell_length(width, base)

    def _shades(self) -> list[str]:
        """Farbleiter des Effekts, Platz 0 bleibt leer."""
        colors = self.band_colors()
        palette = self.palette()
        if self._mode is VisualizerMode.MIRROR and self._rainbow:
            return ["", *colors]
        if self._mode is VisualizerMode.FIRE and self._rainbow:
            return ["", *gradient(_CLASSIC_FIRE, SHADES)]
        if self._mode is VisualizerMode.FIRE:
            # Glut, Flamme, gelber Kern - das Gelb kommt frueh, sonst bleibt alles rot
            stops = (palette.vis_grid, palette.vis_high, palette.vis_mid, palette.vis_mid)
            return ["", *gradient(stops, SHADES)]
        return ["", *gradient((palette.vis_grid, palette.vis_low, palette.vis_mid, palette.vis_high), SHADES)]

    def _paint(self, effect: Effect, row: int, shades: list[str]) -> list[_Run]:
        return self._paint_dots(effect, row, shades) if effect.DOTS else self._paint_halves(effect, row, shades)

    def _paint_halves(self, effect: Effect, row: int, shades: list[str]) -> list[_Run]:
        """Zwei Bildpunkte je Zeichen: der obere als Schrift, der untere als Grund."""
        runs: list[_Run] = []
        for (upper, lower), run in groupby(zip(effect.grid[2 * row], effect.grid[2 * row + 1], strict=True)):
            count = sum(1 for _ in run)
            if upper and lower and upper != lower:
                runs.append(("▀" * count, shades[upper], shades[lower]))
            else:
                sign = " " if not upper and not lower else "█" if upper == lower else "▀" if upper else "▄"
                runs.append((sign * count, shades[upper or lower], ""))
        return runs

    def _paint_dots(self, effect: Effect, row: int, shades: list[str]) -> list[_Run]:
        """Acht Braille-Punkte je Zeichen, die hellste Stufe gibt die Farbe."""
        lines = effect.grid[4 * row : 4 * row + 4]
        # Hellste Stufe je Zeichen, leere Strecken gehen dann in einem Stueck
        tops = list(map(max, *lines))
        cells = [max(pair) for pair in zip(tops[::2], tops[1::2], strict=True)]
        runs: list[_Run] = []
        column = 0
        for value, run in groupby(cells):
            count = sum(1 for _ in run)
            text = "".join(map(self._braille, repeat(lines), range(column, column + count))) if value else " " * count
            runs.append((text, shades[value], ""))
            column += count
        return runs

    @staticmethod
    def _braille(lines: list[list[int]], column: int) -> str:
        bits = 0
        for dots, (left, right) in zip(lines, _BRAILLE, strict=True):
            bits |= (left if dots[2 * column] else 0) | (right if dots[2 * column + 1] else 0)
        return chr(0x2800 + bits)

    def _render_bars(self) -> Text:
        """BARS-Modus: 32 Baender mit Spitzenmarken, Farbe je Band."""
        colors = self.band_colors()
        lines: list[Text] = []
        width, gap = self._bar_text
        indent = self.indent(self.NUM_BARS * self.cell + 4)

        for row in range(self.rows):
            line = Text()
            line.append(f"{indent}  ")
            # row 0 = oben (Stufen 17–24), row 2 = unten (Stufen 1–8)
            row_base = (self.rows - 1 - row) * _STEPS_PER_ROW

            for i in range(self.NUM_BARS):
                bar_val = self._bars[i]
                peak_val = self._peaks[i]
                color = colors[i]

                bar_in_row = bar_val - row_base
                peak_in_row = peak_val - row_base

                if bar_in_row >= _STEPS_PER_ROW:
                    line.append(_BLOCKS[_STEPS_PER_ROW] * width, style=color)
                elif bar_in_row > 0:
                    line.append(_BLOCKS[bar_in_row] * width, style=color)
                elif 0 < peak_in_row <= _STEPS_PER_ROW and peak_val > bar_val:
                    line.append(_PEAK_CHAR * width, style=f"bold {color}")
                else:
                    line.append(" " * width)
                line.append(gap)

            line.append("  ")
            lines.append(line)

        return self._join_lines(lines)

    def _render_blocks(self) -> Text:
        """BLOCKS-Modus: 16 breite Balken, Farbe PRO ZEILE plus Spitzenmarke.

        Jeder aktive Balken gradiert ueber die drei Pegelstufen des Themes
        (unten leise, oben laut), statt nur in der Spitze die laute Farbe zu
        zeigen. Die Spitzenmarke schwebt in vis_peak darueber.
        """
        # 32 Bands auf 16 Balken zusammenfassen (Mittelwert je Paar)
        block_levels: list[int] = []
        block_peaks: list[int] = []
        for i in range(_BLOCKS_NUM_BARS):
            j = i * 2
            a = self._bars[j]
            b = self._bars[j + 1] if j + 1 < self.NUM_BARS else a
            block_levels.append((a + b) // 2)
            pa = self._peaks[j]
            pb = self._peaks[j + 1] if j + 1 < self.NUM_BARS else pa
            block_peaks.append((pa + pb) // 2)

        palette = self.palette()
        lines: list[Text] = []
        gap = self._bar_text[1]
        width = _BLOCKS_BAR_WIDTH * self.cell - len(gap)
        indent = self.indent(self.NUM_BARS * self.cell + 4)

        for row in range(self.rows):
            line = Text()
            line.append(f"{indent}  ")
            row_base = (self.rows - 1 - row) * _STEPS_PER_ROW
            # Oberes Drittel laut, unteres leise. In der Leiste ist das je eine Zeile.
            row_color = (palette.vis_high, palette.vis_mid, palette.vis_low)[row * 3 // self.rows]

            for idx, level in enumerate(block_levels):
                in_row = level - row_base
                peak = block_peaks[idx]
                peak_in_row = peak - row_base

                if in_row >= _STEPS_PER_ROW:
                    line.append(_BLOCKS[_STEPS_PER_ROW] * width, style=row_color)
                elif in_row > 0:
                    line.append(_BLOCKS[in_row] * width, style=row_color)
                elif 0 < peak_in_row <= _STEPS_PER_ROW and peak > level:
                    # Peak-Marker schwebend ueber dem Balken
                    line.append(_PEAK_CHAR * width, style=f"bold {palette.vis_peak}")
                else:
                    line.append(" " * width)
                line.append(gap)

            line.append("  ")
            lines.append(line)

        return self._join_lines(lines)

    def _render_scope(self) -> Text:
        """SCOPE-Modus: Spektralkurve — Punkt pro Band an Pegel-Position.

        Spatiales Smoothing zwischen Nachbarbaendern fuer fluessigeren Kurvenverlauf.
        """
        colors = self.band_colors()

        # Smoothing: Mittelwert ueber 3-Nachbarn-Fenster
        smoothed: list[float] = []
        for i in range(self.NUM_BARS):
            lo = max(0, i - 1)
            hi = min(self.NUM_BARS - 1, i + 1)
            window = self._bars[lo : hi + 1]
            smoothed.append(sum(window) / len(window))

        # Fuer jedes Band: in welcher Zeile sitzt der Punkt?
        # row 0 = oben (hohe Pegel), row 2 = unten (niedrige Pegel)
        dot_rows: list[int] = []
        for value in smoothed:
            if value <= 0:
                dot_rows.append(-1)  # Kein Punkt sichtbar
                continue
            normalized = min(value / self.max_level, 1.0)
            row_idx = self.rows - 1 - int(normalized * (self.rows - 1) + 0.5)
            dot_rows.append(max(0, min(self.rows - 1, row_idx)))

        lines: list[Text] = []
        indent = self.indent(self.NUM_BARS * self.cell + 4)

        for row in range(self.rows):
            line = Text()
            line.append(f"{indent}  ")
            for i in range(self.NUM_BARS):
                if dot_rows[i] == row:
                    line.append(_SCOPE_DOT.center(self.cell), style=colors[i])
                else:
                    line.append(" " * self.cell)
            line.append("  ")
            lines.append(line)

        return self._join_lines(lines)

    def _render_matrix(self) -> Text:
        """MATRIX-Modus: Binaer-Digits, Farbe nach Band-Intensitaet (cliamp-Style).

        Safe-Zone-Farbe kommt vom aktuellen Theme. Yellow/Red bleiben fest als
        Warn-/Clipping-Semantik. Dim-Hintergrund ist eine sehr dunkle Variante
        des Theme-Accents — gibt einen subtilen Theme-Tint im Hintergrund.

        no_wrap=True verhindert dass Ueberlauf-Zeichen auf eine neue Zeile
        umbrechen (sonst sieht man verirrte Digits zwischen den Zeilen).
        """
        palette = self.palette()
        lines: list[Text] = []

        for row in range(self.rows):
            line = Text(self.indent(self.NUM_BARS * self.cell), no_wrap=True)
            # Schwellen pro Zeile: oben braucht hoeheren Pegel, unten reicht jeder
            row_threshold = (self.rows - 1 - row) / (self.rows - 1) * 2 * _MATRIX_ROW_OFFSET

            for i in range(self.NUM_BARS):
                level = self._bars[i]
                raw = level / self.max_level if self.max_level > 0 else 0.0
                intensity = min(raw * _MATRIX_GAIN, 1.0)

                # Digit IMMER zeichnen — nur Farbe haengt vom Pegel ab
                digit = "".join("1" if random.random() > 0.5 else "0" for _ in range(self.cell))

                if intensity >= row_threshold + 0.40:
                    color = palette.vis_high  # sehr aktiv
                elif intensity >= row_threshold + 0.20:
                    color = palette.vis_mid  # aktiv
                elif intensity >= row_threshold + 0.05:
                    color = palette.lcd_foreground  # leicht aktiv
                else:
                    color = palette.vis_grid  # ruhender Untergrund

                line.append(digit, style=color)
            lines.append(line)

        return self._join_lines(lines)

    def _render_lcd(self) -> Text:
        """LCD-Modus: 2 horizontale Segment-VU-Meter im Kassettendeck-Look.

        Oben = Bass-Haelfte (Bands 0..15), unten = Treble-Haelfte (Bands 16..31).
        Jede Spur hat eigenen Peak-Marker. Farb-Schema: Theme-Accent fuer den
        unteren Pegelbereich (LCD "an"-Farbe), Gelb/Rot bleiben fest fuer das
        Headroom-/Clipping-Warning-Schema.
        """
        half = self.NUM_BARS // 2
        bass = sum(self._bars[:half]) / half if half else 0.0
        treble = sum(self._bars[half:]) / (self.NUM_BARS - half) if half < self.NUM_BARS else 0.0

        def gained(value: float) -> float:
            return min(value / self.max_level * _LCD_GAIN, 1.0) if self.max_level else 0.0

        bass_norm = gained(bass)
        treble_norm = gained(treble)
        peak_l_norm = gained(self._lcd_peak_l)
        peak_r_norm = gained(self._lcd_peak_r)

        palette = self.palette()

        filled = _LCD_FILLED * (2 * self.cell - 1)
        indent = self.indent(_LCD_NUM_SEGMENTS * 2 * self.cell + 3)

        def build_bar(level: float, peak: float) -> Text:
            active = int(level * _LCD_NUM_SEGMENTS + 0.5)
            peak_idx = int(peak * _LCD_NUM_SEGMENTS + 0.5) - 1
            line = Text()
            for seg in range(_LCD_NUM_SEGMENTS):
                seg_color = _lcd_segment_color(seg, _LCD_NUM_SEGMENTS, palette)
                if seg < active:
                    line.append(filled, style=seg_color)
                elif seg == peak_idx and peak_idx >= active:
                    line.append(filled, style=f"bold {seg_color}")
                else:
                    line.append(filled, style=palette.lcd_dim)
                # Separator-Zelle als Luecke zwischen den Segmenten
                line.append(_LCD_SEPARATOR)
            return line

        height = (self.rows - 1) // 2  # je Spur, dazwischen bleibt Luft

        def channel(name: str, bar: Text) -> list[Text]:
            lines = []
            for row in range(height):
                line = Text(indent)
                line.append(f" {name if row == height // 2 else ' '} ", style="bold dim")
                lines.append(line.append_text(bar))
            return lines

        top = channel("L", build_bar(bass_norm, peak_l_norm))
        bottom = channel("R", build_bar(treble_norm, peak_r_norm))
        return self._join_lines([*top, *[Text()] * (self.rows - 2 * height), *bottom])

    def _palette_changed(self) -> None:
        """Neues Theme - der Bandverlauf wird neu aufgespannt."""
        self._rebuild_band_colors()

    def band_colors(self) -> list[str]:
        """Farbe je Band. Zieht dabei einen Theme-Wechsel nach."""
        self.palette()
        return self._colors

    def set_rainbow(self, rainbow: bool) -> None:
        """Schaltet zwischen Theme-Verlauf und Regenbogen ueber die Baender."""
        if rainbow == self._rainbow:
            return
        self._rainbow = rainbow
        self._rebuild_band_colors()
        self.refresh()

    def _rebuild_band_colors(self) -> None:
        """Berechnet die Farbe je Band neu.

        Der Verlauf laeuft von der leisen zur lauten Stufe ueber die Baender -
        dieselbe Bewegung wie der frueher feste Regenbogen, nur aus dem Theme.
        """
        if self._rainbow:
            self._colors = [_spectral_color(i, self.NUM_BARS) for i in range(self.NUM_BARS)]
            return
        p = self._palette
        self._colors = gradient((p.vis_low, p.vis_mid, p.vis_high), self.NUM_BARS)

    @staticmethod
    def _join_lines(lines: list[Text]) -> Text:
        """Fuegt mehrere Zeilen mit Newlines zu einem Text-Objekt zusammen."""
        result = Text()
        for idx, line in enumerate(lines):
            result.append_text(line)
            if idx < len(lines) - 1:
                result.append("\n")
        return result
