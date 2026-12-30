"""Fehler aus dem Review vom 30.12.2026, geprueft an der laufenden App."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from textual.pilot import Pilot

from retro_amp.app import RetroAmpApp
from retro_amp.domain.models import AudioTrack, RepeatMode
from retro_amp.i18n import t
from retro_amp.infrastructure.session import load_session, save_session
from retro_amp.services.metadata_service import MetadataService
from retro_amp.widgets.file_table import FileTable

from .conftest import MockAudioPlayer


class WaehlerischerPlayer(MockAudioPlayer):
    """Kann alles abspielen, nur keine Datei mit "defekt" im Namen."""

    def play(self, path: Path) -> None:
        if "defekt" in path.name:
            raise RuntimeError("kaputt")
        super().play(path)


class Aufbau:
    """App mit stummem Player und ohne Netz, dazu die Musikablage."""

    def __init__(self, heim: Path, namen: list[str]) -> None:
        self.musik = heim.parent / "Musik"
        for name in namen:
            datei = self.musik / name
            datei.parent.mkdir(parents=True, exist_ok=True)
            datei.write_bytes(b"")
        self.app = RetroAmpApp()
        self.player = WaehlerischerPlayer()
        self.app._player_service._player = self.player
        self.geladene_tabs: list[str] = []
        self.app._load_tabs_for_track = (  # type: ignore[method-assign]
            lambda track: self.geladene_tabs.append(track.path.name)
        )

    @property
    def laeuft(self) -> str | None:
        titel = self.app._player_service.state.current_track
        return titel.path.name if titel else None

    async def oeffne(self, pilot: Pilot[object], ordner: str, anzahl: int) -> None:
        self.app._scan_directory(self.musik / ordner)
        await warte(pilot, lambda: len(self.app._current_tracks) == anzahl)


async def warte(pilot: Pilot[object], bedingung: Callable[[], bool]) -> None:
    # Grosszuegig: der erste App-Test eines Laufs brauchte auf dem Windows-Runner
    # der CI schon ueber fuenf Sekunden bis zum ersten Scan-Ergebnis
    ende = time.monotonic() + 30
    while time.monotonic() < ende:
        await pilot.pause(0.01)
        if bedingung():
            return
    raise AssertionError("Zustand nicht erreicht")


class TestUeberholteErgebnisse:
    async def test_alter_scan_ueberschreibt_den_neuen_ordner_nicht(
        self, isolierte_ablage: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        aufbau = Aufbau(isolierte_ablage, ["Alben/a.mp3", "Singles/b.mp3"])
        original = MetadataService.scan_directory
        fertig: list[str] = []

        def langsam(service: MetadataService, ordner: Path) -> list[AudioTrack]:
            ergebnis = original(service, ordner)
            if ordner.name == "Alben":
                time.sleep(0.3)
            fertig.append(ordner.name)
            return ergebnis

        async with aufbau.app.run_test() as pilot:
            await pilot.pause(0.1)
            monkeypatch.setattr(MetadataService, "scan_directory", langsam)
            aufbau.app._scan_directory(aufbau.musik / "Alben")
            await pilot.pause(0.05)
            aufbau.app._scan_directory(aufbau.musik / "Singles")
            await warte(pilot, lambda: "Alben" in fertig)
            await pilot.pause(0.05)
            assert fertig == ["Singles", "Alben"]
            assert [track.path.name for track in aufbau.app._current_tracks] == ["b.mp3"]

    async def test_alte_suche_ueberschreibt_die_neue_nicht(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, [])
        async with aufbau.app.run_test():
            geladen: list[str] = []
            baum = aufbau.app.query_one("#search-tree")
            baum.load_results = lambda query, *_: geladen.append(query)  # type: ignore[attr-defined]
            aufbau.app._search_generation = 2
            aufbau.app._apply_search_results("alt", [], aufbau.musik, 0, 1)
            aufbau.app._apply_search_results("neu", [], aufbau.musik, 0, 2)
            assert geladen == ["neu"]


class TestTitelwechsel:
    async def test_weiter_zieht_titelzeile_und_tabs_nach(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, ["Alben/a.mp3", "Alben/b.mp3"])
        async with aufbau.app.run_test() as pilot:
            await aufbau.oeffne(pilot, "Alben", 2)
            aufbau.app._play_track(aufbau.app._current_tracks[0])
            aufbau.app.action_next_track()
            assert aufbau.laeuft == "b.mp3"
            assert aufbau.geladene_tabs == ["a.mp3", "b.mp3"]
            assert aufbau.app.sub_title == "b"

    async def test_play_nach_stop_startet_den_gestoppten_titel(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, ["Alben/a.mp3", "Alben/b.mp3"])
        async with aufbau.app.run_test() as pilot:
            await aufbau.oeffne(pilot, "Alben", 2)
            aufbau.app._play_track(aufbau.app._current_tracks[1])
            aufbau.app.action_stop()
            aufbau.app.action_toggle_pause()
            assert aufbau.laeuft == "b.mp3"
            assert aufbau.app._player_service.state.is_playing

    async def test_defekte_datei_wird_uebersprungen(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, ["Alben/a.mp3", "Alben/b-defekt.mp3", "Alben/c.mp3"])
        async with aufbau.app.run_test() as pilot:
            await aufbau.oeffne(pilot, "Alben", 3)
            aufbau.app._play_track(aufbau.app._current_tracks[0])
            aufbau.app._player_service.stop()
            aufbau.app._on_track_finished()
            assert aufbau.laeuft == "c.mp3"
            assert aufbau.app._player_service.state.is_playing

    async def test_nur_defekte_dateien_enden_im_stillstand(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, ["Alben/a.mp3", "Alben/b-defekt.mp3"])
        async with aufbau.app.run_test() as pilot:
            await aufbau.oeffne(pilot, "Alben", 2)
            aufbau.app._repeat_mode = RepeatMode.ALL
            aufbau.app._play_track(aufbau.app._current_tracks[0])
            (aufbau.musik / "Alben/a.mp3").rename(aufbau.musik / "Alben/a-defekt.mp3")
            aufbau.app._current_tracks[0].path = aufbau.musik / "Alben/a-defekt.mp3"
            aufbau.app._player_service.stop()
            aufbau.app._on_track_finished()
            assert aufbau.app._player_service.state.is_stopped

    async def test_kurzer_titel_wird_wiederholt(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, ["Alben/a.mp3"])
        async with aufbau.app.run_test() as pilot:
            await aufbau.oeffne(pilot, "Alben", 1)
            aufbau.app._repeat_mode = RepeatMode.ONE
            aufbau.app._play_track(aufbau.app._current_tracks[0])
            aufbau.app._player_service.stop()
            aufbau.app._on_track_finished()
            assert aufbau.app._player_service.state.is_playing

    async def test_playlist_laeuft_in_der_playlist_weiter(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, ["Alben/a.mp3", "Alben/b.mp3", "Singles/c.mp3"])
        async with aufbau.app.run_test():
            for name in ("Alben/a.mp3", "Singles/c.mp3"):
                aufbau.app._playlist_service.add_to_playlist("Mix", aufbau.musik / name)
            aufbau.app._refresh_playlist_tree()
            aufbau.app._play_playlist("Mix")
            assert aufbau.app._active_queue() == [aufbau.musik / "Alben/a.mp3", aufbau.musik / "Singles/c.mp3"]

    async def test_pause_laedt_das_spektrum_nicht_neu(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, ["Alben/a.mp3"])
        async with aufbau.app.run_test():
            geladen: list[Path] = []
            aufbau.app._load_spectrum = geladen.append  # type: ignore[assignment, method-assign]
            aufbau.app._play_track(AudioTrack(path=aufbau.musik / "Alben/a.mp3"))
            aufbau.app.action_toggle_pause()
            aufbau.app.action_toggle_pause()
            assert geladen == [aufbau.musik / "Alben/a.mp3"]


class TestSitzung:
    async def test_play_setzt_nach_absturz_an_der_alten_stelle_fort(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, ["Alben/a.mp3", "Alben/b.mp3"])
        save_session(str(aufbau.musik / "Alben/b.mp3"), 42.0, 0.5)
        async with aufbau.app.run_test() as pilot:
            await warte(pilot, lambda: len(aufbau.app._current_tracks) == 2)
            assert not aufbau.app._player_service.state.is_playing
            aufbau.app.action_toggle_pause()
            assert aufbau.laeuft == "b.mp3"
            assert aufbau.player.position == 42.0

    async def test_unbrauchbare_lautstaerke_verhindert_den_start_nicht(self, isolierte_ablage: Path) -> None:
        datei = isolierte_ablage / ".retro-amp" / "settings.json"
        daten = json.loads(datei.read_text(encoding="utf-8"))
        datei.write_text(json.dumps({**daten, "volume": "laut"}), encoding="utf-8")
        assert RetroAmpApp()._player_service.state.volume == 0.8


class TestUmbenennenUndLoeschen:
    async def test_ordner_umbenennen_zieht_tiefere_titel_und_favoriten_nach(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, ["Alben/CD1/a.mp3"])
        alt, neu = aufbau.musik / "Alben", aufbau.musik / "Neu"
        async with aufbau.app.run_test() as pilot:
            aufbau.app._playlist_service.add_to_favorites(alt / "CD1/a.mp3")
            aufbau.app._play_track(AudioTrack(path=alt / "CD1/a.mp3"))
            aufbau.app._player_service.seek_to(30.0)
            aufbau.app.action_toggle_pause()
            aufbau.app._rename_with_unload(alt)
            await pilot.pause()
            alt.rename(neu)
            aufbau.app.screen.dismiss(neu)
            await pilot.pause()

            state = aufbau.app._player_service.state
            assert state.current_track is not None
            assert state.current_track.path == neu / "CD1/a.mp3"
            assert state.is_paused
            assert aufbau.player.position == 30.0
            assert aufbau.app._playlist_service.load_playlist_tracks("Favoriten") == [neu / "CD1/a.mp3"]

    async def test_weiter_nach_umbenanntem_ordner(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, ["Alben/a.mp3", "Alben/b.mp3"])
        alt, neu = aufbau.musik / "Alben", aufbau.musik / "Neu"
        async with aufbau.app.run_test() as pilot:
            await aufbau.oeffne(pilot, "Alben", 2)
            aufbau.app._play_track(aufbau.app._current_tracks[0])
            aufbau.app._rename_with_unload(alt)
            await pilot.pause()
            alt.rename(neu)
            aufbau.app.screen.dismiss(neu)
            await pilot.pause()
            aufbau.app.action_next_track()
            assert aufbau.player.current_path == neu / "b.mp3"

    async def test_abbruch_beim_loeschen_setzt_an_der_stelle_fort(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, ["Alben/a.mp3"])
        async with aufbau.app.run_test() as pilot:
            aufbau.app._play_track(AudioTrack(path=aufbau.musik / "Alben/a.mp3"))
            aufbau.app._player_service.seek_to(30.0)
            aufbau.app._delete_target(aufbau.musik / "Alben/a.mp3")
            await pilot.pause()
            await pilot.press("escape")
            await pilot.pause()
            assert aufbau.player.position == 30.0
            assert aufbau.app._player_service.state.is_playing

    @pytest.mark.parametrize(
        ("ziel", "art", "danach"),
        [("Alben/a.mp3", "file", "b.mp3"), ("Alben", "dir", None)],
    )
    async def test_loeschen_des_laufenden_titels(
        self, isolierte_ablage: Path, monkeypatch: pytest.MonkeyPatch, ziel: str, art: str, danach: str | None
    ) -> None:
        aufbau = Aufbau(isolierte_ablage, ["Alben/a.mp3", "Alben/b.mp3"])
        meldungen: list[str] = []
        async with aufbau.app.run_test() as pilot:
            await aufbau.oeffne(pilot, "Alben", 2)
            aufbau.app._play_track(aufbau.app._current_tracks[0])
            monkeypatch.setattr(aufbau.app, "notify", lambda text, **_: meldungen.append(text))
            aufbau.app._delete_target(aufbau.musik / ziel)
            await pilot.pause()
            await pilot.press("j")
            await pilot.pause()
            assert not (aufbau.musik / ziel).exists()
            assert meldungen[-1] == t(f"notify.deleted_{art}", name=Path(ziel).name)
            assert aufbau.app._player_service.state.is_playing is (danach is not None)
            if danach:
                assert aufbau.laeuft == danach

    @pytest.mark.parametrize(("eingabe", "erwartet"), [("A.mp3", ["A.mp3"]), ("../a.mp3", ["a.mp3"])])
    async def test_umbenennen_schreibweise_ja_verschieben_nein(
        self, isolierte_ablage: Path, eingabe: str, erwartet: list[str]
    ) -> None:
        aufbau = Aufbau(isolierte_ablage, ["Alben/a.mp3"])
        async with aufbau.app.run_test() as pilot:
            aufbau.app._rename_with_unload(aufbau.musik / "Alben/a.mp3")
            await pilot.pause()
            aufbau.app.screen.query_one("#new-name").value = eingabe  # type: ignore[attr-defined]
            await pilot.press("enter")
            await pilot.pause()
            assert [datei.name for datei in (aufbau.musik / "Alben").iterdir()] == erwartet


class TestAnzeige:
    async def test_shuffle_beschriftung_auch_auf_eigener_taste(self, isolierte_ablage: Path) -> None:
        datei = isolierte_ablage / ".retro-amp" / "settings.json"
        daten = json.loads(datei.read_text(encoding="utf-8"))
        datei.write_text(json.dumps({**daten, "keymap_custom": {"toggle_shuffle": ["y"]}}), encoding="utf-8")
        app = RetroAmpApp()
        async with app.run_test():
            app.action_toggle_shuffle()
            assert [binding.description for binding in app._bindings.key_to_bindings["y"]] == [t("binding.shuffle_on")]

    async def test_taste_bleibt_im_suchfeld_ausgegraut_im_footer(self, isolierte_ablage: Path) -> None:
        app = RetroAmpApp()
        async with app.run_test() as pilot:
            app.action_focus_search()
            await pilot.pause()
            eintraege = [aktiv for aktiv in app.screen.active_bindings.values() if aktiv.binding.action == "volume_up"]
            assert eintraege
            assert not any(aktiv.enabled for aktiv in eintraege)

    async def test_gescheiterter_start_bekommt_kein_spielzeichen(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, ["Alben/a-defekt.mp3"])
        async with aufbau.app.run_test() as pilot:
            await aufbau.oeffne(pilot, "Alben", 1)
            aufbau.app._play_track(aufbau.app._current_tracks[0])
            assert aufbau.app.query_one("#file-table", FileTable)._playing_path is None
            assert aufbau.geladene_tabs == []

    async def test_gescheitertes_weiter_laesst_den_alten_titel_nicht_stehen(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, ["Alben/a.mp3", "Alben/b-defekt.mp3"])
        async with aufbau.app.run_test() as pilot:
            await aufbau.oeffne(pilot, "Alben", 2)
            aufbau.app._play_track(aufbau.app._current_tracks[0])
            aufbau.app.action_next_track()
            assert aufbau.app.sub_title == aufbau.app._idle_subtitle()


class TestSuche:
    def test_findet_dateien_und_ordner_sortiert(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, ["Alben/Abba.mp3", "Abba/x.mp3", "Alben/abba.txt"])
        assert aufbau.app._do_file_search("abba", aufbau.musik) == [
            (aufbau.musik / "Abba", True),
            (aufbau.musik / "Alben/Abba.mp3", False),
        ]

    def test_gesperrter_ordner_kostet_nicht_die_ganze_suche(
        self, isolierte_ablage: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import os

        aufbau = Aufbau(isolierte_ablage, ["Alben/Abba.mp3", "Gesperrt/Abba.mp3"])
        original = os.scandir

        def scandir(pfad: str) -> object:
            if str(pfad).endswith("Gesperrt"):
                raise PermissionError(pfad)
            return original(pfad)

        monkeypatch.setattr(os, "scandir", scandir)
        assert aufbau.app._do_file_search("abba", aufbau.musik) == [(aufbau.musik / "Alben/Abba.mp3", False)]


class TestReiterwechsel:
    async def test_schneller_wechsel_kommt_zur_ruhe(self, isolierte_ablage: Path) -> None:
        """Zwei Wechsel kurz hintereinander nahmen sich gegenseitig endlos den Fokus weg."""
        aufbau = Aufbau(isolierte_ablage, ["Alben/a.mp3"])
        async with aufbau.app.run_test() as pilot:
            await pilot.pause(0.2)
            gezaehlt: list[str] = []
            original = aufbau.app._write_log
            aufbau.app._write_log = lambda text, markup=False: (  # type: ignore[method-assign]
                gezaehlt.append(text),
                original(text, markup),
            )[1]
            aufbau.app.action_cycle_view()
            aufbau.app.action_cycle_view()
            await pilot.pause(0.5)
            vorher = len(gezaehlt)
            await pilot.pause(0.5)
            assert len(gezaehlt) == vorher
            assert vorher < 5


class TestWeiterhoeren:
    @staticmethod
    def _einstellen(heim: Path, an: bool) -> None:
        datei = heim / ".retro-amp" / "settings.json"
        daten = json.loads(datei.read_text(encoding="utf-8"))
        datei.write_text(json.dumps({**daten, "resume_on_start": an}), encoding="utf-8")

    @pytest.mark.parametrize("an", [True, False])
    async def test_beenden_merkt_sich_die_stelle_nur_wenn_eingestellt(self, isolierte_ablage: Path, an: bool) -> None:
        self._einstellen(isolierte_ablage, an)
        aufbau = Aufbau(isolierte_ablage, ["Alben/a.mp3"])
        async with aufbau.app.run_test():
            aufbau.app._play_track(AudioTrack(path=aufbau.musik / "Alben/a.mp3"))
            aufbau.app._player_service.seek_to(33.0)
        sitzung = load_session()
        assert (sitzung is not None) is an
        if sitzung is not None:
            assert sitzung["position_seconds"] == 33.0

    async def test_unangetastet_bleibt_die_stelle_ueber_mehrere_starts(self, isolierte_ablage: Path) -> None:
        self._einstellen(isolierte_ablage, True)
        save_session(str(isolierte_ablage.parent / "Musik/Alben/a.mp3"), 21.0, 0.5)
        for _ in range(2):
            aufbau = Aufbau(isolierte_ablage, ["Alben/a.mp3"])
            async with aufbau.app.run_test() as pilot:
                await warte(pilot, lambda: aufbau.laeuft == "a.mp3")  # noqa: B023
        sitzung = load_session()
        assert sitzung is not None and sitzung["position_seconds"] == 21.0

    async def test_gestoppter_titel_beginnt_von_vorn(self, isolierte_ablage: Path) -> None:
        self._einstellen(isolierte_ablage, True)
        aufbau = Aufbau(isolierte_ablage, ["Alben/a.mp3"])
        async with aufbau.app.run_test():
            aufbau.app._play_track(AudioTrack(path=aufbau.musik / "Alben/a.mp3"))
            aufbau.app._player_service.seek_to(33.0)
            aufbau.app.action_stop()
        sitzung = load_session()
        assert sitzung is not None and sitzung["position_seconds"] == 0.0


class TestBeenden:
    async def test_scan_der_beim_beenden_fertig_wird_fasst_die_oberflaeche_nicht_an(
        self, isolierte_ablage: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        aufbau = Aufbau(isolierte_ablage, ["Alben/a.mp3"])
        angewendet: list[bool] = []
        fertig: list[bool] = []

        def bis_zum_beenden(_service: MetadataService, _ordner: Path) -> list[AudioTrack]:
            for _ in range(500):
                if not aufbau.app.is_running:
                    fertig.append(True)
                    break
                time.sleep(0.001)
            return []

        async with aufbau.app.run_test() as pilot:
            await pilot.pause(0.1)
            monkeypatch.setattr(MetadataService, "scan_directory", bis_zum_beenden)
            monkeypatch.setattr(aufbau.app, "_accept_scan_result", lambda *_: angewendet.append(True))
            aufbau.app._scan_directory(aufbau.musik / "Alben")
            await pilot.pause(0.05)
        assert fertig == [True]
        assert angewendet == []
