"""Priority queue: 1. urgent  2. due date  3. contract customer  4. arrival date."""

import heapq
import re
from datetime import date, timedelta

URGENT = re.compile(r"\b(asap|urgent(ly)?|rush|emergency|immediately|line(?: is)? down)\b", re.I)
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def is_urgent_text(text):
    return bool(URGENT.search(re.sub(r"\bnot (an? )?(urgent|rush)\b", "", text or "", flags=re.I)))


def resolve_due(written, arrival):
    """ISO date from the requester's wording, or None. Never invents one."""
    if not written:
        return None
    text = written.lower()
    numeric = re.search(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", text)
    try:
        if numeric:
            return date(int(numeric[3]), int(numeric[1]), int(numeric[2])).isoformat()
        if not arrival:
            return None
        start = date.fromisoformat(arrival)
    except ValueError:
        return None
    if "today" in text:
        return start.isoformat()
    if "tomorrow" in text:
        return (start + timedelta(1)).isoformat()
    day = re.search(r"\b(mon|tue|wed|thu|fri|sat|sun)[a-z]*", text)
    if day:
        return (start + timedelta((WEEKDAYS.index(day[1]) - start.weekday()) % 7)).isoformat()
    return None


def is_urgent(message):
    flag = message.get("manual_priority")
    return flag == "urgent" if flag else message.get("urgent_detected", False)


def sort_key(message):
    return (not is_urgent(message), message.get("due_date") or "9999",
            message.get("tier") != "contract", message.get("arrival_date") or "9999",
            message["rfq_id"])


def ordered(messages):
    heap = [(sort_key(m), m) for m in messages]
    heapq.heapify(heap)
    return [heapq.heappop(heap)[1] for _ in range(len(heap))]
