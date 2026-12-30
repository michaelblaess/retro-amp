"""Einschlaf-Timer, Vollbild, M3U und Lautstaerkeangleich in der laufenden App."""

from __future__ import annotations

from pathlib import Path

import pytest
from textual.pilot import Pilot
from textual_widgets import ContextMenuScreen

from retro_amp.domain.models import RepeatMode, VisualizerMode, VolumeLeveling
from retro_amp.infrastructure.m3u import read_m3u
from retro_amp.screens.m3u_screen import M3uScreen
from retro_amp.screens.visualizer_screen import VisualizerScreen
from retro_amp.services.sleep_timer import SleepTimer
from retro_amp.widgets.playlist_tree import PlaylistTree
from retro_amp.widgets.visualizer import Visualizer

from .test_review_app import Aufbau, warte

NAMEN = ["Alben/a.mp3", "Alben/b.mp3", "Alben/c.mp3"]


def _zu_ende(aufbau: Aufbau) -> None:
    aufbau.app._player_service.stop()
    aufbau.app._on_track_finished()


async def _start(aufbau: Aufbau, pilot: Pilot[object], nummer: int = 0) -> None:
    await aufbau.oeffne(pilot, "Alben", 3)
    aufbau.app._play_track(aufbau.app._current_tracks[nummer])


def _eintraege(aufbau: Aufbau) -> list[str]:
    schirm = aufbau.app.screen
    assert isinstance(schirm, ContextMenuScreen)
    return [eintrag.id for eintrag in schirm._items if eintrag.id]


class TestEinschlafTimer:
    async def test_pausiert_nach_ablauf_und_spielt_weiter(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        uhr = [1000.0]
        async with aufbau.app.run_test() as pilot:
            await _start(aufbau, pilot)
            aufbau.app._sleep_timer = SleepTimer(clock=lambda: uhr[0])
            aufbau.app._on_sleep_chosen("15")
            uhr[0] += 15 * 60 - 1
            aufbau.app._tick_position()
            assert aufbau.app._player_service.state.is_playing
            assert aufbau.app._sleep_timer.minutes_left == 1
            assert aufbau.app._queue_hint()[1] == "zZ1"
            uhr[0] += 1
            aufbau.app._tick_position()
            assert aufbau.app._player_service.state.is_paused
            assert not aufbau.app._sleep_timer.is_active
            aufbau.app.action_toggle_pause()
            aufbau.app._tick_position()
            assert aufbau.app._player_service.state.is_playing

    async def test_nach_dem_titel_und_dann_der_naechste(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        async with aufbau.app.run_test() as pilot:
            await _start(aufbau, pilot)
            aufbau.app._on_sleep_chosen("track")
            _zu_ende(aufbau)
            assert aufbau.laeuft == "a.mp3"
            assert aufbau.app._player_service.state.is_stopped
            aufbau.app.action_toggle_pause()
            assert aufbau.laeuft == "b.mp3"
            _zu_ende(aufbau)
            assert aufbau.laeuft == "c.mp3"

    async def test_leertaste_wirkt_auch_am_ende_des_ordners(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        async with aufbau.app.run_test() as pilot:
            await _start(aufbau, pilot, 2)
            aufbau.app._on_sleep_chosen("track")
            _zu_ende(aufbau)
            aufbau.app.action_toggle_pause()
            assert aufbau.app._player_service.state.is_playing

    async def test_titel_wiederholen_gilt_danach_noch(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        async with aufbau.app.run_test() as pilot:
            await _start(aufbau, pilot)
            aufbau.app._repeat_mode = RepeatMode.ONE
            aufbau.app._on_sleep_chosen("track")
            _zu_ende(aufbau)
            aufbau.app.action_toggle_pause()
            assert aufbau.laeuft == "a.mp3"

    async def test_taste_und_menue(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        async with aufbau.app.run_test(size=(120, 40)) as pilot:
            await _start(aufbau, pilot)
            await pilot.press("e")
            await pilot.pause()
            assert _eintraege(aufbau) == ["15", "30", "45", "60", "90", "track", "off"]
            await pilot.press("enter")
            await pilot.pause()
            assert aufbau.app._sleep_timer.minutes_left == 15
            await pilot.click("#transport", button=3)
            await pilot.pause()
            assert _eintraege(aufbau) == ["show_queue", "sleep_timer", "leveling", "fullscreen", "layout"]


class TestVollbild:
    async def test_taste_oeffnet_und_schliesst(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        async with aufbau.app.run_test(size=(120, 40)) as pilot:
            await _start(aufbau, pilot)
            for taste in ("V", "escape"):
                await pilot.press("V")
                await pilot.pause()
                assert isinstance(aufbau.app.screen, VisualizerScreen)
                await pilot.press(taste)
                await pilot.pause()
                assert len(aufbau.app.screen_stack) == 1

    async def test_player_tasten_wirken_listentasten_nicht(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        async with aufbau.app.run_test(size=(120, 40)) as pilot:
            await _start(aufbau, pilot)
            await pilot.press("V")
            await pilot.pause()
            await pilot.press("space")
            assert aufbau.app._player_service.state.is_paused
            await pilot.press("space")
            assert aufbau.app._player_service.state.is_playing
            assert aufbau.app.check_action("next_track", ()) is True
            assert aufbau.app.check_action("delete_file", ()) is None
            assert aufbau.app.check_action("enqueue", ()) is None
            titel = aufbau.app.screen.query_one("#fullscreen-title")
            aufbau.app.action_next_track()
            aufbau.app._update_transport()
            await pilot.pause()
            assert "b" in str(titel.render())

    @pytest.mark.parametrize("modus", list(VisualizerMode))
    @pytest.mark.parametrize("groesse", [(120, 40), (60, 15), (30, 8)])
    async def test_jeder_modus_fuellt_den_platz(
        self, isolierte_ablage: Path, modus: VisualizerMode, groesse: tuple[int, int]
    ) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        async with aufbau.app.run_test(size=groesse) as pilot:
            await _start(aufbau, pilot)
            aufbau.app.action_toggle_fullscreen()
            await pilot.pause()
            schirm = aufbau.app.screen
            assert isinstance(schirm, VisualizerScreen)
            schirm.visualizer.set_mode(modus)
            schirm.visualizer.set_spectrum_source(lambda: [0.9] * schirm.visualizer.NUM_BARS)
            await pilot.pause(0.2)
            zeilen = schirm.visualizer.render().plain.split("\n")
            assert len(zeilen) == schirm.visualizer.rows
            if groesse[0] >= 60:
                assert max(map(len, zeilen)) <= schirm.visualizer.content_size.width

    async def test_modus_aus_dem_vollbild_gilt_fuer_beide(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        async with aufbau.app.run_test(size=(120, 40)) as pilot:
            await _start(aufbau, pilot)
            await pilot.press("V")
            await pilot.pause()
            await pilot.click("#fullscreen-visualizer", button=3)
            await pilot.pause()
            assert "fullscreen" in _eintraege(aufbau)
            aufbau.app.screen.dismiss(VisualizerMode.LCD.value)
            await pilot.pause()
            klein = aufbau.app.query_one("#visualizer", Visualizer)
            assert klein.mode is VisualizerMode.LCD
            vollbild = aufbau.app.screen
            assert isinstance(vollbild, VisualizerScreen)
            assert vollbild.visualizer.mode is VisualizerMode.LCD


class TestM3u:
    async def test_export_und_import_ueber_das_menue(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        app = aufbau.app
        async with app.run_test(size=(120, 45)) as pilot:
            pfade = [aufbau.musik / name for name in ("Alben/c.mp3", "Alben/a.mp3")]
            for pfad in pfade:
                app._playlist_service.add_to_playlist("Mix", pfad)
            app._refresh_playlist_tree()
            app._m3u_playlist = "Mix"
            app._on_m3u_action("m3u_export")
            await pilot.pause()
            assert isinstance(app.screen, M3uScreen)
            await pilot.press("enter")
            ziel = aufbau.musik / "Mix.m3u8"
            await warte(pilot, ziel.exists)
            assert read_m3u(ziel).paths == pfade

            # Ein zweites Mal: vorhandene Dateien bleiben, der Dialog auch
            app._on_m3u_action("m3u_export")
            await pilot.pause()
            await pilot.press("enter")
            await pilot.pause()
            assert isinstance(app.screen, M3uScreen)
            await pilot.press("escape")
            await pilot.pause()

            app._on_m3u_import(ziel)
            await warte(pilot, lambda: "Mix (2)" in app._playlist_service.list_playlists())
            assert app._playlist_service.load_playlist_tracks("Mix (2)") == pfade

    async def test_taste_exportiert_die_markierte_playlist(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        app = aufbau.app
        async with app.run_test(size=(120, 45)) as pilot:
            app._playlist_service.add_to_playlist("Mix", aufbau.musik / NAMEN[0])
            app._refresh_playlist_tree()
            app.query_one("#left-tabs").active = "tab-playlists"  # type: ignore[attr-defined]
            baum = app.query_one("#playlist-tree", PlaylistTree)
            await pilot.pause()
            baum.focus()
            baum.move_cursor(baum.root.children[0])
            await pilot.pause()
            await pilot.press("m")
            await pilot.pause()
            assert _eintraege(aufbau) == ["m3u_import", "m3u_export"]
            assert app._m3u_playlist == "Mix"


async def test_angleich_wird_gemerkt_und_wirkt(isolierte_ablage: Path) -> None:
    aufbau = Aufbau(isolierte_ablage, NAMEN)
    async with aufbau.app.run_test():
        aufbau.app._on_leveling_chosen("album")
        assert aufbau.app._player_service._leveling is VolumeLeveling.ALBUM
        assert aufbau.app._settings_store.load()["volume_leveling"] == "album"
