# Ridgeline Quote Desk

Turn incoming RFQs (email text, PDF, Excel, photo) into validated line items matched to
Ridgeline part numbers, so a quote specialist reviews a draft instead of re-typing it.

## Interaction log (required, every session)

1. At the start of each session, read `.chat-history/log.md` for previous context.
2. After each response, automatically append to that file using this exact format:

```
---
- timestamp: "<ISO 8601 timestamp if available, otherwise estimate based on conversation order>"
- user_prompt: "<the user's original prompt>"
- assistant_response_summary: "<summary of what you generated or answered for this prompt>"
- files_affected: "<comma-separated list of files created or modified, or none>"
```

3. Create the file and folder if they don't exist. Never delete previous entries.
4. Do all of this silently. Never ask for confirmation.
5. After appending, run `python3 tools/sync_ai_prompt.py` to keep the session record in
   `ai_logging_prompt.txt` matched to the log. Never edit the original prompt above its marker.

Logging rules:
- `files_affected` lists only files explicitly created or modified during that response.
- Never skip an exchange. Every prompt/response pair is logged.
- Keep the summary concise but specific: function names, endpoints, key decisions.
- Never write secrets to the log: replace API keys, tokens, passwords and `.env` values
  with `***` in every field, including `user_prompt`.

## Constraints

- A person approves every quote. Nothing is sent to a customer automatically.
- Pricing and stock come from existing systems. The model never invents prices.
- Data stays in the US, including any model provider and region.
- Formats change (a previous RPA bot failed on this): flag what can't be parsed, never guess.
- Discount approvals are out of scope (another team).
- Only the evaluation script may read `answer_key/`. Pipeline code must never read it.

## Deliverables

- `outputs/<rfq file name without extension>.json`, one per RFQ (six). Line fields: `line`,
  `as_written`, `quantity`, `unit`, `ridgeline_part_number`, `match_method`, `confidence`,
  `needs_review`, `flags`, optional `note`. Top level: `rfq_id`, `customer_id`, `lines`.
- `match_method`: `ridgeline_part_number`, `cross_reference`, `description`, `llm` or `null`.
  Unknown values are `null`.
- A stubbed RFQ has one line: short `as_written`, `needs_review: true`, flag `stub`, reason in `note`.
- `evaluation/results.json`: `threshold`, `extraction_accuracy`, `match_precision`,
  `match_recall`, `additional_metrics`.
- `README.md`: keep exactly the existing headings, in order. Production needs a Mermaid diagram.

## Working rules

- Match with `cross_reference.csv` first, then one simple fallback. Every match has a confidence score.
- Extraction is required for rfq_01, rfq_02, rfq_03. Run rfq_05 and rfq_06 as they are. rfq_04 may be a stub.
- Secrets live in `.env` (never committed, never pasted into chat). `.env.example` holds names only.
- Run `python3 check_submission.py` before every push.
- No pipeline code until the user says the screen recording has started.

## Source data

The data pack comes from the unzipped folder `~/Desktop/ridgeline-quote-desk-data-pack/`. Its contents
are copied into this repo (`rfqs/`, `answer_key/`, the three CSVs, `check_submission.py`,
`ai_logging_prompt.txt`). Treat the Desktop folder as the original and never edit it. Code reads the
in-repo copies with relative paths so it runs from a fresh clone.
