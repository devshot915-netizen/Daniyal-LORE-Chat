from __future__ import annotations

import re
from difflib import SequenceMatcher


def normalize_text(value: str) -> str:
    value = (value or "").casefold()
    value = re.sub(r"[\W_]+", " ", value, flags=re.UNICODE)
    return " ".join(value.split())


def token_set(value: str) -> set[str]:
    return {token for token in normalize_text(value).split() if len(token) > 2}


def similarity_score(left: str, right: str) -> float:
    left_normalized = normalize_text(left)
    right_normalized = normalize_text(right)
    if not left_normalized or not right_normalized:
        return 0.0
    sequence_score = SequenceMatcher(None, left_normalized, right_normalized, autojunk=False).ratio()
    left_tokens = token_set(left_normalized)
    right_tokens = token_set(right_normalized)
    union = left_tokens | right_tokens
    jaccard = len(left_tokens & right_tokens) / len(union) if union else 0.0
    return max(sequence_score, jaccard)


def is_repetitive(candidate: str, recent_assistant_messages: list[str], threshold: float = 0.82) -> bool:
    candidate_tokens = token_set(candidate)
    if len(candidate_tokens) < 24:
        return False
    for previous in recent_assistant_messages[-5:]:
        if len(token_set(previous)) < 24:
            continue
        if similarity_score(candidate, previous) >= threshold:
            return True
    candidate_end = normalize_text(candidate[-220:])
    for previous in recent_assistant_messages[-3:]:
        previous_end = normalize_text(previous[-220:])
        if len(candidate_end) >= 70 and candidate_end == previous_end:
            return True
    return False
