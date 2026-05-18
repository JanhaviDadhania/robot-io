"""Hand / servo command. Thin wrapper over the daemon."""
from __future__ import annotations
from . import daemon


def move(angle: int, speed: int = 12) -> dict:
    return daemon.send_request({"cmd": "hand", "angle": angle, "speed": speed})
