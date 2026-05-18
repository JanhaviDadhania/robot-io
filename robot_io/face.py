"""Face / LCD command implementations. Thin wrappers over the daemon."""
from __future__ import annotations
from . import daemon


def clear() -> dict:
    return daemon.send_request({"cmd": "face_clear"})


def text(row: int, col: int, s: str) -> dict:
    return daemon.send_request({"cmd": "face_text", "row": row, "col": col, "text": s})


def char(slot: int, bitmap: list[int]) -> dict:
    return daemon.send_request({"cmd": "face_char", "slot": slot, "bitmap": bitmap})


def put(row: int, col: int, slot: int) -> dict:
    return daemon.send_request({"cmd": "face_put", "row": row, "col": col, "slot": slot})


def backlight(on: bool) -> dict:
    return daemon.send_request({"cmd": "face_backlight", "on": on})


def parse_bitmap(args: list[str]) -> list[int]:
    """Accept '00 0E 11 ...' (8 tokens) or '000E11...' (single 16-char hex)."""
    if len(args) == 1 and len(args[0]) == 16:
        s = args[0]
        return [int(s[i:i+2], 16) for i in range(0, 16, 2)]
    if len(args) == 8:
        return [int(t, 16) for t in args]
    raise ValueError(
        f"bitmap must be 8 hex bytes (got {len(args)} tokens). "
        "Pass as '00 0E 11 1F 1F 11 11 00' or '000E111F1F111100'."
    )
