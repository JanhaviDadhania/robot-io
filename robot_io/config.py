"""Config file load/save + interactive set-defaults picker."""
from __future__ import annotations
import sys
import tomllib
from pathlib import Path
from typing import Any

from .paths import CONFIG_FILE, ensure_config_dir


DEFAULTS: dict[str, Any] = {
    "serial": {"port": None, "baud": 9600},
    "cam": {"device": 0},
    "mic": {"device": None, "samplerate": 16000},
    "speaker": {"device": None},
}


def load() -> dict[str, Any]:
    if not CONFIG_FILE.exists():
        return _deepcopy(DEFAULTS)
    with open(CONFIG_FILE, "rb") as f:
        data = tomllib.load(f)
    merged = _deepcopy(DEFAULTS)
    _merge(merged, data)
    return merged


def save(cfg: dict[str, Any]) -> None:
    ensure_config_dir()
    CONFIG_FILE.write_text(_to_toml(cfg))


def _to_toml(cfg: dict[str, Any]) -> str:
    lines = []
    for section, kv in cfg.items():
        lines.append(f"[{section}]")
        for k, v in kv.items():
            lines.append(f"{k} = {_fmt(v)}")
        lines.append("")
    return "\n".join(lines)


def _fmt(v: Any) -> str:
    if v is None:
        return '""'  # tomllib has no null; empty string marks unset
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    return f'"{v}"'


def _deepcopy(d: dict[str, Any]) -> dict[str, Any]:
    return {k: (dict(v) if isinstance(v, dict) else v) for k, v in d.items()}


def _merge(into: dict[str, Any], src: dict[str, Any]) -> None:
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(into.get(k), dict):
            _merge(into[k], v)
        else:
            into[k] = v if v != "" else None


def cmd_set_defaults() -> int:
    """Interactive picker. Saves to config file."""
    from . import cam, mic, speaker
    cfg = load()

    print("== robot-io: set defaults ==\n")

    # Serial port
    print("Detecting Arduino serial ports...")
    ports = _list_serial_ports()
    if not ports:
        print("  No serial ports detected. Plug in Arduino and re-run, or leave blank.")
        cfg["serial"]["port"] = _ask("Serial port path (blank to skip): ", cfg["serial"]["port"]) or None
    else:
        for i, p in enumerate(ports):
            print(f"  [{i}] {p}")
        choice = _ask("Pick serial port index (blank to skip): ", "")
        if choice.strip():
            cfg["serial"]["port"] = ports[int(choice)]

    # Cameras
    print("\nCameras:")
    for i in range(4):
        print(f"  [{i}] /dev/video{i} (try this index)")
    cfg["cam"]["device"] = int(_ask("Default camera index: ", str(cfg["cam"]["device"])))

    # Mic
    print("\nInput (mic) devices:")
    for i, name in mic.list_devices():
        print(f"  [{i}] {name}")
    mic_choice = _ask("Default mic index (blank for system default): ", "")
    cfg["mic"]["device"] = int(mic_choice) if mic_choice.strip() else None

    # Speaker
    print("\nOutput (speaker) devices:")
    for i, name in speaker.list_devices():
        print(f"  [{i}] {name}")
    spk_choice = _ask("Default speaker index (blank for system default): ", "")
    cfg["speaker"]["device"] = int(spk_choice) if spk_choice.strip() else None

    save(cfg)
    print(f"\nSaved → {CONFIG_FILE}")
    return 0


def _ask(prompt: str, current: Any) -> str:
    suffix = f" [{current}]" if current not in (None, "") else ""
    val = input(prompt.replace(": ", suffix + ": ")).strip()
    return val if val else (str(current) if current is not None else "")


def _list_serial_ports() -> list[str]:
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    return [p.device for p in list_ports.comports()]
