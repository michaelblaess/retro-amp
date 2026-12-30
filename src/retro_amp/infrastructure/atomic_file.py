"""Dateien so schreiben, dass nie ein halber Inhalt liegen bleibt."""

from __future__ import annotations

import contextlib
import os
from pathlib import Path


def write_text_atomic(path: Path, text: str) -> None:
    """Schreibt ueber eine Temp-Datei im selben Ordner und tauscht sie aus.

    Bricht der Prozess mittendrin ab, bleibt die bisherige Datei unversehrt.

    Args:
        path: Zieldatei, der Ordner wird bei Bedarf angelegt
        text: neuer Inhalt

    Raises:
        OSError: wenn sich die Datei nicht schreiben oder austauschen laesst
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        # Nur fuer den eigenen Benutzer lesbar: settings.json kann einen API-Schluessel
        # enthalten, und die neue Datei erbt die Rechte der ersetzten nicht
        with open(
            temp, "w", encoding="utf-8", newline="\n", opener=lambda name, flags: os.open(name, flags, 0o600)
        ) as f:
            f.write(text)
        os.replace(temp, path)
    except OSError:
        with contextlib.suppress(OSError):
            temp.unlink()
        raise
