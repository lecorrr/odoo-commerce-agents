"""The worker's sign of life. A health check reads it every few seconds, so it imports little."""

import time
from pathlib import Path

_ALIVE_SECONDS = 60


def beat(heartbeat: Path) -> None:
    heartbeat.write_text(str(time.time()), encoding="ascii")


def is_alive(heartbeat: Path) -> bool:
    try:
        return time.time() - float(heartbeat.read_text(encoding="ascii")) < _ALIVE_SECONDS
    except (OSError, ValueError):
        return False
