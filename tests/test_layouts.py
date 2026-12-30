"""Layouts des Hauptfensters: Vorgaben, Merken der Aenderungen, Bedienung in der App."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from textual.geometry import Region
from textual.pilot import Pilot
from textual.widgets import Input, Static
from textual.widgets._footer import FooterKey
from textual_widgets import ContextMenuScreen, DockPane, DockSplit, pane_ids

from retro_amp import layouts
from retro_amp.app import RetroAmpApp
from retro_amp.screens.layout_name_screen import LayoutNameScreen
from retro_amp.widgets.file_table import FileTable

from .test_review_app import Aufbau, warte

EIGENES = DockSplit.row(layouts.LIST, layouts.FILES)
PLAYER = DockSplit.row(layouts.CONTROLS, layouts.TRANSPORT, first_size=layouts.CONTROLS_WIDTH)

NAMEN = ["Alben/a.mp3", "Alben/b.mp3", "Alben/c.mp3"]


class TestEinstellungen:
    @pytest.mark.parametrize("name", layouts.LAYOUTS)
    def test_vorgaben_nennen_nur_bekannte_bereiche_je_einmal(self, name: str) -> None:
        bereiche = pane_ids(layouts.preset(name))
        assert set(bereiche) <= set(layouts.PANES)
        assert len(bereiche) == len(set(bereiche))
        assert {layouts.FILES, layouts.LIST, layouts.CONTROLS, layouts.TRANSPORT} <= set(bereiche)

    def test_verstellte_groessen_bleiben_in_der_vorlage(self) -> None:
        breiter = DockSplit.column(DockSplit.row(layouts.FILES, layouts.LIST, 0.6), PLAYER, second_size=3)
        werte = layouts.with_change({"layout": "compact", "theme": "x"}, breiter)
        assert (layouts.active_name(werte), layouts.load(werte)) == ("compact", breiter)
        assert layouts.is_changed(werte, "compact") and werte["theme"] == "x"
        assert layouts.load(layouts.with_reset(werte)) == layouts.preset("compact")

    def test_umbau_bleibt_ungespeichert_bis_er_einen_namen_bekommt(self) -> None:
        werte = layouts.with_change({"layout": "compact"}, EIGENES)
        assert (layouts.active_name(werte), layouts.load(werte)) == (layouts.DRAFT, EIGENES)
        assert layouts.draft_of(werte) == "compact"
        for name in layouts.LAYOUTS:
            assert layouts.load({**werte, "layout": name}) == layouts.preset(name)
        assert layouts.load({**werte, "layout": layouts.DRAFT}) == EIGENES
        assert layouts.active_name(layouts.with_reset(werte)) == "compact"

        werte = layouts.with_saved(werte, "Arbeit")
        assert layouts.names(werte) == [*layouts.LAYOUTS, "own:Arbeit"]
        assert (layouts.active_name(werte), layouts.load(werte)) == ("own:Arbeit", EIGENES)

    def test_mehrere_layouts_aendern_umbenennen_loeschen(self) -> None:
        werte: dict[str, Any] = {}
        for name in ("Party", "arbeit", "Nacht"):
            werte = layouts.with_saved(layouts.with_change({**werte, "layout": "standard"}, EIGENES), name)
        assert layouts.own_names(werte) == ["arbeit", "Nacht", "Party"]

        # Ein Umbau laesst das gespeicherte Layout in Ruhe, bis es ueberschrieben wird
        umgebaut = layouts.with_change(werte, layouts.FILES)
        assert layouts.draft_of(umgebaut) == "own:Nacht"
        assert layouts.load({**umgebaut, "layout": "own:Nacht"}) == EIGENES
        assert layouts.load(layouts.with_saved(umgebaut, "Nacht")) == layouts.FILES

        # Neue Groessen gehoeren dagegen gleich dazu
        breiter = DockSplit.row(layouts.LIST, layouts.FILES, 0.7)
        assert layouts.load(layouts.with_change(werte, breiter)) == breiter
        assert layouts.active_name(layouts.with_change(werte, breiter)) == "own:Nacht"

        assert layouts.own_names(layouts.with_saved(werte, "ARBEIT")) == ["ARBEIT", "Nacht", "Party"]
        umbenannt = layouts.with_renamed(werte, "Abend")
        assert (layouts.own_names(umbenannt), layouts.load(umbenannt)) == (["Abend", "arbeit", "Party"], EIGENES)
        ohne = layouts.with_deleted(umbenannt)
        assert (layouts.own_names(ohne), layouts.active_name(ohne)) == (["arbeit", "Party"], "standard")

    def test_eigene_layouts_aus_der_ersten_fassung_bleiben(self) -> None:
        alt = {"layouts": {"own-1": {"split": "row", "first": layouts.LIST, "second": layouts.FILES}}}
        assert layouts.own_names(alt) == ["Layout 1"]
        assert layouts.own_names(layouts.with_deleted({**alt, "layout": "own:Layout 1"})) == []

    @pytest.mark.parametrize(
        ("eingabe", "name"), [("  Mein \t Layout ", "Mein Layout"), ("a\x1b[31m", "a [31m"), ("x" * 90, "x" * 40)]
    )
    def test_namen_werden_bereinigt(self, eingabe: str, name: str) -> None:
        assert layouts.clean_name(eingabe) == name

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
            {"layout": "own:a", "own_layouts": {"a": "pane-fremd", "": "pane-list"}},
            {"layout": "own:a", "own_layouts": [1]},
            {"layout": "draft", "layout_draft_of": "draft"},
            {"layouts": {"standard": "pane-list"}},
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

    async def test_ziehen_speichern_wechseln_und_loeschen(self, isolierte_ablage: Path) -> None:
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
            assert _gespeichert(isolierte_ablage)["layout"] == layouts.DRAFT

            # Der Name enthaelt Buchstaben, die sonst Tasten der App sind, und Markup.
            # ESC in Dialogen beendet das Anpassen nicht nebenbei.
            await _waehle(app, pilot, "save_as")
            await pilot.press("escape")
            await pilot.pause()
            assert not isinstance(app.screen, LayoutNameScreen)
            await _waehle(app, pilot, "save_as")
            await pilot.press(*"flL q", "left_square_bracket", "slash", "b", "right_square_bracket", "enter")
            await pilot.pause()
            assert list(_gespeichert(isolierte_ablage)["own_layouts"]) == ["flL q[/b]"]
            assert _gespeichert(isolierte_ablage)["layouts"] == {}
            assert not app._dock.editing and not app.query_one("#layout-hint").display

            await _waehle(app, pilot, "use:standard")
            assert app._dock.dock_layout == layouts.preset("standard")
            app.action_show_settings()
            await pilot.pause()
            await pilot.press("escape")
            await pilot.pause()
            await _waehle(app, pilot, "own", "use:own:flL q[/b]")
            assert pane_ids(app._dock.dock_layout)[:2] == [layouts.LIST, layouts.FILES]
            await _waehle(app, pilot, "own", "rename")
            app.screen.query_one("#layout-name", Input).value = "Arbeit"
            await pilot.press("enter")
            await pilot.pause()
            assert _gespeichert(isolierte_ablage)["layout"] == "own:Arbeit"
            await _waehle(app, pilot, "own", "delete", "no")
            assert layouts.own_names(_gespeichert(isolierte_ablage)) == ["Arbeit"]
            await _waehle(app, pilot, "own", "delete", "yes")
            assert app._dock.dock_layout == layouts.preset("standard")
            assert _gespeichert(isolierte_ablage)["own_layouts"] == {}

    async def test_vergebener_name_wird_vor_dem_speichern_gemeldet(self, isolierte_ablage: Path) -> None:
        app = Aufbau(isolierte_ablage, NAMEN).app
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            app._save_layout("Arbeit")
            for ersetzen in (True, False):
                ergebnis: list[str | None] = []
                app.push_screen(LayoutNameScreen("Titel", "", ["Arbeit"], may_replace=ersetzen), ergebnis.append)
                await pilot.pause()
                assert app.screen.query_one("#btn-save").disabled
                await pilot.press("enter")
                await pilot.press(*"arbeit")
                await pilot.pause()
                assert str(app.screen.query_one("#name-hint", Static).content)
                await pilot.press("enter")
                await pilot.pause()
                assert ergebnis == (["arbeit"] if ersetzen else [])

    @pytest.mark.parametrize("stil", ["function_keys", "classic"])
    async def test_layout_ist_im_footer_zu_sehen(self, isolierte_ablage: Path, stil: str) -> None:
        ablage = isolierte_ablage / ".retro-amp"
        ablage.mkdir(exist_ok=True)
        (ablage / "settings.json").write_text(json.dumps({"keymap_style": stil}), encoding="utf-8")
        app = Aufbau(isolierte_ablage, NAMEN).app
        async with app.run_test(size=(120, 30)) as pilot:
            await pilot.pause()

            def eintrag() -> list[FooterKey]:
                return [k for k in app.query(FooterKey) if k.action.endswith("show_layout") and k.region.width]

            await warte(pilot, lambda: bool(eintrag()))
            assert eintrag()[0].key_display == "Shift+L"
            assert eintrag()[0].region.right <= 120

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
