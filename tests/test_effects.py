"""Die bewegten Bilder des Visualizers und die Wellenform, die das Oszilloskop zeigt."""

from __future__ import annotations

import array
import math

import pytest
from textual.app import App, ComposeResult
from textual.screen import ModalScreen, Screen

from retro_amp.domain.models import VisualizerMode
from retro_amp.effects import (
    SHADES,
    Effect,
    Fire,
    Groove,
    Mirror,
    Oscilloscope,
    Plasma,
    Ridges,
    Starfield,
    spread,
)
from retro_amp.infrastructure.spectrum import SpectrumAnalyzer
from retro_amp.widgets.visualizer import Visualizer

ALLE: list[type[Effect]] = [Fire, Mirror, Oscilloscope, Plasma, Ridges, Starfield]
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


def _lied(sekunden: float = 8.0, fps: int = 20) -> list[tuple[list[float], bool]]:
    """Leise Musik mit zwei Schlaegen je Sekunde, Pegel wie bei einer echten Ballade."""
    bilder = []
    for i in range(int(sekunden * fps)):
        seit = i % (fps // 2)
        schlag = 0.15 * math.exp(-seit / 3)
        bilder.append(([0.12 + schlag] * 12 + [0.02 + schlag / 2] * 12 + [0.0] * 8, seit == 0))
    return bilder


def test_groove_findet_jeden_schlag_und_nur_den() -> None:
    groove = Groove()
    treffer = []
    for i, (baender, schlag) in enumerate(_lied()):
        groove.update(baender, 1 / 20)
        if i > 20:
            treffer.append((groove.hit, schlag))
    assert [hit for hit, _ in treffer] == [schlag for _, schlag in treffer]


def test_groove_streckt_leise_musik_und_fuellt_die_breite() -> None:
    groove = Groove()
    verlauf = []
    for baender, _ in _lied():
        groove.update(baender, 1 / 20)
        verlauf.append(groove.energy)
    spaeter = verlauf[60:]
    # Roh schwankt der Mittelwert nur um etwa 0.08
    assert max(spaeter) - min(spaeter) > 0.3
    # Die obersten acht Baender sind leer, das Bild soll trotzdem voll sein
    groove.update(_lied()[0][0], 1 / 20)
    assert groove.levels[-1] > 0


def test_groove_macht_aus_stille_kein_signal() -> None:
    groove = Groove()
    for _ in range(100):
        groove.update(STILL, 1 / 20)
        assert not groove.hit
    assert groove.energy == groove.beat == 0.0


@pytest.mark.parametrize("art", [Mirror, Plasma, Starfield])
@pytest.mark.parametrize("masse", [(32, 3), (120, 30)])
def test_schlag_ist_im_bild_zu_sehen(art: type[Effect], masse: tuple[int, int]) -> None:
    """Direkt nach dem Schlag muss sich deutlich mehr tun als kurz vor dem naechsten."""
    effekt = art(*masse)
    vorher = effekt.grid
    nach_schlag, vor_schlag = 0, 0
    for i, (baender, _) in enumerate(_lied(12)):
        effekt.advance(baender, 1 / 20, True)
        bewegung = sum(abs(a - b) for x, y in zip(effekt.grid, vorher, strict=True) for a, b in zip(x, y, strict=True))
        vorher = [list(zeile) for zeile in effekt.grid]
        if i > 40:
            nach_schlag += bewegung if i % 10 in (0, 1, 2) else 0
            vor_schlag += bewegung if i % 10 in (7, 8, 9) else 0
    assert nach_schlag > 1.5 * vor_schlag


def test_spiegel_ist_symmetrisch_und_laeuft_nach_aussen() -> None:
    effekt = Mirror(64, 12)
    raender = []
    for i in range(30):
        effekt.advance([0.6] * 32 if i == 1 else STILL, 1 / 20, True)
        assert effekt.grid == effekt.grid[::-1] == [zeile[::-1] for zeile in effekt.grid]
        besetzt = [x for x in range(effekt.width) if any(zeile[x] for zeile in effekt.grid)]
        raender.append(max(besetzt, default=0))
    assert raender[1] < raender[8] < raender[20]


def test_gebirge_verdeckt_hintere_linien() -> None:
    effekt = Ridges(100, 30)
    for _ in range(60):
        effekt.advance(LAUT, 1 / 20, True)
    # Vorne steht der Berg in der Mitte hoch, darunter ist nichts mehr zu sehen
    mitte = [zeile[effekt.width // 2] for zeile in effekt.grid]
    unten = max(y for y, wert in enumerate(mitte) if wert)
    assert unten < effekt.height - 1 - effekt.height // 8


def test_stern_explodiert_genau_beim_schlag() -> None:
    effekt = Starfield(64, 12)
    for i, (baender, schlag) in enumerate(_lied()):
        effekt.advance(baender, 1 / 20, True)
        if i > 20:
            assert any(alter < 0.1 for _, _, _, alter, _ in effekt._blasts) == schlag
    # Ohne Musik verglueht alles
    for _ in range(40):
        effekt.advance(STILL, 1 / 20, True)
    assert not effekt._blasts and not effekt._comets


def test_feuer_wirft_funken_beim_schlag() -> None:
    effekt = Fire(64, 12)
    anzahl = []
    for baender, schlag in _lied():
        effekt.advance(baender, 1 / 20, True)
        if schlag:
            anzahl.append(len(effekt._sparks))
    assert min(anzahl[2:]) >= 2
    for _ in range(40):
        effekt.advance(STILL, 1 / 20, True)
    assert not effekt._sparks


def test_oszilloskop_zeichnet_ohne_daten_eine_flache_linie() -> None:
    effekt = Oscilloscope(32, 6)
    for _ in range(12):
        effekt.advance(LAUT, TAKT, True)
    assert sum(1 for zeile in effekt.grid if any(zeile)) == 1
    effekt.advance(LAUT, TAKT, True, [math.sin(x / 6) for x in range(64)])
    assert sum(1 for zeile in effekt.grid if any(zeile)) > 15
    # Der Ausschlag leuchtet heller als die Mitte
    assert max(effekt.grid[1]) > max(effekt.grid[effekt.height // 2])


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


class _NurVisualizer(App[None]):
    def compose(self) -> ComposeResult:
        yield Visualizer(mode=VisualizerMode.FIRE)


@pytest.mark.parametrize("modus", [VisualizerMode.FIRE, VisualizerMode.STARFIELD, VisualizerMode.PLASMA])
async def test_bildzeilen_entsprechen_dem_text(modus: VisualizerMode) -> None:
    """Der schnelle Weg an Textual vorbei muss dasselbe zeigen wie render()."""
    app = _NurVisualizer()
    async with app.run_test(size=(50, 6)) as pilot:
        widget = app.query_one(Visualizer)
        widget.set_mode(modus)
        widget.set_spectrum_source(lambda: LAUT)
        widget._active = True
        for _ in range(12):
            widget._tick()
        await pilot.pause()
        zeilen = widget.render().split("\n")
        for y, zeile in enumerate(zeilen):
            streifen = widget.render_line(y)
            assert streifen.cell_length == widget.content_size.width
            assert streifen.text.rstrip() == zeile.plain.rstrip()
            erwartet = {str(s.style).split(" on ")[0] for s in zeile.spans if zeile.plain[s.start : s.end].strip()}
            farben = {str(s.style.color.name) for s in streifen if s.style and s.style.color and s.text.strip()}
            assert erwartet <= farben


async def test_verdeckt_ruht_unter_einem_dialog_laeuft_es_weiter() -> None:
    app = _NurVisualizer()
    async with app.run_test(size=(50, 6)) as pilot:
        widget = app.query_one(Visualizer)
        app.push_screen(ModalScreen())
        await pilot.pause()
        assert not widget._is_covered
        app.push_screen(Screen())
        await pilot.pause()
        assert widget._is_covered
        app.pop_screen()
        await pilot.pause()
        assert not widget._is_covered
