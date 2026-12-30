"""Umwandeln im Hintergrund: der Aufruf kommt sofort zurueck, Fehler kommen spaeter an."""

from __future__ import annotations

import io
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pygame
import pytest

from retro_amp.domain.models import AudioTrack
from retro_amp.infrastructure import audio_player
from retro_amp.infrastructure.audio_player import PygameAudioPlayer
from retro_amp.services.player_service import PlayerService

from .conftest import MockAudioPlayer
from .test_output_recovery import _lose_device, _wav_bytes, player  # noqa: F401
from .test_review_app import Aufbau

Bremse = threading.Event


@pytest.fixture
def gebremst(monkeypatch: pytest.MonkeyPatch) -> Bremse:
    """ffmpeg-Ersatz, der erst nach set() liefert. "kaputt" im Namen liefert nichts."""
    bremse = threading.Event()

    def dekodieren(path: Path) -> io.BytesIO | None:
        bremse.wait(5)
        return None if "kaputt" in path.name else io.BytesIO(_wav_bytes())

    monkeypatch.setattr(audio_player, "_decode_with_ffmpeg", dekodieren)
    monkeypatch.setattr(audio_player, "_find_ffmpeg", lambda: "ffmpeg")
    return bremse


def _bis(bedingung: Callable[[], bool]) -> None:
    ende = time.monotonic() + 30
    while time.monotonic() < ende:
        if bedingung():
            return
        time.sleep(0.01)
    raise AssertionError("Zustand nicht erreicht")


@pytest.mark.usefixtures("gebremst")
class TestPlayer:
    def test_kommt_sofort_zurueck_und_beginnt_spaeter(self, player: PygameAudioPlayer, gebremst: Bremse) -> None:  # noqa: F811
        beginn = time.monotonic()
        player.play(Path("a.m4a"))
        assert time.monotonic() - beginn < 0.5
        assert player.is_loading() and player.is_busy()
        assert not pygame.mixer.music.get_busy()
        gebremst.set()
        _bis(lambda: not player.is_loading())
        assert pygame.mixer.music.get_busy()

    def test_sprung_und_pause_vor_dem_beginn_gelten(self, player: PygameAudioPlayer, gebremst: Bremse) -> None:  # noqa: F811
        player.play(Path("a.m4a"))
        player.seek(12.0)
        player.pause()
        gebremst.set()
        _bis(lambda: not player.is_loading())
        assert player.get_position() == pytest.approx(12.0, abs=0.3)
        assert not pygame.mixer.music.get_busy()
        player.unpause()
        assert pygame.mixer.music.get_busy()

    @pytest.mark.parametrize("abbruch", ["stop", "unload", "anderer"])
    def test_ueberholter_titel_beginnt_nicht(
        self,
        player: PygameAudioPlayer,  # noqa: F811
        gebremst: Bremse,
        tmp_path: Path,
        abbruch: str,
    ) -> None:
        player.play(Path("kaputt.m4a"))
        if abbruch == "anderer":
            (tmp_path / "b.wav").write_bytes(_wav_bytes())
            player.play(tmp_path / "b.wav")
        else:
            getattr(player, abbruch)()
        gebremst.set()
        time.sleep(0.2)
        assert player.take_error() is None
        assert pygame.mixer.music.get_busy() is (abbruch == "anderer")

    def test_fehler_kommt_genau_einmal(self, player: PygameAudioPlayer, gebremst: Bremse) -> None:  # noqa: F811
        gebremst.set()
        player.play(Path("kaputt.m4a"))
        _bis(lambda: not player.is_loading())
        assert player.take_error()
        assert player.take_error() is None
        assert not player.is_busy()

    def test_geraeteverlust_beim_umwandeln(self, player: PygameAudioPlayer, gebremst: Bremse) -> None:  # noqa: F811
        player.play(Path("a.m4a"))
        _lose_device()
        assert player.recover_output()
        assert player.is_loading()
        gebremst.set()
        _bis(lambda: not player.is_loading())
        assert pygame.mixer.music.get_busy()

    def test_fehlendes_ffmpeg_wird_sofort_gemeldet(
        self,
        player: PygameAudioPlayer,  # noqa: F811
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(audio_player, "_find_ffmpeg", lambda: None)
        with pytest.raises(RuntimeError):
            player.play(Path("a.m4a"))


def test_sid_sprung_hinter_den_anfang_wartet_auf_die_volle_fassung(
    player: PygameAudioPlayer,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    voll = threading.Event()

    def dekodieren(path: Path, duration: int = 180) -> io.BytesIO:
        if duration == audio_player._SID_FULL_SECONDS:
            voll.wait(5)
            return io.BytesIO(_wav_bytes(60))
        time.sleep(0.1)
        return io.BytesIO(_wav_bytes(15))

    monkeypatch.setattr(audio_player, "_decode_sid_to_wav", dekodieren)
    monkeypatch.setattr(audio_player, "_find_sidplayfp", lambda: "sidplayfp")
    player.play(Path("a.sid"))
    player.seek(40.0)
    time.sleep(0.3)
    assert player.is_loading()
    voll.set()
    _bis(lambda: not player.is_loading())
    assert player.get_position() == pytest.approx(40.0, abs=0.3)


def test_verlauf_erst_wenn_der_titel_wirklich_beginnt() -> None:
    mock, gestartet = MockAudioPlayer(), []
    dienst = PlayerService(mock)
    dienst.set_callbacks(on_started=gestartet.append)
    mock.loading = True
    titel = AudioTrack(path=Path("a.m4a"))
    dienst.play_file(titel)
    dienst.update_position()
    assert gestartet == []
    mock.loading = False
    dienst.update_position()
    dienst.update_position()
    assert gestartet == [titel]


class TestApp:
    async def test_spaeter_fehler_beim_weiterspielen_geht_zum_naechsten(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, ["Alben/a.mp3", "Alben/b.mp3", "Alben/c.mp3"])
        async with aufbau.app.run_test() as pilot:
            await aufbau.oeffne(pilot, "Alben", 3)
            aufbau.app._play_track(aufbau.app._current_tracks[0])
            aufbau.app._player_service.stop()
            aufbau.app._on_track_finished()
            assert aufbau.laeuft == "b.mp3"
            aufbau.player.error = "kaputt"
            aufbau.app._tick_position()
            assert aufbau.laeuft == "c.mp3"
            assert aufbau.app._player_service.state.is_playing

    async def test_spaeter_fehler_beim_gewaehlten_titel_bleibt_stehen(self, isolierte_ablage: Path) -> None:
        aufbau = Aufbau(isolierte_ablage, ["Alben/a.mp3", "Alben/b.mp3"])
        async with aufbau.app.run_test() as pilot:
            await aufbau.oeffne(pilot, "Alben", 2)
            aufbau.app._play_track(aufbau.app._current_tracks[0])
            aufbau.player.error = "kaputt"
            aufbau.app._tick_position()
            assert aufbau.laeuft == "a.mp3"
            assert aufbau.app._player_service.state.is_stopped

    async def test_lauter_spaete_fehler_enden(self, isolierte_ablage: Path) -> None:
        namen = [f"Alben/{i}.mp3" for i in range(9)]
        aufbau = Aufbau(isolierte_ablage, namen)
        async with aufbau.app.run_test() as pilot:
            await aufbau.oeffne(pilot, "Alben", 9)
            aufbau.app._play_track(aufbau.app._current_tracks[0])
            aufbau.app._player_service.stop()
            aufbau.app._on_track_finished()
            for _ in range(8):
                aufbau.player.error = "kaputt"
                aufbau.app._tick_position()
            assert aufbau.app._player_service.state.is_stopped
            assert aufbau.laeuft == "3.mp3"
