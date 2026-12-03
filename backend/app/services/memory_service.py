from __future__ import annotations

import json
import re


def tokenize(value: str) -> set[str]:
    return {token.casefold() for token in re.findall(r"\w{2,}", value or "", flags=re.UNICODE)}


def retrieve_relevant_memories(memories: list[dict], query: str, limit: int = 8) -> list[dict]:
    query_terms = tokenize(query)
    scored = []
    for memory in memories:
        content_terms = tokenize(memory.get("content", ""))
        overlap = len(query_terms & content_terms)
        pinned = bool(memory.get("pinned"))
        verified = bool(memory.get("verified"))
        if not (pinned or overlap):
            continue
        score = overlap * 5 + int(memory.get("priority", 50)) / 20
        score += 12 if pinned else 0
        score += 4 if verified else 0
        score += max(0.0, min(1.0, float(memory.get("confidence", 0.5)))) * 2
        scored.append((score, memory))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [memory for _, memory in scored[:limit]]


def parse_candidate_json(text: str) -> list[dict]:
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
        raw = re.sub(r"\s*```$", "", raw)
    start_positions = [position for position in (raw.find("["), raw.find("{")) if position >= 0]
    if not start_positions:
        raise ValueError("The utility model did not return JSON")
    start = min(start_positions)
    parsed, _ = json.JSONDecoder().raw_decode(raw[start:])
    candidates = parsed if isinstance(parsed, list) else parsed.get("memories", [])
    if not isinstance(candidates, list):
        raise ValueError("The returned memory structure is invalid")
    return [item for item in candidates if isinstance(item, dict)]
