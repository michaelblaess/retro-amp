<p align="center">
  <img src="docs/retro-amp-cat.jpg" width="400" alt="retro-amp">
</p>

# retro-amp

<p align="center">
  <img src="docs/flags/gb.svg" height="13" alt=""> <a href="README.md">English</a> ·
  <img src="docs/flags/de.svg" height="13" alt=""> <b>Deutsch</b>
</p>

---

[![Stars](https://img.shields.io/github/stars/michaelblaess/retro-amp?logo=github&logoColor=white&color=fbbf24)](https://github.com/michaelblaess/retro-amp/stargazers)
[![Forks](https://img.shields.io/github/forks/michaelblaess/retro-amp?logo=github&logoColor=white&color=34d399)](https://github.com/michaelblaess/retro-amp/network/members)
[![Issues](https://img.shields.io/github/issues/michaelblaess/retro-amp?logo=github&logoColor=white&color=f87171)](https://github.com/michaelblaess/retro-amp/issues)
[![Pull Requests](https://img.shields.io/github/issues-pr/michaelblaess/retro-amp?logo=github&logoColor=white&color=a78bfa)](https://github.com/michaelblaess/retro-amp/pulls)

[![Last Commit](https://img.shields.io/github/last-commit/michaelblaess/retro-amp?logo=git&logoColor=white&color=3b82f6)](https://github.com/michaelblaess/retro-amp/commits/main)
[![License](https://img.shields.io/badge/license-Apache_2.0-3b82f6)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.12+-3b82f6?logo=python&logoColor=white)](https://www.python.org/)
[![Themes](https://img.shields.io/badge/themes-41-fbbf24)](https://github.com/michaelblaess/textual-themes)

Terminal-Musikplayer mit Retro-Charme — geschrieben in Python mit [Textual](https://textual.textualize.io/).
Die Themes stammen aus [textual-themes](https://github.com/michaelblaess/textual-themes), die Dialoge und Widgets aus
[textual-widgets](https://github.com/michaelblaess/textual-widgets). Beides sind eigene Bibliotheken, die Du in Deiner
eigenen Textual-App verwenden kannst.

https://github.com/user-attachments/assets/68465a19-9eee-4d31-a176-7576425cf1c8

<p align="center"><sub><a href="https://youtu.be/CUD5f7TyIMk">Auch auf YouTube</a></sub></p>

![BeBox Theme](docs/screenshots/01-main.png)
*BeBox Theme — Ordner-Browser, Datei-Tabelle, Lyrics, Spektral-Visualizer*

| | |
|---|---|
| ![Classic Terminal](docs/screenshots/02-ibm-theme.png) | ![Boing](docs/screenshots/09-amiga-theme.png) |
| *Classic Terminal — Phosphor-Grün* | *Boing — Blau/Orange* |

| | |
|---|---|
| ![Brotkasten Theme](docs/screenshots/05-c64-theme.png) | ![Lyrics](docs/screenshots/04-lyrics.png) |
| *Brotkasten — YouTube-Links* | *Lyrics — Original (Englisch)* |

## Installation

### One-Click-Installer

Keine Abhängigkeiten nötig — kein Python, kein Git.

**Linux / macOS:**

```bash
curl -fsSL https://github.com/michaelblaess/retro-amp/releases/latest/download/install.sh | bash
```

**Windows (PowerShell als Administrator):**

```powershell
irm https://github.com/michaelblaess/retro-amp/releases/latest/download/install.ps1 | iex
```

### Installationspfade

| Plattform | Pfad |
|-----------|------|
| Linux | `~/.local/bin/retro-amp` |
| macOS | `/usr/local/bin/retro-amp` |
| Windows | `C:\Program Files\retro-amp\retro-amp.exe` |

### Optionale Abhängigkeit

Für M4A/AAC-Playback wird **ffmpeg** benötigt. Ohne ffmpeg werden alle anderen Formate normal abgespielt — nur M4A/AAC wird übersprungen (mit Log-Hinweis).

```bash
# Windows
choco install ffmpeg        # oder: scoop install ffmpeg / winget install ffmpeg

# Linux
sudo apt install ffmpeg

# macOS
brew install ffmpeg
```

### Ohne Installation starten (uv)

Ist [uv](https://docs.astral.sh/uv/) installiert, holt und startet eine Zeile das Programm:

```bash
uvx retro-amp ~/Music
```

### Manuell (Python >= 3.12)

```bash
pip install retro-amp
retro-amp
```

Den neuesten Stand von `main`, noch vor dem nächsten Release:

```bash
uvx --from git+https://github.com/michaelblaess/retro-amp retro-amp ~/Music
```

### Aus Quellcode

Benötigt [uv](https://docs.astral.sh/uv/). `bootstrap` legt die `.venv` an,
installiert alle Abhängigkeiten aus `uv.lock` und das Build-Tool Nuitka.

```bash
git clone https://github.com/michaelblaess/retro-amp.git
cd retro-amp
.\bootstrap.ps1     # Windows      (Linux/macOS: ./bootstrap.sh)
.\run.ps1           # starten       (Linux/macOS: ./run.sh)
```

## Benutzung

```bash
retro-amp                     # Startet mit Standard-Musikordner
retro-amp /pfad/zur/musik     # Startet in einem bestimmten Ordner
retro-amp song.mp3            # Spielt eine Datei direkt ab
retro-amp --lang en           # Startet mit englischer Oberfläche
retro-amp --version           # Zeigt die Version
```

## Features

- **Ordner-Browser** — Linkes Panel mit Verzeichnisbaum, filtert Audio-Dateien automatisch. Rechtsklick öffnet ein Kontextmenü: bei Ordnern Abspielen, Aus-/Einklappen, **Alles einklappen**, zur Playlist hinzufügen, als Musikbibliothek setzen, umbenennen und löschen - bei Dateien zusätzlich Favorit und automatische Titelergänzung
- **Quick-Jump-Sidebar** — Oben im Dateien-Tab: Home, Musik (= konfigurierte Bibliothek), XDG-Ordner (Downloads, Desktop, Dokumente, Bilder, Videos) und verfügbare Laufwerke. Klick auf einen Eintrag wechselt den Tree-Root *temporär* — die persistierte Bibliothek bleibt unverändert, das freundliche Label (z.B. `💾 C:\`, `📁 Downloads`) erscheint auch als Wurzel im Baum. Die Sidebar startet eingeklappt als eine Zeile `▸ Schnellzugriff` - Klick darauf oder `O` klappt sie auf, der Zustand bleibt gespeichert
- **Favoriten-Ansicht** — Alle Favoriten als Baumstruktur, mit TAB umschalten. Ein dort gestarteter Titel spielt in den Favoriten weiter: nach seinem Ende folgt der nächste Favorit der Liste, nicht der nächste Titel aus dem Album. Weiter, Zurück, Shuffle und Repeat gelten dann ebenfalls für die Favoriten. Wer danach in der Datei-Tabelle oder im Ordner-Baum etwas startet, hört wieder im Ordner weiter. Der laufende Titel trägt im Baum ein ▶. "Abspielen" im Kontextmenü der Wurzel spielt alle Favoriten von oben, auf einer Gruppe nur die Favoriten dieses Ordners. Die Transportleiste zeigt hinter der Formatangabe, woraus gespielt wird und an welcher Stelle (`★ Favoriten 3/19`, bei einer Playlist `♫ Name 2/5`). Wird das Fenster schmal, schrumpft der Hinweis erst auf `★ 3/19` und entfällt dann ganz, damit der Titel lesbar bleibt
- **Kontextmenüs überall** — Rechtsklick auf einen Eintrag in Favoriten, Verlauf, Suche, Playlists oder in der Datei-Tabelle: Abspielen, Favorit setzen oder entfernen, zur Playlist hinzufügen und "Im Ordner-Baum zeigen" (wechselt in den Dateien-Tab und markiert die Datei dort). In der Datei-Tabelle zusätzlich Umbenennen, Löschen und Titel automatisch ergänzen, im Playlist-Baum "Playlist abspielen" und "Aus Playlist entfernen". Auf Gruppen-Knoten Aus-/Einklappen und **Alles einklappen**. Einträge, deren Datei verschwunden ist, sind ausgegraut
- **Playlist-Ansicht** — Playlists als Baumstruktur, Songs direkt abspielen oder entfernen
- **Datei-Tabelle** — Rechtes Panel mit Name, Format, Bitrate, Dauer, Datum und Größe (via mutagen). Ein Klick auf den Spaltenkopf sortiert nach dieser Spalte, ein zweiter kehrt die Richtung um. Der Pfeil ▲/▼ zeigt die aktive Sortierung, und die Abspiel-Reihenfolge folgt der sichtbaren Sortierung.
- **Audio-Playback** — MP3, M4A/AAC, OGG/Opus, FLAC, WAV, MOD/XM/S3M, SID (via pygame.mixer + pyogg + ffmpeg)
- **Spektral-Visualizer** — Echte FFT-Analyse, 11 Darstellungs-Modi: Bars, Blocks, Punkte, Matrix, LCD VU-Meter im Kassettendeck-Style, Spiegel, Klanglandschaft, Oszilloskop mit der echten Wellenform, Feuer, Sternenflug und Plasma. Jeder Modus nimmt seine Farben aus dem eingestellten Theme, der frühere feste Regenbogen bleibt als Einstellung erreichbar. Modus per Rechtsklick auf den Visualizer wechseln oder im Settings-Tab "Visualizer" konfigurieren. `Shift+V` zeigt ihn im Vollbild.
- **Studio-Optik** — Alle Flächen, die retro-amp selbst zeichnet, leiten ihre Farben aus dem Theme ab: Pegelanzeige, LCD, Transporttasten, Positions- und Lautstärkeleiste, Trennlinien. Das Pegelverhalten folgt einer echten Spitzenanzeige — Abfall in Dezibel je Sekunde (unabhängig von der Bildrate), Haltezeit für die Spitze, Ausklingen beim Anhalten statt eines eingefrorenen Bildes.
- **Synced Lyrics** — Zeitgestempelte Lyrics von [lrclib.net](https://lrclib.net), farbig synchronisiert (gespielt/aktuell/kommend), Click-to-Seek auf jede Zeile, Auto-Scroll mit 3s Timeout nach manuellem Scrollen
- **Übersetzung** — Fremdsprachige Songtexte übersetzt [MyMemory](https://mymemory.translated.net/) in eine von 13 Zielsprachen, 5.000 Zeichen am Tag. Die Sprache steht unter Einstellungen > Übersetzung oder im Kontextmenü der Übersetzung. Mit eigener E-Mail-Adresse unter Einstellungen > Übersetzung sind es 50.000, die Adresse geht dann mit jeder Anfrage an den Dienst
- **Liner Notes** — Wikipedia-Info zum aktuellen Artist (Taste I), automatisch gecached
- **Album Cover Art** — Eingebettete Cover aus Audio-Tags (ID3, FLAC, MP4) oder Bilddateien im Ordner (cover.jpg, folder.jpg, etc.), gerendert als Unicode Half-Blocks via [Pillow](https://pillow.readthedocs.io/)
- **Globale Suche mit Verlauf** — Dateien in der gesamten Bibliothek suchen; Klick ins Suchfeld zeigt die letzten 20 Suchanfragen, beim Tippen werden passende Einträge gefiltert und Treffer hervorgehoben (Persistenz in SQLite). Treffer erscheinen im Tab "Suche" links als Baum, gruppiert nach übergeordnetem Verzeichnis — bei mehreren Treffern im selben Album-Ordner steht der Pfad nur einmal. Die Suche ignoriert Akzente und Sonderzeichen: `eternita` findet `Eternità`, `gruen` und `grun` finden `Grün`, `dont stop` findet `Don't Stop`, `ac dc` findet `AC/DC`
- **Cloud-Dateien** - Liegt eine Datei nur online (Dropbox oder OneDrive "nur online") und lässt sich nicht nachladen, sagt retro-amp das, statt irreführend "corrupt mp3 file" zu melden
- **Playlists** — In der SQLite-Datenbank gespeichert, Standard-Playlist "Favoriten". Ein im Playlist-Baum gestarteter Titel spielt in seiner Playlist weiter, wie bei den Favoriten. Markdown-Playlists älterer Versionen werden beim Start einmalig übernommen.
- **Shuffle & Repeat** — Shuffle-Modus (X) und Repeat Off/All/One (R), kombinierbar
- **41 Retro-Themes** — vintage 8-bit, terminal, Unix workstation, watch, comic-pulp und 80s-pastel Palettes (siehe [textual-themes](https://github.com/michaelblaess/textual-themes))
- **Einstellungs-Dialog** — Einstellungen in Tabs (Taste S): Default-Musik-Verzeichnis (Bibliothek), Cover-Renderer, Visualizer-Modus, Datenbank-Journal-Modus, Verlauf, Auto-Titel (MusicBrainz / AcoustID-API-Key), Sprache, plus ein Speicherort-Tab, der die Datenordner öffnet (settings.json, Datenbank, Caches)
- **Footer-Tooltips** — Maus über eine Taste im Footer zeigt eine ausführliche Beschreibung, was der Befehl macht
- **Klickbare Links** — Links im About-Dialog, in der Wikipedia-Quelle und im YouTube-Panel öffnen per normalem Klick (kein Ctrl nötig) und werden beim Hover hervorgehoben
- **Mehrsprachig** — Deutsch (Standard) und Englisch, umschaltbar via `--lang` oder im Einstellungs-Dialog (Sprache-Tab)
- **Warteschlange** — `a` reiht den markierten Titel, Ordner oder die Playlist ein, `A` zeigt die Warteschlange zum Umsortieren und Entfernen. Danach geht es an der bisherigen Stelle weiter. Auch in jedem Kontextmenü
- **Einschlaf-Timer** — `e` hält die Wiedergabe nach 15 bis 90 Minuten oder nach dem laufenden Titel an, die Restzeit steht in der Transportleiste
- **Lautstärkeangleich** — Nutzt ReplayGain-Werte, die schon in den Dateien stehen, je Titel oder je Album. Einstellbar unter Einstellungen > Wiedergabe oder per Rechtsklick auf die Transportleiste, anfangs aus
- **M3U** — `m` oder ein Rechtsklick auf Playlists und Favoriten liest M3U-Dateien ein und speichert Playlists als `.m3u8`. Vorhandene Playlists und Dateien werden nie überschrieben
- **Session-Recovery** — Nach einem Crash wird der letzte Track und Ordner wiederhergestellt (ohne Auto-Play), die Leertaste setzt an der alten Stelle fort. Unter Einstellungen > Wiedergabe geht das auch nach normalem Beenden
- **Haftungshinweis** — Beim ersten Start wird einmalig eine Zustimmung eingeholt, vorher spielt nichts und es geht keine Anfrage ins Internet
- **Crash-Schutz** — Ein unerwarteter Fehler öffnet einen Dialog mit kopierbarem Fehlerbericht, statt die App abstürzen zu lassen — du entscheidest, ob du weitermachst oder beendest
- **Debug-Log** — Ausführliches Log mit Artist/Titel, Pfaden, Events (Taste L). Rechtsklick auf das Log-Panel öffnet ein Kontextmenü — kopieren, als Textdatei exportieren oder ausblenden. Ein Splitter oberhalb des Panels passt die Größe an
- **Dateiverwaltung** — Umbenennen (U) und Löschen (DEL, in den Papierkorb, auf Laufwerken ohne Papierkorb warnt der Dialog vor dem endgültigen Löschen) direkt aus dem Player. Favoriten, Playlists und Verlauf ziehen beim Umbenennen mit, auch bei ganzen Ordnern
- **Defekte Dateien** — Lässt sich ein Titel nicht abspielen, geht es mit dem nächsten weiter
- **Auto-Titel (fehlende Titel ergänzen)** — Für Dateien, die nur eine Tracknummer tragen (`01.mp3`, `Track 07.mp3`), sammelt Taste `G` Titel-Vorschläge aus drei Quellen — eingebettete ID3-Tags, [AcoustID](https://acoustid.org/)-Audio-Fingerprint und die [MusicBrainz](https://musicbrainz.org/)-Trackliste — und zeigt vor jeder Änderung einen Vorschau-Dialog. Bestätigte Treffer sind vorausgewählt, die heuristische MusicBrainz-Trackliste nicht. Übernommene Dateien werden nach `NN - Titel.ext` umbenannt und der Titel wird in den Tag geschrieben; siehe den Abschnitt [Auto-Titel](#auto-titel)
- **Settings-Persistenz** — Lautstärke, letzter Ordner, Theme, Sprache werden gespeichert
- **Layouts** — Vier Anordnungen zur Auswahl: Standard, Dateien rechts, Großer Visualizer und Kompakt (`Shift+L`, Einstellungen oder Rechtsklick auf die Player-Leiste). Jeder Bereich lässt sich außerdem wie in Visual Studio an seiner Titelzeile ziehen, an den Linien in der Größe ändern und ausblenden, dasselbe geht ohne Ziehen über das Menü. Eigene Anordnungen lassen sich über `Layout speichern unter...` mit Namen ablegen, beliebig viele, und stehen im Untermenü `Eigene Layouts`. Die Vorlagen bleiben unverändert
- **Datei-Verknüpfung** — Doppelklick auf Audio-Datei öffnet retro-amp direkt
- **Single-Instance** — Zweiter Doppelklick sendet den Track an die laufende Instanz
- **Terminal-Tab-Titel** — Der Terminal-Tab zeigt den laufenden Track; wird vor dem Textual-Start gesetzt und während der Wiedergabe live aktualisiert

## Tastenbelegung

Die Belegung ist **umschaltbar** (Einstellungen -> Tastatur). Es gibt zwei Stile,
und die Vim-Navigation lässt sich zu beiden dazuschalten. Welche Tasten gerade
gelten, zeigt `?` jederzeit an.

Ohne eigene Wahl entscheidet das Betriebssystem: auf macOS der klassische Stil,
weil das System mehrere F-Tasten selbst belegt, überall sonst die F-Tasten.

### Klassisch (nur Buchstaben)

| Taste | Aktion |
|-------|--------|
| `Space` | Play / Pause |
| `+` `-` | Lautstärke |
| `Z` `V` `B` | Vorheriger Titel / Stop / Nächster Titel |
| `<` `>` | 5 Sekunden zurück / vor |
| `/` | Globale Suche |
| `O` | Schnellzugriff auf- / zuklappen |
| `TAB` | Ansicht wechseln: Dateien → Favoriten → Playlists → Verlauf |
| `↑` `↓` | Navigation in der Liste |
| `Enter` | Song abspielen / Ordner öffnen |
| `F` | Favorit hinzufügen/entfernen |
| `P` | Playlist-Menü |
| `a` | Auswahl in die Warteschlange |
| `A` | Warteschlange anzeigen |
| `Shift+V` | Visualizer im Vollbild (auch `ESC` schließt) |
| `Shift+L` | Layout wählen, Bereiche verschieben, vergrößern oder ausblenden |
| `e` | Einschlaf-Timer |
| `m` | M3U importieren / exportieren |
| `U` | Datei umbenennen |
| `G` | Auto-Titel (fehlende Titel ergänzen) |
| `DEL` | Datei löschen |
| `T` | Theme wechseln |
| `S` | Einstellungen |
| `I` | Info / About |
| `L` | Debug-Log ein-/ausblenden |
| `C` | Debug-Log kopieren |
| `X` | Shuffle ein/aus |
| `R` | Repeat: Off → All → One |
| `Q` | Beenden |
| `?` | Übersicht der Tastenbelegung |

Die Transport-Tasten `Z` `V` `B` folgen Winamp. Sie stehen nicht in der Fußzeile, weil die Steuerleiste dieselben Funktionen als Schaltflächen zeigt - anklicken geht also weiterhin.

### Mit F-Tasten

Die F-Taste tritt **neben** den Buchstaben, sie ersetzt ihn nicht. Alles oben gilt
also weiter, mit zwei Ausnahmen: `L` und `G` weichen aus, weil die Vim-Navigation
diese Buchstaben braucht.

| Taste | Aktion |
|-------|--------|
| `F1` | Info / About |
| `F2` | Einstellungen |
| `F3` | Globale Suche |
| `F4` oder `Alt+L` | Debug-Log ein-/ausblenden (nicht mehr `L`) |
| `F7` | Playlist-Menü |
| `F8` | Datei umbenennen |
| `F9` oder `Alt+G` | Auto-Titel (nicht mehr `G`) |
| `F10` | Favorit hinzufügen/entfernen |

`F5` und `F6` bleiben frei. In den Schwesteranwendungen liegen dort Aktualisieren
und Details, und beides hat retro-amp nicht.

### Vim-Navigation

Optional, gilt in der Dateiliste und in allen Bäumen, solange eines davon den
Fokus hat.

| Taste | Dateiliste | Baum |
|-------|------------|------|
| `j` `k` | Zeile auf und ab | Zeile auf und ab |
| `Strg+U` `Strg+D` | Seite auf und ab | Seite auf und ab |
| `g` `G` | an Anfang und Ende | an Anfang und Ende |
| `h` `l` | Spalte zurück und vor | Elternknoten, aufklappen |

Im klassischen Stil nimmt das der Anwendung die Tasten `L` und `G` weg. Das steht
dann als Hinweis im Debug-Log, und der F-Tasten-Stil hat die beiden ohnehin schon
verlegt.

### Eigene Belegung

In `settings.json` unter `keymap_custom`, als Zuordnung von Aktion auf Tastenliste:

```json
"keymap_custom": { "cycle_theme": ["alt+t"], "toggle_log": ["f4"] }
```

Was dabei schiefgeht - ein unbekannter Aktionsname, eine Taste, die einer anderen
Aktion die letzte wegnimmt - steht als Hinweis im Debug-Log.

## Dateiverknüpfung

retro-amp kann als Standard-Player für Audio-Dateien registriert werden.

**Windows (PowerShell):**

```powershell
powershell -ExecutionPolicy Bypass -File register-file-types.ps1
```

**Windows (CMD):**

```batch
register-file-types.bat
```

**Linux:**

```bash
./register-file-types.sh
```

Doppelklick auf eine Audio-Datei startet retro-amp. Bei laufender Instanz wird der neue Track automatisch übernommen (Single-Instance).

## Fernsteuerung

Andere Programme können sehen, was retro-amp gerade spielt, und es steuern, zum Beispiel
der [Turbo-MOD](https://github.com/michaelblaess/turbo-mod) für Claude Code. Dafür gibt
es keinen Port und kein Netzwerk, nur zwei Dateien in `~/.retro-amp/`:

| Datei | Wer sie schreibt | Inhalt |
|---|---|---|
| `now-playing.json` | retro-amp | Zustand (`playing`, `paused`, `stopped`), Titel, Interpret, Album, Position, Länge, Zeitstempel |
| `control` | das andere Programm | ein Wort: `play_pause`, `play`, `pause`, `next`, `previous` oder `stop` |

- retro-amp schreibt den Status sofort, wenn sich Zustand oder Titel ändern, und
  solange es läuft alle 5 Sekunden. Ein Leser rechnet die Zeit seit `updated` selbst
  auf die Position.
- Die laufende Instanz sieht jede halbe Sekunde nach `control`, führt den Befehl aus
  wie der passende Knopf und löscht die Datei. Unbekannte Wörter werden verworfen und
  ins Log geschrieben.
- Beim Beenden bleibt die Datei mit `"running": false` liegen, damit ein Leser den
  letzten Titel anzeigen kann. Ein Dateipfad steht nicht im Status.

## Themes

Mit `T` durch die Themes wechseln, oder per Theme-Picker (`Ctrl+P` → "theme").

retro-amp registriert alle Themes aus dem
[textual-themes](https://github.com/michaelblaess/textual-themes) Paket
(41 Themes — Dark + Light, von 8-bit über Terminal-Phosphor bis zu
80s-Pastel und Comic-Pulp). Die komplette Galerie mit Live-Carousel:
**[michaelblaess.github.io/textual-themes](https://michaelblaess.github.io/textual-themes/)**.

> **Migration aus älteren Versionen:** retro-amp 0.16+ migriert
> gespeicherte Theme-Slugs automatisch beim Laden — wer vorher z.B.
> `c64` als Lieblings-Theme hatte, landet auf dem umbenannten
> `brotkasten` ohne dass etwas zu tun ist.

## Spektral-Visualizer

- Echte FFT-basierte Analyse (stdlib `cmath`, kein numpy)
- 2048-Punkt-FFT mit Hann-Fenster
- 32 log-skalierte Frequenzbänder (20 Hz – 18 kHz)
- Farben aus dem Theme: die Bänder verlaufen zwischen den drei Pegelfarben des
  Themes, ein Bernstein-Monitor bekommt also einen Bernstein-Pegel. Der feste
  Regenbogen (Rot → Gelb → Grün → Cyan → Blau) bleibt für Bars, Punkte, Spiegel und Feuer über
  das Häkchen "Regenbogen" im Reiter "Ansicht" der Einstellungen erreichbar.
- Verhalten einer echten Spitzenanzeige: die Balken fallen mit einer festen
  Rate in **Dezibel je Sekunde**, das Bild bleibt damit unabhängig von der
  Bildrate gleich. Eine Spitze wird mindestens ein Analysefenster lang
  gehalten und fällt danach langsamer als der Balken, sodass die Marke
  sichtbar darüber steht.
- Beim Anhalten klingt die Anzeige aus, statt einzufrieren
- 3-zeilige Multi-Row-Darstellung (24 Höhenstufen)
- PCM-Laden im Hintergrund-Thread

## Playlists

Playlists liegen in der SQLite-Datenbank unter `~/.retro-amp/retro-amp.db`.

Frühere Versionen haben sie als Markdown-Dateien in `~/.retro-amp/playlists/`
abgelegt. Die werden beim Start einmalig übernommen und danach entfernt - von
Hand ist nichts zu tun.

- `F` — Song zu Favoriten hinzufügen/entfernen
- `P` — Playlist-Menü: neue erstellen, bestehende laden, Song hinzufügen

## Auto-Titel

Dateien, die im Namen nur eine Tracknummer haben (`01.mp3`, `Track 07.mp3`),
können ihre echten Titel ergänzt bekommen. Drücke `G` auf einem Ordner —
retro-amp sammelt Vorschläge und zeigt einen **Vorschau-Dialog**
(Bestätigen / Abbrechen), bevor etwas angefasst wird. Zeilen ohne sicheren
Treffer bleiben unverändert.

Vier Quellen, nach Sicherheit geordnet:

1. **Eingebetteter ID3-Tag** — deterministisch, vorausgewählt. Ein generischer
   Platzhalter-Tag (`Track 01`, `Untitled`) gilt als fehlend, damit ein echter
   Titel gefunden werden kann.
2. **AcoustID-Audio-Fingerprint** — erkennt den Titel am echten Audio
   ([acoustid.org](https://acoustid.org/)); die sicherste Online-Quelle,
   vorausgewählt. Benötigt das Programm `fpcalc` (Chromaprint) und einen
   kostenlosen *Application API Key* (Einstellungen → Auto-Titel). Standardmäßig
   aus.
3. **MusicBrainz-Trackliste** — ordnet Ordner = Album und Dateinummer = Track
   der [MusicBrainz](https://musicbrainz.org/)-Trackliste zu. Das ist heuristisch
   — nur eine exakt passende Track-Anzahl mit plausiblen Dauern wird akzeptiert —
   deshalb gelb markiert und **nicht** vorausgewählt; Du bestätigst sie.
   Standardmäßig an.
4. **Dateiname-Fallback** — letzte Option: Findet keine Quelle einen Titel, der
   Dateiname trägt aber einen (`01 Jonny Controletti.mp3`), wird der Titel aus
   dem Dateinamen übernommen. Nicht vorausgewählt. Standardmäßig an.

Übernommene Zeilen werden nach `NN - Titel.ext` umbenannt und der Titel wird in
den Tag der Datei geschrieben. **Enthält der Dateiname den Titel bereits (nur der
Tag fehlte oder war generisch), wird ausschließlich der Tag gesetzt — die Datei
wird nicht umbenannt.** Die gerade spielende Datei wird für die Änderung entladen
und an derselben Position fortgesetzt; Playlist- und Verlauf-Pfade werden
automatisch aktualisiert.

## Architektur

Clean Architecture mit strikter Dependency Rule:

```
src/retro_amp/
├── domain/           # Models, Protocols — keine externen Imports
│   ├── models.py     #   AudioTrack, PlayerState, Playlist
│   └── protocols.py  #   AudioPlayer, MetadataReader, PlaylistRepository
├── services/         # Business-Logik — importiert nur domain/
│   ├── player_service.py
│   ├── playlist_service.py
│   └── metadata_service.py
├── infrastructure/   # Implementierungen — pygame, mutagen, JSON
│   ├── audio_player.py    # PygameAudioPlayer
│   ├── spectrum.py        # SpectrumAnalyzer (FFT)
│   ├── metadata_reader.py # MutagenMetadataReader + Cover-Art-Extraktion
│   ├── sqlite_playlist_repository.py  # SqlitePlaylistRepository
│   ├── playlist_migration.py          # einmalige Übernahme alter .md-Playlists
│   ├── settings.py        # JsonSettingsStore
│   ├── session.py         # Crash-Recovery (session.json)
│   └── single_instance.py # Single-Instance Lock + Play-Request
├── widgets/          # Textual Widgets
├── screens/          # Textual ModalScreens
├── i18n.py           # Internationalisierung (de/en)
├── locale/           # JSON-Sprachpakete (de.json, en.json)
├── themes.py         # Re-Export aus textual-themes
└── app.py            # Composition Root
```

## Entwicklung

```bash
# Setup (uv: .venv + Dev-Abhängigkeiten + Nuitka)
git clone https://github.com/michaelblaess/retro-amp.git
cd retro-amp
.\bootstrap.ps1     # Windows      (Linux/macOS: ./bootstrap.sh)

# Tasks (poethepoet, in pyproject.toml definiert)
uv run poe test         # pytest
uv run poe typecheck    # mypy strict
uv run poe lint         # ruff
uv run poe run          # retro-amp starten
```

### Lokaler Build (Standalone-Binary)

**Nuitka** kompiliert retro-amp zu einer nativen, eigenständigen Binary, die
ohne Python-Installation läuft (ein verteilbares Archiv pro OS). Ein Skript pro
OS; jedes führt zuerst `uv sync` aus und schreibt nach `dist/`:

```bash
.\compile-win64.ps1     # Windows -> dist/retro-amp-vX.Y.Z-win64.zip
./compile-linux.sh      # Linux   -> dist/retro-amp-vX.Y.Z-linux-x86_64.tar.gz
./compile-macos.sh      # macOS   -> dist/retro-amp-vX.Y.Z-macos-<arch>.tar.gz
```

Nuitka braucht `nuitka` im venv (`uv pip install nuitka`) und einen C-Compiler —
Windows: MSVC; Linux: `gcc patchelf python3-dev`; macOS: Xcode Command Line Tools.
Nuitka cross-kompiliert nicht — jedes OS wird auf dem jeweiligen OS gebaut.

### Release erstellen

```bash
git tag v0.4.0
git push origin v0.4.0
# GitHub Actions baut automatisch Windows/macOS/Linux Installer
```

## Tech-Stack

| Komponente | Library |
|------------|---------|
| TUI-Framework | [Textual](https://textual.textualize.io/) >= 8.2.6 |
| Rich Text | [Rich](https://rich.readthedocs.io/) >= 13.0 |
| Audio-Playback | [pygame.mixer](https://www.pygame.org/) >= 2.5 |
| Audio-Metadaten | [mutagen](https://mutagen.readthedocs.io/) >= 1.47 |
| Album Cover Art | [Pillow](https://pillow.readthedocs.io/) >= 10.0 |
| Cover-Rendering (TGP/Sixel) | [textual-image](https://github.com/lnqs/textual-image) >= 0.12 |
| Themes | [textual-themes](https://github.com/michaelblaess/textual-themes) >= 0.8 |
| UI-Widgets (About-Dialog, Crash-Schutz, Einstellungs-Dialog, Such-Verlauf, Kontextmenü, Splitter) | [textual-widgets](https://github.com/michaelblaess/textual-widgets) >= 0.25 |
| Lyrics-API | [lrclib.net](https://lrclib.net/) (synced + plain) |
| Titelsuche (Fingerprint) | [AcoustID](https://acoustid.org/) + Chromaprint `fpcalc` |
| Titelsuche (Trackliste) | [MusicBrainz](https://musicbrainz.org/) |
| Testing | pytest, pytest-asyncio, pytest-cov |
| Type-Checking | mypy (strict) |

## Inspiration & Dank

Synced Lyrics, Album Art Rendering und Session-Recovery wurden inspiriert von [ytm-player](https://github.com/peternaame-boop/ytm-player) — einem YouTube-Music-Player in Textual.

Mehrere Visualizer-Modi und das UX-Konzept "Player-First, Fokus auf Tastatur" wurden inspiriert von [cliamp](https://github.com/bjarneo/cliamp) ([cliamp.stream](https://www.cliamp.stream/)) von **[@bjarneo](https://github.com/bjarneo)** — einem Winamp-inspirierten Terminal-Player in Go.

Pixelgenaues Cover-Rendering via TGP (Kitty-Protokoll) und Sixel basiert auf der großartigen [textual-image](https://github.com/lnqs/textual-image) von **[@lnqs](https://github.com/lnqs)** — herzlichen Dank!

## Lizenz

Apache License 2.0 — siehe [LICENSE](LICENSE).

## Autor

Michael Blaess — [GitHub](https://github.com/michaelblaess)
