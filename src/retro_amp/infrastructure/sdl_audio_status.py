"""Erkennt, ob SDL das geoeffnete Tongeraet verloren hat.

Verschwindet das Geraet (USB-Lautsprecher abgezogen, Standby, Dockingstation),
haengt SDL es ab und spielt ins Leere weiter: get_busy() bleibt True und get_pos()
zaehlt weiter. pygame reicht den Verlust nicht durch, nur die Statusabfrage von SDL
selbst zeigt ihn (belegt mit SDL 2.28.4 unter Windows).
"""

from __future__ import annotations

import ctypes
import functools
import logging
import sys

import pygame.base
import pygame.mixer

logger = logging.getLogger(__name__)

# SDL_OpenAudioDevice vergibt IDs ab 2 (1 ist die alte SDL_OpenAudio-API), Obergrenze 16
_DEVICE_IDS = range(2, 17)
_STATUS_STOPPED = 0


@functools.cache
def _sdl_library() -> ctypes.CDLL | None:
    """Liefert die von pygame bereits geladene SDL2-Bibliothek.

    Returns:
        Die Bibliothek oder None, wenn sie sich nicht ansprechen laesst
    """
    try:
        if sys.platform == "win32":
            kernel32 = ctypes.WinDLL("kernel32")
            kernel32.GetModuleHandleW.restype = ctypes.c_void_p
            kernel32.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
            handle = kernel32.GetModuleHandleW("SDL2.dll")
            if not handle:
                raise OSError("SDL2.dll ist nicht geladen")
            library = ctypes.CDLL("SDL2.dll", handle=handle)
        else:
            # dlsym sucht auch in den Abhaengigkeiten des Moduls, der Dateiname der
            # mitgelieferten SDL-Bibliothek muss deshalb nicht bekannt sein
            library = ctypes.CDLL(pygame.base.__file__)
        library.SDL_GetAudioDeviceStatus.argtypes = [ctypes.c_uint32]
        library.SDL_GetAudioDeviceStatus.restype = ctypes.c_int
        return library
    except (OSError, AttributeError, TypeError):
        logger.warning("SDL-Statusabfrage nicht verfuegbar, Geraeteverlust bleibt unerkannt", exc_info=True)
        return None


def output_device_lost() -> bool:
    """Prueft, ob der Mixer offen ist, sein Tongeraet aber nicht mehr.

    Returns:
        True nur bei nachgewiesenem Verlust, sonst False
    """
    if not pygame.mixer.get_init():
        return False
    library = _sdl_library()
    if library is None:
        return False
    return all(library.SDL_GetAudioDeviceStatus(device_id) == _STATUS_STOPPED for device_id in _DEVICE_IDS)
