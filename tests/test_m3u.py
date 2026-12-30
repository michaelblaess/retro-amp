"""M3U lesen, schreiben und als Playlist uebernehmen."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from retro_amp.domain.models import AudioTrack
from retro_amp.infrastructure import m3u
from retro_amp.infrastructure.m3u import read_m3u, write_m3u
from retro_amp.services.playlist_service import FAVORITES_NAME, PlaylistService

from .conftest import MockPlaylistRepository


def _musik(ordner: Path, *namen: str) -> list[Path]:
    pfade = [ordner / name for name in namen]
    for pfad in pfade:
        pfad.parent.mkdir(parents=True, exist_ok=True)
        pfad.write_bytes(b"")
    return pfade


def test_relative_absolute_und_file_adressen(tmp_path: Path) -> None:
    a, b, c = _musik(tmp_path, "Lied eins.mp3", "sub/zwei.ogg", "drei ä.flac")
    liste = tmp_path / "liste.m3u8"
    liste.write_text(f"#EXTM3U\n#EXTINF:1,x\nLied eins.mp3\n\n{b}\n{c.as_uri()}\n", encoding="utf-8")
    inhalt = read_m3u(liste)
    assert inhalt.paths == [a, b, c]
    assert inhalt.skipped == 0


def test_alte_playlist_in_der_windows_codepage(tmp_path: Path) -> None:
    (titel,) = _musik(tmp_path, "Größe.mp3")
    liste = tmp_path / "alt.m3u"
    liste.write_bytes("Größe.mp3\r\n".encode("cp1252"))
    assert read_m3u(liste).paths == [titel]


def test_kaputte_adresse_kostet_nur_ihren_eintrag(tmp_path: Path) -> None:
    (titel,) = _musik(tmp_path, "a.mp3")
    liste = tmp_path / "kaputt.m3u"
    liste.write_text("http://[kaputt\na.mp3\n", encoding="utf-8")
    inhalt = read_m3u(liste)
    assert inhalt.paths == [titel]
    assert inhalt.skipped == 1


def test_bom_stoert_den_ersten_eintrag_nicht(tmp_path: Path) -> None:
    (titel,) = _musik(tmp_path, "a.mp3")
    liste = tmp_path / "bom.m3u"
    liste.write_bytes(b"\xef\xbb\xbfa.mp3\n")
    assert read_m3u(liste).paths == [titel]


def test_fehlendes_fremdes_und_streams_werden_gezaehlt(tmp_path: Path) -> None:
    (titel, _) = _musik(tmp_path, "a.mp3", "geheim.txt")
    liste = tmp_path / "l.m3u"
    liste.write_text(
        "a.mp3\nweg.mp3\ngeheim.txt\nhttp://example.org/a.mp3\nfile://server/share/a.mp3\n", encoding="utf-8"
    )
    inhalt = read_m3u(liste)
    assert inhalt.paths == [titel]
    assert inhalt.skipped == 4


@pytest.mark.skipif(os.name != "nt", reason="Netzwerkpfade gibt es so nur unter Windows")
@pytest.mark.parametrize(
    "eintrag",
    [r"\\fremd\share\a.mp3", "//fremd/share/a.mp3", r"\\?\UNC\fremd\share\a.mp3", r"\\.\UNC\fremd\share\a.mp3"],
)
def test_fremde_freigabe_wird_nicht_einmal_angefragt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, eintrag: str
) -> None:
    gefragt: list[Path] = []
    monkeypatch.setattr(m3u, "_is_file", lambda pfad: bool(gefragt.append(pfad)))
    liste = tmp_path / "l.m3u"
    liste.write_text(f"{eintrag}\na.mp3\n", encoding="utf-8")
    assert read_m3u(liste).skipped == 2
    assert gefragt == [tmp_path / "a.mp3"]


def test_zu_grosse_datei_wird_abgelehnt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(m3u, "_MAX_BYTES", 10)
    liste = tmp_path / "l.m3u"
    liste.write_bytes(b"x" * 11)
    with pytest.raises(ValueError):
        read_m3u(liste)


def test_hin_und_zurueck(tmp_path: Path) -> None:
    ordner = tmp_path / "Musik"
    drin, raute, draussen = _musik(tmp_path, "Musik/ä b.mp3", "Musik/#1.mp3", "woanders/c.mp3")
    ziel = ordner / "liste.m3u8"
    titel = [
        AudioTrack(path=drin, artist="Wer", title="Zeile\neins\n/etc/passwd", duration_seconds=61.4),
        AudioTrack(path=raute),
        AudioTrack(path=draussen),
    ]
    write_m3u(ziel, titel)
    zeilen = ziel.read_text(encoding="utf-8").splitlines()
    assert zeilen[:3] == ["#EXTM3U", "#EXTINF:61,Wer - Zeile eins /etc/passwd", "ä b.mp3"]
    assert zeilen[-1] == str(draussen)
    assert read_m3u(ziel).paths == [drin, raute, draussen]


def test_import_ueberschreibt_keine_playlist() -> None:
    dienst = PlaylistService(MockPlaylistRepository())
    a, b = Path("a.mp3"), Path("b.mp3")
    dienst.add_to_playlist("Mix", a)
    dienst.add_to_playlist(FAVORITES_NAME, a)
    neu = dienst.import_playlist("mix", [b, a, b])
    assert neu.name == "mix (2)"
    assert dienst.load_playlist_tracks("mix (2)") == [b, a]
    assert dienst.load_playlist_tracks("Mix") == [a]
    assert dienst.import_playlist(FAVORITES_NAME, [b]).name == f"{FAVORITES_NAME} (2)"
