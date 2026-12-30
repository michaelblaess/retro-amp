"""Loeschen ueber den Papierkorb, mit Auskunft, ob es dort wirklich ankommt.

Windows loescht endgueltig und ohne ein Wort, wenn ein Laufwerk keinen Papierkorb
hat (Netzlaufwerk, USB-Stick), wenn er abgeschaltet ist oder wenn die Datei nicht
hineinpasst. Das muss die Rueckfrage vorher wissen, deshalb `fits_in_trash()`.
"""

from __future__ import annotations

import logging
import shutil
import sys
from pathlib import Path

from send2trash import send2trash

logger = logging.getLogger(__name__)

_DRIVE_FIXED = 3
_BITBUCKET_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\BitBucket\Volume"


def fits_in_trash(path: Path, size_bytes: int) -> bool:
    """Prueft, ob ein Loeschen im Papierkorb landet statt endgueltig zu sein.

    Ausserhalb von Windows immer True: dort meldet das Loeschen selbst einen
    Fehler, wenn es keinen Papierkorb gibt, und die Datei bleibt liegen.

    Args:
        path: Datei oder Ordner, der geloescht werden soll
        size_bytes: Groesse, bei einem Ordner mit allem darin

    Returns:
        False, wenn Windows die Datei endgueltig loeschen wuerde
    """
    if sys.platform != "win32":
        return True
    root = path.absolute().anchor
    if _drive_type(root) != _DRIVE_FIXED:
        return False
    limit = _trash_limit(root)
    return limit is None or size_bytes <= limit


def move_to_trash(path: Path) -> None:
    """Verschiebt eine Datei oder einen Ordner in den Papierkorb.

    Raises:
        OSError: wenn das nicht geht, die Datei liegt dann noch an ihrem Platz
    """
    send2trash(str(path))


def delete_permanently(path: Path) -> None:
    """Loescht eine Datei oder einen Ordner samt Inhalt ohne Papierkorb.

    Raises:
        OSError: wenn das Loeschen scheitert
    """
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink()


def _drive_type(root: str) -> int:
    """Art des Laufwerks nach GetDriveTypeW, 3 ist eine fest eingebaute Platte."""
    if sys.platform != "win32":
        return _DRIVE_FIXED
    import ctypes

    return int(ctypes.windll.kernel32.GetDriveTypeW(root))


def _trash_limit(root: str) -> int | None:
    """Groesse des Papierkorbs eines Laufwerks in Byte.

    Returns:
        0, wenn der Papierkorb abgeschaltet ist, None wenn nichts eingestellt ist
    """
    if sys.platform != "win32":
        return None
    import ctypes
    import winreg

    volume = ctypes.create_unicode_buffer(64)
    if not ctypes.windll.kernel32.GetVolumeNameForVolumeMountPointW(root, volume, 64):
        return None
    # Aus "\\?\Volume{guid}\" wird "{guid}", so heisst der Schluessel
    guid = volume.value[volume.value.find("{") : volume.value.find("}") + 1]
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"{_BITBUCKET_KEY}\{guid}") as key:
            if winreg.QueryValueEx(key, "NukeOnDelete")[0]:
                return 0
            return int(winreg.QueryValueEx(key, "MaxCapacity")[0]) * 1024 * 1024
    except OSError:
        logger.debug("Papierkorb-Einstellung nicht lesbar fuer %s", root)
        return None
