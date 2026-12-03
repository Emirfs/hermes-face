# hermes-face

A tiny desktop companion: an **ESP32-S3** with a **128×64 SSD1306 OLED** that shows an animated face.
It reacts to what happens on the PC — chats with [Hermes Agent](https://github.com/NousResearch/hermes-agent),
tools running, Spotify playback, touch on a wire, and whether you are actually sitting at the computer.
The repo also contains a prototype **touch-wire instrument** that turns how you touch a wire into live sound.

<p align="center">
  <img src="docs/images/anim_idle.gif" alt="idle animation" width="384">
  <img src="docs/images/anim_talking.gif" alt="talking animation" width="384">
</p>

All images in this README are rendered by the same face engine that streams frames to the display
(`host/face_render.py`), via [`tools/render_readme_images.py`](tools/render_readme_images.py).

## Expressions

![All expressions](docs/images/faces_sheet.png)

| Working (tool running) | In love | Listening to music |
|---|---|---|
| ![working](docs/images/anim_working.gif) | ![love](docs/images/anim_love.gif) | ![music](docs/images/anim_music.gif) |

Fatigue follows how full the agent's context window is (levels 0–3: heavier eyelids, yawning, sweat):

![Tired levels](docs/images/tired_levels.png)

## Features

- **13 expressions**: idle, happy, thinking, talking, sad, surprised, sleepy, love, angry, working, music, sleep, pet.
- **Smooth animation**: spring-based transitions, squash & stretch on mood changes, blinking, breathing, eyebrows,
  mouth movement while talking, 4× supersampled drawing thresholded down to 1-bit.
- **Hermes Agent reactions** (via shell hooks): thinking → tool name caption while working → talking →
  an expression matching the sentiment of the reply → idle. Errors get a reaction too.
- **Ambient state** when nothing happens: sleeps at night / during breaks, wears headphones and shows the track
  title when Spotify is playing, dozes off when you are away, greets you when you are back.
- **Presence & gaze**: eyes follow the mouse cursor; idle time comes from the OS (no content is read).
- **Touch** on a bare wire (GPIO4, capacitive): tap = boop, double/triple tap = Spotify next / play-pause,
  long touch = petting; an affection meter is kept between sessions.
- **Doom on the OLED** (optional): captures a Chocolate Doom window, dithers it to 128×64 and streams it.
- **Touch-wire instrument prototype**: raw touch readings → note, loudness, brightness and vibrato
  (see [INSTRUMENT_PLAN.md](INSTRUMENT_PLAN.md) for the planned GSR sensor, multi-wire version and I2S amp).
- **Fallback**: if the PC service is not running, the firmware plays its own simple animation.

## Architecture

The face is drawn on the PC (Python + Pillow) and streamed to the ESP32 at 30 fps over USB serial.
The ESP32 only displays frames, reports touch events and falls back to its own animation when frames stop.
Wi-Fi is not used.

```mermaid
flowchart LR
    subgraph PC["PC (host/)"]
        H["Hermes Agent<br/>shell hooks"] -->|face_hook.py| D
        S["spotify_probe.py<br/>(Hermes Spotify plugin)"] -->|spotify_status.json| D
        P["Presence<br/>cursor + idle time"] --> D
        CLI["face.py / doom_stream.py"] -->|"TCP 127.0.0.1:47811"| D
        D["face_daemon.py<br/>FaceEngine (face_render.py)<br/>30 fps, 1-bit 128×64"]
        D -->|"UDP 47812<br/>raw touch"| T["touch_synth.py<br/>live sound"]
    end
    D <-->|"USB CDC serial 115200<br/>0xA5 0x5A + 1024-byte frame → ACK 0x06<br/>text commands / EVT TOUCH"| E
    subgraph Board["ESP32-S3 (src/main.cpp)"]
        E["firmware v0.6.0"] -->|"I2C"| O["SSD1306 OLED<br/>128×64 @ 0x3C"]
        W["touch wire<br/>GPIO4"] --> E
    end
```

### Serial protocol (USB CDC, 115200, newline-terminated)

| Command | Reply / effect |
|---|---|
| `PING` | `PONG <fw>` |
| `MOOD <name>` | switch the built-in fallback animation |
| `SAY <text>` | caption on the top line (max 21 ASCII chars) |
| `TIRED <0-3>` | fatigue level |
| `TOUCHRAW` | `touch raw=.. base=.. touched=..` |
| `TSTREAM 1` | stream raw touch values (`T <raw>`) at 50 Hz for 3 s |
| `STATUS` | `mood=... tired=... fw=...` |
| `0xA5 0x5A` + 1024 bytes | full frame in SSD1306 page layout, answered with `0x06` |

The board sends `EVT TOUCH 1/0` on touch changes. Without frames for 2.5 s it returns to its own animation.

## Hardware

- ESP32-S3 board (tested on an ESP32-S3 Super Mini, 4 MB flash; any ESP32-S3 works)
- SSD1306 128×64 I2C OLED
- Optional: a bare wire / copper tape for touch

| OLED pin | ESP32-S3 | Notes |
|---|---|---|
| VCC | 3V3 | |
| GND | GND | |
| SDA | GPIO8 | I2C data |
| SCL | GPIO9 | I2C clock |
| — | — | I2C address `0x3C` |

| Touch | ESP32-S3 | Notes |
|---|---|---|
| bare wire | GPIO4 | capacitive touch; on the S3 the reading *increases* when touched |

## Quick start (Windows)

```
git clone https://github.com/Emirfs/hermes-face && cd hermes-face
pip install -r requirements.txt
python flash.py            # flashes the prebuilt firmware (firmware/v0.6.0), backs up the old flash first
python install_hooks.py    # registers the Hermes hooks (Hermes Agent must be installed)
copy face_config.example.json face_config.json
python setup_doom.py       # optional: Doom
```

The service starts automatically on the first Hermes event. Manually: `python host/face_daemon.py`,
then try `python host/face.py demo`.

- Preview all expressions without hardware: `python host/face_render.py sheet out.png`
- One animation as a GIF: `python host/face_render.py gif love out.gif`
- Regenerate the README images: `python tools/render_readme_images.py`
- Touch instrument: `python host/touch_synth.py` (`--sim` / `--wav out.wav` work without hardware)
- Build the firmware from source: `platformio run` (env `supermini_s3`, 4 MB flash, `default.csv`)

### Configuration (`face_config.json`, not committed)

```json
{"context_tokens": 1000000, "night": "23:00-07:00", "breaks": ["12:30-13:30"],
 "spotify": true, "gaze": true, "away_after": 480, "sleep_after": 2700,
 "touch_actions": {"2": "next", "3": "toggle", "4": "tickle"}}
```

## Repository layout

| Path | Contents |
|---|---|
| `src/main.cpp` | ESP32-S3 firmware (Arduino/PlatformIO) |
| `firmware/v0.6.0/` | prebuilt binaries used by `flash.py` |
| `host/face_render.py` | face engine (springs, blinking, brows, mouth, overlays) |
| `host/face_daemon.py` | owns the serial port, mood logic, presence, touch gestures |
| `host/face_hook.py` | Hermes Agent shell hook |
| `host/face.py` | CLI (`demo`, `mood`, `say`, `tired`, `daemon-stop`, …) |
| `host/spotify_probe.py` | reads playback through the Hermes Spotify plugin |
| `host/touch_synth.py` | touch-wire instrument synth |
| `host/doom_stream.py` | Doom → OLED streamer |
| `skill/SKILL.md` | Hermes skill describing how to drive the face |
| `AGENTS.md`, `INSTRUMENT_PLAN.md` | development notes and the instrument plan (Turkish) |
| `tools/render_readme_images.py` | generates the images in `docs/images/` |

## Privacy

Flash backups, `face_state.json`, `spotify_*.json`, logs and Doom files are git-ignored. The Spotify probe uses
Hermes' own plugin and never touches the token; presence detection only reads cursor position and idle time.

## License

[Apache License 2.0](LICENSE) © 2026 Emir Furkan Sarı
