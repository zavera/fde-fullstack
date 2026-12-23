"""STUB for Ridgeline's customer system, queried before a draft is built.

Today: customers.csv for existence and tier, stubs/order_history.json for past orders.
Production: a read-only ERP/CRM query returning the same shape.
"""

import csv
import json
import re
from pathlib import Path

from pipeline.matching import MAX_CANDIDATES, catalog, tokens
from pipeline.pricing import discount_for

ROOT = Path(__file__).resolve().parent.parent
REFERS_TO_HISTORY = re.compile(
    r"\b(last (order|time)|previous order|(same )?as before|like before|the usual|like usual|as usual)\b", re.I)


def _squash(text):
    return re.sub(r"\s+", "", text or "").lower()


def lookup_customer(name):
    """Existing only when exactly one customer matches. Unknown customers pay list price."""
    record = {"exists": False, "customer_id": None, "tier": None, "discount": 0.0, "history": []}
    if not _squash(name):
        return record
    with open(ROOT / "customers.csv", newline="") as f:
        hits = [r for r in csv.DictReader(f)
                if _squash(r["name"]) in _squash(name) or _squash(name) in _squash(r["name"])]
    if len(hits) != 1:
        return record
    history = json.loads((ROOT / "stubs" / "order_history.json").read_text())
    tier = hits[0]["pricing_tier"]
    record.update(exists=True, customer_id=hits[0]["customer_id"], tier=tier,
                  discount=float(discount_for(tier)),
                  history=history.get(hits[0]["customer_id"], []))
    return record


def from_history(customer, line, text):
    """Past purchases that fit a "like before" line. Suggestions only: a person confirms."""
    if not REFERS_TO_HISTORY.search(text):
        return []
    products, index, _ = catalog()
    wanted = tokens(" ".join([line.get("product_name") or "", line.get("description") or ""]))
    fits = [h for h in customer["history"]
            if h["part_number"] in products and wanted & index[h["part_number"]]]
    fits.sort(key=lambda h: h["last_ordered"], reverse=True)
    return [{**h, "description": products[h["part_number"]]["description"]} for h in fits[:MAX_CANDIDATES]]
