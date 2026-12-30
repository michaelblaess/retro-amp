"""Warteschlange: eingereihte Titel zuerst, danach geht es an der alten Stelle weiter."""

from __future__ import annotations

from pathlib import Path

import pytest
from textual.pilot import Pilot
from textual_widgets import ContextMenuScreen

from retro_amp.domain.models import AudioTrack, RepeatMode
from retro_amp.screens.queue_screen import QueueScreen
from retro_amp.services.up_next_service import UpNextService
from retro_amp.widgets.favorites_tree import FavoritesTree
from retro_amp.widgets.file_table import FileDataTable, FileTable

from .test_review_app import Aufbau, warte

NAMEN = ["Alben/a.mp3", "Alben/b.mp3", "Alben/c.mp3", "Singles/x.mp3", "Singles/y.mp3"]


def _titel(aufbau: Aufbau, name: str) -> AudioTrack:
    return AudioTrack(path=aufbau.musik / name)


def _zu_ende(aufbau: Aufbau) -> None:
    """Laesst den laufenden Titel auslaufen."""
    aufbau.app._player_service.stop()
    aufbau.app._on_track_finished()


async def _alben_offen(aufbau: Aufbau, pilot: Pilot[object], start: int = 0) -> None:
    await aufbau.oeffne(pilot, "Alben", 3)
    aufbau.app._play_track(aufbau.app._current_tracks[start])


class TestReihenfolge:
    async def test_eingereihte_zuerst_dann_weiter_im_ordner(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        async with aufbau.app.run_test() as pilot:
            await _alben_offen(aufbau, pilot)
            aufbau.app._enqueue_paths([aufbau.musik / "Singles/x.mp3"])
            aufbau.app._enqueue_paths([aufbau.musik / "Singles/y.mp3"])
            gespielt = [aufbau.laeuft]
            for _ in range(4):
                _zu_ende(aufbau)
                gespielt.append(aufbau.laeuft)
            assert gespielt == ["a.mp3", "x.mp3", "y.mp3", "b.mp3", "c.mp3"]

    async def test_weiter_taste_geht_denselben_weg(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        async with aufbau.app.run_test() as pilot:
            await _alben_offen(aufbau, pilot)
            aufbau.app._up_next.add([_titel(aufbau, "Singles/x.mp3")])
            aufbau.app.action_next_track()
            assert aufbau.laeuft == "x.mp3"
            aufbau.app.action_next_track()
            assert aufbau.laeuft == "b.mp3"

    async def test_zurueck_fuehrt_zum_titel_davor(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        async with aufbau.app.run_test() as pilot:
            await _alben_offen(aufbau, pilot, 1)
            aufbau.app._up_next.add([_titel(aufbau, "Singles/x.mp3")])
            aufbau.app.action_next_track()
            aufbau.app.action_previous_track()
            assert aufbau.laeuft == "b.mp3"
            aufbau.app.action_next_track()
            assert aufbau.laeuft == "c.mp3"

    async def test_weiter_am_ende_laesst_den_eingereihten_laufen(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        async with aufbau.app.run_test() as pilot:
            await _alben_offen(aufbau, pilot, 2)
            aufbau.app._up_next.add([_titel(aufbau, "Singles/x.mp3")])
            aufbau.app.action_next_track()
            aufbau.app.action_next_track()
            assert aufbau.laeuft == "x.mp3"
            assert aufbau.app._player_service.state.is_playing
            aufbau.app.action_previous_track()
            assert aufbau.laeuft == "c.mp3"

    async def test_playlist_geht_danach_weiter(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        async with aufbau.app.run_test():
            for name in ("Alben/c.mp3", "Alben/a.mp3"):
                aufbau.app._playlist_service.add_to_playlist("Mix", aufbau.musik / name)
            aufbau.app._refresh_playlist_tree()
            aufbau.app._play_playlist("Mix")
            aufbau.app._up_next.add([_titel(aufbau, "Singles/x.mp3")])
            _zu_ende(aufbau)
            assert aufbau.laeuft == "x.mp3"
            _zu_ende(aufbau)
            assert aufbau.laeuft == "a.mp3"
            assert aufbau.app._active_queue() is not None

    async def test_ordnerwechsel_waehrenddessen_verliert_die_stelle_nicht(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        async with aufbau.app.run_test() as pilot:
            await _alben_offen(aufbau, pilot)
            aufbau.app._up_next.add([_titel(aufbau, "Singles/x.mp3")])
            _zu_ende(aufbau)
            await aufbau.oeffne(pilot, "Singles", 2)
            assert aufbau.laeuft == "x.mp3"
            _zu_ende(aufbau)
            assert aufbau.laeuft == "b.mp3"

    async def test_wiederholen_gilt_dem_titel_von_vorher(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        async with aufbau.app.run_test() as pilot:
            await _alben_offen(aufbau, pilot)
            aufbau.app._repeat_mode = RepeatMode.ONE
            aufbau.app._up_next.add([_titel(aufbau, "Singles/x.mp3")])
            gespielt = []
            for _ in range(3):
                _zu_ende(aufbau)
                gespielt.append(aufbau.laeuft)
            assert gespielt == ["x.mp3", "a.mp3", "a.mp3"]

    async def test_ohne_laufenden_titel_startet_play_die_warteschlange(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        async with aufbau.app.run_test():
            aufbau.app._up_next.add([_titel(aufbau, "Singles/x.mp3")])
            aufbau.app.action_toggle_pause()
            assert aufbau.laeuft == "x.mp3"
            _zu_ende(aufbau)
            assert aufbau.app._player_service.state.is_stopped

    async def test_stop_und_play_behalten_die_rueckkehr(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        async with aufbau.app.run_test() as pilot:
            await _alben_offen(aufbau, pilot)
            aufbau.app._up_next.add([_titel(aufbau, "Singles/x.mp3")])
            aufbau.app.action_next_track()
            aufbau.app.action_stop()
            aufbau.app.action_toggle_pause()
            assert aufbau.laeuft == "x.mp3"
            _zu_ende(aufbau)
            assert aufbau.laeuft == "b.mp3"

    async def test_defekte_und_fehlende_eintraege_halten_nicht_auf(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, [*NAMEN, "Singles/defekt.mp3"])
        async with aufbau.app.run_test() as pilot:
            await _alben_offen(aufbau, pilot)
            aufbau.app._up_next.add([_titel(aufbau, "Singles/weg.mp3"), _titel(aufbau, "Singles/defekt.mp3")])
            _zu_ende(aufbau)
            assert aufbau.laeuft == "b.mp3"
            assert aufbau.app._player_service.state.is_playing

    async def test_umbenennen_zieht_wartende_titel_nach(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        async with aufbau.app.run_test():
            aufbau.app._up_next.add([_titel(aufbau, "Singles/x.mp3")])
            aufbau.app._follow_rename(aufbau.musik / "Singles", aufbau.musik / "Neu")
            assert aufbau.app._up_next.tracks[0].path == aufbau.musik / "Neu/x.mp3"


class TestBedienung:
    async def test_tasten_reihen_ein_und_oeffnen_den_dialog(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        async with aufbau.app.run_test(size=(140, 45)) as pilot:
            await aufbau.oeffne(pilot, "Alben", 3)
            aufbau.app.query_one("#file-table FileDataTable", FileDataTable).focus()
            await pilot.press("down", "a", "A")
            await pilot.pause()
            assert [track.path.name for track in aufbau.app._up_next.tracks] == ["b.mp3"]
            assert isinstance(aufbau.app.screen, QueueScreen)
            await pilot.press("A")
            await pilot.pause()
            assert not isinstance(aufbau.app.screen, QueueScreen)

    async def test_gruppe_im_favoriten_baum(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        async with aufbau.app.run_test(size=(140, 45)) as pilot:
            for name in ("Alben/a.mp3", "Singles/x.mp3"):
                aufbau.app._playlist_service.add_to_favorites(aufbau.musik / name)
            await pilot.pause(0.2)
            aufbau.app.query_one("#left-tabs").active = "tab-favorites"  # type: ignore[attr-defined]
            baum = aufbau.app.query_one("#favorites-tree", FavoritesTree)
            # Der Reiterwechsel laedt den Baum neu und gibt ihm danach den Fokus
            await warte(pilot, lambda: aufbau.app.focused is baum)
            await pilot.pause()
            baum.move_cursor(baum.root)
            aufbau.app.action_enqueue()
            await warte(pilot, lambda: len(aufbau.app._up_next) == 2)

    @pytest.mark.parametrize("ziel", ["datei", "ordner", "tabelle", "favorit", "verlauf", "suche", "playlist"])
    async def test_jedes_kontextmenue_kann_einreihen(self, isolierte_ablage: Path, ziel: str) -> None:
        """Alles, was eine Taste hat, geht auch per Rechtsklick."""
        from retro_amp.widgets.folder_browser import FolderBrowser
        from retro_amp.widgets.history_tree import HistoryTree
        from retro_amp.widgets.playlist_tree import PlaylistTree
        from retro_amp.widgets.search_tree import SearchTree

        aufbau = Aufbau(isolierte_ablage, NAMEN)
        app, datei = aufbau.app, aufbau.musik / "Alben/a.mp3"
        async with app.run_test(size=(140, 45)) as pilot:
            if ziel in ("datei", "ordner"):
                pfad = datei if ziel == "datei" else datei.parent
                app.on_folder_browser_context_menu_requested(
                    FolderBrowser.ContextMenuRequested(pfad, ziel == "ordner", False, (1, 1))
                )
            elif ziel == "tabelle":
                app.on_file_table_context_menu_requested(FileTable.ContextMenuRequested(AudioTrack(path=datei), (1, 1)))
            else:
                klasse, kennung, melden = {
                    "favorit": (FavoritesTree, "#favorites-tree", app.on_favorites_tree_context_menu_requested),
                    "verlauf": (HistoryTree, "#history-tree", app.on_history_tree_context_menu_requested),
                    "suche": (SearchTree, "#search-tree", app.on_search_tree_context_menu_requested),
                    "playlist": (PlaylistTree, "#playlist-tree", app.on_playlist_tree_context_menu_requested),
                }[ziel]
                baum = app.query_one(kennung, klasse)
                baum._menu_node = baum.root.add_leaf("a", data=datei)
                melden(klasse.ContextMenuRequested(datei, False, (1, 1)))  # type: ignore[operator]
            await pilot.pause()
            menue = app.screen
            assert isinstance(menue, ContextMenuScreen)
            menue.dismiss("enqueue")
            erwartet = 3 if ziel == "ordner" else 1
            await warte(pilot, lambda: len(app._up_next) == erwartet)

    @pytest.mark.parametrize("leiste", ["#transport", "#control-panel"])
    async def test_rechtsklick_auf_die_player_leiste(self, isolierte_ablage: Path, leiste: str) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        async with aufbau.app.run_test(size=(140, 45)) as pilot:
            await _alben_offen(aufbau, pilot)
            for x in range(4, 24, 4):
                await pilot.click(leiste, offset=(x, 0), button=3)
                await pilot.pause()
                assert isinstance(aufbau.app.screen, ContextMenuScreen)
                aufbau.app.screen.dismiss(None)
                await pilot.pause()
            assert aufbau.laeuft == "a.mp3"
            assert aufbau.app._player_service.state.is_playing
            await pilot.click(leiste, offset=(4, 0), button=3)
            await pilot.pause()
            aufbau.app.screen.dismiss("show_queue")
            await pilot.pause()
            assert isinstance(aufbau.app.screen, QueueScreen)


class TestDialog:
    async def test_umsortieren_entfernen_und_sofort_spielen(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)

        def stand() -> list[str]:
            return [track.path.stem for track in aufbau.app._up_next.tracks]

        async with aufbau.app.run_test(size=(140, 45)) as pilot:
            aufbau.app._up_next.add([_titel(aufbau, name) for name in NAMEN[:4]])
            aufbau.app.action_show_queue()
            await pilot.pause()
            await pilot.press("shift+down")
            assert stand() == ["b", "a", "c", "x"]
            await pilot.press("shift+up")
            assert stand() == ["a", "b", "c", "x"]
            await pilot.press("delete")
            assert stand() == ["b", "c", "x"]
            await pilot.press("down", "enter")
            await pilot.pause()
            assert aufbau.laeuft == "c.mp3"
            assert stand() == ["b", "x"]

    async def test_liste_folgt_wenn_ein_titel_drankommt(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        async with aufbau.app.run_test(size=(140, 45)) as pilot:
            aufbau.app._up_next.add([_titel(aufbau, name) for name in NAMEN[:2]])
            aufbau.app.action_show_queue()
            await pilot.pause()
            aufbau.app._play_next_queued()
            tabelle = aufbau.app.screen.query_one("#queue-table", FileDataTable)
            await warte(pilot, lambda: tabelle.row_count == 1)

    async def test_rechtsklick_in_der_liste(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, NAMEN)
        async with aufbau.app.run_test(size=(140, 45)) as pilot:
            aufbau.app._up_next.add([_titel(aufbau, name) for name in NAMEN[:3]])
            aufbau.app.action_show_queue()
            await pilot.pause()
            await pilot.click("#queue-table", offset=(6, 2), button=3)
            await pilot.pause()
            assert isinstance(aufbau.app.screen, ContextMenuScreen)
            aufbau.app.screen.dismiss("remove")
            await pilot.pause()
            assert [track.path.stem for track in aufbau.app._up_next.tracks] == ["a", "c"]


def test_derselbe_titel_darf_mehrfach_warten() -> None:
    dienst = UpNextService()
    erster, zweiter = AudioTrack(path=Path("a.mp3")), AudioTrack(path=Path("a.mp3"))
    dienst.add([erster, zweiter])
    dienst.remove(zweiter)
    assert dienst.tracks[0] is erster and len(dienst) == 1
