from __future__ import annotations

import re
from typing import Dict, Iterable, List, Optional

from .models import NormalizedSignal, RawAspectSignal, Review
from .aspect_schema import normalize_with_schema


ASPECT_KEYWORDS = {
    "taste": [
        "aftertaste",
        "bitter",
        "candy",
        "citrus",
        "flavor",
        "flavour",
        "mint",
        "skoal",
        "sugar",
        "sweet",
        "taste",
    ],
    "packaging": [
        "bottle",
        "cap",
        "container",
        "disk",
        "jar",
        "leak",
        "lid",
        "package",
        "packaging",
        "seal",
        "spoon",
    ],
    "effectiveness": [
        "effective",
        "gain",
        "gains",
        "performance",
        "pump",
        "pumps",
        "result",
        "results",
        "strength",
        "work",
        "works",
    ],
    "convenience": [
        "convenient",
        "easy",
        "gym",
        "mixing",
        "no mixing",
        "take",
    ],
    "whitening_effectiveness": [
        "bright",
        "coffee",
        "difference",
        "shade",
        "stain",
        "stains",
        "tea",
        "white",
        "whiten",
        "whitener",
        "whitening",
        "whiteness",
        "yellow",
    ],
    "sensitivity_gum_comfort": [
        "burn",
        "enamel",
        "gentle",
        "gum",
        "gums",
        "harsh",
        "irritation",
        "pain",
        "sensitive",
        "sensitivity",
        "sore",
        "tissues",
    ],
    "cleanliness_freshness": [
        "breath",
        "clean",
        "cleaning",
        "dentist",
        "fresh",
        "mouth",
        "plaque",
        "smooth",
        "tartar",
    ],
    "ingredients_safety": [
        "chemical",
        "chemicals",
        "fluoride",
        "formula",
        "hydroxyapatite",
        "ingredient",
        "ingredients",
        "natural",
        "non-gmo",
        "toxic",
        "vegan",
    ],
    "powder_handling": [
        "application",
        "brush",
        "brushing",
        "dip",
        "dipping",
        "mess",
        "messy",
        "paste",
        "powder",
        "scoop",
        "sink",
        "toothbrush",
        "use",
        "using",
    ],
    "dosage": ["dose", "dosage", "gummies per day", "serving", "six gummies"],
    "value": ["amount", "buy", "cost", "expensive", "money", "month", "price", "priced", "purchase", "purchasing", "supply", "value", "worth"],
    "texture": ["chew", "chewy", "clump", "clumped", "melted", "stick", "sticky", "texture"],
    "size_ease_of_use": ["huge", "large", "size", "small", "swallow", "tiny"],
}

TOOTHCARE_CONTEXT_TERMS = {
    "breath",
    "brushing",
    "cavity",
    "dentist",
    "enamel",
    "fluoride",
    "gum",
    "gums",
    "hydroxyapatite",
    "mint",
    "mouth",
    "plaque",
    "sensitivity",
    "stain",
    "teeth",
    "tooth",
    "toothbrush",
    "toothpaste",
    "whiten",
    "whitening",
}


def normalize_sentiment(sentiment: str) -> str:
    value = sentiment.strip().lower()
    if value.startswith("pos") or value in {"1", "positive"}:
        return "positive"
    if value.startswith("neg") or value in {"0", "-1", "negative"}:
        return "negative"
    if value.startswith("neu"):
        return "neutral"
    if value.startswith("mix"):
        return "mixed"
    return "neutral"


def normalize_aspect(aspect_term: str, evidence: str = "", sentence: str = "") -> str:
    raw_text = aspect_term.lower()
    text = " ".join([aspect_term, evidence, sentence]).lower()

    toothcare_aspect = _normalize_toothcare_aspect(raw_text, text)
    if toothcare_aspect:
        return toothcare_aspect

    for aspect, keywords in ASPECT_KEYWORDS.items():
        if _contains_any(raw_text, keywords):
            return aspect

    for aspect, keywords in ASPECT_KEYWORDS.items():
        if _contains_any(text, keywords):
            return aspect
    return "other"


def _normalize_toothcare_aspect(raw_text: str, text: str) -> str:
    if not _contains_any(text, TOOTHCARE_CONTEXT_TERMS):
        return ""

    if _contains_any(raw_text, ASPECT_KEYWORDS["taste"]):
        return "taste"

    if _contains_any(raw_text, ASPECT_KEYWORDS["value"]):
        return "value"

    if _contains_any(raw_text, ASPECT_KEYWORDS["packaging"]):
        return "packaging"

    if _contains_any(raw_text, ASPECT_KEYWORDS["sensitivity_gum_comfort"]) and not (
        _contains_any(raw_text, ["gum"]) and _contains_any(text, ASPECT_KEYWORDS["taste"])
    ):
        return "sensitivity_gum_comfort"

    if _contains_any(text, ["stick to my teeth", "sticks to my teeth", "hard to chew", "sticky", "chewy"]):
        return "texture"

    if _contains_any(text, ASPECT_KEYWORDS["taste"]):
        return "taste"

    if _contains_any(text, ["sensitive", "sensitivity", "gum", "gums", "sore", "burn", "pain", "irritation", "gentle", "harsh"]):
        return "sensitivity_gum_comfort"

    if _contains_any(text, ["cavity", "cavities", "remineral", "enamel", "hydroxyapatite"]):
        return "remineralization_enamel"

    if _contains_any(text, ["whiten", "white", "whitening", "whiteness", "stain", "stains", "coffee", "tea", "yellow", "noticeable difference", "results", "shade"]):
        return "whitening_effectiveness"

    if _contains_any(text, ["clean", "fresh", "breath", "plaque", "tartar", "smooth", "dentist"]):
        return "cleanliness_freshness"

    if _contains_any(text, ["ingredient", "ingredients", "fluoride", "chemical", "chemicals", "natural", "vegan", "non-gmo", "toxic", "formula"]):
        return "ingredients_safety"

    if _contains_any(text, ["taste", "tastes", "flavor", "flavour", "mint", "citrus", "aftertaste", "bitter", "sweet"]):
        return "taste"

    if _contains_any(text, ["jar", "bottle", "lid", "cap", "container", "package", "packaging", "seal", "spoon", "disk"]):
        return "packaging"

    if _contains_any(text, ["mess", "messy", "toothbrush", "brush", "brushing", "dip", "dipping", "scoop", "application", "powder", "paste"]):
        return "powder_handling"

    if _contains_any(text, ["price", "money", "worth", "expensive", "cost", "supply", "amount", "month"]):
        return "value"

    if raw_text in {"teeth", "tooth", "toothpaste", "powder", "tooth powder"}:
        return "powder_handling" if "powder" in raw_text else "whitening_effectiveness"

    return ""


def _contains_any(text: str, terms: Iterable[str]) -> bool:
    for term in terms:
        term = term.lower()
        if not term:
            continue
        if not re.fullmatch(r"[a-z0-9]+", term):
            if term in text:
                return True
            continue
        if re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", text):
            return True
    return False


def topic_for(normalized_aspect: str, evidence: str, sentence: str = "") -> str:
    text = " ".join([evidence, sentence]).lower()

    if normalized_aspect == "taste":
        if any(term in text for term in ["too sweet", "way too sweet", "sugary", "sickly sweet"]):
            return "excessive_sweetness"
        if "aftertaste" in text or "chemical" in text:
            return "chemical_or_bad_aftertaste"
        if "great" in text or "mild" in text or "good flavor" in text:
            return "pleasant_or_mild_flavor"
        return "taste_feedback"

    if normalized_aspect == "packaging":
        if "melt" in text or "clump" in text:
            return "melted_or_clumped"
        if "broken" in text and "seal" in text:
            return "broken_safety_seal"
        if "seal was fine" in text or "seal fine" in text:
            return "intact_seal"
        if "leak" in text:
            return "leaking_packaging"
        if "jar" in text or "lid" in text or "container" in text:
            return "jar_or_container_design"
        return "packaging_feedback"

    if normalized_aspect == "effectiveness":
        if "didn't notice" in text or "no strength" in text or "no gains" in text:
            return "no_noticeable_effect"
        if "pump" in text or "strength" in text or "gains" in text:
            return "workout_performance"
        return "effectiveness_feedback"

    if normalized_aspect == "whitening_effectiveness":
        if any(term in text for term in ["no noticeable", "does not whiten", "didn't", "no difference", "zero difference", "not whiten"]):
            return "no_visible_whitening"
        if "coffee" in text or "tea" in text or "stain" in text:
            return "stain_removal"
        if "first use" in text or "instantly" in text or "immediately" in text:
            return "fast_visible_results"
        return "whitening_results"

    if normalized_aspect == "sensitivity_gum_comfort":
        if "sensitive" in text or "sensitivity" in text:
            return "tooth_sensitivity"
        if "gum" in text or "gums" in text:
            return "gum_comfort"
        if "gentle" in text:
            return "gentle_formula"
        return "comfort_feedback"

    if normalized_aspect == "remineralization_enamel":
        if "cavity" in text or "cavities" in text:
            return "cavity_or_repair_claim"
        if "hydroxyapatite" in text:
            return "hydroxyapatite_claim"
        return "enamel_remineralization"

    if normalized_aspect == "cleanliness_freshness":
        if "breath" in text or "fresh" in text:
            return "fresh_breath"
        if "dentist" in text:
            return "dentist_feedback"
        if "plaque" in text or "tartar" in text:
            return "plaque_or_tartar"
        return "clean_feel"

    if normalized_aspect == "ingredients_safety":
        if "fluoride" in text:
            return "fluoride_free"
        if "chemical" in text or "toxic" in text:
            return "chemical_concerns"
        if "hydroxyapatite" in text:
            return "hydroxyapatite_ingredient"
        return "clean_ingredients"

    if normalized_aspect == "powder_handling":
        if "mess" in text or "messy" in text or "sink" in text:
            return "messy_powder"
        if "dip" in text or "dipping" in text or "toothbrush" in text or "scoop" in text or "spoon" in text:
            return "application_method"
        if "easy" in text or "quick" in text:
            return "easy_to_use"
        return "powder_use_feedback"

    if normalized_aspect == "convenience":
        if "no mixing" in text or "easy" in text or "gym" in text:
            return "easy_to_take_no_mixing"
        return "convenience_feedback"

    if normalized_aspect == "dosage":
        if "six" in text or "serving" in text:
            return "dosage_burden"
        return "dosage_feedback"

    if normalized_aspect == "value":
        if "expensive" in text or "month" in text or "supply" in text:
            return "expensive_supply"
        if "good value" in text or "worth" in text:
            return "good_value"
        return "value_feedback"

    if normalized_aspect == "texture":
        if "teeth" in text or "stick" in text or "chew" in text:
            return "sticky_or_hard_to_chew"
        return "texture_feedback"

    if normalized_aspect == "size_ease_of_use":
        if "huge" in text or "large" in text:
            return "gummies_too_large"
        return "size_feedback"

    return "other_feedback"


def normalize_signals(
    raw_signals: Iterable[RawAspectSignal],
    reviews: Iterable[Review],
    aspect_schema: Optional[Dict] = None,
) -> List[NormalizedSignal]:
    rating_by_key = {(review.asin, review.id): review.rating for review in reviews}
    normalized: List[NormalizedSignal] = []
    for signal in raw_signals:
        evidence = signal.evidence or signal.aspect_term
        if aspect_schema:
            aspect, topic = normalize_with_schema(signal, aspect_schema)
        else:
            aspect = normalize_aspect(signal.aspect_term, evidence, signal.sentence)
            topic = topic_for(aspect, evidence, signal.sentence)
        normalized.append(
            NormalizedSignal(
                review_id=signal.review_id,
                asin=signal.asin,
                rating=rating_by_key[(signal.asin, signal.review_id)],
                sentence=signal.sentence,
                raw_aspect_term=signal.aspect_term,
                normalized_aspect=aspect,
                topic=topic,
                sentiment=normalize_sentiment(signal.sentiment),
                confidence=signal.confidence,
                evidence=evidence,
            )
        )
    return normalized


_PROTECTED_PERIOD = "<prd>"
_ABBREVIATIONS = {
    "adm",
    "ave",
    "capt",
    "co",
    "col",
    "corp",
    "dr",
    "e.g",
    "etc",
    "fig",
    "gen",
    "gov",
    "hon",
    "i.e",
    "inc",
    "jr",
    "ltd",
    "maj",
    "mr",
    "mrs",
    "ms",
    "no",
    "prof",
    "rep",
    "rev",
    "sen",
    "sr",
    "st",
    "u.s",
    "u.k",
    "vs",
}
_ABBREVIATION_RE = re.compile(
    rf"\b({'|'.join(re.escape(item) for item in sorted(_ABBREVIATIONS, key=len, reverse=True))})\.",
    flags=re.IGNORECASE,
)
_ACRONYM_RE = re.compile(r"\b(?:[A-Za-z]\.){2,}")
_CONTRAST_MARKER_RE = re.compile(r"\b(?:but|however|yet|though|whereas)\b", flags=re.IGNORECASE)
_COORDINATING_MARKER_RE = re.compile(r"\band\b", flags=re.IGNORECASE)
_CLAUSE_STARTERS = {
    "a",
    "an",
    "he",
    "i",
    "it",
    "its",
    "my",
    "our",
    "she",
    "that",
    "the",
    "their",
    "there",
    "these",
    "they",
    "this",
    "those",
    "we",
    "you",
}
_FINITE_VERBS = {
    "am",
    "are",
    "arrived",
    "be",
    "been",
    "being",
    "broke",
    "can",
    "caused",
    "could",
    "costs",
    "did",
    "didn't",
    "do",
    "does",
    "doesn't",
    "don't",
    "feel",
    "feels",
    "felt",
    "had",
    "has",
    "have",
    "is",
    "leaked",
    "made",
    "should",
    "taste",
    "tasted",
    "tastes",
    "was",
    "were",
    "will",
    "work",
    "worked",
    "works",
    "would",
}


def split_sentences(text: str) -> List[str]:
    """Split review text into extraction units for aspect/sentiment analysis.

    The splitter keeps normal coordinated phrases intact and only creates
    smaller clauses at strong contrast markers where sentiment often flips.
    """
    normalized = re.sub(r"\s+", " ", text).strip()
    if not normalized:
        return []

    protected = _protect_sentence_periods(normalized)
    parts: List[str] = []
    for sentence in _split_on_sentence_boundaries(protected):
        for contrast_clause in _split_contrast_clauses(sentence):
            parts.extend(_split_independent_coordinate_clauses(contrast_clause))

    cleaned = [_clean_sentence_part(part) for part in parts]
    return [part for part in cleaned if part]


def _protect_sentence_periods(text: str) -> str:
    text = re.sub(r"(?<=\d)\.(?=\d)", _PROTECTED_PERIOD, text)
    text = _ACRONYM_RE.sub(lambda match: match.group(0).replace(".", _PROTECTED_PERIOD), text)
    return _ABBREVIATION_RE.sub(lambda match: match.group(0)[:-1] + _PROTECTED_PERIOD, text)


def _split_on_sentence_boundaries(text: str) -> List[str]:
    parts: List[str] = []
    start = 0
    index = 0

    while index < len(text):
        if text[index] not in ".!?":
            index += 1
            continue

        end = index + 1
        while end < len(text) and text[end] in ".!?":
            end += 1
        while end < len(text) and text[end] in "\"')]}":
            end += 1

        if end == len(text) or text[end].isspace():
            part = text[start:end].strip()
            if part:
                parts.append(part)
            start = end
            while start < len(text) and text[start].isspace():
                start += 1
            index = start
            continue

        index = end

    tail = text[start:].strip()
    if tail:
        parts.append(tail)
    return parts


def _split_contrast_clauses(sentence: str) -> List[str]:
    parts: List[str] = []
    start = 0

    for match in _CONTRAST_MARKER_RE.finditer(sentence):
        left = sentence[start:match.start()].strip(" ,;:")
        right = sentence[match.end():].strip(" ,;:")
        if _word_count(left) < 2 or _word_count(right) < 2:
            continue
        parts.append(left)
        start = match.end()

    tail = sentence[start:].strip(" ,;:")
    if tail:
        parts.append(tail)
    return parts


def _split_independent_coordinate_clauses(sentence: str) -> List[str]:
    parts: List[str] = []
    start = 0

    for match in _COORDINATING_MARKER_RE.finditer(sentence):
        left = sentence[start:match.start()].strip(" ,;:")
        right = sentence[match.end():].strip(" ,;:")
        if _word_count(left) < 2 or not _looks_like_independent_clause(right):
            continue
        parts.append(left)
        start = match.end()

    tail = sentence[start:].strip(" ,;:")
    if tail:
        parts.append(tail)
    return parts


def _looks_like_independent_clause(text: str) -> bool:
    tokens = [token.lower() for token in re.findall(r"[A-Za-z]+(?:'[A-Za-z]+)?|[0-9]+", text)]
    if len(tokens) < 2:
        return False

    if tokens[0] in _CLAUSE_STARTERS and any(token in _FINITE_VERBS for token in tokens[1:6]):
        return True

    if len(tokens) >= 3 and tokens[1] in _FINITE_VERBS and tokens[1] not in {"are", "were"}:
        return True

    return False


def _word_count(text: str) -> int:
    return len(re.findall(r"[A-Za-z0-9]+", text))


def _clean_sentence_part(text: str) -> str:
    return text.replace(_PROTECTED_PERIOD, ".").strip(" \t\r\n.,;:!?\"'()[]{}")
