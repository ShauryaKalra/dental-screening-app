"""Structured logs with no personal data. Only a short list of named fields is ever written, and message text is scrubbed
as a second line of defence. There is no field for an image, an address, a location or a typed place."""
import json
import logging
import re
import sys
from datetime import UTC, datetime

# Everything a log line may carry beyond its message. Add to this list deliberately, never with free-form request data.
ALLOWED_FIELDS = ("request_id", "status", "latency_ms", "model_version", "provider", "reason", "removed", "error_type")
SCRUBS = [
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b"), "[ip]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[email]"),
    (re.compile(r"[A-Za-z0-9+/=_-]{120,}"), "[blob]"),                                     # base64 or other long opaque strings
    (re.compile(r"-?\d{1,3}\.\d{3,}\s*,\s*-?\d{1,3}\.\d{3,}"), "[coords]"),                 # a latitude, longitude pair
]
MARK = "_dental_handler"


def scrub(text: str) -> str:
    for pattern, repl in SCRUBS:
        text = pattern.sub(repl, text)
    return text


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out = {"ts": datetime.fromtimestamp(record.created, UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ"), "level": record.levelname,
               "logger": record.name, "msg": scrub(record.getMessage())}
        out.update({k: getattr(record, k) for k in ALLOWED_FIELDS if hasattr(record, k)})
        return json.dumps(out, default=str)


class TextFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        extras = " ".join(f"{k}={getattr(record, k)}" for k in ALLOWED_FIELDS if hasattr(record, k))
        return f"{record.levelname} {record.name} {scrub(record.getMessage())} {extras}".strip()


def setup_logging(level: str = "INFO", fmt: str = "json") -> None:
    """Idempotent. Attaches one handler to the app's own logger. It still propagates, so tests and hosts can add their own."""
    log = logging.getLogger("dental")
    log.setLevel(level)
    for h in log.handlers:
        if getattr(h, MARK, False):
            h.setFormatter(JsonFormatter() if fmt == "json" else TextFormatter())
            return
    handler = logging.StreamHandler(sys.stdout)
    setattr(handler, MARK, True)
    handler.setFormatter(JsonFormatter() if fmt == "json" else TextFormatter())
    log.addHandler(handler)
