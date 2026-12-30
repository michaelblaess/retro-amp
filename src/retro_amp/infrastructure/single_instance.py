"""Single-Instance-Mechanismus via Lock-Datei und Play-Request-Datei.

Verhindert mehrere gleichzeitige Instanzen von retro-amp.
Neue Instanzen schreiben den Dateipfad in eine Request-Datei,
die laufende Instanz prueft diese periodisch per Timer.
"""

from __future__ import annotations

import contextlib
import logging
import os
import sys
from pathlib import Path

from .atomic_file import write_text_atomic

logger = logging.getLogger(__name__)

_LOCK_DIR = Path.home() / ".retro-amp"
_LOCK_FILE = _LOCK_DIR / "instance.lock"
_PLAY_REQUEST = _LOCK_DIR / "play_request"


def _is_process_alive(pid: int) -> bool:
    """Prueft ob ein Prozess mit der gegebenen PID noch laeuft."""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        # Windows: OpenProcess allein reicht nicht — gibt auch fuer beendete
        # Prozesse ein Handle zurueck wenn das Kernel-Objekt noch existiert.
        # WaitForSingleObject(handle, 0) ist zuverlaessig:
        # WAIT_TIMEOUT (258) = Prozess laeuft, WAIT_OBJECT_0 (0) = beendet.
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        # Ohne Typen behandelt ctypes ein HANDLE als 32-Bit-Zahl
        kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        SYNCHRONIZE = 0x00100000
        handle = kernel32.OpenProcess(SYNCHRONIZE, False, pid)
        if not handle:
            return False
        WAIT_TIMEOUT = 258
        result = kernel32.WaitForSingleObject(handle, 0)
        kernel32.CloseHandle(handle)
        return bool(result == WAIT_TIMEOUT)
    # Unix: Signal 0 prueft nur ob der Prozess existiert
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except (ProcessLookupError, OSError):
        return False


def is_already_running() -> bool:
    """Prueft ob eine Instanz laeuft (Lock-Datei + PID-Check)."""
    pid = _lock_owner()
    return pid is not None and _is_process_alive(pid)


def _lock_owner() -> int | None:
    """PID aus der Lock-Datei, None wenn sie fehlt oder unlesbar ist."""
    try:
        return int(_LOCK_FILE.read_text(encoding="utf-8").strip())
    except (ValueError, OSError):
        return None


def send_play_request(file_path: str) -> bool:
    """Schreibt einen Play-Request fuer die laufende Instanz.

    Returns True wenn eine Instanz laeuft und der Request geschrieben wurde.
    """
    if not is_already_running():
        return False
    try:
        # Atomar: die laufende Instanz schaut jede halbe Sekunde nach und saehe
        # sonst eine leere oder halbe Datei
        write_text_atomic(_PLAY_REQUEST, file_path)
        return True
    except OSError:
        return False


def acquire_lock() -> None:
    """Schreibt die Lock-Datei mit der aktuellen PID.

    Registriert atexit-Handler als Fallback, falls on_unmount
    nicht aufgerufen wird (z.B. Terminal geschlossen).
    """
    import atexit

    _LOCK_DIR.mkdir(parents=True, exist_ok=True)
    _LOCK_FILE.write_text(str(os.getpid()), encoding="utf-8")
    atexit.register(release_lock)


def release_lock() -> None:
    """Entfernt Lock-Datei und ggf. offene Play-Requests.

    Gehoert der Lock inzwischen einer anderen Instanz, bleibt beides stehen -
    sonst waere die noch laufende fuer Doppelklicks nicht mehr erreichbar.
    """
    if _lock_owner() not in (None, os.getpid()):
        return
    for f in (_LOCK_FILE, _PLAY_REQUEST):
        with contextlib.suppress(OSError):
            f.unlink()


def read_play_request() -> str | None:
    """Liest und loescht einen Play-Request.

    Returns den Dateipfad oder None wenn kein Request vorhanden.
    """
    if not _PLAY_REQUEST.is_file():
        return None
    try:
        path = _PLAY_REQUEST.read_text(encoding="utf-8").strip()
        _PLAY_REQUEST.unlink()
        return path if path else None
    except (OSError, UnicodeDecodeError):
        logger.debug("Play-Request nicht lesbar", exc_info=True)
        return None
