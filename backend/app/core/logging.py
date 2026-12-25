"""Structured JSON logs, one object per line."""
import json
import logging
import sys
from datetime import UTC, datetime

_STANDARD = set(logging.makeLogRecord({}).__dict__) | {"message", "asctime", "color_message", "taskName"}


class JsonFormatter(logging.Formatter):
    def format(self, r: logging.LogRecord) -> str:
        out = {"time": datetime.now(UTC).isoformat(), "level": r.levelname, "logger": r.name, "message": r.getMessage()}
        out |= {k: v for k, v in r.__dict__.items() if k not in _STANDARD}
        if r.exc_info:
            out["exception"] = self.formatException(r.exc_info)
        return json.dumps(out, default=str)


def configure(level: str = "INFO") -> None:
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(JsonFormatter())
    logging.basicConfig(level=level, handlers=[h], force=True)
    logging.getLogger("uvicorn.access").disabled = True
    logging.getLogger("httpx").setLevel("WARNING")
