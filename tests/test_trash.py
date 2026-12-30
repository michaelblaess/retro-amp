"""Loeschen geht in den Papierkorb, und wo es keinen gibt, sagt der Dialog das."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from textual.widgets import Label

from retro_amp.i18n import load_locale, t
from retro_amp.infrastructure import trash
from retro_amp.screens import confirm_screen

from .test_review_app import Aufbau

nur_windows = pytest.mark.skipif(sys.platform != "win32", reason="Papierkorb-Einstellung gibt es nur unter Windows")


@nur_windows
class TestPasstHinein:
    @pytest.mark.parametrize(
        ("laufwerk", "grenze", "groesse", "erwartet"),
        [(3, 100, 100, True), (3, 100, 101, False), (3, 0, 1, False), (3, None, 10**12, True), (4, 100, 1, False)],
    )
    def test_laufwerk_und_groesse(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        laufwerk: int,
        grenze: int | None,
        groesse: int,
        erwartet: bool,
    ) -> None:
        monkeypatch.setattr(trash, "_drive_type", lambda _root: laufwerk)
        monkeypatch.setattr(trash, "_trash_limit", lambda _root: grenze)
        assert trash.fits_in_trash(tmp_path, groesse) is erwartet

    def test_systemlaufwerk_ist_eine_festplatte(self) -> None:
        assert trash._drive_type(Path.home().anchor) == 3

    def test_unbekanntes_laufwerk_hat_keinen_papierkorb(self) -> None:
        assert not trash.fits_in_trash(Path(r"\\gibt-es-nicht.invalid\frei\a.mp3"), 1)


@pytest.mark.parametrize("mit_papierkorb", [True, False])
async def test_dialog_loescht_auf_dem_angesagten_weg(
    isolierte_ablage: Path, monkeypatch: pytest.MonkeyPatch, mit_papierkorb: bool
) -> None:
    load_locale("de")
    aufbau = Aufbau(isolierte_ablage, ["Alben/a.mp3"])
    ziel = aufbau.musik / "Alben/a.mp3"
    papierkorb: list[Path] = []
    monkeypatch.setattr(confirm_screen, "move_to_trash", papierkorb.append)
    monkeypatch.setattr("retro_amp.app.fits_in_trash", lambda _path, _size: mit_papierkorb)
    async with aufbau.app.run_test() as pilot:
        aufbau.app._delete_target(ziel)
        await pilot.pause()
        text = str(aufbau.app.screen.query_one("#destination", Label).render())
        assert text == t("confirm.trash" if mit_papierkorb else "confirm.permanent")
        await pilot.press("j")
        await pilot.pause()
    assert papierkorb == ([ziel] if mit_papierkorb else [])
    assert ziel.exists() is mit_papierkorb


async def test_scheitert_der_papierkorb_bleibt_die_datei_liegen(
    isolierte_ablage: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def scheitert(_path: Path) -> None:
        raise PermissionError("kein Papierkorb")

    aufbau = Aufbau(isolierte_ablage, ["Alben/a.mp3"])
    ziel = aufbau.musik / "Alben/a.mp3"
    monkeypatch.setattr(confirm_screen, "move_to_trash", scheitert)
    monkeypatch.setattr("retro_amp.app.fits_in_trash", lambda _path, _size: True)
    async with aufbau.app.run_test() as pilot:
        aufbau.app._delete_target(ziel)
        await pilot.pause()
        await pilot.press("j")
        await pilot.pause()
        assert isinstance(aufbau.app.screen, confirm_screen.ConfirmScreen)
    assert ziel.exists()
