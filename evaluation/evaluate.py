"""Score outputs/ against answer_key/. The only code that reads the answer key.

    python3 evaluation/evaluate.py      # prints metrics, writes evaluation/results.json

extraction_accuracy  key lines with the right quantity AND unit; extra lines count against it
match_precision      correct part numbers / part numbers the pipeline assigned
match_recall         correct part numbers / key lines that have an expected part
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SWEEP = (0.5, 0.6, 0.7, 0.75, 0.8, 0.9, 0.96)
INFORMATIONAL = ("resolved_reference", "cross_reference_stale")


def ratio(a, b):
    return round(a / b, 3) if b else 0.0


def main():
    pairs, total_lines, customers = [], 0, []
    for key_file in sorted((ROOT / "answer_key").glob("*.json")):
        key = json.loads(key_file.read_text())
        out = json.loads((ROOT / "outputs" / key_file.name).read_text())
        got = {l["line"]: l for l in out["lines"]}
        total_lines += max(len(key["lines"]), len(out["lines"]))
        customers.append(out["customer_id"] == key["customer_id"])
        pairs += [(key_file.stem, want, got.get(want["line"], {})) for want in key["lines"]]

    print(f"{'rfq':<20}{'line':<5}{'qty/unit (key -> got)':<28}{'part (key -> got)':<24}{'conf':<6}review")
    for rfq, want, got in pairs:
        same_qty = (want["quantity"], want["unit"]) == (got.get("quantity"), got.get("unit"))
        same_part = want["expected_part_number"] == got.get("ridgeline_part_number")
        qty = f"{want['quantity']} {want['unit']} -> {got.get('quantity')} {got.get('unit')}"
        part = f"{want['expected_part_number']} -> {got.get('ridgeline_part_number')}"
        mark = "" if same_qty and same_part else "   <-- MISMATCH"
        print(f"{rfq:<20}{want['line']:<5}{qty:<28}{part:<24}{got.get('confidence', 0):<6}"
              f"{'yes' if got.get('needs_review') else 'no'}{mark}")

    assigned = [(w, g) for _, w, g in pairs if g.get("ridgeline_part_number")]
    correct = sum(w["expected_part_number"] == g["ridgeline_part_number"] for w, g in assigned)
    expected = sum(bool(w["expected_part_number"]) for _, w, _ in pairs)
    must_flag = [g for _, w, g in pairs if w["flags"]]

    sweep = []
    for t in SWEEP:
        auto = [(w, g) for _, w, g in pairs
                if g.get("confidence", 0) >= t and not [f for f in g.get("flags", []) if f.split(":")[0] not in INFORMATIONAL]]
        right = sum((w["quantity"], w["unit"], w["expected_part_number"]) ==
                    (g["quantity"], g["unit"], g["ridgeline_part_number"]) for w, g in auto)
        sweep.append({"threshold": t, "auto_cleared": len(auto), "auto_cleared_wrong": len(auto) - right,
                      "sent_to_review": len(pairs) - len(auto)})

    results = {
        "threshold": json.loads((ROOT / "config.json").read_text())["review_threshold"],
        "extraction_accuracy": ratio(sum((w["quantity"], w["unit"]) == (g.get("quantity"), g.get("unit"))
                                         for _, w, g in pairs), total_lines),
        "match_precision": ratio(correct, len(assigned)),
        "match_recall": ratio(correct, expected),
        "additional_metrics": {
            "key_lines": len(pairs),
            "customer_id_accuracy": ratio(sum(customers), len(customers)),
            "must_flag_lines_sent_to_review": ratio(sum(bool(g.get("needs_review")) for g in must_flag), len(must_flag)),
            "threshold_sweep": sweep,
            "caveat": "Prompt and matching rules were tuned after comparing with these same three keys, "
                      "so these figures are optimistic and not a held-out measure.",
        },
    }
    (ROOT / "evaluation" / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    print("\n" + json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
