"""Filesystem paths used by robot-io."""
from __future__ import annotations
import os
from pathlib import Path

RUN_DIR = Path.home() / ".robot-io"
CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / "robot-io"

SOCKET_PATH = RUN_DIR / "sock"
DAEMON_LOCK = RUN_DIR / "daemon.lock"
DAEMON_LOG = RUN_DIR / "daemon.log"

MIC_STATE = RUN_DIR / "mic.state"
MIC_DEFAULT_OUT = RUN_DIR / "last.wav"

CONFIG_FILE = CONFIG_DIR / "config.toml"


def ensure_run_dir() -> None:
    RUN_DIR.mkdir(parents=True, exist_ok=True)


def ensure_config_dir() -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
