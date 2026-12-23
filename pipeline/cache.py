"""Saved normalized + extracted views, so an unchanged message costs no tokens twice.

The key covers the file's bytes, the prompt, the schema and the model names: changing
any of them extracts again. Matching and pricing always re-run on the saved view.
"""

import hashlib
import json
import os
from pathlib import Path

from pipeline import llm

FOLDER = Path(__file__).resolve().parent.parent / "app_data" / "cache"


def _path(source):
    llm.load_env()
    recipe = [llm.SYSTEM, json.dumps(llm.SCHEMA), os.environ.get("LLM_MODEL") or llm.MODEL, llm.VISION_MODEL]
    digest = hashlib.sha256(source.read_bytes() + "\0".join(recipe).encode())
    return FOLDER / f"{source.stem}-{digest.hexdigest()[:16]}.json"


def load(source):
    """(doc, extracted) or None."""
    try:
        saved = json.loads(_path(source).read_text())
        return saved["doc"], saved["extracted"]
    except (OSError, ValueError, KeyError):
        return None


def save(source, doc, extracted):
    if any("unavailable" in w for w in doc["warnings"]):  # degraded OCR: try again next time
        return
    FOLDER.mkdir(parents=True, exist_ok=True)
    path = _path(source)
    path.with_suffix(".tmp").write_text(json.dumps({"doc": doc, "extracted": extracted}, indent=2))
    os.replace(path.with_suffix(".tmp"), path)
