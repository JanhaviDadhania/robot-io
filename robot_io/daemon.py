"""Serial daemon: owns the Arduino serial port, serves CLI over a unix socket.

Wire protocol on the unix socket: one JSON object per line.
  request:   {"cmd": "ping"}
             {"cmd": "face_clear"}
             {"cmd": "face_text", "row": 0, "col": 0, "text": "hi"}
             {"cmd": "face_char", "slot": 0, "bitmap": [0, 14, 17, ...]}   # 8 bytes
             {"cmd": "face_put", "row": 0, "col": 5, "slot": 0}
             {"cmd": "face_backlight", "on": true}
             {"cmd": "hand", "angle": 90, "speed": 12}
             {"cmd": "shutdown"}
  response:  {"ok": true}                          (also for ping)
             {"ok": false, "error": "bad_angle"}
"""
from __future__ import annotations
import errno
import json
import os
import select
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from . import config
from .paths import (
    DAEMON_LOCK,
    DAEMON_LOG,
    SOCKET_PATH,
    ensure_run_dir,
)


SERIAL_TIMEOUT = 15.0  # seconds for any Arduino reply (HAND sweep can be slow)
ARDUINO_BOOT_DELAY = 2.0  # seconds to wait for Arduino to reset after open
PROBE_TIMEOUT = 3.0  # seconds per port during auto-detect scan


class DaemonError(RuntimeError):
    pass


# ---------- serial wrapper ----------

class Arduino:
    def __init__(self, port: str, baud: int = 9600, timeout: float = SERIAL_TIMEOUT) -> None:
        import serial
        self._ser = serial.Serial(port, baud, timeout=timeout)
        self._lock = threading.Lock()
        time.sleep(ARDUINO_BOOT_DELAY)
        self._ser.reset_input_buffer()

    def close(self) -> None:
        try:
            self._ser.close()
        except Exception:
            pass

    def send(self, line: str) -> str:
        """Send one command line, return reply line (no trailing newline)."""
        if not line.endswith("\n"):
            line = line + "\n"
        with self._lock:
            self._ser.write(line.encode("ascii", errors="replace"))
            self._ser.flush()
            reply = self._ser.readline().decode("ascii", errors="replace").strip()
            if not reply:
                raise DaemonError("arduino_timeout")
            return reply


# ---------- command translation ----------

def _arduino_line(req: dict[str, Any]) -> str | None:
    """Translate a JSON request into an Arduino serial line. None means 'no serial needed'."""
    cmd = req.get("cmd")
    if cmd == "ping":
        return "PING"
    if cmd == "face_clear":
        return "FACE_CLEAR"
    if cmd == "face_text":
        row = int(req["row"]); col = int(req["col"]); text = str(req["text"])
        if "\n" in text or "\r" in text:
            raise DaemonError("text_has_newline")
        return f"FACE_TEXT {row} {col} {text}"
    if cmd == "face_char":
        slot = int(req["slot"])
        bitmap = req["bitmap"]
        if len(bitmap) != 8:
            raise DaemonError("bitmap_must_be_8_bytes")
        hex_bytes = " ".join(f"{int(b) & 0xFF:02X}" for b in bitmap)
        return f"FACE_CHAR {slot} {hex_bytes}"
    if cmd == "face_put":
        return f"FACE_PUT {int(req['row'])} {int(req['col'])} {int(req['slot'])}"
    if cmd == "face_backlight":
        return f"FACE_BACKLIGHT {'ON' if req.get('on') else 'OFF'}"
    if cmd == "hand":
        return f"HAND {int(req['angle'])} {int(req.get('speed', 12))}"
    raise DaemonError(f"unknown_cmd:{cmd}")


def _handle(req: dict[str, Any], arduino: Arduino) -> dict[str, Any]:
    cmd = req.get("cmd")
    if cmd == "shutdown":
        return {"ok": True, "_shutdown": True}
    try:
        line = _arduino_line(req)
    except DaemonError as e:
        return {"ok": False, "error": str(e)}
    try:
        reply = arduino.send(line)
    except DaemonError as e:
        return {"ok": False, "error": str(e)}
    except Exception as e:
        return {"ok": False, "error": f"serial_error:{e}"}
    if reply == "OK" or reply == "PONG":
        return {"ok": True}
    if reply.startswith("ERR "):
        return {"ok": False, "error": reply[4:].strip()}
    return {"ok": False, "error": f"unexpected_reply:{reply}"}


# ---------- arduino discovery ----------

def _probe_arduino(port: str, baud: int) -> "Arduino | None":
    """Open a candidate port and verify it speaks our protocol by sending PING.
    Returns an open Arduino on PONG; returns None on any failure.

    Tolerates a stray `READY` reply: opening the port can trigger an
    Arduino reset, and if the boot greeting arrives just after we drain
    the input buffer it'll be sitting in the queue when we send PING.
    In that case we just send PING again — boot only happens once."""
    try:
        ard = Arduino(port, baud=baud, timeout=PROBE_TIMEOUT)
    except Exception as e:
        _log(f"probe: open failed {port}: {e}")
        return None
    try:
        for attempt in range(2):
            reply = ard.send("PING")
            if reply == "PONG":
                _log(f"probe: PONG from {port}")
                return ard
            _log(f"probe: ignoring {reply!r} from {port} (attempt {attempt + 1})")
    except Exception as e:
        _log(f"probe: PING failed on {port}: {e}")
    ard.close()
    return None


def _candidate_ports(configured: str | None) -> list[str]:
    """Ordered list of serial ports to try. Configured port first (if present),
    then USB-CDC serial devices typical for Arduino-style boards."""
    seen: set[str] = set()
    out: list[str] = []
    if configured and Path(configured).exists():
        out.append(configured); seen.add(configured)
    try:
        from serial.tools import list_ports
    except ImportError:
        return out
    for p in list_ports.comports():
        dev = p.device
        if dev in seen:
            continue
        name = dev.rsplit("/", 1)[-1].lower()
        # macOS: cu.usbmodem* / cu.usbserial*   Linux: ttyACM* / ttyUSB*
        if any(name.startswith(prefix) for prefix in
               ("cu.usbmodem", "cu.usbserial", "ttyacm", "ttyusb")):
            out.append(dev); seen.add(dev)
    return out


# ---------- daemon main ----------

def run() -> int:
    ensure_run_dir()
    if _another_daemon_alive():
        print("robot-iod: another daemon is already running", file=sys.stderr)
        return 1

    cfg = config.load()
    baud = int(cfg["serial"]["baud"])
    candidates = _candidate_ports(cfg["serial"]["port"] or None)
    if not candidates:
        print("robot-iod: no serial ports detected. Plug in the Arduino.", file=sys.stderr)
        return 3

    arduino: "Arduino | None" = None
    port: str | None = None
    for cand in candidates:
        arduino = _probe_arduino(cand, baud)
        if arduino is not None:
            port = cand
            break
    if arduino is None or port is None:
        print(
            "robot-iod: no Arduino responded to PING on any of: "
            + ", ".join(candidates)
            + ". Confirm chatbot_serial.ino is flashed.",
            file=sys.stderr,
        )
        return 3

    # Claim lock + socket.
    DAEMON_LOCK.write_text(f"{os.getpid()}\n{port}\n")
    if SOCKET_PATH.exists():
        SOCKET_PATH.unlink()

    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        server.bind(str(SOCKET_PATH))
        server.listen(8)
        _log(f"daemon up on {SOCKET_PATH}, serial={port}")
    except Exception as e:
        arduino.close()
        DAEMON_LOCK.unlink(missing_ok=True)
        print(f"robot-iod: failed to bind socket: {e}", file=sys.stderr)
        return 4

    shutdown_flag = {"v": False}

    def serve_conn(conn: socket.socket) -> None:
        with conn:
            f = conn.makefile("rwb", buffering=0)
            for raw in f:
                try:
                    req = json.loads(raw.decode("utf-8"))
                except Exception:
                    f.write(b'{"ok": false, "error": "bad_json"}\n')
                    continue
                resp = _handle(req, arduino)
                if resp.pop("_shutdown", False):
                    shutdown_flag["v"] = True
                    f.write((json.dumps(resp) + "\n").encode("utf-8"))
                    return
                f.write((json.dumps(resp) + "\n").encode("utf-8"))

    try:
        while not shutdown_flag["v"]:
            rlist, _, _ = select.select([server], [], [], 1.0)
            if not rlist:
                continue
            conn, _ = server.accept()
            t = threading.Thread(target=serve_conn, args=(conn,), daemon=True)
            t.start()
    finally:
        server.close()
        arduino.close()
        SOCKET_PATH.unlink(missing_ok=True)
        DAEMON_LOCK.unlink(missing_ok=True)
        _log("daemon down")
    return 0


def _another_daemon_alive() -> bool:
    if not DAEMON_LOCK.exists():
        return False
    try:
        pid = int(DAEMON_LOCK.read_text().splitlines()[0])
    except Exception:
        DAEMON_LOCK.unlink(missing_ok=True)
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError as e:
        if e.errno == errno.ESRCH:
            DAEMON_LOCK.unlink(missing_ok=True)
            SOCKET_PATH.unlink(missing_ok=True)
            return False
        return True


def _log(msg: str) -> None:
    try:
        with open(DAEMON_LOG, "a") as f:
            f.write(f"[{time.strftime('%H:%M:%S')}] {msg}\n")
    except Exception:
        pass


# ---------- client-side helpers ----------

def ensure_running() -> None:
    """Spawn the daemon if it isn't already up. Returns when it's reachable."""
    if SOCKET_PATH.exists() and _ping_socket():
        return
    # Spawn detached daemon process.
    ensure_run_dir()
    log_fh = open(DAEMON_LOG, "a")
    subprocess.Popen(
        [sys.executable, "-m", "robot_io.daemon"],
        stdout=log_fh, stderr=log_fh,
        start_new_session=True,
    )
    # Wait for socket to come up. Generous because the daemon may probe
    # multiple candidate ports (each ~2s for the Arduino boot delay).
    deadline = time.time() + 12.0
    while time.time() < deadline:
        if SOCKET_PATH.exists() and _ping_socket():
            return
        time.sleep(0.1)
    raise DaemonError("daemon_did_not_start")


def _ping_socket() -> bool:
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(1.0)
            s.connect(str(SOCKET_PATH))
            s.sendall(b'{"cmd": "ping"}\n')
            f = s.makefile("rb")
            line = f.readline()
            if not line:
                return False
            resp = json.loads(line.decode("utf-8"))
            return bool(resp.get("ok"))
    except Exception:
        return False


def send_request(req: dict[str, Any], auto_start: bool = True) -> dict[str, Any]:
    if auto_start:
        ensure_running()
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(SERIAL_TIMEOUT + 5.0)
        s.connect(str(SOCKET_PATH))
        s.sendall((json.dumps(req) + "\n").encode("utf-8"))
        f = s.makefile("rb")
        line = f.readline()
        if not line:
            raise DaemonError("empty_response")
        return json.loads(line.decode("utf-8"))


def status() -> dict[str, Any]:
    alive = _another_daemon_alive()
    info: dict[str, Any] = {"running": alive}
    if alive and DAEMON_LOCK.exists():
        parts = DAEMON_LOCK.read_text().splitlines()
        info["pid"] = int(parts[0])
        if len(parts) > 1:
            info["serial_port"] = parts[1]
    return info


if __name__ == "__main__":
    sys.exit(run())
