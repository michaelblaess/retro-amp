"""ReplayGain-Werte aus den Tags lesen, so wie sie die Formate jeweils ablegen."""

from __future__ import annotations

import re
from typing import Any

from ..domain.models import ReplayGain

_NUMBER = re.compile(r"[-+]?\d+(?:[.,]\d+)?")

# Opus rechnet auf -23 LUFS, ReplayGain auf -18
_R128_OFFSET_DB = 5.0
# Groessere Werte kommen nicht aus einer Messung, sondern aus einem kaputten Tag
_LIMIT_DB = 40.0


def read_replay_gain(audio: Any) -> ReplayGain:
    """Liest Titel- und Albumwert aus einer mit mutagen geoeffneten Datei.

    ID3 nennt das Feld ``TXXX:replaygain_track_gain``, MP4
    ``----:com.apple.iTunes:replaygain_track_gain``, Vorbis, APE und ASF nur
    ``replaygain_track_gain``. Verglichen wird deshalb der Teil hinter dem
    letzten Doppelpunkt, ohne Gross- und Kleinschreibung.
    """
    tags = getattr(audio, "tags", None)
    if tags is None:
        return ReplayGain()
    found = {str(key).rsplit(":", 1)[-1].lower(): tags[key] for key in set(tags.keys()) if _is_gain(str(key))}
    return ReplayGain(track_db=_gain(found, "track"), album_db=_gain(found, "album"))


def _is_gain(key: str) -> bool:
    return key.lower().endswith("_gain")


def _gain(found: dict[str, Any], kind: str) -> float | None:
    classic = _to_number(found.get(f"replaygain_{kind}_gain"))
    if classic is not None:
        return _checked(classic)
    # Opus: Ganzzahl in 256stel Dezibel
    r128 = _to_number(found.get(f"r128_{kind}_gain"))
    return None if r128 is None else _checked(r128 / 256 + _R128_OFFSET_DB)


def _checked(value: float) -> float | None:
    return value if abs(value) <= _LIMIT_DB else None


def _to_number(value: Any) -> float | None:
    """Zahl am Anfang eines Tag-Werts, etwa ``-6.48 dB``."""
    if value is None:
        return None
    if isinstance(value, list):
        value = value[0] if value else ""
    elif getattr(value, "text", None):
        value = value.text[0]
    text = bytes(value).decode("utf-8", errors="replace") if isinstance(value, bytes) else str(value)
    match = _NUMBER.match(text.strip())
    return float(match.group().replace(",", ".")) if match else None
