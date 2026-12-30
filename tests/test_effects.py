"""Die bewegten Bilder des Visualizers und die Wellenform, die das Oszilloskop zeigt."""

from __future__ import annotations

import array
import math

import pytest

from retro_amp.domain.models import VisualizerMode
from retro_amp.effects import (
    SHADES,
    Effect,
    Fire,
    Mirror,
    Oscilloscope,
    Plasma,
    Starfield,
    Waterfall,
    spread,
)
from retro_amp.infrastructure.spectrum import SpectrumAnalyzer
from retro_amp.widgets.visualizer import Visualizer

ALLE: list[type[Effect]] = [Fire, Mirror, Oscilloscope, Plasma, Starfield, Waterfall]
TAKT = 1 / 12
LAUT = [0.9] * 32
STILL = [0.0] * 32


def _summe(effekt: Effect) -> int:
    return sum(map(sum, effekt.grid))


@pytest.mark.parametrize("art", ALLE)
@pytest.mark.parametrize("masse", [(32, 3), (150, 36), (33, 7), (1, 1)])
def test_raster_haelt_seine_masse(art: type[Effect], masse: tuple[int, int]) -> None:
    effekt = art(*masse)
    for _ in range(20):
        effekt.advance(LAUT, TAKT, True, [5.0, -5.0] * (effekt.width // 2))
    assert len(effekt.grid) == effekt.height
    assert {len(zeile) for zeile in effekt.grid} == {effekt.width}
    assert all(0 <= wert <= SHADES for zeile in effekt.grid for wert in zeile)
    assert _summe(effekt) > 0


@pytest.mark.parametrize("art", ALLE)
def test_klingt_nach_dem_anhalten_aus(art: type[Effect]) -> None:
    effekt = art(60, 12)
    for _ in range(20):
        effekt.advance(LAUT, TAKT, True)
    assert not effekt.is_quiet
    for _ in range(12 * 10):
        effekt.advance(STILL, TAKT, False)
    assert effekt.is_quiet


def test_wasserfall_laeuft_nach_unten() -> None:
    effekt = Waterfall(32, 10)
    effekt.advance(LAUT, TAKT, True)
    for schritt in range(5):
        assert [y for y, zeile in enumerate(effekt.grid) if any(zeile)] == [schritt]
        effekt.advance(STILL, TAKT, True)


def test_bass_beschleunigt_die_sterne() -> None:
    def weg(pegel: list[float]) -> float:
        effekt = Starfield(100, 30)
        vorher = [stern[2] for stern in effekt._stars]
        effekt.advance(pegel, TAKT, True)
        return max(alt - neu[2] for alt, neu in zip(vorher, effekt._stars, strict=True))

    assert weg(LAUT) > 5 * weg(STILL)


def test_spiegel_ist_symmetrisch_mit_dem_bass_innen() -> None:
    effekt = Mirror(32, 10)
    effekt.advance([1.0] * 2 + [0.0] * 30, TAKT, True)
    assert effekt.grid == effekt.grid[::-1]
    assert all(zeile == [0] * 15 + [1, 1] + [0] * 15 for zeile in effekt.grid)
    effekt.advance([i / 32 for i in range(32)], TAKT, True)
    assert all([bool(w) for w in zeile] == [bool(w) for w in zeile[::-1]] for zeile in effekt.grid)


def test_feuer_brennt_dort_wo_die_musik_ist() -> None:
    effekt = Fire(64, 12)
    for _ in range(20):
        effekt.advance([0.9] * 8 + [0.0] * 24, TAKT, True)
    links = sum(sum(zeile[:32]) for zeile in effekt.grid)
    rechts = sum(sum(zeile[32:]) for zeile in effekt.grid)
    assert links > 10 * rechts
    # Funken springen nicht um den Rand herum
    assert not any(zeile[-1] for zeile in effekt.grid)


def test_oszilloskop_zeichnet_ohne_daten_eine_flache_linie() -> None:
    effekt = Oscilloscope(32, 6)
    for _ in range(12):
        effekt.advance(LAUT, TAKT, True)
    assert sum(1 for zeile in effekt.grid if any(zeile)) == 1
    effekt.advance(LAUT, TAKT, True, [math.sin(x / 6) for x in range(64)])
    assert sum(1 for zeile in effekt.grid if any(zeile)) > 15


def test_verteilen_trifft_beide_enden() -> None:
    assert spread([0.0, 1.0], 5) == [0.0, 0.25, 0.5, 0.75, 1.0]
    assert spread([0.5], 3) == [0.5, 0.5, 0.5]
    assert spread([], 2) == [0.0, 0.0]


class TestWellenform:
    @staticmethod
    def _analyse(sekunden: float = 1.0) -> SpectrumAnalyzer:
        analyse = SpectrumAnalyzer()
        analyse._sample_rate = 44100
        analyse._pcm = array.array(
            "h", [int(16384 * math.sin(math.tau * 200 * i / 44100)) for i in range(int(44100 * sekunden))]
        )
        return analyse

    def test_stehender_ton_steht_still(self) -> None:
        analyse = self._analyse()
        bilder = [analyse.get_waveform(stelle, 100) for stelle in (0.1, 0.1013, 0.337)]
        for bild in bilder:
            assert max(bild) == pytest.approx(0.5, abs=0.01)
            assert bild[0] == pytest.approx(0.0, abs=0.03)
            assert bild == pytest.approx(bilder[0], abs=0.05)

    def test_raender_und_fehlende_daten(self) -> None:
        analyse = self._analyse(0.1)
        assert analyse.get_waveform(5.0, 10) == [0.0] * 10
        assert analyse.get_waveform(0.09, 10) == [0.0] * 10
        assert len(analyse.get_waveform(-1.0, 10)) == 10
        assert analyse.get_waveform(0.0, 0) == []
        assert SpectrumAnalyzer().get_waveform(0.0, 10) == []


def test_moduswechsel_beginnt_ein_neues_bild_und_braille_zeigt_die_linie() -> None:
    widget = Visualizer(mode=VisualizerMode.FIRE)
    jetzt = [0.0]
    widget._clock = lambda: jetzt[0]
    widget._active = True
    widget.set_spectrum_source(lambda: LAUT)
    for modus, zeichen in ((VisualizerMode.FIRE, "▀▄█"), (VisualizerMode.OSCILLOSCOPE, "⠒⠤⣀⠉")):
        widget.set_mode(modus)
        assert widget.render().plain.strip() == ""
        for _ in range(15):
            jetzt[0] += TAKT
            widget._tick()
        bild = widget.render().plain
        assert set(bild) & set(zeichen)
        assert {len(zeile) for zeile in bild.split("\n")} == {32}
