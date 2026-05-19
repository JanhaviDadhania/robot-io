# robot-io

body for Bismuth
<img width="1200" height="1600" alt="bismuth-body" src="https://github.com/user-attachments/assets/06bf36bb-40a7-4601-a4c8-71d0c809d606" />


A CLI hardware abstraction for a small chatbot robot. One command, several subcommands, one job each: drive an LCD face, a servo hand, a webcam, a microphone, and a speaker.

Designed to be consumed by an LLM agent (bismuth) that learns the CLI from `llms.txt`. Also fine to drive by hand for testing.

- **Setting up the hardware?** See `humans.txt` for wiring, parts, and first-time setup.
- **Driving the CLI (human or LLM)?** See `llms.txt` for the command reference.

## What's in the box

| Organ | Hardware | Driver |
|---|---|---|
| face | 16×2 I2C LCD on Arduino | serial daemon → Arduino |
| hand | SG90 servo on Arduino pin 9 | serial daemon → Arduino |
| cam | USB webcam | OpenCV |
| mic | system input device | sounddevice + soundfile |
| speaker | system output device | sounddevice + soundfile |

The LCD and servo share one Arduino, and the Arduino serial port has exactly one owner — so there's a small `robot-iod` daemon that holds the port open and serves CLI requests over a unix socket. Camera, mic, and speaker talk to OS devices directly and don't need the daemon.

## Install

```bash
git clone git@github.com:JanhaviDadhania/robot-io.git
cd robot-io
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

After install, the `robot-io` command is available on your PATH (inside the venv). Verify with `robot-io --help`.

On macOS with Homebrew Python, installing system-wide will fail with a PEP 668 "externally-managed-environment" error — the venv step above is what avoids that. If you'd rather have `robot-io` available globally without activating a venv, use `pipx install -e .` instead.

PortAudio (used by `sounddevice`) needs to be installed at the OS level:
- macOS: `brew install portaudio`
- Linux: `sudo apt install libportaudio2`

## Flash the Arduino

1. Open `arduino/chatbot_serial/chatbot_serial.ino` in the Arduino IDE.
2. Install the **LiquidCrystal I2C** library by Frank de Brabander.
3. Wiring (same as the original `chatbot_face_and_hand` sketch):
   - LCD: SDA→A4, SCL→A5, VCC→5V, GND→GND
   - Servo: signal→pin 9, V→5V, GND→GND
4. Upload to the Uno.
5. Open the Serial Monitor at 9600 baud, you should see `READY`.

## First-time setup

```bash
robot-io config set-defaults
```

Pick the default camera index and default mic/speaker devices. Saves to `~/.config/robot-io/config.toml`.

The serial port for the Arduino is **auto-detected** on each daemon start — it scans `/dev/cu.usbmodem*` (macOS) and `/dev/ttyACM*` / `/dev/ttyUSB*` (Linux), opens each, and uses whichever one replies `PONG` to a `PING`. So if macOS reshuffles your `cu.usbmodemNNN` suffix after a reboot, nothing breaks. You can still pin a port in config as a hint (it's tried first), but it's not required.

## Manual smoke test

```bash
robot-io ping                              # daemon auto-starts, OK
robot-io face clear
robot-io face text 0 0 "Hello robot-io"
robot-io face char 0 00 0A 1F 1F 0E 04 00 00
robot-io face put 1 7 0                    # heart on bottom row, center
robot-io hand 0
robot-io hand 180
robot-io hand 90 --speed 5
robot-io cam list
robot-io cam snap --out /tmp/snap.jpg && open /tmp/snap.jpg
robot-io mic list
robot-io mic start --out /tmp/hello.wav
# (speak)
robot-io mic stop
robot-io speaker play /tmp/hello.wav
robot-io daemon status
robot-io daemon stop
```

## How the daemon behaves

- Lock file: `~/.robot-io/daemon.lock` (PID + serial port).
- Socket: `~/.robot-io/sock` (line-delimited JSON).
- Log: `~/.robot-io/daemon.log`.
- Any CLI invocation that talks to the Arduino auto-spawns the daemon if it's not running.
- If the daemon crashes, the next CLI call respawns it.
- `robot-io daemon stop` cleanly shuts it down (closes serial port, removes lock + socket).

## How mic recording behaves

- `mic start` spawns a detached recorder process and writes its PID + output path to `~/.robot-io/mic.state`.
- The recorder writes the WAV file as it captures.
- Self-terminates after 180 seconds (safety cap so a forgotten `mic start` doesn't fill the disk).
- `mic stop` SIGTERMs the recorder and waits for the WAV to be finalized.

## Troubleshooting

- **`daemon_did_not_start`** — this almost always means no Arduino was found, not a daemon-spawn problem. The daemon scans USB-CDC ports and PINGs each one; if nothing replies `PONG`, it bails. Check, in order:
    1. Arduino USB cable is plugged in (data-capable cable, not charge-only) and the board enumerates: `ls /dev/cu.usbmodem*` should show something.
    2. Nothing else is holding the port: `lsof /dev/cu.usbmodem*`. If the harness/agent or a stuck `avrdude` is there, kill it.
    3. The `chatbot_serial.ino` sketch is actually flashed. Open Serial Monitor at 9600 baud and press reset — you should see `READY`. If you see nothing, re-upload the sketch.
    4. Check `~/.robot-io/daemon.log` for the `probe:` lines — they say which ports were tried and why each failed.
- **`ERR arduino_timeout` mid-session** — the Arduino stopped replying after a successful start. Unplug + replug the USB cable, then `robot-io ping`.
- **Need to re-flash the sketch** — stop everything first, otherwise the daemon holds the serial port and avrdude can't open it: `pkill -f harness.py; pkill -f robot_io.daemon; rm -f ~/.robot-io/daemon.lock ~/.robot-io/sock`. Then upload from the Arduino IDE.
- **`error: already_recording`** — `mic start` was called while one was active. Run `mic stop` first.
- **`cam list` finds nothing** — the macOS camera permission might not be granted yet. Run `robot-io cam snap` once to trigger the prompt, then grant.
- **Multiple Arduinos plugged in** — auto-detect picks the first one that responds with `PONG`. To pin a specific board, set its port in `~/.config/robot-io/config.toml` (`[serial] port = "..."`); the configured port is always tried first.

## Layout

```
robot-io/
├── arduino/chatbot_serial/chatbot_serial.ino   # serial-controlled firmware
├── robot_io/
│   ├── cli.py        argparse entrypoint
│   ├── daemon.py     serial owner + socket server (+ client helpers)
│   ├── face.py       LCD commands (route through daemon)
│   ├── hand.py       servo command (routes through daemon)
│   ├── cam.py        OpenCV-based camera
│   ├── mic.py        background recorder + start/stop
│   ├── speaker.py    sounddevice playback
│   ├── config.py     TOML config + interactive set-defaults
│   └── paths.py      filesystem paths used across modules
├── llms.txt          docs for bismuth (or any LLM) to read
├── humans.txt        setup guide for humans (wiring, parts, flashing)
├── docs/             reference material (wiring diagrams, etc.)
├── pyproject.toml
└── README.md
```

## Status

v0.1 — first cut. Built per `bismuth-memory/projects/bismuth_body/v5_plan.md`. Not yet hardware-tested end-to-end (that's the next step — plug Arduino in, run the smoke test).
