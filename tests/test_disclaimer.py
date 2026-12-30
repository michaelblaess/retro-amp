"""Der Haftungshinweis kommt vor allem anderen und laesst sich nicht umgehen."""

from __future__ import annotations

from pathlib import Path

import pytest
from textual.widgets import Button, Checkbox
from textual_widgets import DISCLAIMER_VERSION, DisclaimerScreen

from retro_amp.app import RetroAmpApp

from .conftest import MockAudioPlayer


@pytest.fixture
def ohne_zustimmung(isolierte_ablage: Path) -> Path:
    datei = isolierte_ablage / ".retro-amp" / "disclaimer.json"
    datei.unlink()
    return datei


def app_mit_titel(heim: Path) -> tuple[RetroAmpApp, MockAudioPlayer]:
    titel = heim / "a.mp3"
    titel.write_bytes(b"")
    app = RetroAmpApp(play_file=str(titel))
    player = MockAudioPlayer()
    app._player_service._player = player
    app._load_tabs_for_track = lambda track: None  # type: ignore[method-assign]
    return app, player


async def test_ablehnen_beendet_ohne_etwas_abzuspielen(ohne_zustimmung: Path) -> None:
    app, player = app_mit_titel(ohne_zustimmung.parent)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert isinstance(app.screen, DisclaimerScreen)
        assert not player.playing
        await pilot.press("escape")
        await pilot.pause()
    assert not ohne_zustimmung.exists()
    assert player.current_path is None


async def test_zustimmen_wird_gemerkt_und_startet_den_titel(ohne_zustimmung: Path) -> None:
    app, player = app_mit_titel(ohne_zustimmung.parent)
    async with app.run_test(size=(120, 45)) as pilot:
        await pilot.pause()
        app.screen.query_one("#disclaimer-agree", Checkbox).value = True
        await pilot.pause()
        app.screen.query_one("#disclaimer-accept", Button).press()
        await pilot.pause()
        assert not isinstance(app.screen, DisclaimerScreen)
        assert player.playing
    assert DISCLAIMER_VERSION in ohne_zustimmung.read_text(encoding="utf-8")


async def test_wunsch_von_aussen_wartet_auf_die_zustimmung(
    ohne_zustimmung: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, player = app_mit_titel(ohne_zustimmung.parent)
    monkeypatch.setattr("retro_amp.app.read_play_request", lambda: str(ohne_zustimmung.parent.parent / "a.mp3"))
    (ohne_zustimmung.parent.parent / "a.mp3").write_bytes(b"")
    async with app.run_test() as pilot:
        await pilot.pause(0.8)
        assert isinstance(app.screen, DisclaimerScreen)
        assert player.current_path is None
