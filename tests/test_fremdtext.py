"""Datei-, Titel- und Liedtexte sind Fremdtext und werden woertlich gezeigt."""

from __future__ import annotations

import webbrowser
from pathlib import Path

import pytest
from textual.app import App, ComposeResult
from textual.widgets import Static

from retro_amp.app import RetroAmpApp
from retro_amp.widgets.favorites_tree import FavoritesTree
from retro_amp.widgets.info_panel import InfoPanel, _SourceLink
from retro_amp.widgets.lyrics_panel import LyricLine, LyricsPanel
from retro_amp.widgets.playlist_tree import PlaylistTree

BOESE = "Lied [/x] [@click=app.quit]KLICK[/] [Remix]"


class _HostApp(App[None]):
    def compose(self) -> ComposeResult:
        yield LyricsPanel(id="lyrics")
        yield InfoPanel(id="info")
        yield PlaylistTree(id="playlists")


async def test_fremdtext_steht_woertlich_da() -> None:
    app = _HostApp()
    async with app.run_test() as pilot:
        lyrics = app.query_one(LyricsPanel)
        lyrics.show_lyrics("Band", BOESE, BOESE)
        app.query_one(InfoPanel).show_info(BOESE, BOESE)
        app.query_one(PlaylistTree).load_playlists({BOESE: [Path(f"{BOESE.replace('/', '')}.mp3")]})
        await pilot.pause()
        for id_ in ("#lyrics-title", "#lyrics-text", "#info-title", "#info-body"):
            assert BOESE in str(app.query_one(id_, Static).render()), id_
        lyrics.show_lyrics("Band", "Titel", "", [(1.0, BOESE)])
        await pilot.pause()
        assert str(app.query_one(LyricLine).render()) == BOESE
        gruppe = app.query_one(PlaylistTree).root.children[0]
        assert BOESE in str(gruppe.label)
        assert "[@click=app.quit]KLICK" in str(gruppe.children[0].label)


@pytest.mark.parametrize(
    ("url", "offen"),
    [("https://de.wikipedia.org/wiki/Band", True), ("C:/fremd/programm.exe", False), ("file:///C:/x.exe", False)],
)
async def test_quelle_oeffnet_nur_webadressen(monkeypatch: pytest.MonkeyPatch, url: str, offen: bool) -> None:
    geoeffnet: list[str] = []
    monkeypatch.setattr(webbrowser, "open", lambda ziel: geoeffnet.append(ziel))
    app = _HostApp()
    async with app.run_test():
        quelle = app.query_one(_SourceLink)
        quelle.set_source("Wikipedia", url)
        quelle.action_open_link()
    assert geoeffnet == ([url] if offen else [])


def test_titel_im_baum_ist_kein_markup() -> None:
    assert FavoritesTree().track_label(Path("a [Remix].mp3")).plain.endswith("a [Remix].mp3")


def test_meldungen_sind_nie_markup(monkeypatch: pytest.MonkeyPatch) -> None:
    """Widgets reichen ``markup=True`` von sich aus durch, auch das muss ins Leere laufen."""
    gesehen: list[object] = []
    monkeypatch.setattr(App, "notify", lambda self, message, *, markup=True, **rest: gesehen.append(markup))
    RetroAmpApp.notify(RetroAmpApp.__new__(RetroAmpApp), "Titel [/x]")
    RetroAmpApp.notify(RetroAmpApp.__new__(RetroAmpApp), "Titel [/x]", markup=True)
    assert gesehen == [False, False]
