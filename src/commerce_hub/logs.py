"""One line of JSON per event, on stdout. Lines carry ids and never what a customer wrote."""

import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any


class _AsJson(logging.Formatter):
    def __init__(self, service: str, version: str) -> None:
        super().__init__()
        self._about = {"service": service, "version": version}

    def format(self, record: logging.LogRecord) -> str:
        line: dict[str, Any] = {
            "time": datetime.fromtimestamp(record.created, tz=UTC).isoformat(
                timespec="milliseconds"
            ),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
            **self._about,
        }
        if record.exc_info:
            line["traceback"] = self.formatException(record.exc_info)
        return json.dumps(line, ensure_ascii=False)


def set_up(service: str, version: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(_AsJson(service, version))
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    # httpx writes down the address of every request, and Telegram's hold the token of the bot.
    # The others report at each start that they have started.
    for name in ("httpx", "httpx2", "alembic.runtime.migration", "pymorphy3"):
        logging.getLogger(name).setLevel(logging.WARNING)
