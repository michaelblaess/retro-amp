"""Tests fuer die Neuverbindung der Tonausgabe nach einem Geraeteverlust.

Der Verlust wird echt nachgestellt: stummer SDL-Treiber, dann wird das Geraet unter
dem Mixer geschlossen. pygame merkt davon nichts, genau wie nach einem Standby.
"""

from __future__ import annotations

import io
import time
import wave
from collections.abc import Iterator
from pathlib import Path

import pygame
import pytest

from retro_amp.domain.models import AudioTrack, PlaybackState
from retro_amp.infrastructure import audio_player, sdl_audio_status
from retro_amp.infrastructure.audio_player import PygameAudioPlayer
from retro_amp.services.player_service import PlayerService
from tests.conftest import MockAudioPlayer


def _wav_bytes(seconds: int = 30) -> bytes:
    """Erzeugt eine stille WAV-Datei."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(44100)
        wav.writeframes(b"\0" * 44100 * 4 * seconds)
    return buffer.getvalue()


def _lose_device() -> None:
    """Schliesst das Tongeraet unter dem offenen Mixer."""
    library = sdl_audio_status._sdl_library()
    assert library is not None
    for device_id in range(2, 17):
        library.SDL_CloseAudioDevice(device_id)


@pytest.fixture
def player(monkeypatch: pytest.MonkeyPatch) -> Iterator[PygameAudioPlayer]:
    """Echter Player auf dem stummen SDL-Treiber."""
    pygame.mixer.quit()
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    instance = PygameAudioPlayer(buffer_size=1024)
    assert instance._initialized
    yield instance
    instance.cleanup()
    pygame.mixer.quit()


@pytest.fixture
def track(tmp_path: Path) -> Path:
    path = tmp_path / "titel.wav"
    path.write_bytes(_wav_bytes())
    return path


class TestVerlustErkennen:
    def test_offenes_geraet_gilt_nicht_als_verloren(self, player: PygameAudioPlayer) -> None:
        assert not sdl_audio_status.output_device_lost()

    def test_geschlossenes_geraet_wird_erkannt(self, player: PygameAudioPlayer) -> None:
        _lose_device()
        assert pygame.mixer.get_init()
        assert sdl_audio_status.output_device_lost()

    def test_ohne_mixer_kein_verlust(self) -> None:
        pygame.mixer.quit()
        assert not sdl_audio_status.output_device_lost()


class TestNeuVerbinden:
    def test_intakte_ausgabe_bleibt_unberuehrt(self, player: PygameAudioPlayer, track: Path) -> None:
        player.play(track)
        assert not player.recover_output()

    def test_titel_laeuft_an_derselben_stelle_weiter(self, player: PygameAudioPlayer, track: Path) -> None:
        player.set_volume(0.5)
        player.play(track)
        player.seek(12.0)
        _lose_device()

        assert player.recover_output()

        assert not sdl_audio_status.output_device_lost()
        assert player.is_busy()
        assert player.get_position() == pytest.approx(12.0, abs=0.5)
        assert pygame.mixer.music.get_volume() == pytest.approx(0.5, abs=0.02)

    def test_dekodierter_stream_ueberlebt(
        self, player: PygameAudioPlayer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """mixer.quit() schliesst den Stream von m4a, er muss vorher gesichert werden."""
        monkeypatch.setattr(audio_player, "_decode_with_ffmpeg", lambda _path: io.BytesIO(_wav_bytes()))
        monkeypatch.setattr(audio_player, "_find_ffmpeg", lambda: "ffmpeg")
        player.play(tmp_path / "titel.m4a")
        while player.is_loading():
            time.sleep(0.01)
        for _ in range(2):
            _lose_device()
            assert player.recover_output()
            assert player.is_busy()

    def test_pause_bleibt_pause(self, player: PygameAudioPlayer, track: Path) -> None:
        player.play(track)
        player.pause()
        _lose_device()

        assert player.recover_output()
        assert not pygame.mixer.music.get_busy()
        player.unpause()
        assert pygame.mixer.music.get_busy()

    def test_ausgelaufener_titel_beginnt_nicht_von_vorn(self, player: PygameAudioPlayer, track: Path) -> None:
        player.play(track)
        pygame.mixer.music.stop()
        _lose_device()

        assert player.recover_output()
        assert not player.is_busy()

    def test_ohne_geraet_wartet_der_titel(
        self, player: PygameAudioPlayer, track: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        player.play(track)
        player.seek(7.0)
        _lose_device()
        monkeypatch.setenv("SDL_AUDIODRIVER", "gibtesnicht")

        assert not player.recover_output()
        assert player.is_busy()
        assert player.get_position() == pytest.approx(7.0, abs=0.5)

        monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
        assert not player.recover_output(), "vor Ablauf der Wartezeit kein neuer Versuch"
        player._next_output_retry = 0.0
        assert player.recover_output()
        assert player.get_position() == pytest.approx(7.0, abs=0.5)

    def test_neuer_titel_oeffnet_die_ausgabe(self, player: PygameAudioPlayer, track: Path) -> None:
        player.play(track)
        _lose_device()
        player.play(track)
        # Direkt bei SDL nachsehen, nicht ueber die Erkennung, die der Player selbst nutzt
        library = sdl_audio_status._sdl_library()
        assert library is not None
        assert any(library.SDL_GetAudioDeviceStatus(device_id) for device_id in range(2, 17))

    def test_abspielen_ohne_geraet_meldet_fehler(
        self, player: PygameAudioPlayer, track: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _lose_device()
        monkeypatch.setenv("SDL_AUDIODRIVER", "gibtesnicht")
        with pytest.raises(RuntimeError):
            player.play(track)


def test_position_nach_sprung_ohne_versatz(player: PygameAudioPlayer, track: Path) -> None:
    """get_pos() zaehlt nach set_pos() weiter, die verstrichene Zeit darf nicht doppelt zaehlen."""
    player.play(track)
    time.sleep(1.0)
    player.seek(10.0)
    assert player.get_position() == pytest.approx(10.0, abs=0.3)


class TestPlayerService:
    def test_verlust_beim_abspielen_wird_gemeldet(self) -> None:
        mock = MockAudioPlayer()
        meldungen: list[str] = []
        service = PlayerService(mock)
        service.set_callbacks(on_output_recovered=lambda: meldungen.append("neu"))
        service.play_file(AudioTrack(path=Path("a.mp3")))

        service.update_position()
        assert meldungen == []
        mock.output_lost = True
        service.update_position()
        service.update_position()
        assert meldungen == ["neu"]
        assert service.state.state == PlaybackState.PLAYING

    def test_pausierter_titel_verbindet_erst_beim_fortsetzen(self) -> None:
        mock = MockAudioPlayer()
        service = PlayerService(mock)
        service.play_file(AudioTrack(path=Path("a.mp3")))
        service.toggle_pause()
        service.update_position()
        assert mock.recover_calls == 0
        service.toggle_pause()
        assert mock.recover_calls == 1
