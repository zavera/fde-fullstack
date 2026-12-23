# Ridgeline Quote Desk

## Repository

https://github.com/zavera/fde-fullstack

## How to Run

Needs Python 3.9+, and Homebrew or apt if Tesseract is not installed yet.

```bash
./install.sh --run
```

This installs Tesseract, creates `.venv`, installs `requirements.txt`, creates `.env` and starts the
app at http://127.0.0.1:8000. Put your key in `.env` (`GROQ_API_KEY=...`); it is never committed.

**The UI has no build step.** It is one HTML page (`app/index.html`) served by a standard-library
Python server (`app/server.py`). To start it again: `.venv/bin/python app/server.py`.

**Adding new messages:** drop the file (`.txt`, `.pdf`, `.xlsx`, `.png`, `.jpg`) into `rfqs/`, reload
the page and press **Process**. Only new or changed files are processed. They appear in the list in
priority order; click a row to see the original message and the draft. Files that fail are listed in
the dead letter queue and retried on the next Process.

Command line equivalents (`--all` rebuilds every draft, reusing saved extractions):

```bash
.venv/bin/python -m pipeline.run --all
```

```bash
python3 evaluation/evaluate.py
```

Stubbed business values are in `config.json`. The customer lookup and order history are stubs
(`pipeline/customer_backend.py`, `stubs/`).

## Approach

- **Extraction:** text, email, Excel and PDF are read with the Python standard library. Photos are
  upscaled to 400 dpi and read by Tesseract, or by a vision model when its confidence is low. The
  normalized text goes to an LLM with a fixed JSON schema (`prompts/extraction.md`).
- **Guardrails:** code checks every extracted line and part number against the source text. Anything
  not found, vague or unreadable is flagged, not guessed.
- **Matching:** `cross_reference.csv` first, then a weighted description match, with at most 5
  candidates when there is no clear winner (`docs/rules.md`). Every match has a confidence score.
- **The decision that matters most:** the model only reads; code decides. Part numbers, customers,
  prices and priority come from data files and rules, so they are repeatable and auditable.
- **Model provider and region:** Groq, a US company: `openai/gpt-oss-120b` for extraction,
  `qwen/qwen3.8-27b` for handwriting. Requests are not pinned to a region, so **US-only processing is
  not yet confirmed** and must be before real customer data is used.
- **Not built:** the PDF reader handles text PDFs only (scans are flagged); real ERP queries; an
  approve/edit screen.

## Evaluation

`python3 evaluation/evaluate.py` compares `outputs/` with the three answer keys and writes
`evaluation/results.json`. The pipeline never reads the keys.

| Metric | How it is computed |
|---|---|
| Extraction accuracy | Lines with the right quantity and unit / key lines (extra lines count against it) |
| Match precision | Correct part numbers / part numbers assigned |
| Match recall | Correct part numbers / key lines that expect a part |
| Must-flag recall | Lines the key says to flag that were sent to review |

**Read these results with care.** The prompt and matching rules were tuned against these same three
keys (19 lines), so the scores are optimistic and say little about unseen RFQs.

**Threshold: 0.8.** A line goes to review when its confidence is below 0.8 or it carries a flag. The
sweep in `results.json` found no wrong auto-cleared line at any threshold, so this data cannot pick
one. 0.8 keeps weaker evidence in front of a person: cross-reference rows with notes, competitor
numbers missing from the sheet (both capped at 0.75) and substitutes for discontinued parts (0.7).
The cost is one correct line reviewed unnecessarily. Revisit it using advisor override rates.

**Growing the evaluation set:** pair past RFQ emails with the quotes sent in reply to get expected
lines and part numbers; have specialists check a sample; sample by customer and format, including
photos and forwarded chains; add every advisor correction; keep a held-out split that is never used
for tuning.

## Production

Solid boxes and arrows run today (stubs are labelled). Dashed ones are planned.

```mermaid
flowchart TD
    IN["rfqs/ folder: txt, pdf, xlsx, photo"] --> NEW{"New or changed file?"}
    NEW -- no --> SKIP["Skip"]
    NEW -- yes --> CACHE{"Saved view for this file, prompt and model?"}
    CACHE -- "yes: no tokens spent" --> SAVED
    CACHE -- no --> TYPE{"Image?"}
    TYPE -- no --> STD["Standard-library parsers"]
    TYPE -- yes --> OCR["400 dpi + Tesseract, vision model if unsure"]
    STD --> NORM["Normalized text"]
    OCR --> NORM
    NORM --> LLM["LLM extraction (Groq, fixed schema)"]
    LLM --> SAVED[("Saved normalized and extracted views")]
    SAVED --> CHECK["Validate against source text"]
    CHECK --> CUST["Customer and order-history lookup (STUB)"]
    CUST --> MATCH["Match: cross-reference, then description"]
    MATCH --> PRICE["Price from products.csv, tier discount from config.json (STUB values)"]
    PRICE --> QUEUE["Priority queue: urgent, due date, contract, arrival"]
    QUEUE --> UI["Advisor review UI"]
    UI --> APPROVE["Advisor approves quote (outside this app)"]

    NORM -- unreadable --> DLQ["Dead letter queue: retried each run"]
    LLM -- fails --> DLQ
    DLQ --> UI
    DLQ -- "more than 10 stuck" --> ALERT["Alert (STUB: stderr and UI banner)"]

    MATCH -- "cross-reference row older than 2 years" --> STALE["Stale-data note on the line"]
    STALE --> UI
    UI -. "advisor confirms or corrects" .-> WRITE["Write-back with audit trail"]
    WRITE -. "new part and last_verified date" .-> XREF[("cross_reference.csv")]
    XREF --> MATCH

    UI -. "advisor asks for a missing detail" .-> ASK["Drafted follow-up question"]
    ASK -. "advisor edits and sends" .-> CUSTOMER(["Customer"])
    CUSTOMER -. "reply re-enters as a new message" .-> IN

    UI -. "corrections" .-> LABELS[("Labeled evaluation set")]
    LABELS -. "tune prompt, synonyms, threshold" .-> MATCH

    classDef planned stroke-dasharray: 5 5
    class WRITE,ASK,LABELS planned
```

Nothing is sent to a customer automatically, and the model never produces a price.

### Persistence, reuse and token efficiency
- The normalized text and extracted lines are saved (`normalized/`, `extracted/`, `app_data/cache/`).
- The cache key is the file's bytes plus prompt, schema and model, so only real changes cost tokens.
- A change to matching, pricing, discounts or the threshold rebuilds drafts with no model calls.
- Saved views give reviewers an audit trail of what the model read and returned.

### Extraction failures and new formats
- Unreadable or failed messages go to the dead letter queue with a reason and attempt count. One bad file does not stop the batch.
- Unsupported file types and empty parses are not guessed at. A new layout inside a supported type still reaches the model as text, and lines not found in the source are flagged.
- A new format gets a parser in `pipeline/parsers.py`; the file is picked up again on the next run.

### Monitoring and alerts
- Built: alert when more than 10 messages are in the dead letter queue (`config.json`).
- Planned: age of the oldest unprocessed message, share of lines sent to review, "no match" rate by customer and format, advisor override rate, model errors and rate limits, latency, daily token spend.
- Planned alerts: a sharp rise in review or no-match rate (usually a new format), or any override of an auto-cleared line.

### Cost and latency per RFQ
- Measured on the six samples: 1.1 to 3.9 seconds, about 1,200 to 1,400 input and 750 to 1,850 output tokens per message. The photo adds one vision call.
- Estimated model cost: about $0.001 to $0.003 per message, so a few dollars a month at 400 RFQs a week. Based on third-party price listings that disagree; confirm on Groq's pricing page.
- Excludes hosting, and waits caused by rate limits.

### How corrections improve the system
- Each correction is stored with the original line, so it becomes a labelled example.
- Confirmed competitor parts update the cross-reference sheet and its `last_verified` date.
- Repeated wording misses become synonyms or prompt rules, checked against the evaluation set before release.
- The review threshold moves based on how often auto-cleared lines get overridden.

### With two more weeks
- Real customer, order-history and pricing queries in place of the stubs.
- Advisor edit and approve screen, with the two write-back loops above.
- A held-out evaluation set from past RFQs and quotes.
- Confirm US-only processing with the model provider, or move to one that guarantees it.
- Login, a database instead of JSON files, and ingestion from the mailbox.
