"""Settings-Persistenz in ~/.retro-amp/settings.json."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from .atomic_file import write_text_atomic

logger = logging.getLogger(__name__)

_SETTINGS_DIR = Path.home() / ".retro-amp"
_SETTINGS_FILE = _SETTINGS_DIR / "settings.json"

# Defaults
_DEFAULTS: dict[str, object] = {
    "theme": "textual-dark",
    "volume": 0.8,
    "last_path": "",
    "music_library": "",
    "quick_jump_collapsed": True,  # Schnellzugriff im Dateien-Tab eingeklappt
    "cover_renderer": "halfblock",  # halfblock | graphics (TGP/Sixel)
    # Tastenbelegung. Leer heisst "noch nicht entschieden" - dann entscheidet
    # die Plattform (siehe keymap.style_from_settings).
    "keymap_style": "",  # "" | classic | function_keys
    "keymap_vim": False,
    "keymap_custom": {},  # Aktion -> Tastenliste, vom Anwender in der Datei
}


class JsonSettingsStore:
    """SettingsStore-Implementation mit JSON-Dateien.

    Implementiert das SettingsStore-Protocol aus domain/protocols.py.
    Fail-safe: bei korrupter Datei werden Defaults verwendet, die Datei selbst
    wird als ``settings.json.defekt`` aufgehoben.
    """

    def __init__(self, settings_file: Path | None = None) -> None:
        self._file = settings_file or _SETTINGS_FILE

    def load(self) -> dict[str, object]:
        """Laedt Settings. Gibt Defaults zurueck bei Fehler."""
        result = dict(_DEFAULTS)
        if not self._file.is_file():
            return result

        try:
            raw = self._file.read_text(encoding="utf-8")
            data = json.loads(raw)
            if isinstance(data, dict):
                result.update(data)
        except OSError:
            logger.warning("Settings nicht lesbar, verwende Defaults: %s", self._file, exc_info=True)
        except ValueError:
            # JSONDecodeError und UnicodeDecodeError sind beide ValueError
            logger.warning("Settings sind defekt, verwende Defaults: %s", self._file, exc_info=True)
            self._keep_broken_file()

        return result

    def _keep_broken_file(self) -> None:
        """Legt eine defekte Datei beiseite, bevor das naechste Speichern sie ueberschreibt."""
        try:
            os.replace(self._file, self._file.with_name(f"{self._file.name}.defekt"))
        except OSError:
            logger.warning("Defekte Settings liessen sich nicht aufheben", exc_info=True)

    def save(self, data: dict[str, object]) -> None:
        """Speichert Settings."""
        try:
            write_text_atomic(self._file, json.dumps(data, indent=2, ensure_ascii=False))
        except (OSError, TypeError, ValueError):
            logger.warning("Settings konnten nicht gespeichert werden: %s", self._file, exc_info=True)
