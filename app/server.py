"""Local review UI for RFQ drafts. Standard library only.

    python3 app/server.py        then open http://127.0.0.1:8000

Reads rfqs/ and outputs/. Never reads answer_key/. Sends nothing to anyone.
"""

import json
import os
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

from priority import is_urgent, ordered

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pipeline import dead_letter  # noqa: E402
from pipeline.parsers import xlsx_sheets  # noqa: E402
from pipeline.run import QUOTES, pending, process_new  # noqa: E402

RFQ_DIR = ROOT / "rfqs"
OUTPUT_DIR = ROOT / "outputs"
FLAGS_FILE = ROOT / "app_data" / "priority.json"
PAGE = Path(__file__).with_name("index.html")
PRIORITIES = ("urgent", "non_urgent")
CONTENT_TYPES = {".pdf": "application/pdf", ".png": "image/png", ".txt": "text/plain; charset=utf-8"}


def rfq_files():
    """rfq_id -> source file. Only ids in this map can be requested."""
    return {p.stem: p for p in sorted(RFQ_DIR.iterdir()) if p.is_file() and not p.name.startswith(".")}


def load_flags():
    try:
        return json.loads(FLAGS_FILE.read_text())
    except (OSError, ValueError):
        return {}


def save_flag(rfq_id, priority):
    flags = load_flags()
    if priority is None:
        flags.pop(rfq_id, None)
    else:
        flags[rfq_id] = priority
    FLAGS_FILE.parent.mkdir(exist_ok=True)
    tmp = FLAGS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(flags, indent=2))
    os.replace(tmp, FLAGS_FILE)


def load_output(rfq_id):
    """(draft, error). Both None when the pipeline has not written this RFQ yet."""
    path = OUTPUT_DIR / f"{rfq_id}.json"
    if not path.exists():
        return None, None
    try:
        data = json.loads(path.read_text())
        if not isinstance(data, dict) or not isinstance(data.get("lines"), list):
            raise ValueError("expected an object with a 'lines' list")
        return data, None
    except (OSError, ValueError) as exc:
        return None, f"{path.name} could not be read: {exc}"


def read_quote(rfq_id):
    try:
        return json.loads((QUOTES / f"{rfq_id}.json").read_text())
    except (OSError, ValueError):
        return None


def messages(files):
    """Processed messages in priority-queue order, plus how many still wait."""
    flags, rows = load_flags(), []
    for rfq_id, path in files.items():
        quote, (draft, _) = read_quote(rfq_id), load_output(rfq_id)
        if not quote or not draft:
            continue
        row = {k: quote.get(k) for k in ("tier", "due_date", "due_date_as_written", "arrival_date",
                                         "arrival_source", "urgent_detected", "matched", "total",
                                         "provisional_total")}
        row.update(rfq_id=rfq_id, file=path.name, manual_priority=flags.get(rfq_id),
                   customer=draft.get("customer_name"), lines=len(draft["lines"]),
                   review=sum(bool(l.get("needs_review")) for l in draft["lines"]))
        row["urgent"] = is_urgent(row)
        rows.append(row)
    return {"folder": RFQ_DIR.name, "messages": ordered(rows), "pending": [p.name for p in pending()],
            "dead_letter": dead_letter.entries(), "alert": dead_letter.alert()}


class Handler(BaseHTTPRequestHandler):
    def send(self, status, body, content_type="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def local_request(self):
        host = self.headers.get("Host", "").rsplit(":", 1)[0]
        return host in ("127.0.0.1", "localhost")

    def do_GET(self):
        if not self.local_request():
            return self.send(403, {"error": "local access only"})
        url = unquote(self.path)  # file names may contain spaces
        if url == "/":
            return self.send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        files = rfq_files()
        if url == "/api/messages":
            return self.send(200, messages(files))
        match = re.fullmatch(r"/(api/rfqs|source)/([^/]+)", url)
        if not match or match[2] not in files:
            return self.send(404, {"error": "not found"})
        path = files[match[2]]
        if match[1] == "source":
            return self.send(200, path.read_bytes(), CONTENT_TYPES.get(path.suffix, "application/octet-stream"))
        draft, error = load_output(match[2])
        sheets = None
        if path.suffix == ".xlsx":
            try:
                sheets = xlsx_sheets(path)
            except Exception as exc:  # show the rest of the page if a new layout breaks this
                error = error or f"Could not preview {path.name}: {exc}"
        quote = read_quote(match[2])
        return self.send(200, {"file": path.name, "draft": draft, "quote": quote, "error": error, "sheets": sheets})

    def do_POST(self):
        # Requiring a JSON content type stops other websites posting here with a plain form.
        if not self.local_request() or self.headers.get("Content-Type") != "application/json":
            return self.send(403, {"error": "forbidden"})
        if self.path == "/api/process":
            return self.send(200, process_new())
        match = re.fullmatch(r"/api/rfqs/([^/]+)/priority", unquote(self.path))
        if not match or match[1] not in rfq_files():
            return self.send(404, {"error": "not found"})
        try:
            length = int(self.headers.get("Content-Length", 0))
            priority = json.loads(self.rfile.read(min(length, 1000)))["priority"]
        except (ValueError, KeyError, TypeError):
            return self.send(400, {"error": "bad request"})
        if priority is not None and priority not in PRIORITIES:
            return self.send(400, {"error": "unknown priority"})
        save_flag(match[1], priority)
        return self.send(200, {"priority": priority})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    print(f"Review UI: http://127.0.0.1:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
