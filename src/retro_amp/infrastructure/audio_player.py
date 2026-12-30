"""Audio-Playback via pygame.mixer.

OGG/Opus-Dateien werden per pyogg dekodiert und als WAV-Stream geladen,
da pygame's SDL_mixer nur Vorbis (nicht Opus) unterstuetzt.

SID-Dateien (C64) werden per sidplayfp Subprocess zu WAV dekodiert,
falls sidplayfp installiert ist.

M4A/AAC-Dateien werden per ffmpeg Subprocess zu WAV dekodiert,
da pygame's SDL_mixer keinen AAC-Decoder hat.

Diese Umwandlungen laufen im Hintergrund, die Oberflaeche bleibt dabei bedienbar.
"""

from __future__ import annotations

import ctypes
import io
import logging
import shutil
import struct
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pygame
import pygame.mixer

from ..i18n import t
from .cloud_files import is_cloud_placeholder
from .sdl_audio_status import output_device_lost

logger = logging.getLogger(__name__)

# Unterstuetzte Formate fuer pygame.mixer (nativ)
_PYGAME_FORMATS = {".mp3", ".ogg", ".oga", ".opus", ".flac", ".wav", ".mod", ".xm", ".s3m", ".m4a"}

# OGG-Endungen die Opus enthalten koennten
_OGG_EXTENSIONS = {".ogg", ".oga", ".opus"}

# Formate die ffmpeg-Dekodierung benoetigen
FFMPEG_FORMATS = {".m4a", ".aac", ".wma", ".mpc", ".mp+"}

# Tracker-Module: play(start=...) meint dort eine Pattern-Nummer, keine Sekunden
_TRACKER_FORMATS = {".mod", ".xm", ".s3m"}

# Abstand zwischen zwei Versuchen, solange gar kein Tongeraet da ist
_OUTPUT_RETRY_SECONDS = 3.0


def _is_opus(path: Path) -> bool:
    """Prueft ob eine OGG-Datei Opus-kodiert ist (Header-Check)."""
    try:
        with open(path, "rb") as f:
            header = f.read(40)
            # OGG/Opus hat 'OpusHead' im ersten OGG-Segment
            return b"OpusHead" in header
    except Exception:
        return False


def _decode_opus_to_wav(path: Path) -> io.BytesIO:
    """Dekodiert eine OGG/Opus-Datei zu einem WAV-Stream im Speicher."""
    import pyogg

    opus = pyogg.OpusFile(str(path))
    pcm = ctypes.cast(
        opus.buffer,
        ctypes.POINTER(ctypes.c_char * opus.buffer_length),
    ).contents.raw

    channels: int = opus.channels
    sample_rate: int = opus.frequency
    bits = 16
    data_size = len(pcm)

    wav = io.BytesIO()
    wav.write(b"RIFF")
    wav.write(struct.pack("<I", 36 + data_size))
    wav.write(b"WAVE")
    wav.write(b"fmt ")
    wav.write(
        struct.pack(
            "<IHHIIHH",
            16,
            1,
            channels,
            sample_rate,
            sample_rate * channels * bits // 8,
            channels * bits // 8,
            bits,
        )
    )
    wav.write(b"data")
    wav.write(struct.pack("<I", data_size))
    wav.write(pcm)
    wav.seek(0)
    return wav


# SID startet zweistufig: erst ein kurzer Anfang (sidplayfp braucht dafuer gut eine
# Sekunde), die volle Laenge dekodiert ein Hintergrund-Thread und wird dann an der
# aktuellen Stelle eingewechselt. Volle 180 s dauern sonst rund 8 s, in denen nichts
# spielt (gemessen mit sidplayfp 3.2.1).
_SID_PREVIEW_SECONDS = 15
_SID_FULL_SECONDS = 180


def _find_sidplayfp() -> str | None:
    """Sucht nach sidplayfp im PATH."""
    return shutil.which("sidplayfp") or shutil.which("sidplay2")


def _decode_sid_to_wav(path: Path, duration: int = 180) -> io.BytesIO | None:
    """Dekodiert eine SID-Datei zu einem WAV-Stream per sidplayfp.

    Args:
        path: Pfad zur SID-Datei
        duration: Maximale Spieldauer in Sekunden (Default: 3 Minuten)

    Returns:
        WAV-Stream oder None wenn sidplayfp nicht verfuegbar
    """
    sid_bin = _find_sidplayfp()
    if not sid_bin:
        logger.warning("sidplayfp nicht gefunden — SID-Playback nicht verfuegbar")
        return None

    # sidplayfp kennt keine Ausgabe nach stdout: "--wav=-" legt eine Datei "=-.wav"
    # im Arbeitsordner an (belegt mit sidplayfp 3.2.1). Deshalb in eine temporaere
    # Datei schreiben, "-w<datei>" verstehen Version 2 und 3.
    with tempfile.TemporaryDirectory(prefix="retro-amp-sid-") as ordner:
        ziel = Path(ordner) / "sid.wav"
        return _run_sidplayfp(sid_bin, path, ziel, duration)


def _run_sidplayfp(sid_bin: str, path: Path, ziel: Path, duration: int) -> io.BytesIO | None:
    """Ruft sidplayfp auf und liest die erzeugte WAV-Datei.

    Args:
        sid_bin: Pfad zu sidplayfp
        path: Pfad zur SID-Datei
        ziel: Pfad der WAV-Datei, die sidplayfp schreiben soll
        duration: Maximale Spieldauer in Sekunden

    Returns:
        WAV-Stream oder None bei einem Fehler
    """
    try:
        result = subprocess.run(
            [
                sid_bin,
                f"-w{ziel}",  # WAV-Datei
                f"-t{duration}",  # Maximale Dauer
                "-f44100",  # Sample Rate
                str(path),
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=duration + 10,
        )
        if result.returncode != 0 or not ziel.is_file() or ziel.stat().st_size < 44:
            logger.warning("sidplayfp Fehler fuer %s: %s", path, result.stderr[:200])
            return None
        return io.BytesIO(ziel.read_bytes())
    except FileNotFoundError:
        logger.warning("sidplayfp nicht gefunden")
        return None
    except subprocess.TimeoutExpired:
        logger.warning("sidplayfp Timeout fuer %s", path)
        return None
    except Exception:
        logger.exception("SID-Dekodierung fehlgeschlagen fuer %s", path)
        return None


def _find_ffmpeg() -> str | None:
    """Sucht nach ffmpeg im PATH."""
    return shutil.which("ffmpeg")


def _decode_with_ffmpeg(path: Path) -> io.BytesIO | None:
    """Dekodiert eine Audio-Datei zu einem WAV-Stream per ffmpeg.

    Args:
        path: Pfad zur Audio-Datei (M4A, AAC, WMA etc.)

    Returns:
        WAV-Stream oder None wenn ffmpeg nicht verfuegbar
    """
    wav = _run_ffmpeg(path, "wav", channels=2)
    return None if wav is None or len(wav) < 44 else io.BytesIO(wav)


def decode_to_mono(path: Path) -> bytes | None:
    """Dekodiert per ffmpeg zu rohem PCM: ein Kanal, 16 Bit, 44,1 kHz."""
    return _run_ffmpeg(path, "s16le", channels=1) or None


def _run_ffmpeg(path: Path, output_format: str, channels: int) -> bytes | None:
    ffmpeg_bin = _find_ffmpeg()
    if not ffmpeg_bin:
        logger.warning(
            "ffmpeg nicht gefunden — M4A/AAC-Playback nicht verfuegbar. "
            "Installation: choco install ffmpeg (Windows), "
            "apt install ffmpeg (Linux), brew install ffmpeg (macOS)"
        )
        return None

    try:
        result = subprocess.run(
            [
                ffmpeg_bin,
                "-nostdin",
                "-i",
                str(path),
                "-f",
                output_format,
                "-acodec",
                "pcm_s16le",
                "-ar",
                "44100",
                "-ac",
                str(channels),
                "-",  # nach stdout
            ],
            # ffmpeg liest sonst Tastendruecke, die der Oberflaeche gehoeren
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=60,
        )
        if result.returncode != 0:
            stderr = result.stderr.decode("utf-8", errors="replace")[:200]
            logger.warning("ffmpeg Fehler fuer %s: %s", path, stderr)
            return None
        return result.stdout
    except FileNotFoundError:
        logger.warning("ffmpeg nicht gefunden")
        return None
    except subprocess.TimeoutExpired:
        logger.warning("ffmpeg Timeout fuer %s", path)
        return None
    except Exception:
        logger.exception("ffmpeg-Dekodierung fehlgeschlagen fuer %s", path)
        return None


class PygameAudioPlayer:
    """AudioPlayer-Implementation mit pygame.mixer.

    Implementiert das AudioPlayer-Protocol aus domain/protocols.py.
    OGG/Opus-Dateien werden automatisch per pyogg dekodiert.
    SID-Dateien werden per sidplayfp Subprocess dekodiert (falls installiert).
    """

    # Zustand der Dekodierung im Hintergrund. Als Klassenwerte, damit auch ein per
    # __new__ gebauter Player (Tests) sie hat. Es gibt genau einen Player je App,
    # das geteilte Lock ist deshalb unkritisch. Es wird nie waehrend des Dekodierens
    # gehalten, sonst staende die Oberflaeche doch wieder.
    _generation: int = 0  # steigt mit jedem Titel, ein aelterer Thread verwirft sein Ergebnis
    _loading: bool = False  # der Titel hat noch nicht begonnen
    _start_position: float = 0.0  # Sprung, der vor dem Beginn kam
    _error: str | None = None
    _sid_pending: bool = False  # die volle SID-Fassung fehlt noch
    _paused: bool = False
    _lock = threading.Lock()
    # Wer schnell weiterblaettert, soll keine Reihe von ffmpeg-Prozessen anwerfen.
    # Wer hier warten musste und inzwischen ueberholt ist, faengt gar nicht erst an.
    _decode_slots = threading.Semaphore(2)
    _sid_full_slot = threading.Semaphore(1)

    # Zustand nach einem verlorenen Tongeraet, aus demselben Grund als Klassenwerte.
    # _output_lost heisst: der Mixer ist zu und wartet auf ein neues Geraet.
    _output_lost: bool = False
    _resume_position: float | None = None
    _next_output_retry: float = 0.0
    _volume: float | None = None
    _decoded_wav: io.BytesIO | None = None

    def __init__(self, frequency: int = 44100, buffer_size: int = 8192) -> None:
        self._initialized = False
        self._frequency = frequency
        self._buffer_size = buffer_size
        self._current_path: Path | None = None
        self._seek_offset: float = 0.0
        self._init_mixer()

    def _init_mixer(self) -> None:
        """Initialisiert pygame.mixer."""
        try:
            if not pygame.mixer.get_init():
                pygame.mixer.init(
                    frequency=self._frequency,
                    size=-16,
                    channels=2,
                    buffer=self._buffer_size,
                )
            self._initialized = True
        except Exception:
            logger.exception("pygame.mixer konnte nicht initialisiert werden")
            self._initialized = False

    def play(self, path: Path) -> None:
        """Spielt eine Audio-Datei ab.

        Formate, die erst umgewandelt werden muessen, beginnen erst danach. Der
        Aufruf kommt trotzdem sofort zurueck: is_loading() sagt, ob es noch
        laeuft, take_error() ob es gescheitert ist.
        """
        self._cancel_decoding()
        self._output_lost = False
        if self._initialized and output_device_lost():
            logger.info("Tongeraet verloren, Mixer wird vor dem naechsten Titel neu geoeffnet")
            pygame.mixer.quit()
            self._initialized = False
        if not self._initialized:
            self._init_mixer()
            self._apply_volume()
        if not self._initialized:
            raise RuntimeError(t("error.no_audio_device"))

        self._decoded_wav = None
        self._paused = False
        decode = self._decoder_for(path)
        if decode is not None:
            self._play_decoded(path, decode)
            return
        try:
            pygame.mixer.music.load(str(path))
            pygame.mixer.music.play()
            self._current_path = path
            self._seek_offset = 0.0
        except RuntimeError as error:
            # pygame.error ist ein RuntimeError. Bei einem Cloud-Platzhalter ist die
            # Meldung "corrupt mp3" falsch - die Datei ist heil, nur nicht lokal da.
            if is_cloud_placeholder(path):
                raise RuntimeError(t("error.cloud_only", name=path.name)) from error
            raise
        except Exception as error:
            # Nicht verschlucken: der Aufrufer hielte den Titel sonst fuer gestartet
            logger.exception("Fehler beim Abspielen von %s", path)
            raise RuntimeError(t("error.decode_failed", name=path.name)) from error

    @staticmethod
    def _decoder_for(path: Path) -> Callable[[Path], io.BytesIO | None] | None:
        """Umwandlung nach WAV fuer Formate, die pygame nicht selbst kann.

        Raises:
            RuntimeError: wenn das noetige Programm nicht installiert ist
        """
        ext = path.suffix.lower()
        if ext == ".sid":
            if not _find_sidplayfp():
                raise RuntimeError(t("error.sidplayfp_missing"))
            return lambda source: _decode_sid_to_wav(source, duration=_SID_PREVIEW_SECONDS)
        if ext in FFMPEG_FORMATS:
            if not _find_ffmpeg():
                raise RuntimeError(t("error.ffmpeg_missing"))
            return lambda source: _decode_with_ffmpeg(source)
        if ext in _OGG_EXTENSIONS and _is_opus(path):
            return lambda source: _decode_opus_to_wav(source)
        return None

    def _play_decoded(self, path: Path, decode: Callable[[Path], io.BytesIO | None]) -> None:
        """Startet die Umwandlung im Hintergrund, der vorige Titel verstummt sofort.

        Bei SID laeuft daneben die volle Laenge an, sie loest den kurzen Anfang ab.
        """
        is_sid = path.suffix.lower() == ".sid"
        with self._lock:
            pygame.mixer.music.stop()
            generation = self._generation
            self._loading = True
            self._sid_pending = is_sid
            self._start_position = 0.0
            self._current_path = path
            self._seek_offset = 0.0
        self._in_background("retro-amp-decode", self._decode_and_start, path, generation, decode)
        if is_sid:
            self._in_background("retro-amp-sid-full", self._upgrade_sid, path, generation)

    @staticmethod
    def _in_background(name: str, target: Callable[..., None], *args: object) -> None:
        threading.Thread(target=target, args=args, name=name, daemon=True).start()

    def _decode_and_start(self, path: Path, generation: int, decode: Callable[[Path], io.BytesIO | None]) -> None:
        """Wandelt eine Datei um und beginnt sie, wenn sie noch gewuenscht ist.

        Args:
            path: Pfad zur Audio-Datei
            generation: Zaehlerstand beim Start - ist er inzwischen weiter, wurde
                ein anderer Titel gestartet oder gestoppt und das Ergebnis entfaellt
            decode: Umwandlung nach WAV
        """
        with self._decode_slots:
            if generation != self._generation:
                return
            try:
                wav = decode(path)
            except Exception:
                logger.exception("Umwandlung fehlgeschlagen: %s", path)
                wav = None
        with self._lock:
            if generation != self._generation or not self._loading:
                return
            if wav is None:
                self._fail(path)
            elif self._sid_pending and self._start_position >= _SID_PREVIEW_SECONDS:
                # Der Sprung geht ueber den kurzen Anfang hinaus, erst die volle Fassung reicht so weit
                return
            else:
                self._begin(path, wav, self._start_position)

    def _upgrade_sid(self, path: Path, generation: int) -> None:
        """Dekodiert die volle SID-Laenge im Hintergrund und wechselt an der aktuellen Stelle.

        Args:
            path: Pfad zur SID-Datei
            generation: Zaehlerstand beim Start, siehe `_decode_and_start()`
        """
        with self._sid_full_slot:
            if generation != self._generation:
                return
            full = _decode_sid_to_wav(path, duration=_SID_FULL_SECONDS)
        with self._lock:
            if generation != self._generation:
                return
            self._sid_pending = False
            if full is None:
                logger.warning("Volle SID-Dekodierung fehlgeschlagen, es bleibt beim Anfang: %s", path)
                if self._loading and self._start_position >= _SID_PREVIEW_SECONDS:
                    self._fail(path)
                return
            if self._loading:
                position = self._start_position
            elif not self._output_lost and not pygame.mixer.music.get_busy() and not self._paused:
                # Ist der Anfang schon ausgelaufen, liefert pygame keine Position mehr
                position = float(_SID_PREVIEW_SECONDS)
            else:
                position = self.get_position()
            self._begin(path, full, position)

    def _begin(self, path: Path, wav: io.BytesIO, position: float) -> None:
        """Spielt eine fertige Umwandlung ab ``position``. Nur mit gehaltenem Lock aufrufen."""
        was_loading, self._loading = self._loading, False
        self._decoded_wav = wav
        if self._output_lost:
            # Kein Mixer offen - recover_output() spielt die Fassung dann weiter
            self._resume_position = position
            return
        try:
            pygame.mixer.music.load(wav)
            pygame.mixer.music.play(start=position)
            self._seek_offset = position
            if self._paused:
                pygame.mixer.music.pause()
        except Exception:
            logger.exception("Umgewandelter Titel laesst sich nicht abspielen: %s", path)
            if was_loading:
                self._fail(path)

    def _fail(self, path: Path) -> None:
        """Meldet einen Titel, der nicht beginnen konnte. Nur mit gehaltenem Lock aufrufen."""
        self._generation += 1
        self._loading = self._sid_pending = False
        self._error = t("error.cloud_only" if is_cloud_placeholder(path) else "error.decode_failed", name=path.name)

    def _cancel_decoding(self) -> None:
        """Verwirft jede noch laufende Umwandlung."""
        with self._lock:
            self._generation += 1
            self._loading = self._sid_pending = False
            self._error = None

    def is_loading(self) -> bool:
        """Sagt, ob der Titel noch umgewandelt wird und deshalb nichts zu hoeren ist."""
        return self._loading

    def take_error(self) -> str | None:
        """Gibt den Fehler eines nachtraeglich gescheiterten Titels genau einmal heraus."""
        with self._lock:
            error, self._error = self._error, None
            return error

    def pause(self) -> None:
        """Pausiert die Wiedergabe."""
        with self._lock:
            self._paused = True
            if self._initialized:
                pygame.mixer.music.pause()

    def unpause(self) -> None:
        """Setzt die Wiedergabe fort."""
        with self._lock:
            self._paused = False
            if self._initialized:
                pygame.mixer.music.unpause()

    def stop(self) -> None:
        """Stoppt die Wiedergabe."""
        self._output_lost = False
        self._cancel_decoding()
        if self._initialized:
            pygame.mixer.music.stop()
            self._current_path = None

    def unload(self) -> None:
        """Entlaedt die aktuelle Datei und gibt den File-Handle frei."""
        self._output_lost = False
        self._cancel_decoding()
        if self._initialized:
            pygame.mixer.music.stop()
            pygame.mixer.music.unload()
            self._current_path = None
            self._decoded_wav = None

    def set_volume(self, volume: float) -> None:
        """Setzt die Lautstaerke (0.0 bis 1.0)."""
        self._volume = max(0.0, min(1.0, volume))
        self._apply_volume()

    def _apply_volume(self) -> None:
        """Uebertraegt die gemerkte Lautstaerke auf den offenen Mixer."""
        if self._initialized and self._volume is not None:
            pygame.mixer.music.set_volume(self._volume)

    def recover_output(self) -> bool:
        """Oeffnet die Tonausgabe neu, wenn ihr Geraet verschwunden ist.

        Der laufende Titel geht auf dem aktuellen Standardgeraet an derselben Stelle
        weiter. Ist gerade gar kein Geraet da, bleibt der Titel stehen und der
        naechste Aufruf versucht es nach kurzer Pause wieder.

        Returns:
            True, wenn die Ausgabe gerade neu verbunden wurde
        """
        with self._lock:
            if not self._output_lost:
                if not self._initialized or not output_device_lost():
                    return False
                self._release_output()
            if time.monotonic() < self._next_output_retry:
                return False
            self._init_mixer()
            if not self._initialized:
                self._next_output_retry = time.monotonic() + _OUTPUT_RETRY_SECONDS
                return False
            self._output_lost = False
            self._next_output_retry = 0.0
            self._apply_volume()
            self._resume_current()
            logger.info("Tonausgabe neu verbunden")
            return True

    def _release_output(self) -> None:
        """Merkt sich die Stelle im Titel und schliesst den Mixer ohne Geraet."""
        logger.info("Tongeraet verloren, Mixer wird neu geoeffnet")
        # Ein bereits ausgelaufener Titel darf nicht von vorn beginnen
        ended = not pygame.mixer.music.get_busy() and not self._paused
        self._resume_position = None if ended and not self._loading else self.get_position()
        # mixer.quit() schliesst die geladenen Streams, deshalb vorher kopieren
        if self._decoded_wav is not None:
            self._decoded_wav = io.BytesIO(self._decoded_wav.getvalue())
        pygame.mixer.quit()
        self._initialized = False
        self._output_lost = True

    def _resume_current(self) -> None:
        """Laedt den aktuellen Titel in den neuen Mixer und spielt an der alten Stelle weiter."""
        path = self._current_path
        position = self._resume_position
        if path is None or position is None or self._loading:
            return
        if path.suffix.lower() in _TRACKER_FORMATS:
            position = 0.0
        try:
            pygame.mixer.music.load(self._decoded_wav or str(path))
            pygame.mixer.music.play(start=position)
            self._seek_offset = position
            if self._paused:
                pygame.mixer.music.pause()
        except Exception:
            logger.exception("Titel laesst sich nach dem Geraetewechsel nicht fortsetzen: %s", path)

    def get_position(self) -> float:
        """Gibt die aktuelle Position in Sekunden zurueck."""
        if self._loading:
            return self._start_position
        if self._output_lost:
            return self._resume_position or 0.0
        if not self._initialized:
            return 0.0
        pos_ms = pygame.mixer.music.get_pos()
        if pos_ms < 0:
            return 0.0
        return self._seek_offset + pos_ms / 1000.0

    def seek(self, position_seconds: float) -> None:
        """Springt zu einer bestimmten Position in Sekunden."""
        with self._lock:
            if self._loading:
                self._start_position = max(0.0, position_seconds)
                return
        if self._output_lost:
            self._resume_position = max(0.0, position_seconds)
            return
        if not self._initialized:
            return
        try:
            pos = max(0.0, position_seconds)
            pygame.mixer.music.set_pos(pos)
            # get_pos() zaehlt seit play() weiter und springt nicht mit
            self._seek_offset = pos - max(0, pygame.mixer.music.get_pos()) / 1000.0
        except Exception:
            logger.debug("Seek nicht unterstuetzt fuer dieses Format")

    def is_busy(self) -> bool:
        """Prueft ob gerade abgespielt wird."""
        if self._loading:
            return True
        if self._output_lost:
            # Wartet auf ein Tongeraet - der Titel ist nicht zu Ende
            return self._resume_position is not None
        if not self._initialized:
            return False
        # Waehrend die volle SID-Fassung noch dekodiert wird, ist der Titel nicht zu
        # Ende, auch wenn der kurze Anfang schon ausgelaufen ist
        return pygame.mixer.music.get_busy() or self._sid_pending

    def cleanup(self) -> None:
        """Raumt pygame.mixer auf."""
        self._cancel_decoding()
        if self._initialized:
            try:
                pygame.mixer.music.stop()
                pygame.mixer.quit()
            except Exception:
                pass
            self._initialized = False
