#!/usr/bin/env python3
"""Resume-Matcher-style similarity (stdlib only, display evidence — never a gate).

Computes a deterministic TF-IDF cosine similarity between the candidate
corpus (verified claims + technical stack + target domains) and a job
posting. The result is stored as ``fit.resume_similarity`` (0-100) for the
UI drawer and outreach; it never changes eligibility, gates, or fit.score.
No numpy/pandas/sklearn dependency — plain ``math`` + ``Counter``.
"""

from __future__ import annotations

import math
from collections import Counter
from typing import Any

_STOPWORDS = frozenset(
    "a an the and or of to in for on with as at by from is are was were be been "
    "being it its this that these those we you they he she him her our your their "
    "will shall may can could should would must need needs needed across within "
    "into over under about etc per vs via using use used day days week weeks year "
    "years month months plus minus join help work working team teams role based "
    "candidate ideal looking seeks seeking who what when where why how not no yes "
    "all any some each more most other such only own same so than too very just "
    "also have has had having do does did doing are isn isn aren wasn weren don "
    "doesn didn won wouldn shouldn couldn mustn can will would should could been "
    "being out up down off again once here there their them then than that this "
    "these those you your yours our ours my mine his hers its ours myself yourself".split()
)


def _tokens(text: str) -> list[str]:
    words: list[str] = []
    current: list[str] = []
    for char in (text or "").lower():
        if char.isalnum() or char in ("+", "#", "."):
            current.append(char)
        else:
            if current:
                token = "".join(current).strip("+#.")
                if len(token) >= 2 and token not in _STOPWORDS:
                    words.append(token)
                current = []
    if current:
        token = "".join(current).strip("+#.")
        if len(token) >= 2 and token not in _STOPWORDS:
            words.append(token)
    # Keep informative bigrams for multi-word skills (distributed systems, etc.)
    bigrams = [f"{words[i]} {words[i + 1]}" for i in range(len(words) - 1)]
    return words + bigrams


def candidate_corpus(profile: dict[str, Any]) -> str:
    """Build the candidate document from verified claims + stack + domains."""
    candidate = (profile or {}).get("candidate", {}) if isinstance(profile, dict) else {}
    parts: list[str] = []
    for claim in candidate.get("verified_claims", []) or []:
        if not isinstance(claim, dict):
            continue
        parts.append(str(claim.get("achievement", "") or ""))
        parts.extend(str(metric) for metric in claim.get("metrics", []) or [])
        parts.extend(str(tech) for tech in claim.get("technologies", []) or [])
    stack = candidate.get("technical_stack", {}) if isinstance(candidate, dict) else {}
    if isinstance(stack, dict):
        for value in stack.values():
            if isinstance(value, list):
                parts.extend(str(item) for item in value)
    prefs = candidate.get("search_preferences", {}) if isinstance(candidate, dict) else {}
    if isinstance(prefs, dict):
        for key in ("priority_domains", "priority_languages", "primary_levels"):
            parts.extend(str(item) for item in prefs.get(key, []) or [])
    employment = candidate.get("employment", {}) if isinstance(candidate, dict) else {}
    if isinstance(employment, dict):
        for job in employment.get("career_history", []) or []:
            if isinstance(job, dict):
                parts.extend(str(line) for line in job.get("highlights", []) or [])
    return "\n".join(part for part in parts if part)


def tfidf_cosine(candidate_text: str, posting_text: str) -> float:
    """TF-IDF cosine similarity in 0..1 (two-document corpus, smoothed IDF)."""
    doc_a = Counter(_tokens(candidate_text))
    doc_b = Counter(_tokens(posting_text or ""))
    if not doc_a or not doc_b:
        return 0.0
    vocab = set(doc_a) | set(doc_b)
    if not vocab:
        return 0.0
    # Smoothed IDF over the 2-document corpus: terms appearing in both docs
    # get lower weight; posting-unique terms get higher weight.
    idf = {
        term: 1.0 + math.log(2.0 / (float((term in doc_a) + (term in doc_b)) + 1.0)) + 1.0
        for term in vocab
    }
    dot = sum(doc_a[t] * doc_b[t] * idf[t] * idf[t] for t in vocab if t in doc_a and t in doc_b)
    norm_a = math.sqrt(sum((doc_a[t] * idf[t]) ** 2 for t in vocab if t in doc_a))
    norm_b = math.sqrt(sum((doc_b[t] * idf[t]) ** 2 for t in vocab if t in doc_b))
    if norm_a <= 0.0 or norm_b <= 0.0:
        return 0.0
    return max(0.0, min(1.0, dot / (norm_a * norm_b)))


def resume_similarity(title: str, description: str, profile: dict[str, Any]) -> dict[str, Any]:
    """Score 0-100 + matched-skill overlap evidence for fit.resume_similarity."""
    corpus = candidate_corpus(profile)
    posting = f"{title or ''}\n{description or ''}"
    score01 = tfidf_cosine(corpus, posting)
    posting_tokens = set(_tokens(posting))
    overlap = sorted({term for term in _tokens(corpus) if term in posting_tokens})
    # Prefer informative multi-word / longer terms in the evidence list.
    overlap.sort(key=lambda term: (len(term.split()) < 2, -len(term), term))
    return {
        "score": round(score01 * 100.0, 1),
        "cosine": round(score01, 4),
        "overlap_terms": overlap[:12],
        "method": "tfidf-cosine-2doc (stdlib; display-only, never gates or scores)",
    }
