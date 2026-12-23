"""Tunable values, all in config.json at the repository root."""

import json
from pathlib import Path

CONFIG = json.loads((Path(__file__).resolve().parent.parent / "config.json").read_text())
