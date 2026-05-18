"""Speaker commands: list output devices, play a file (blocks until done)."""
from __future__ import annotations
from pathlib import Path


def list_devices() -> list[tuple[int, str]]:
    import sounddevice as sd
    out = []
    for i, d in enumerate(sd.query_devices()):
        if d.get("max_output_channels", 0) > 0:
            out.append((i, d["name"]))
    return out


def play(path: Path, device: int | None = None) -> None:
    import sounddevice as sd
    import soundfile as sf
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(str(path))
    data, sr = sf.read(str(path), dtype="float32", always_2d=False)
    sd.play(data, samplerate=sr, device=device)
    sd.wait()
