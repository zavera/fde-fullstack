"""Process RFQs: normalize -> extract -> match -> price. Only new or changed files.

    python3 -m pipeline.run          # new messages only
    python3 -m pipeline.run --all    # reprocess everything

Writes outputs/<rfq>.json (deliverable) and app_data/quotes/<rfq>.json (prices,
candidates, priority fields for the review UI).
"""

import hashlib
import json
import os
import re
import sys
import threading
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

from priority import is_urgent_text, resolve_due  # noqa: E402

from pipeline import cache, dead_letter, llm  # noqa: E402
from pipeline.config import CONFIG  # noqa: E402
from pipeline.customer_backend import from_history, lookup_customer  # noqa: E402
from pipeline.matching import catalog, match  # noqa: E402
from pipeline.parsers import normalize  # noqa: E402
from pipeline.pricing import price  # noqa: E402

RFQ_DIR = ROOT / "rfqs"
REGISTRY = ROOT / "app_data" / "processed.json"
QUOTES = ROOT / "app_data" / "quotes"
INFORMATIONAL = ("resolved_reference", "cross_reference_stale")  # shown, but no review on their own
_lock = threading.Lock()


def squash(text):
    return re.sub(r"[\s|]+", "", text or "").lower()


def rfq_files():
    return sorted(p for p in RFQ_DIR.iterdir() if p.is_file() and not p.name.startswith("."))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    os.replace(tmp, path)


def pending():
    done = read_json(REGISTRY, {})
    return [p for p in rfq_files() if done.get(p.name) != digest(p)]


def build(doc, extracted):
    """Validate model output against the source, then match and price in code."""
    threshold = CONFIG["review_threshold"]
    source = squash(doc["text"])
    customer = lookup_customer(extracted["customer_name"])  # before any output is prepared
    customer_id, tier = customer["customer_id"], customer["tier"]
    from_ocr = any(w.startswith("ocr_source") for w in doc["warnings"])
    out_lines, quote_lines = [], []
    for number, line in enumerate(extracted["lines"], 1):
        flags = list(line["flags"])
        if squash(line["as_written"]) not in source:
            flags.append("not_in_source")
        for key in ("ridgeline_part_number_as_written", "competitor_part_number"):
            if line[key] and squash(line[key]) not in source:
                flags.append(f"part_number_not_in_source: {line[key]}")
                line[key] = None
        quantity = line["quantity"] if line["quantity"] and line["quantity"] > 0 else None
        if quantity is None:
            flags.append("missing_quantity")
        elif quantity == int(quantity):
            quantity = int(quantity)
        found = match(line)
        flags += found["flags"]
        history = [] if found["part"] else from_history(
            customer, line, f"{line['as_written']} {line['note'] or ''}")
        if history:
            flags.append("order_history_suggestion")
            suggested = [{"part_number": h["part_number"], "description": h["description"]} for h in history]
            others = [c for c in found["candidates"] if c["part_number"] not in {h["part_number"] for h in history}]
            found["candidates"] = (suggested + others)[:5]
        unit = line["unit"]
        if unit == "PAIL":  # the catalog sells each pail as EA
            unit = "EA"
        if found["part"]:
            catalog_unit = catalog()[0][found["part"]]["unit"]
            if unit and unit != catalog_unit:
                flags.append(f"unit_mismatch: asked {unit}, sold as {catalog_unit}")
            if "needs_human_review" not in flags:
                unit = unit or catalog_unit
        if from_ocr:
            flags.append("ocr_source")
        flags = sorted(set(flags))
        needs_review = found["confidence"] < threshold or any(f.split(":")[0] not in INFORMATIONAL for f in flags)
        row = {"line": number, "as_written": line["as_written"], "quantity": quantity, "unit": unit,
               "ridgeline_part_number": found["part"], "match_method": found["method"],
               "confidence": found["confidence"], "needs_review": needs_review, "flags": flags}
        if line["note"]:
            row["note"] = line["note"]
        out_lines.append(row)
        quote_lines.append({"line": number, "candidates": found["candidates"], "history": history,
                            "price": price(found["part"], quantity, "EA" if line["unit"] == "PAIL" else line["unit"], tier,
                                           unit_unclear="needs_human_review" in flags)})
    if not out_lines:
        return failed(doc, "no line items found in this message")
    due = extracted["due_date_as_written"]
    output = {"rfq_id": doc["rfq_id"], "customer_id": customer_id,
              "customer_name": extracted["customer_name"], "lines": out_lines,
              "non_item_rows": extracted["non_item_rows"]}
    quote = {"tier": tier, "customer_exists": customer["exists"], "due_date_as_written": due, "due_date": resolve_due(due, doc["arrival_date"]),
             "contact": {k: extracted[k] for k in ("contact_name", "contact_email", "contact_phone")},
             "ship_to": extracted["ship_to"], "lines": quote_lines,
             "total": total_of(out_lines, quote_lines, needs_review=False),
             "provisional_total": total_of(out_lines, quote_lines, needs_review=True),
             "matched": sum(bool(l["ridgeline_part_number"]) for l in out_lines)}
    return output, quote


def total_of(lines, quote_lines, needs_review):
    """Lines still awaiting review are totalled apart from the cleared ones."""
    return round(sum(q["price"]["total"] for row, q in zip(lines, quote_lines)
                     if row["needs_review"] == needs_review and q["price"] and q["price"]["total"]), 2)


def failed(doc, reason):
    line = {"line": 1, "as_written": "entire RFQ", "quantity": None, "unit": None,
            "ridgeline_part_number": None, "match_method": None, "confidence": 0.0,
            "needs_review": True, "flags": ["extraction_failed"], "note": reason}
    output = {"rfq_id": doc["rfq_id"], "customer_id": None, "customer_name": None,
              "lines": [line], "non_item_rows": []}
    quote = {"tier": None, "due_date_as_written": None, "due_date": None, "contact": {}, "ship_to": None,
             "lines": [{"line": 1, "candidates": [], "price": None}], "total": 0, "provisional_total": 0, "matched": 0}
    return output, quote


def process(path):
    """Returns an error string, or None on success. Failures are retried next time."""
    saved = cache.load(path)
    doc = saved[0] if saved else normalize(path)
    (ROOT / "normalized").mkdir(exist_ok=True)
    (ROOT / "normalized" / f"{path.stem}.txt").write_text(doc["text"])
    error = None
    try:
        if saved:
            extracted = saved[1]
        elif not doc["text"].strip():
            raise llm.LLMUnavailable("no text to extract from: " + "; ".join(doc["warnings"]))
        else:
            extracted = llm.extract(doc)
            cache.save(path, doc, extracted)
        write_json(ROOT / "extracted" / f"{path.stem}.json", extracted)
        output, quote = build(doc, extracted)
    except (llm.LLMUnavailable, json.JSONDecodeError, KeyError) as exc:
        error = f"{type(exc).__name__}: {exc}"
        # A machine that never processed this file (fresh clone, no key) keeps the draft it has.
        if (ROOT / "outputs" / f"{path.stem}.json").exists() and path.name not in read_json(REGISTRY, {}):
            return error
        output, quote = failed(doc, error)
    arrival = doc["arrival_date"]
    quote.update(rfq_id=path.stem, file=path.name, warnings=doc["warnings"],
                 urgent_detected=is_urgent_text(doc["text"]),
                 arrival_date=arrival or date.fromtimestamp(path.stat().st_mtime).isoformat(),
                 arrival_source="message" if arrival else "file time")
    write_json(ROOT / "outputs" / f"{path.stem}.json", output)
    write_json(QUOTES / f"{path.stem}.json", quote)
    return error


def process_new(everything=False):
    with _lock:
        llm.load_env()
        report = {"processed": [], "failed": {}}
        for path in (rfq_files() if everything else pending()):
            try:
                error = process(path)
            except Exception as exc:  # one bad message must not stop the batch
                error = f"{type(exc).__name__}: {exc}"
            if error:
                report["failed"][path.name] = error
                dead_letter.add(path.name, error)
                continue
            dead_letter.remove(path.name)
            report["processed"].append(path.name)
            done = read_json(REGISTRY, {})
            done[path.name] = digest(path)
            write_json(REGISTRY, done)
        report["alert"] = dead_letter.alert()
        return report


if __name__ == "__main__":
    result = process_new("--all" in sys.argv)
    print(json.dumps(result, indent=2))
    sys.exit(1 if result["failed"] else 0)
