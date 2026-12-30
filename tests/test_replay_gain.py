"""Lautstaerkeangleich ueber die ReplayGain-Werte in den Tags."""

from __future__ import annotations

import wave
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from mutagen._vorbis import VCommentDict
from mutagen.apev2 import APEv2
from mutagen.asf import ASFTags, ASFUnicodeAttribute
from mutagen.id3 import ID3, TXXX
from mutagen.mp4 import MP4FreeForm, MP4Tags
from mutagen.wave import WAVE

from retro_amp.domain.models import AudioTrack, ReplayGain, VolumeLeveling
from retro_amp.infrastructure.metadata_reader import MutagenMetadataReader
from retro_amp.infrastructure.replay_gain import read_replay_gain
from retro_amp.services.player_service import PlayerService

from .conftest import MockAudioPlayer


def _id3() -> ID3:
    tags = ID3()
    tags.add(TXXX(encoding=3, desc="REPLAYGAIN_TRACK_GAIN", text=["-6.50 dB"]))
    tags.add(TXXX(encoding=3, desc="replaygain_album_gain", text=["-7.25 dB"]))
    return tags


def _vorbis() -> VCommentDict:
    tags = VCommentDict()
    tags["REPLAYGAIN_TRACK_GAIN"] = "-6.50 dB"
    tags["REPLAYGAIN_ALBUM_GAIN"] = "-7.25 dB"
    return tags


def _mp4() -> MP4Tags:
    tags = MP4Tags()
    tags["----:com.apple.iTunes:replaygain_track_gain"] = [MP4FreeForm(b"-6.50 dB")]
    tags["----:com.apple.iTunes:replaygain_album_gain"] = [MP4FreeForm(b"-7.25 dB")]
    return tags


def _ape() -> APEv2:
    tags = APEv2()
    tags["REPLAYGAIN_TRACK_GAIN"] = "-6.50 dB"
    tags["REPLAYGAIN_ALBUM_GAIN"] = "-7.25 dB"
    return tags


def _asf() -> ASFTags:
    tags = ASFTags()
    tags["replaygain_track_gain"] = [ASFUnicodeAttribute("-6.50 dB")]
    tags["replaygain_album_gain"] = [ASFUnicodeAttribute("-7.25 dB")]
    return tags


@pytest.mark.parametrize(
    "tags", [_id3(), _vorbis(), _mp4(), _ape(), _asf()], ids=["id3", "vorbis", "mp4", "ape", "asf"]
)
def test_liest_die_werte_aus_jedem_tag_format(tags: Any) -> None:
    assert read_replay_gain(SimpleNamespace(tags=tags)) == ReplayGain(-6.5, -7.25)


def test_opus_rechnet_auf_die_gemeinsame_lautheit_um() -> None:
    tags = VCommentDict()
    tags["R128_TRACK_GAIN"] = "-2560"
    assert read_replay_gain(SimpleNamespace(tags=tags)) == ReplayGain(-5.0, None)


@pytest.mark.parametrize("wert", ["", "laut", "nan", "-900 dB", "1e9"])
def test_unbrauchbare_werte_zaehlen_nicht(wert: str) -> None:
    tags = VCommentDict()
    tags["REPLAYGAIN_TRACK_GAIN"] = wert
    faktor = read_replay_gain(SimpleNamespace(tags=tags)).factor(VolumeLeveling.TRACK)
    assert 0.0 < faktor < 2.0


def test_ohne_tags_bleibt_die_lautstaerke() -> None:
    assert read_replay_gain(SimpleNamespace(tags=None)).factor(VolumeLeveling.TRACK) == 1.0


def test_der_reader_liefert_den_wert_mit(tmp_path: Path) -> None:
    datei = tmp_path / "a.wav"
    with wave.open(str(datei), "wb") as ton:
        ton.setnchannels(1)
        ton.setsampwidth(2)
        ton.setframerate(8000)
        ton.writeframes(b"\0\0" * 800)
    audio = WAVE(str(datei))
    audio.add_tags()
    audio.tags.add(TXXX(encoding=3, desc="replaygain_track_gain", text=["-6.00 dB"]))
    audio.save()
    assert MutagenMetadataReader().read(datei).replay_gain == ReplayGain(-6.0, None)


def test_album_nimmt_den_titelwert_wenn_der_albumwert_fehlt() -> None:
    assert ReplayGain(-20.0, None).factor(VolumeLeveling.ALBUM) == pytest.approx(0.1)
    assert ReplayGain(-20.0, 0.0).factor(VolumeLeveling.ALBUM) == 1.0
    assert ReplayGain(-20.0, 0.0).factor(VolumeLeveling.OFF) == 1.0


class TestPlayer:
    LAUT = AudioTrack(path=Path("laut.mp3"), replay_gain=ReplayGain(-20.0, None))
    LEISE = AudioTrack(path=Path("leise.mp3"), replay_gain=ReplayGain(20.0, None))
    OHNE = AudioTrack(path=Path("ohne.mp3"))

    def test_jeder_titel_bekommt_seinen_wert(self) -> None:
        player = MockAudioPlayer()
        dienst = PlayerService(player)
        dienst.set_volume(0.5)
        dienst.set_leveling(VolumeLeveling.TRACK)
        gehoert = []
        for titel in (self.LAUT, self.OHNE, self.LEISE):
            dienst.play_file(titel)
            gehoert.append(round(player.volume, 3))
        # Der leise Titel stoesst an die volle Lautstaerke
        assert gehoert == [0.05, 0.5, 1.0]
        assert dienst.state.volume == 0.5

    def test_umschalten_wirkt_sofort(self) -> None:
        player = MockAudioPlayer()
        dienst = PlayerService(player)
        dienst.set_volume(0.5)
        dienst.play_file(self.LAUT)
        assert player.volume == 0.5
        dienst.set_leveling(VolumeLeveling.TRACK)
        assert player.volume == pytest.approx(0.05)
        dienst.set_leveling(VolumeLeveling.OFF)
        assert player.volume == 0.5
