"""Layouts des Hauptfensters: Vorgaben, Merken der Aenderungen, Bedienung in der App."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from textual.geometry import Region
from textual.pilot import Pilot
from textual_widgets import ContextMenuScreen, DockPane, DockSplit, pane_ids

from retro_amp import layouts
from retro_amp.app import RetroAmpApp
from retro_amp.widgets.file_table import FileTable

from .test_review_app import Aufbau

NAMEN = ["Alben/a.mp3", "Alben/b.mp3", "Alben/c.mp3"]


class TestEinstellungen:
    @pytest.mark.parametrize("name", layouts.LAYOUTS)
    def test_vorgaben_nennen_nur_bekannte_bereiche_je_einmal(self, name: str) -> None:
        bereiche = pane_ids(layouts.preset(name))
        assert set(bereiche) <= set(layouts.PANES)
        assert len(bereiche) == len(set(bereiche))
        assert {layouts.FILES, layouts.LIST, layouts.CONTROLS, layouts.TRANSPORT} <= set(bereiche)

    def test_jedes_layout_merkt_sich_seine_aenderung(self) -> None:
        eigenes = DockSplit.row(layouts.LIST, layouts.FILES)
        werte = layouts.with_change({"layout": "compact", "theme": "x"}, eigenes)
        assert layouts.load(werte) == eigenes
        assert layouts.load({**werte, "layout": "standard"}) == layouts.preset("standard")
        assert layouts.is_changed(werte, "compact") and not layouts.is_changed(werte, "standard")
        assert werte["theme"] == "x"

    def test_zuruecksetzen_trifft_nur_das_aktive(self) -> None:
        eigenes = DockSplit.row(layouts.LIST, layouts.FILES)
        werte = layouts.with_change(
            layouts.with_change({"layout": "compact"}, eigenes) | {"layout": "standard"}, eigenes
        )
        werte = layouts.with_reset(werte)
        assert layouts.load(werte) == layouts.preset("standard")
        assert layouts.load({**werte, "layout": "compact"}) == eigenes

    def test_groessen_aus_alten_versionen_gelten_weiter(self) -> None:
        alt: dict[str, Any] = {"pane_sizes": {"left-panel": 44, "file-table": 12}}
        oben = layouts.load(alt).first  # type: ignore[union-attr]
        assert isinstance(oben, DockSplit) and isinstance(oben.second, DockSplit)
        assert (oben.first_size, oben.second.first_size) == (44, 12)
        assert layouts.load(layouts.with_reset(alt)) == layouts.preset("standard")

    @pytest.mark.parametrize(
        "werte",
        [
            {"layout": "gibt-es-nicht"},
            {"layout": 7, "layouts": [1]},
            {"layouts": {"standard": {"split": "row"}}},
            {"layouts": {"standard": "pane-fremd"}},
            {"pane_sizes": {"left-panel": "breit", "file-table": -4}},
            {"pane_sizes": 3},
        ],
    )
    def test_kaputte_einstellungen_ergeben_das_standardlayout(self, werte: dict[str, Any]) -> None:
        assert layouts.load(werte) == layouts.preset("standard")


async def _waehle(app: RetroAmpApp, pilot: Pilot[Any], *eintraege: str) -> None:
    """Oeffnet das Layout-Menue und geht die Eintraege nacheinander durch."""
    app.set_focus(None)
    await pilot.press("L")
    for eintrag in eintraege:
        await pilot.pause()
        menue = app.screen
        assert isinstance(menue, ContextMenuScreen)
        assert eintrag in [item.id for item in menue._items if item.enabled]
        menue.dismiss(eintrag)
    await pilot.pause()


def _gespeichert(heim: Path) -> dict[str, Any]:
    daten: dict[str, Any] = json.loads((heim / ".retro-amp" / "settings.json").read_text(encoding="utf-8"))
    return daten


class TestApp:
    async def test_wechsel_behaelt_auswahl_und_ueberlebt_den_neustart(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        async with aufbau.app.run_test(size=(140, 40)) as pilot:
            await aufbau.oeffne(pilot, "Alben", 3)
            tabelle = aufbau.app.query_one("#file-table", FileTable)
            await _waehle(aufbau.app, pilot, "use:compact")
            assert aufbau.app.query_one("#file-table", FileTable) is tabelle
            assert not aufbau.app.query_one("#pane-visualizer").display
            assert len(aufbau.app._current_tracks) == 3
        assert _gespeichert(isolierte_ablage)["layout"] == "compact"

        zweite = Aufbau(isolierte_ablage, NAMEN)
        async with zweite.app.run_test(size=(140, 40)):
            assert pane_ids(zweite.app._dock.dock_layout) == pane_ids(layouts.preset("compact"))

    async def test_ziehen_wird_gespeichert_und_laesst_sich_zuruecksetzen(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        app = aufbau.app
        async with app.run_test(size=(140, 40)) as pilot:
            await aufbau.oeffne(pilot, "Alben", 3)
            await _waehle(app, pilot, "edit")
            assert app.query_one("#layout-hint").display
            griff = app.query_one("#pane-files DockTitle").region
            ziel = app.query_one("#pane-list").region
            stelle = (ziel.right - 3, ziel.y + ziel.height // 2)
            await pilot.mouse_down(offset=(griff.x + 3, griff.y))
            await pilot.hover(offset=stelle)
            await pilot.mouse_up(offset=stelle)
            await pilot.pause()
            assert pane_ids(app._dock.dock_layout)[:2] == [layouts.LIST, layouts.FILES]
            assert "standard" in _gespeichert(isolierte_ablage)["layouts"]
            await pilot.press("escape")
            assert not app._dock.editing and not app.query_one("#layout-hint").display
            await _waehle(app, pilot, "reset")
            assert app._dock.dock_layout == layouts.preset("standard")
            assert _gespeichert(isolierte_ablage)["layouts"] == {}

    async def test_alles_geht_auch_ueber_das_menue(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        app = aufbau.app
        async with app.run_test(size=(180, 40)) as pilot:
            await aufbau.oeffne(pilot, "Alben", 3)
            await _waehle(app, pilot, "panes", layouts.FILES, "to:right")
            assert app.query_one("#pane-files").region.right == 180
            await _waehle(app, pilot, "panes", layouts.LIST, "swap", layouts.DETAILS)
            assert app.query_one("#pane-details").region.y < app.query_one("#pane-list").region.y
            breite = app.query_one("#pane-files").region.width
            await _waehle(app, pilot, "panes", layouts.FILES, "grow", "grow")
            await pilot.press("escape")
            await pilot.pause()
            assert app.query_one("#pane-files").region.width == breite + 4
            await _waehle(app, pilot, "panes", layouts.VISUALIZER, "hide")
            assert not app.query_one("#pane-visualizer").display
            await _waehle(app, pilot, "panes", layouts.VISUALIZER)
            assert app.query_one("#pane-visualizer").display

    async def test_ausblenden_nimmt_den_fokus_mit(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        async with aufbau.app.run_test(size=(140, 40)) as pilot:
            await aufbau.oeffne(pilot, "Alben", 3)
            aufbau.app.query_one("#folder-browser").focus()
            await pilot.pause()
            aufbau.app._dock.hide_pane(layouts.FILES)
            await pilot.pause()
            assert aufbau.app.focused is None or aufbau.app.focused.is_on_screen
            aufbau.app._play_track(aufbau.app._current_tracks[0])
            await pilot.press("space")
            assert aufbau.app._player_service.state.is_paused

    @pytest.mark.parametrize("groesse", [(140, 40), (80, 24), (40, 12)])
    async def test_kein_layout_bricht_in_kleinen_fenstern(
        self, isolierte_ablage: Path, groesse: tuple[int, int]
    ) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        app = aufbau.app
        async with app.run_test(size=groesse) as pilot:
            await aufbau.oeffne(pilot, "Alben", 3)
            for name in layouts.LAYOUTS:
                app._use_layout(name)
                await pilot.pause()
                flaeche = app._dock.region
                for pane in app._dock.query(DockPane):
                    assert not pane.display or flaeche.contains_region(pane.region) or pane.region == Region()

    @pytest.mark.parametrize("breite", [100, 80])
    async def test_bedienfeld_bricht_in_schmalen_fenstern_nicht_um(self, isolierte_ablage: Path, breite: int) -> None:
        app = Aufbau(isolierte_ablage, NAMEN).app
        async with app.run_test(size=(breite, 30)) as pilot:
            await pilot.pause()
            bedienfeld = app.query_one("#control-panel")
            assert bedienfeld.region.size == (layouts.CONTROLS_WIDTH, layouts.BAR_HEIGHT)
            if breite == 100:
                assert app.query_one("#pane-controls").region.width == layouts.CONTROLS_WIDTH
