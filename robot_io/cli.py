"""robot-io CLI entrypoint."""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path

from . import cam, config, daemon, face, hand, mic, speaker


# ---------- face ----------

def _build_face(p: argparse.ArgumentParser) -> None:
    s = p.add_subparsers(dest="cmd", required=True)

    s.add_parser("clear").set_defaults(func=_face_clear)

    t = s.add_parser("text")
    t.add_argument("row", type=int, choices=[0, 1])
    t.add_argument("col", type=int)
    t.add_argument("text")
    t.set_defaults(func=_face_text)

    c = s.add_parser("char", help="Define a custom 5x8 char in slot 0-7 from 8 hex bytes")
    c.add_argument("slot", type=int, choices=range(8))
    c.add_argument("bytes", nargs="+",
                   help="8 hex bytes ('00 0E ...') or one 16-hex-char string ('000E11...')")
    c.set_defaults(func=_face_char)

    pu = s.add_parser("put", help="Place a custom char at row,col")
    pu.add_argument("row", type=int, choices=[0, 1])
    pu.add_argument("col", type=int)
    pu.add_argument("slot", type=int, choices=range(8))
    pu.set_defaults(func=_face_put)

    b = s.add_parser("backlight")
    b.add_argument("state", choices=["on", "off"])
    b.set_defaults(func=_face_backlight)


def _face_clear(_a) -> int: return _emit(face.clear())
def _face_text(a) -> int:  return _emit(face.text(a.row, a.col, a.text))


def _face_char(a) -> int:
    try:
        bitmap = face.parse_bitmap(a.bytes)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr); return 2
    return _emit(face.char(a.slot, bitmap))


def _face_put(a) -> int:       return _emit(face.put(a.row, a.col, a.slot))
def _face_backlight(a) -> int: return _emit(face.backlight(a.state == "on"))


# ---------- hand ----------

def _build_hand(p: argparse.ArgumentParser) -> None:
    p.add_argument("angle", type=int, help="0-180 degrees")
    p.add_argument("--speed", type=int, default=12, help="ms per degree (1-50, default 12)")
    p.set_defaults(func=lambda a: _emit(hand.move(a.angle, a.speed)))


# ---------- cam ----------

def _build_cam(p: argparse.ArgumentParser) -> None:
    s = p.add_subparsers(dest="cmd", required=True)
    s.add_parser("list").set_defaults(func=_cam_list)

    snap = s.add_parser("snap")
    snap.add_argument("--device", type=int, default=None)
    snap.add_argument("--out", type=Path, default=None)
    snap.set_defaults(func=_cam_snap)


def _cam_list(_a) -> int:
    print("Probing camera indices 0..7 (this may take a few seconds)...")
    found = cam.list_devices()
    if not found:
        print("(no cameras found)")
    else:
        for i in found:
            print(f"  [{i}] camera")
    return 0


def _cam_snap(a) -> int:
    cfg = config.load()
    device = a.device if a.device is not None else int(cfg["cam"]["device"] or 0)
    out = a.out if a.out is not None else Path("snap.jpg")
    try:
        path = cam.snap(device, out)
    except Exception as e:
        print(f"error: {e}", file=sys.stderr); return 1
    print(path)
    return 0


# ---------- mic ----------

def _build_mic(p: argparse.ArgumentParser) -> None:
    s = p.add_subparsers(dest="cmd", required=True)
    s.add_parser("list").set_defaults(func=_mic_list)

    st = s.add_parser("start")
    st.add_argument("--device", type=int, default=None)
    st.add_argument("--out", type=Path, default=None)
    st.set_defaults(func=_mic_start)

    s.add_parser("stop").set_defaults(func=_mic_stop)


def _mic_list(_a) -> int:
    for i, name in mic.list_devices():
        print(f"  [{i}] {name}")
    return 0


def _mic_start(a) -> int:
    cfg = config.load()
    device = a.device if a.device is not None else cfg["mic"]["device"]
    try:
        path = mic.start(device, a.out)
    except RuntimeError as e:
        print(f"error: {e}", file=sys.stderr); return 1
    print(path)
    return 0


def _mic_stop(_a) -> int:
    try:
        path = mic.stop()
    except RuntimeError as e:
        print(f"error: {e}", file=sys.stderr); return 1
    print(path)
    return 0


# ---------- speaker ----------

def _build_speaker(p: argparse.ArgumentParser) -> None:
    s = p.add_subparsers(dest="cmd", required=True)
    s.add_parser("list").set_defaults(func=_speaker_list)

    play = s.add_parser("play")
    play.add_argument("file", type=Path)
    play.add_argument("--device", type=int, default=None)
    play.set_defaults(func=_speaker_play)


def _speaker_list(_a) -> int:
    for i, name in speaker.list_devices():
        print(f"  [{i}] {name}")
    return 0


def _speaker_play(a) -> int:
    cfg = config.load()
    device = a.device if a.device is not None else cfg["speaker"]["device"]
    try:
        speaker.play(a.file, device)
    except FileNotFoundError as e:
        print(f"error: file not found: {e}", file=sys.stderr); return 1
    except Exception as e:
        print(f"error: {e}", file=sys.stderr); return 1
    return 0


# ---------- daemon ----------

def _build_daemon(p: argparse.ArgumentParser) -> None:
    s = p.add_subparsers(dest="cmd", required=True)
    s.add_parser("start").set_defaults(func=_daemon_start)
    s.add_parser("stop").set_defaults(func=_daemon_stop)
    s.add_parser("status").set_defaults(func=_daemon_status)


def _daemon_start(_a) -> int:
    try:
        daemon.ensure_running()
    except daemon.DaemonError as e:
        print(f"error: {e}", file=sys.stderr); return 1
    info = daemon.status()
    print(json.dumps(info, indent=2))
    return 0


def _daemon_stop(_a) -> int:
    if not daemon.status().get("running"):
        print("daemon not running")
        return 0
    resp = daemon.send_request({"cmd": "shutdown"}, auto_start=False)
    print(json.dumps(resp))
    return 0 if resp.get("ok") else 1


def _daemon_status(_a) -> int:
    print(json.dumps(daemon.status(), indent=2))
    return 0


# ---------- config ----------

def _build_config(p: argparse.ArgumentParser) -> None:
    s = p.add_subparsers(dest="cmd", required=True)
    s.add_parser("set-defaults").set_defaults(func=lambda _a: config.cmd_set_defaults())


# ---------- ping ----------

def _ping(_a) -> int:
    return _emit(daemon.send_request({"cmd": "ping"}))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="robot-io")
    sub = parser.add_subparsers(dest="group", required=True)
    _build_face(sub.add_parser("face", help="LCD: text, custom chars, backlight"))
    _build_hand(sub.add_parser("hand", help="Servo: move to an angle"))
    _build_cam(sub.add_parser("cam", help="Camera: list, snap"))
    _build_mic(sub.add_parser("mic", help="Microphone: list, start, stop"))
    _build_speaker(sub.add_parser("speaker", help="Speaker: list, play"))
    _build_daemon(sub.add_parser("daemon", help="Serial daemon: start, stop, status"))
    _build_config(sub.add_parser("config", help="Config: set-defaults"))
    ping = sub.add_parser("ping", help="Round-trip to Arduino through the daemon")
    ping.set_defaults(func=_ping)

    args = parser.parse_args(argv)
    return args.func(args)


# ---------- response printer ----------

def _emit(resp: dict) -> int:
    if resp.get("ok"):
        return 0
    print(f"error: {resp.get('error', 'unknown')}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
