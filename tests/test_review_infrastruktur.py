"""Fehler aus dem Review vom 30.12.2026 unterhalb der Oberflaeche."""

from __future__ import annotations

import math
import os
import struct
import subprocess
import threading
import urllib.error
import urllib.parse
import urllib.request
import wave
from email.message import Message
from pathlib import Path
from typing import Any

import pytest
from textual.app import App, ComposeResult
from textual.widgets import Input

from retro_amp.domain.models import AudioTrack, PlaybackState
from retro_amp.infrastructure import acoustid_client, musicbrainz_client, single_instance
from retro_amp.infrastructure import audio_player as player_modul
from retro_amp.infrastructure.metadata_reader import MutagenMetadataReader
from retro_amp.infrastructure.remote_bridge import RemoteBridge
from retro_amp.infrastructure.settings import JsonSettingsStore
from retro_amp.infrastructure.spectrum import SpectrumAnalyzer
from retro_amp.services import tagging_service
from retro_amp.services.lyrics_service import LyricsService
from retro_amp.services.metadata_service import MetadataService
from retro_amp.services.player_service import PlayerService
from retro_amp.widgets.lyrics_panel import LyricLine, LyricsPanel

from .conftest import MockAudioPlayer, MockMetadataReader


class TestPlayerDienst:
    def test_vorspulen_ohne_bekannte_dauer_springt_nicht_an_den_anfang(self, mock_player: MockAudioPlayer) -> None:
        dienst = PlayerService(mock_player)
        dienst.play_file(AudioTrack(path=Path("x.mod")))
        mock_player.position = 60.0
        dienst.update_position()
        dienst.seek_forward(5.0)
        assert mock_player.position == 65.0

    def test_titel_unter_einer_sekunde_geht_zu_ende(self, mock_player: MockAudioPlayer) -> None:
        dienst = PlayerService(mock_player)
        fertig: list[bool] = []
        dienst.set_callbacks(on_finished=lambda: fertig.append(True))
        dienst.play_file(AudioTrack(path=Path("kurz.wav"), duration_seconds=0.4))
        mock_player.playing = False
        dienst.update_position()
        assert not fertig, "eine einzelne Luecke direkt nach dem Start zaehlt noch nicht"
        dienst.update_position()
        assert fertig == [True]

    def test_gescheiterter_start_haelt_den_vorigen_titel_an(self, mock_player: MockAudioPlayer) -> None:
        dienst = PlayerService(mock_player)
        dienst.load_tracks([AudioTrack(path=Path(name)) for name in ("a.mp3", "b.mp3", "c.mp3")])
        dienst.play_track(0)

        def scheitert(path: Path) -> None:
            raise RuntimeError("kaputt")

        mock_player.play = scheitert  # type: ignore[method-assign]
        dienst.next_track()
        assert not mock_player.playing
        assert dienst.state.state is PlaybackState.STOPPED
        assert dienst.state.start_failed
        assert dienst.state.current_index == 1, "sonst kommt 'weiter' nie an der defekten Datei vorbei"


class TestUnterprozesse:
    @pytest.mark.parametrize("name", ["_decode_with_ffmpeg", "_decode_sid_to_wav"])
    def test_bekommen_keine_tastatur(self, name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        aufrufe: list[dict[str, Any]] = []

        def run(befehl: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
            aufrufe.append(kwargs)
            return subprocess.CompletedProcess(befehl, 1, b"", b"")

        monkeypatch.setattr("shutil.which", lambda programm: programm)
        monkeypatch.setattr("subprocess.run", run)
        getattr(player_modul, name)(tmp_path / "x")
        assert aufrufe[0]["stdin"] == subprocess.DEVNULL


class TestAblage:
    def test_defekte_einstellungen_werden_aufgehoben(self, tmp_path: Path) -> None:
        datei = tmp_path / "settings.json"
        datei.write_text('{"music_library": "D:/Mus', encoding="utf-8")
        ablage = JsonSettingsStore(datei)
        daten = ablage.load()
        ablage.save(daten)
        assert (tmp_path / "settings.json.defekt").read_text(encoding="utf-8").startswith('{"music_library"')

    def test_abbruch_beim_schreiben_laesst_die_alte_datei_heil(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ablage = JsonSettingsStore(tmp_path / "settings.json")
        ablage.save({"volume": 0.3})

        def bricht_ab(*_: object) -> None:
            raise OSError("voll")

        monkeypatch.setattr(os, "replace", bricht_ab)
        ablage.save({"volume": 0.9})
        assert ablage.load()["volume"] == 0.3
        assert [datei.name for datei in tmp_path.iterdir()] == ["settings.json"]

    def test_fremder_lock_bleibt_stehen(self, isolierte_ablage: Path) -> None:
        lock = isolierte_ablage / ".retro-amp" / "instance.lock"
        lock.write_text(str(os.getpid() + 1), encoding="utf-8")
        single_instance.release_lock()
        assert lock.is_file()
        lock.write_text(str(os.getpid()), encoding="utf-8")
        assert single_instance.is_already_running()
        single_instance.release_lock()
        assert not lock.exists()

    @pytest.mark.parametrize("kodierung", ["utf-8", "utf-8-sig", "utf-16"])
    def test_steuerdatei_aus_jeder_shell(self, tmp_path: Path, kodierung: str) -> None:
        """``echo next > control`` schreibt in der Windows PowerShell 5.1 UTF-16."""
        steuer = tmp_path / "control"
        steuer.write_bytes("next\r\n".encode(kodierung))
        assert RemoteBridge("1", tmp_path / "status", steuer).take_command() == "next"
        assert not steuer.exists()

    def test_nicht_lesbarer_ordner_beendet_den_scan_ohne_ausnahme(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def weg(ordner: Path) -> object:
            raise FileNotFoundError(ordner)

        monkeypatch.setattr(Path, "iterdir", weg)
        assert MetadataService(MockMetadataReader()).scan_directory(tmp_path) == []


class TestMetadaten:
    def test_sid_autor_mit_umlaut(self, tmp_path: Path) -> None:
        kopf = bytearray(0x76)
        kopf[0x16:0x1A] = b"Test"
        kopf[0x36:0x3C] = "Hülsbeck"[:6].encode("latin-1")
        datei = tmp_path / "x.sid"
        datei.write_bytes(bytes(kopf))
        track = MutagenMetadataReader().read(datei)
        assert (track.title, track.artist) == ("Test", "Hülsbe")

    def test_mod_titel_endet_am_nullbyte(self, tmp_path: Path) -> None:
        datei = tmp_path / "x.mod"
        datei.write_bytes(b"space debris\x00\x05\xffmuell")
        assert MutagenMetadataReader().read(datei).title == "space debris"

    @pytest.mark.parametrize(
        ("zeile", "sekunden"), [("[01:02.50] a", 62.5), ("[01:02.345] a", 62.345), ("[01:02] a", 62.0)]
    )
    def test_lrc_zeitstempel(self, tmp_path: Path, zeile: str, sekunden: float) -> None:
        assert LyricsService(tmp_path)._parse_synced_lyrics(zeile) == [(sekunden, "a")]


class TestSpektrum:
    def test_wav_mit_24_bit_zeigt_den_richtigen_ton(self, tmp_path: Path) -> None:
        """Als 16 Bit gelesen wird aus dem reinen Ton ein Rauschen ueber alle Baender."""
        datei = tmp_path / "ton.wav"
        werte = (int(8_000_000 * math.sin(2 * math.pi * 1000 * i / 44100)) for i in range(44100))
        with wave.open(str(datei), "wb") as ausgabe:
            ausgabe.setnchannels(1)
            ausgabe.setsampwidth(3)
            ausgabe.setframerate(44100)
            ausgabe.writeframes(b"".join(struct.pack("<i", wert)[:3] for wert in werte))
        analyse = SpectrumAnalyzer()
        assert analyse.load(datei)
        baender = analyse.get_bands(0.5)
        spitze = baender.index(max(baender))
        fern = [wert for i, wert in enumerate(baender) if abs(i - spitze) > 4]
        assert max(baender) > 0.6
        assert max(fern) < 0.1

    def test_ueberholter_ladevorgang_ueberschreibt_nicht(self, monkeypatch: pytest.MonkeyPatch) -> None:
        analyse = SpectrumAnalyzer()
        weiter = threading.Event()

        def dekodieren(pfad: Path) -> tuple[bytes, int, int]:
            if pfad.name == "alt":
                weiter.wait(5)
                return b"\x01\x00" * 4, 44100, 1
            return b"\x02\x00" * 4, 44100, 1

        monkeypatch.setattr(analyse, "_decode_to_pcm", dekodieren)
        alt = threading.Thread(target=analyse.load, args=(Path("alt"),))
        alt.start()
        while analyse._generation == 0:
            pass
        analyse.load(Path("neu"))
        weiter.set()
        alt.join()
        assert analyse._pcm is not None
        assert set(analyse._pcm) == {2}


class TestTexte:
    def test_lange_strophe_passt_in_die_anfrage(self, tmp_path: Path) -> None:
        text = "\n".join(f"Zeile Nummer {i}" for i in range(100))
        teile = LyricsService(tmp_path)._split_text(text, 450)
        assert max(len(teil) for teil in teile) <= 450
        assert "\n".join(teile) == text

    def test_abgebrochene_uebersetzung_landet_nicht_im_cache(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        dienst = LyricsService(tmp_path)
        monkeypatch.setattr(dienst, "_fetch_lyrics", lambda *_: ("text", []))

        def gebremst(*_: object, **__: object) -> object:
            raise urllib.error.HTTPError("url", 429, "zu viele", Message(), None)

        monkeypatch.setattr("urllib.request.urlopen", gebremst)
        assert dienst.get_lyrics("a", "b") == ("text", "", [])
        assert dienst._read_cache("a", "b") is None

    @pytest.mark.parametrize("modul", [tagging_service, acoustid_client, musicbrainz_client])
    def test_vergleich_kennt_umlaute_und_andere_schriften(self, modul: Any) -> None:
        assert modul._normalize("Übermut!") == "übermut"
        assert modul._normalize("Кино - 01") == "кино01"


class LyricsApp(App[None]):
    def compose(self) -> ComposeResult:
        yield LyricsPanel()


async def test_zwei_titel_mit_zeitstempeln_direkt_nacheinander() -> None:
    app = LyricsApp()
    async with app.run_test() as pilot:
        panel = app.query_one(LyricsPanel)
        zeilen = [(1.0, "eins"), (2.0, "zwei")]
        for titel in ("a", "b"):
            panel.show_loading("x", titel)
            panel.show_lyrics("x", titel, "eins", zeilen)
        await pilot.pause()
        panel.update_position(1.5)
        assert [sorted(zeile.classes) for zeile in app.query(LyricLine)] == [["current"], ["upcoming"]]


def test_mehrere_interpreten_im_id3_tag() -> None:
    from mutagen.id3 import ID3, TPE1

    tags = ID3()
    tags.add(TPE1(encoding=3, text=["Erste", "Zweiter"]))
    assert MutagenMetadataReader()._read_tag(tags, "artist", "TPE1") == "Erste"


@pytest.mark.parametrize(("adresse", "erwartet"), [("", None), (" a@example.org ", ["a@example.org"])])
def test_uebersetzung_schickt_nur_die_eigene_adresse(
    adresse: str, erwartet: list[str] | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    urls: list[str] = []

    def aufzeichnen(anfrage: urllib.request.Request, **_: object) -> object:
        urls.append(anfrage.full_url)
        raise OSError

    monkeypatch.setattr("urllib.request.urlopen", aufzeichnen)
    LyricsService(tmp_path, email_provider=lambda: adresse)._translate_chunk("hello", "de")
    assert urllib.parse.parse_qs(urllib.parse.urlsplit(urls[0]).query).get("de") == erwartet


async def test_einstellungen_speichern_die_adresse() -> None:
    from retro_amp.screens.settings_screen import SettingsScreen

    app: App[None] = App()
    ergebnis: list[Any] = []
    async with app.run_test(size=(120, 40)) as pilot:
        await app.push_screen(SettingsScreen({"translation_email": "alt@example.org"}), ergebnis.append)
        feld = app.screen.query_one("#input-translation-email", Input)
        assert feld.value == "alt@example.org"
        feld.value = "neu@example.org"
        await pilot.press("ctrl+s")
        await pilot.pause()
    assert ergebnis[0]["translation_email"] == "neu@example.org"


def test_wav_mit_winziger_abtastrate_wird_nicht_aufgeblasen(tmp_path: Path) -> None:
    datei = tmp_path / "bombe.wav"
    with wave.open(str(datei), "wb") as ziel:
        ziel.setnchannels(1)
        ziel.setsampwidth(1)
        ziel.setframerate(1)
        ziel.writeframes(bytes(100))
    assert SpectrumAnalyzer().load(datei) is False


@pytest.mark.skipif(os.name == "nt", reason="Windows kennt keine Rechtebits")
def test_einstellungen_sind_nur_fuer_den_eigenen_benutzer_lesbar(tmp_path: Path) -> None:
    datei = tmp_path / "settings.json"
    JsonSettingsStore(datei).save({"a": 1})
    assert datei.stat().st_mode & 0o077 == 0
