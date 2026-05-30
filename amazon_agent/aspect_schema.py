from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .models import RawAspectSignal, Review


class LLMAspectSchemaGenerator:
    """Generate a category-specific business aspect schema from extracted review signals."""

    def __init__(
        self,
        client,
        max_groups: int = 25,
        max_evidence_per_group: int = 4,
    ) -> None:
        self.client = client
        self.model_name = getattr(client, "model", "")
        self.max_groups = max_groups
        self.max_evidence_per_group = max_evidence_per_group

    def generate(
        self,
        raw_signals: Iterable[RawAspectSignal],
        reviews: Iterable[Review],
        own_asin: str,
        competitor_asin: str,
        product_context: str = "",
    ) -> Dict:
        raw_signals = list(raw_signals)
        reviews = list(reviews)
        groups = build_raw_aspect_groups(
            raw_signals,
            max_groups=self.max_groups,
            max_evidence_per_group=self.max_evidence_per_group,
        )
        messages = _build_schema_messages(
            own_asin=own_asin,
            competitor_asin=competitor_asin,
            product_context=product_context,
            groups=groups,
            reviews=reviews,
        )
        payload = self.client.complete_json(messages, max_tokens=4000, temperature=0.0)
        return sanitize_aspect_schema(payload, raw_signals=raw_signals, model=self.model_name)


def build_raw_aspect_groups(
    raw_signals: Iterable[RawAspectSignal],
    max_groups: int = 50,
    max_evidence_per_group: int = 4,
) -> List[Dict]:
    grouped: Dict[str, Dict] = {}
    for signal in raw_signals:
        key = _clean_text(signal.aspect_term).lower()
        if not key:
            continue
        item = grouped.setdefault(
            key,
            {
                "raw_aspect": key,
                "count": 0,
                "sentiments": Counter(),
                "evidence": [],
            },
        )
        item["count"] += 1
        item["sentiments"][_clean_text(signal.sentiment).lower() or "neutral"] += 1
        evidence = _clean_text(signal.evidence or signal.sentence)
        if evidence and evidence not in item["evidence"] and len(item["evidence"]) < max_evidence_per_group:
            item["evidence"].append(evidence)

    output = []
    for item in grouped.values():
        output.append(
            {
                "raw_aspect": item["raw_aspect"],
                "count": item["count"],
                "sentiment_distribution": dict(item["sentiments"]),
                "sample_evidence": item["evidence"],
            }
        )
    return sorted(output, key=lambda group: (-group["count"], group["raw_aspect"]))[:max_groups]


def sanitize_aspect_schema(payload: Dict, raw_signals: Iterable[RawAspectSignal], model: str = "") -> Dict:
    aspects = []
    seen_aspects = set()
    for item in payload.get("aspects", []):
        if not isinstance(item, dict):
            continue
        aspect_id = _safe_id(item.get("id") or item.get("label") or item.get("name"))
        if not aspect_id or aspect_id in seen_aspects or aspect_id == "other":
            continue
        seen_aspects.add(aspect_id)
        topics = []
        seen_topics = set()
        for topic in item.get("topics", []) or []:
            if not isinstance(topic, dict):
                continue
            topic_id = _safe_id(topic.get("id") or topic.get("label") or topic.get("name"))
            if not topic_id or topic_id in seen_topics:
                continue
            seen_topics.add(topic_id)
            topics.append(
                {
                    "id": topic_id,
                    "label": _clean_text(topic.get("label") or topic_id.replace("_", " ")),
                    "keywords": _clean_list(topic.get("keywords", []), limit=20),
                }
            )
        aspects.append(
            {
                "id": aspect_id,
                "label": _clean_text(item.get("label") or aspect_id.replace("_", " ")),
                "description": _clean_text(item.get("description") or ""),
                "keywords": _clean_list(item.get("keywords", []), limit=40),
                "topics": topics,
            }
        )

    aspect_ids = {aspect["id"] for aspect in aspects}
    mappings = {}
    raw_terms = {_clean_text(signal.aspect_term).lower() for signal in raw_signals if _clean_text(signal.aspect_term)}
    for item in payload.get("raw_aspect_mappings", []) or []:
        if not isinstance(item, dict):
            continue
        raw_aspect = _clean_text(item.get("raw_aspect")).lower()
        if not raw_aspect:
            continue
        default_aspect = _safe_id(item.get("default_aspect"))
        if default_aspect not in aspect_ids:
            default_aspect = ""
        rules = []
        for rule in item.get("context_rules", []) or []:
            if not isinstance(rule, dict):
                continue
            aspect = _safe_id(rule.get("aspect"))
            if aspect not in aspect_ids:
                continue
            keywords = _clean_list(rule.get("when_keywords", []), limit=30)
            if keywords:
                rules.append({"aspect": aspect, "when_keywords": keywords})
        mappings[raw_aspect] = {"default_aspect": default_aspect, "context_rules": rules}

    for raw_term in raw_terms:
        mappings.setdefault(raw_term, {"default_aspect": "", "context_rules": []})

    return {
        "category": _safe_id(payload.get("category") or "marketplace_product"),
        "source": "llm",
        "model": model,
        "aspects": aspects,
        "raw_aspect_mappings": mappings,
    }


def normalize_with_schema(signal: RawAspectSignal, schema: Dict) -> Tuple[str, str]:
    text = " ".join([signal.aspect_term, signal.evidence or "", signal.sentence or ""]).lower()
    raw_text = _clean_text(signal.aspect_term).lower()
    aspect_by_id = {aspect["id"]: aspect for aspect in schema.get("aspects", [])}
    mapping = (schema.get("raw_aspect_mappings") or {}).get(raw_text, {})

    for rule in mapping.get("context_rules", []):
        if _contains_any(text, rule.get("when_keywords", [])):
            aspect = rule["aspect"]
            return aspect, _topic_for_schema(aspect_by_id.get(aspect, {}), text)

    default_aspect = mapping.get("default_aspect")
    if default_aspect in aspect_by_id:
        return default_aspect, _topic_for_schema(aspect_by_id[default_aspect], text)

    scored = []
    for aspect in schema.get("aspects", []):
        score = _score_aspect_match(raw_text, text, aspect)
        if score > 0:
            scored.append((score, aspect["id"], aspect))
    if scored:
        _, aspect_id, aspect = sorted(scored, key=lambda item: (-item[0], item[1]))[0]
        return aspect_id, _topic_for_schema(aspect, text)

    return "other", "other_feedback"


def _build_schema_messages(
    own_asin: str,
    competitor_asin: str,
    product_context: str,
    groups: Sequence[Dict],
    reviews: Sequence[Review],
) -> List[Dict[str, str]]:
    rating_summary = _rating_summary(reviews)
    content = {
        "task": "Generate a dynamic business aspect schema for marketplace product review analytics.",
        "own_asin": own_asin,
        "competitor_asin": competitor_asin,
        "product_context": product_context,
        "rating_summary": rating_summary,
        "raw_aspect_groups": list(groups),
        "requirements": [
            "Return JSON only.",
            "Create 6 to 10 business aspects that are useful for product improvement and competitor comparison.",
            "Use stable snake_case ids.",
            "Do not overfit to one product; create category-level aspects.",
            "For each aspect include keywords and 2 to 5 topic definitions.",
            "Create raw_aspect_mappings for the provided raw_aspect values only.",
            "Keep raw_aspect_mappings compact; prefer default_aspect plus at most 3 context_rules per raw_aspect.",
            "Use context_rules when a raw aspect can mean different things depending on evidence.",
            "Do not include markdown, comments, ellipses, or trailing commas.",
        ],
        "schema": {
            "category": "snake_case_category",
            "aspects": [
                {
                    "id": "business_aspect_id",
                    "label": "Human label",
                    "description": "What this aspect means.",
                    "keywords": ["keyword"],
                    "topics": [
                        {
                            "id": "topic_id",
                            "label": "Human topic label",
                            "keywords": ["keyword"],
                        }
                    ],
                }
            ],
            "raw_aspect_mappings": [
                {
                    "raw_aspect": "raw term from extractor",
                    "default_aspect": "business_aspect_id",
                    "context_rules": [
                        {
                            "when_keywords": ["word or phrase in evidence"],
                            "aspect": "business_aspect_id",
                        }
                    ],
                }
            ],
        },
    }
    return [
        {
            "role": "system",
            "content": (
                "You are a senior product analytics taxonomist. "
                "You design aspect schemas for aspect-based sentiment analysis of e-commerce reviews. "
                "You must return compact valid JSON and no prose."
            ),
        },
        {"role": "user", "content": _json_dumps(content)},
    ]


def _rating_summary(reviews: Sequence[Review]) -> Dict:
    grouped = defaultdict(list)
    for review in reviews:
        grouped[review.asin].append(review.rating)
    return {
        asin: {
            "count": len(values),
            "avg_rating": round(sum(values) / len(values), 3) if values else None,
        }
        for asin, values in grouped.items()
    }


def _topic_for_schema(aspect: Dict, text: str) -> str:
    scored = []
    for topic in aspect.get("topics", []) or []:
        score = _count_keyword_hits(text, topic.get("keywords", []))
        if score:
            scored.append((score, topic["id"]))
    if scored:
        return sorted(scored, key=lambda item: (-item[0], item[1]))[0][1]
    aspect_id = aspect.get("id") or "other"
    return f"{aspect_id}_feedback" if aspect_id != "other" else "other_feedback"


def _score_aspect_match(raw_text: str, text: str, aspect: Dict) -> int:
    keywords = aspect.get("keywords", [])
    score = 0
    if _contains_any(raw_text, keywords):
        score += 5
    score += _count_keyword_hits(text, keywords)
    label_words = [word for word in re.split(r"[^a-z0-9]+", aspect.get("label", "").lower()) if len(word) > 3]
    score += _count_keyword_hits(text, label_words)
    return score


def _count_keyword_hits(text: str, keywords: Iterable[str]) -> int:
    return sum(1 for keyword in keywords if _contains_keyword(text, keyword))


def _contains_any(text: str, keywords: Iterable[str]) -> bool:
    return any(_contains_keyword(text, keyword) for keyword in keywords)


def _contains_keyword(text: str, keyword: str) -> bool:
    keyword = _clean_text(keyword).lower()
    if not keyword:
        return False
    if not re.fullmatch(r"[a-z0-9]+", keyword):
        return keyword in text
    return re.search(rf"(?<![a-z0-9]){re.escape(keyword)}(?![a-z0-9])", text) is not None


def _safe_id(value) -> str:
    text = _clean_text(value).lower()
    text = re.sub(r"[^a-z0-9]+", "_", text).strip("_")
    text = re.sub(r"_+", "_", text)
    return text[:80]


def _clean_list(values, limit: int) -> List[str]:
    if not isinstance(values, list):
        return []
    output = []
    seen = set()
    for value in values:
        text = _clean_text(value).lower()
        if not text or text in seen:
            continue
        seen.add(text)
        output.append(text)
        if len(output) >= limit:
            break
    return output


def _clean_text(value) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _json_dumps(value: Dict) -> str:
    import json

    return json.dumps(value, ensure_ascii=False, indent=2)
