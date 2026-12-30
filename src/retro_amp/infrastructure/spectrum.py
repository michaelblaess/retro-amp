"""Spectrum-Analyzer — FFT-basierte Frequenzanalyse fuer Visualizer."""

from __future__ import annotations

import array
import cmath
import functools
import logging
import math
import threading
from pathlib import Path

import pygame
import pygame.mixer

from .audio_player import FFMPEG_FORMATS, decode_to_mono

logger = logging.getLogger(__name__)

# Konstanten
FFT_SIZE = 2048
NUM_BANDS = 32
MIN_FREQ = 20.0
MAX_FREQ = 18000.0
DB_FLOOR = -60.0  # Untergrenze in dB

# Formate, fuer die es absichtlich kein Spektrum gibt: Tracker-Module haben
# keine feste PCM-Laenge, pygame.mixer.Sound blockiert darauf endlos. Ein
# fehlendes Spektrum ist hier also kein Fehler und gehoert nicht ins Log.
NO_SPECTRUM_EXTENSIONS = frozenset({".mod", ".s3m", ".xm"})


@functools.lru_cache(maxsize=32)
def _twiddles(n: int) -> tuple[complex, ...]:
    """Drehfaktoren der Laenge n/2 - einmal berechnet, danach nur noch nachgeschlagen."""
    return tuple(cmath.exp(-2j * math.pi * k / n) for k in range(n // 2))


def _fft(x: list[complex]) -> list[complex]:
    """Rekursive Cooley-Tukey Radix-2 FFT (stdlib only).

    Bewusst ueber Slices und List Comprehensions: die laufen im Interpreter
    deutlich schneller als dieselben Butterfly-Schritte mit Indexzugriffen.
    """
    n = len(x)
    if n <= 1:
        return x
    even = _fft(x[::2])
    odd = [w * value for w, value in zip(_twiddles(n), _fft(x[1::2]), strict=True)]
    return [e + o for e, o in zip(even, odd, strict=True)] + [e - o for e, o in zip(even, odd, strict=True)]


def _real_magnitudes(samples: list[float]) -> list[float]:
    """Betraege der positiven Frequenzen eines reellen Signals.

    Zwei reelle Werte passen in eine komplexe Zahl, die FFT braucht deshalb nur
    die halbe Laenge. Danach werden beide Haelften wieder getrennt.
    """
    n = len(samples)
    half = n // 2
    packed = _fft([complex(re, im) for re, im in zip(samples[::2], samples[1::2], strict=True)])
    mirrored = [value.conjugate() for value in (packed[0], *packed[:0:-1])]
    return [
        abs((z + m) * 0.5 - 0.5j * w * (z - m)) / half for z, m, w in zip(packed, mirrored, _twiddles(n), strict=True)
    ]


# Darunter gibt es keine Musik, nur kaputte oder boesartige Dateien
_MIN_SAMPLE_RATE = 4000

# Oszilloskop: Breite des Schirms und Spielraum fuer die Suche nach dem Nulldurchgang
_WAVE_SECONDS = 0.02
_TRIGGER_SECONDS = 0.025


class SpectrumAnalyzer:
    """Analysiert Audio-PCM-Daten und liefert Frequenzband-Werte.

    Laedt Audio via pygame.mixer.Sound (separater Pfad von der Wiedergabe),
    extrahiert PCM-Rohdaten und berechnet per FFT die Frequenzverteilung.
    """

    def __init__(self) -> None:
        self._pcm: array.array[int] | None = None
        self._sample_rate: int = 44100
        self._channels: int = 2
        self._ready = False
        # Laeuft ein aelterer Ladevorgang laenger als ein neuer, darf er ihn nicht
        # ueberschreiben - sonst tanzt die Anzeige zu einem anderen Titel
        self._generation = 0
        self._lock = threading.Lock()
        # Schnelles Weiterblaettern soll keine Reihe von Umwandlungen anwerfen
        self._decode_slot = threading.Lock()

        # Hann-Fenster vorberechnen
        self._hann = [0.5 * (1.0 - math.cos(2.0 * math.pi * i / (FFT_SIZE - 1))) for i in range(FFT_SIZE)]

        # Log-skalierte Band-Grenzen (Bin-Indices)
        self._band_bins: list[tuple[int, int]] = []
        self._compute_band_bins(self._sample_rate)

    def _compute_band_bins(self, sample_rate: int) -> None:
        """Berechnet die FFT-Bin-Grenzen fuer log-skalierte Baender."""
        nyquist = sample_rate / 2.0
        max_freq = min(MAX_FREQ, nyquist)
        half_fft = FFT_SIZE // 2

        self._band_bins = []
        for i in range(NUM_BANDS):
            lo = MIN_FREQ * (max_freq / MIN_FREQ) ** (i / NUM_BANDS)
            hi = MIN_FREQ * (max_freq / MIN_FREQ) ** ((i + 1) / NUM_BANDS)
            lo_bin = max(1, int(lo * FFT_SIZE / sample_rate))
            hi_bin = min(half_fft - 1, int(hi * FFT_SIZE / sample_rate))
            if hi_bin < lo_bin:
                hi_bin = lo_bin
            self._band_bins.append((lo_bin, hi_bin))

    def load(self, path: Path) -> bool:
        """Laedt PCM-Daten einer Audio-Datei (blocking, in Worker aufrufen).

        Nutzt einen separaten Dekodierungspfad (nicht pygame.mixer.Sound),
        um Konflikte mit dem laufenden Music-Stream zu vermeiden.

        Returns:
            True, wenn danach Bandwerte geliefert werden koennen. Der Aufrufer
            soll ein False sichtbar machen - schlaegt das Laden fehl, zeigt der
            Visualizer Zufallswerte, und das sieht aus wie eine Anzeige, die der
            Musik hinterherhinkt.
        """
        with self._lock:
            self._generation += 1
            generation = self._generation
            self._ready = False
            self._pcm = None

        try:
            with self._decode_slot:
                if generation != self._generation:
                    return True
                raw, sample_rate, channels = self._decode_to_pcm(path)
            if raw is None:
                return False

            # Raw-Bytes in signed 16-bit Array
            pcm = array.array("h")
            pcm.frombytes(raw)

            # Mehrere Kanaele zu Mono mischen
            if channels > 1:
                usable = len(pcm) - len(pcm) % channels
                lanes = [pcm[lane:usable:channels] for lane in range(channels)]
                pcm = array.array("h", [sum(frame) // channels for frame in zip(*lanes, strict=True)])
        except Exception:
            logger.debug("Spectrum-Daten konnten nicht geladen werden", exc_info=True)
            return False

        with self._lock:
            if generation == self._generation:
                self._sample_rate = sample_rate
                self._channels = channels
                self._compute_band_bins(sample_rate)
                self._pcm = pcm
                self._ready = True
        # Ein ueberholter Ladevorgang ist kein Fehlschlag und gehoert nicht ins Log
        return True

    def _decode_to_pcm(self, path: Path) -> tuple[bytes | None, int, int]:
        """Dekodiert Audio zu PCM ohne pygame.mixer.Sound zu verwenden.

        Returns:
            (raw_bytes, sample_rate, channels) oder (None, 0, 0) bei Fehler.
        """
        ext = path.suffix.lower()

        # OGG/Opus: per pyogg
        if ext in {".ogg", ".oga", ".opus"}:
            return self._decode_ogg(path)

        # MP3/FLAC/WAV: per miniaudio (kein Konflikt mit pygame Music-Stream). Bei WAV
        # rechnet es auch 8, 24 und 32 Bit richtig um, das wave-Modul liefert nur Bytes
        if ext in {".mp3", ".flac", ".wav"}:
            return self._decode_via_miniaudio(path)

        # M4A, WMA und Musepack kennt pygame nicht, der Player nimmt dafuer auch ffmpeg
        if ext in FFMPEG_FORMATS:
            return decode_to_mono(path), 44100, 1

        # Tracker (MOD/S3M/XM): pygame.mixer.Sound blockiert endlos,
        # da Module keine feste PCM-Laenge haben - kein Spectrum moeglich
        if ext in NO_SPECTRUM_EXTENSIONS:
            return None, 0, 0

        return self._decode_via_pygame(path)

    def _decode_ogg(self, path: Path) -> tuple[bytes | None, int, int]:
        """Dekodiert OGG/Opus per pyogg."""
        import ctypes

        try:
            # Erst Opus versuchen
            try:
                import pyogg

                opus = pyogg.OpusFile(str(path))
                raw = ctypes.cast(
                    opus.buffer,
                    ctypes.POINTER(ctypes.c_char * opus.buffer_length),
                ).contents.raw
                return raw, opus.frequency, opus.channels
            except Exception:
                pass

            # Fallback: Vorbis via pyogg
            try:
                import pyogg

                vorbis = pyogg.VorbisFile(str(path))
                raw = ctypes.cast(
                    vorbis.buffer,
                    ctypes.POINTER(ctypes.c_char * vorbis.buffer_length),
                ).contents.raw
                return raw, vorbis.frequency, vorbis.channels
            except Exception:
                pass

            # Letzter Fallback: pygame
            return self._decode_via_pygame(path)
        except Exception:
            return None, 0, 0

    def _decode_via_miniaudio(self, path: Path) -> tuple[bytes | None, int, int]:
        """Dekodiert MP3/FLAC per miniaudio (kein Konflikt mit pygame Music-Stream).

        Zwei Punkte, die hier bewusst anders sind als der naheliegende Weg:

        `decode_file()` reicht den Dateinamen an die C-Bibliothek durch und
        scheitert unter Windows an jedem Zeichen ausserhalb von ASCII - ein
        Album wie "Oggi Le Canto Cosi" mit Akzent im Ordnernamen liefert
        `DecodeError(-7)`, obwohl dieselbe Datei unter ASCII-Namen einwandfrei
        dekodiert. Deshalb lesen wir die Bytes selbst und geben sie an
        `decode()` - damit sieht die Bibliothek nie einen Pfad.

        Und `nchannels=1` laesst den Downmix in C geschehen. Die frueher
        nachgelagerte Python-Schleife ueber alle Samples kostete bei einem
        Titel von vier Minuten rund 1,4 Sekunden und hielt dabei die GIL.
        """
        try:
            import miniaudio

            data = path.read_bytes()
            # Umgerechnet wird auf 44,1 kHz. Nennt der Kopf nur wenige Hertz, wuerden
            # aus einem Megabyte viele Gigabyte.
            info = {".wav": miniaudio.wav_get_info, ".flac": miniaudio.flac_get_info}.get(path.suffix.lower())
            if info is not None and info(data).sample_rate < _MIN_SAMPLE_RATE:
                return None, 0, 0

            decoded = miniaudio.decode(
                data,
                output_format=miniaudio.SampleFormat.SIGNED16,
                nchannels=1,
                sample_rate=44100,
            )
            # decoded.samples ist ein array von int16, hier bereits Mono
            raw = bytes(decoded.samples)
            return raw, decoded.sample_rate, decoded.nchannels
        except Exception:
            logger.debug("miniaudio-Dekodierung fehlgeschlagen: %s", path, exc_info=True)
            return None, 0, 0

    def _decode_via_pygame(self, path: Path) -> tuple[bytes | None, int, int]:
        """Fallback-Dekodierung per pygame.mixer.Sound.

        Wartet kurz damit der Music-Stream nicht gestoert wird.
        """
        import time

        time.sleep(0.5)  # Music-Stream stabilisieren lassen

        try:
            if not pygame.mixer.get_init():
                return None, 0, 0

            init_info = pygame.mixer.get_init()
            sr = init_info[0] if init_info else 44100
            ch = init_info[2] if init_info else 2

            sound = pygame.mixer.Sound(str(path))
            raw = sound.get_raw()
            del sound
            return raw, sr, ch
        except Exception:
            return None, 0, 0

    def unload(self) -> None:
        """Gibt PCM-Daten frei und verwirft einen noch laufenden Ladevorgang."""
        with self._lock:
            self._generation += 1
            self._ready = False
            self._pcm = None

    @property
    def is_ready(self) -> bool:
        return self._ready

    def get_waveform(self, position_seconds: float, count: int) -> list[float]:
        """Ausschnitt der Wellenform mit ``count`` Werten von -1.0 bis 1.0.

        Er beginnt wie bei einem Oszilloskop immer an derselben Stelle der Welle:
        am Nulldurchgang nach dem tiefsten Punkt. Ohne diesen Ausloeser spraenge
        ein stehender Ton von Bild zu Bild. Leer, wenn keine Daten da sind.
        """
        with self._lock:
            pcm = self._pcm
            sample_rate = self._sample_rate
        if pcm is None or count <= 0:
            return []
        length = int(sample_rate * _WAVE_SECONDS)
        search = int(sample_rate * _TRIGGER_SECONDS)
        start = max(0, int(position_seconds * sample_rate))
        window = pcm[start : start + search]
        if len(pcm) - start < search + length:
            return [0.0] * count
        lowest = window.index(min(window))
        # Ein tiefer Ton steigt langsam, deshalb darf die Suche ueber das Fenster hinaus
        rising = next((i for i in range(lowest, search) if window[i] >= 0), lowest)
        first = start + rising
        return [pcm[first + i * length // count] / 32768.0 for i in range(count)]

    def get_bands(self, position_seconds: float) -> list[float]:
        """Berechnet normalisierte Band-Werte (0.0–1.0) fuer eine Position.

        Returns:
            Liste mit NUM_BANDS float-Werten, oder leere Liste wenn nicht bereit.
        """
        with self._lock:
            pcm = self._pcm
            sample_rate = self._sample_rate
            band_bins = self._band_bins
        if pcm is None:
            return []

        # Sample-Index fuer Position
        sample_idx = int(position_seconds * sample_rate)
        total_samples = len(pcm)

        if sample_idx < 0 or sample_idx >= total_samples:
            return [0.0] * NUM_BANDS

        # Fenster extrahieren
        start = max(0, sample_idx - FFT_SIZE // 2)
        end = min(total_samples, start + FFT_SIZE)
        if end - start < FFT_SIZE:
            start = max(0, end - FFT_SIZE)

        window = pcm[start:end]

        # Padding falls noetig
        if len(window) < FFT_SIZE:
            window.extend([0] * (FFT_SIZE - len(window)))

        # Hann-Fenster anwenden, dann Magnitude der positiven Frequenzen
        magnitudes = _real_magnitudes(
            [sample * weight / 32768.0 for sample, weight in zip(window, self._hann, strict=True)]
        )

        # Band-Werte berechnen (Durchschnitt pro Band)
        bands: list[float] = []
        for lo_bin, hi_bin in band_bins:
            if hi_bin >= lo_bin:
                count = hi_bin - lo_bin + 1
                avg = sum(magnitudes[lo_bin : hi_bin + 1]) / count
            else:
                avg = 0.0

            # In dB umrechnen und normalisieren
            db = 20.0 * math.log10(avg + 1e-10) if avg > 0 else DB_FLOOR

            # Normalisieren: DB_FLOOR..0 -> 0.0..1.0
            normalized = max(0.0, min(1.0, (db - DB_FLOOR) / (-DB_FLOOR)))
            bands.append(normalized)

        return bands
