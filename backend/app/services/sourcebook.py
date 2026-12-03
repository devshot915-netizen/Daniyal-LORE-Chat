from __future__ import annotations

import json
import re


def _normalize(value: str, case_sensitive: bool) -> str:
    normalized = " ".join((value or "").split())
    return normalized if case_sensitive else normalized.casefold()


def keyword_matches(text: str, keyword: str, case_sensitive: bool = False, whole_word: bool = False) -> bool:
    needle = _normalize(keyword, case_sensitive)
    haystack = _normalize(text, case_sensitive)
    if not needle:
        return False
    if whole_word:
        return re.search(r"(?<!\w)" + re.escape(needle) + r"(?!\w)", haystack, flags=re.UNICODE) is not None
    return needle in haystack


def retrieve_entries(entries: list[dict], text: str, limit: int = 8) -> list[dict]:
    ranked = []
    for entry in entries:
        if not entry.get("enabled", True):
            continue
        try:
            keywords = json.loads(entry.get("keywords", "[]"))
        except (TypeError, json.JSONDecodeError):
            keywords = []
        if entry.get("always_active"):
            ranked.append((int(entry.get("priority", 50)) + 100, entry))
            continue
        matched = [word for word in keywords if keyword_matches(
            text, word, bool(entry.get("case_sensitive")), bool(entry.get("whole_word"))
        )]
        if matched:
            bonus = max((len(word) for word in matched), default=0)
            ranked.append((int(entry.get("priority", 50)) + min(bonus, 40), entry))
    ranked.sort(key=lambda item: item[0], reverse=True)
    return [entry for _, entry in ranked[:limit]]
