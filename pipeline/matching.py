"""Line -> Ridgeline part. Cross-reference first, then description. See docs/rules.md."""

import csv
import fnmatch
import math
import re
from datetime import date
from functools import lru_cache
from pathlib import Path

from pipeline.config import CONFIG

ROOT = Path(__file__).resolve().parent.parent
MAX_CANDIDATES = CONFIG["max_candidates"]
MIN_SCORE = CONFIG["min_match_score"]    # below this a description hit is only a candidate
MIN_MARGIN = CONFIG["min_match_margin"]  # the winner must beat the runner-up by this much
STOPWORDS = {"a", "an", "the", "of", "in", "to", "x", "with", "and", "or", "for", "size", "qty", "ea",
             "box", "boxes", "case", "cases", "usual", "some", "few", "type", "material"}
# The model words the same thing differently from run to run, so normalize before comparing.
ABBREVIATIONS = {
    r"\bfp\b": "full port", r"\bss\b": "stainless steel", r"\bhorsepower\b": "hp",
    r"(\d)\s*hp\b": r"\1 hp", r"\bpounds?\b": "lb", r"\binch(es)?\b": "in",
    r"\bgr\s?(\d)\b": r"grade \1", r"\btotally enclosed fan[- ]cooled\b": "tefc",
    r"\bbolts?\b": "hex cap screw",
}


def _rows(name):
    with open(ROOT / name, newline="") as f:
        return list(csv.DictReader(f))


def tokens(text):
    text = re.sub(r"(\d) (\d+/\d+)", r"\1-\2", (text or "").lower())  # 1 1/2 -> 1-1/2
    for short, full in ABBREVIATIONS.items():
        text = re.sub(short, full, text)
    found = set()
    text = re.sub(r"(\d)#", r"\1", text)  # pressure class 150# -> 150
    for token in re.findall(r"[a-z0-9#]+(?:[-/.][a-z0-9]+)*", text):
        mixed = re.fullmatch(r"\d+-\d+/\d+", token)  # 1-1/2 is one size, not 1 and 1/2
        for part in [token] + (token.split("-") if "-" in token and not mixed else []):
            if len(part) > 3 and part.endswith("s") and part.isalpha():
                part = part[:-1]
            if part and part not in STOPWORDS:
                found.add(part)
    return found


@lru_cache(maxsize=1)
def catalog():
    products = {r["part_number"]: r for r in _rows("products.csv")}
    index = {p: tokens(r["description"] + " " + r["category"]) for p, r in products.items()}
    counts = {}
    for words in index.values():
        for word in words:
            counts[word] = counts.get(word, 0) + 1
    weight = {w: math.log(1 + len(products) / n) for w, n in counts.items()}
    return products, index, weight


def by_description(text):
    """[(score 0-1, part)] best first. Tokens with digits (sizes, models) count double."""
    products, index, weight = catalog()
    query = tokens(text)
    if not query:
        return []
    rare = math.log(1 + len(products))
    weights = {w: weight.get(w, rare) * (2 if any(c.isdigit() for c in w) else 1) for w in query}
    total = sum(weights.values())
    scored = [(sum(weights[w] for w in query & words) / total, part) for part, words in index.items()]
    return sorted((s for s in scored if s[0] > 0.2), key=lambda s: (-s[0], s[1]))


def _key(number):
    return re.sub(r"[^A-Z0-9*?]", "", (number or "").upper())


def cross_reference(number):
    """Rows for a competitor number. Wildcards and partial numbers may return several."""
    wanted = _key(number)
    rows = _rows("cross_reference.csv")
    if not wanted:
        return []
    exact = [r for r in rows if _key(r["competitor_part_number"]) == wanted]
    if exact:
        return exact
    pattern = wanted if set("*?") & set(wanted) else wanted + "*"
    if len(wanted.strip("*?")) < 4:
        return []
    return [r for r in rows if fnmatch.fnmatchcase(_key(r["competitor_part_number"]), pattern)]


def stale_date(rows):
    """Oldest last_verified among the rows if it is past the configured age, else None."""
    dates = sorted(r["last_verified"] for r in rows if r["last_verified"])
    if not dates:
        return None
    age = (date.today() - date.fromisoformat(dates[0])).days
    return dates[0] if age > CONFIG["cross_reference_stale_years"] * 365 else None


def match(line):
    """Returns part, method, confidence, flags and up to 5 candidates."""
    products, _, _ = catalog()
    result = {"part": None, "method": None, "confidence": 0.0, "flags": [], "candidates": []}
    flags = result["flags"]

    def candidates(parts):
        unique = list(dict.fromkeys(p for p in parts if p in products))
        result["candidates"] = [{"part_number": p, "description": products[p]["description"]}
                                for p in unique[:MAX_CANDIDATES]]

    def assign(part, method, confidence):
        row = products[part]
        if row["status"] != "active":
            if row["replaced_by"] in products:
                flags.append(f"replaced_discontinued: {part}")
                part, confidence = row["replaced_by"], min(confidence, 0.7)
            else:
                flags.append("discontinued")
                confidence = min(confidence, 0.5)
        result.update(part=part, method=method, confidence=round(confidence, 2))

    own = (line.get("ridgeline_part_number_as_written") or "").upper()
    competitor = line.get("competitor_part_number")
    if own and not own.startswith("RL"):  # model put a supplier number in the wrong field
        competitor, own = competitor or own, ""
    if own:
        if own in products:
            assign(own, "ridgeline_part_number", 0.99)
        else:
            flags.append("part_number_not_in_catalog")
        return result

    cap = 0.95
    if competitor:
        hits = cross_reference(competitor)
        parts = list(dict.fromkeys(h["ridgeline_part_number"] for h in hits if h["ridgeline_part_number"] in products))
        if len(parts) == 1:
            note = next((h["notes"] for h in hits if h["notes"]), "")
            partial = _key(competitor) != _key(hits[0]["competitor_part_number"])
            if note:
                flags.append(f"cross_reference_note: {note}")
            if partial:
                flags.append("partial_part_number")
            if stale_date(hits):
                flags.append(f"cross_reference_stale: last verified {stale_date(hits)}")
            assign(parts[0], "cross_reference", 0.75 if note or partial else 0.97)
            return result
        if parts:
            flags.append(f"multiple_cross_reference_matches: {len(parts)}")
            candidates(parts)
            return result
        flags.append("competitor_part_not_in_cross_reference")
        cap = 0.75

    text = " ".join([line.get("product_name") or "", line.get("description") or "", *line.get("attributes", [])])
    scored = by_description(text if text.strip() else line.get("as_written"))
    if not scored:
        flags.append("no_match")
        return result
    best, part = scored[0]
    margin = best - (scored[1][0] if len(scored) > 1 else 0)
    if best >= MIN_SCORE and margin >= MIN_MARGIN:
        assign(part, "description", min(best, cap))
        return result
    flags.append("ambiguous_match" if best >= MIN_SCORE else "no_match")
    result["confidence"] = round(min(best, cap) * 0.6, 2)
    candidates([p for _, p in scored])
    return result
