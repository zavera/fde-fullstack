"""Messages that could not be processed. They stay pending, so each run retries them."""

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from pipeline.config import CONFIG

PATH = Path(__file__).resolve().parent.parent / "app_data" / "dead_letter.json"


def entries():
    try:
        return json.loads(PATH.read_text())
    except (OSError, ValueError):
        return {}


def _save(data):
    PATH.parent.mkdir(exist_ok=True)
    tmp = PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    os.replace(tmp, PATH)


def add(file, reason):
    data, now = entries(), datetime.now(timezone.utc).isoformat(timespec="seconds")
    old = data.get(file, {})
    data[file] = {"reason": reason[:300], "attempts": old.get("attempts", 0) + 1,
                  "first_failed": old.get("first_failed", now), "last_failed": now}
    _save(data)


def remove(file):
    data = entries()
    if data.pop(file, None) is not None:
        _save(data)


def alert():
    """Message when more than the configured number are stuck, else None.

    STUB: written to stderr and shown in the UI. Production pages the on-call channel.
    """
    count, limit = len(entries()), CONFIG["dead_letter_alert_threshold"]
    if count <= limit:
        return None
    message = f"ALERT: {count} undeliverable messages in the dead letter queue (limit {limit})"
    print(message, file=sys.stderr)
    return message
