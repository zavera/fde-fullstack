"""Rebuild the session record at the bottom of ai_logging_prompt.txt from .chat-history/log.md.

    python3 tools/sync_ai_prompt.py

Everything above the marker is the original prompt from the data pack and is never changed.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROMPT = ROOT / "ai_logging_prompt.txt"
MARKER = "===== SESSION RECORD (added later, not part of the original prompt) ====="

original = PROMPT.read_text().split(MARKER)[0].rstrip()
entries = re.findall(r'- timestamp: "(.*?)"\n- user_prompt: "(.*?)"\n- assistant_response_summary:',
                     (ROOT / ".chat-history" / "log.md").read_text(), re.S)
record = [
    MARKER,
    "This prompt was not sent as the first chat message of the session. Its rules were written into",
    "CLAUDE.md during setup, and the log was kept in .chat-history/log.md from the first exchange.",
    "The prompts below are copied from that log (the pasted brief and an email address are omitted).",
    "",
] + [f"{n}. [{when}] {prompt}" for n, (when, prompt) in enumerate(entries, 1)]
PROMPT.write_text(original + "\n\n" + "\n".join(record) + "\n")
print(f"{len(entries)} prompts recorded")
