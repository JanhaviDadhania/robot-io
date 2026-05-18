"""Microphone commands.

`mic start` spawns a background recorder process (this module run as `__main__`)
which writes WAV chunks to disk until SIGTERM or the safety cap (180s).
`mic stop` reads the state file and signals the recorder.

State file format (`~/.robot-io/mic.state`), three lines:
    PID
    OUTPUT_PATH
    START_EPOCH
"""
from __future__ import annotations
import argparse
import errno
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from .paths import MIC_DEFAULT_OUT, MIC_STATE, ensure_run_dir

MAX_DURATION_S = 180
SAMPLERATE_DEFAULT = 16000
CHANNELS = 1
DTYPE = "int16"


# ---------- introspection ----------

def list_devices() -> list[tuple[int, str]]:
    """Return (index, name) tuples for input-capable devices."""
    import sounddevice as sd
    out = []
    for i, d in enumerate(sd.query_devices()):
        if d.get("max_input_channels", 0) > 0:
            out.append((i, d["name"]))
    return out


# ---------- start / stop (called from CLI) ----------

def start(device: int | None, out_path: Path | None) -> Path:
    ensure_run_dir()
    if _recorder_alive():
        raise RuntimeError("already_recording")
    out_path = Path(out_path) if out_path else MIC_DEFAULT_OUT
    out_path.parent.mkdir(parents=True, exist_ok=True)

    args = [sys.executable, "-m", "robot_io.mic", "--record",
            "--out", str(out_path), "--max", str(MAX_DURATION_S)]
    if device is not None:
        args += ["--device", str(device)]

    log_fh = open(MIC_STATE.parent / "mic.log", "a")
    subprocess.Popen(args, stdout=log_fh, stderr=log_fh, start_new_session=True)

    # Wait for recorder to write its state file (confirms it actually started).
    deadline = time.time() + 3.0
    while time.time() < deadline:
        if MIC_STATE.exists():
            return out_path
        time.sleep(0.05)
    raise RuntimeError("recorder_did_not_start")


def stop() -> Path:
    if not MIC_STATE.exists():
        raise RuntimeError("not_recording")
    lines = MIC_STATE.read_text().splitlines()
    pid = int(lines[0])
    out_path = Path(lines[1])

    try:
        os.kill(pid, signal.SIGTERM)
    except OSError as e:
        if e.errno == errno.ESRCH:
            MIC_STATE.unlink(missing_ok=True)
            raise RuntimeError("recorder_already_dead")
        raise

    # Wait for the recorder to clean up its state file.
    deadline = time.time() + 5.0
    while time.time() < deadline:
        if not MIC_STATE.exists():
            return out_path
        time.sleep(0.05)
    # Recorder didn't clean up — force it.
    MIC_STATE.unlink(missing_ok=True)
    return out_path


def _recorder_alive() -> bool:
    if not MIC_STATE.exists():
        return False
    try:
        pid = int(MIC_STATE.read_text().splitlines()[0])
        os.kill(pid, 0)
        return True
    except (OSError, ValueError):
        MIC_STATE.unlink(missing_ok=True)
        return False


# ---------- recorder process (run via `python -m robot_io.mic --record`) ----------

def _record_main(out_path: Path, device: int | None, max_seconds: int,
                 samplerate: int = SAMPLERATE_DEFAULT) -> int:
    import sounddevice as sd
    import soundfile as sf

    MIC_STATE.write_text(f"{os.getpid()}\n{out_path}\n{int(time.time())}\n")

    stop_flag = {"v": False}

    def handle_stop(signum, frame):  # noqa: ARG001
        stop_flag["v"] = True

    signal.signal(signal.SIGTERM, handle_stop)
    signal.signal(signal.SIGINT, handle_stop)

    try:
        with sf.SoundFile(str(out_path), mode="w",
                          samplerate=samplerate, channels=CHANNELS, subtype="PCM_16") as wav:
            def callback(indata, frames, time_info, status):  # noqa: ARG001
                if status:
                    print(f"sounddevice status: {status}", file=sys.stderr)
                wav.write(indata.copy())

            with sd.InputStream(samplerate=samplerate, channels=CHANNELS,
                                dtype=DTYPE, device=device, callback=callback):
                start = time.time()
                while not stop_flag["v"]:
                    if time.time() - start >= max_seconds:
                        break
                    time.sleep(0.05)
    finally:
        MIC_STATE.unlink(missing_ok=True)
    return 0


def _parse_record_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--record", action="store_true")
    p.add_argument("--out", required=True)
    p.add_argument("--device", type=int, default=None)
    p.add_argument("--max", type=int, default=MAX_DURATION_S)
    p.add_argument("--samplerate", type=int, default=SAMPLERATE_DEFAULT)
    return p.parse_args(argv)


if __name__ == "__main__":
    ns = _parse_record_args(sys.argv[1:])
    if not ns.record:
        print("robot_io.mic: this module is run by `robot-io mic start`", file=sys.stderr)
        sys.exit(2)
    sys.exit(_record_main(Path(ns.out), ns.device, ns.max, ns.samplerate))
