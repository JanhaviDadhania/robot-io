"""Camera commands: list available indices, snap a frame to disk."""
from __future__ import annotations
import time
from pathlib import Path


def list_devices(max_index: int = 8) -> list[int]:
    """OpenCV has no portable camera enumeration. Probe indices 0..max_index-1.

    Returns the indices that opened successfully.
    """
    import cv2
    found = []
    for i in range(max_index):
        cap = cv2.VideoCapture(i)
        ok = cap.isOpened()
        if ok:
            # Confirm we can actually read a frame, not just open the device.
            ret, _ = cap.read()
            if ret:
                found.append(i)
        cap.release()
    return found


def snap(device: int, out_path: Path, warmup_frames: int = 5) -> Path:
    """Grab one frame. Reads several warmup frames first because many webcams
    return a black/garbage frame on the first read."""
    import cv2
    cap = cv2.VideoCapture(device)
    if not cap.isOpened():
        raise RuntimeError(f"could not open camera index {device}")
    try:
        frame = None
        for _ in range(warmup_frames):
            ret, frame = cap.read()
            if not ret:
                time.sleep(0.05)
        if frame is None:
            raise RuntimeError("camera opened but returned no frames")
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        ok = cv2.imwrite(str(out_path), frame)
        if not ok:
            raise RuntimeError(f"cv2.imwrite failed for {out_path}")
        return out_path
    finally:
        cap.release()
