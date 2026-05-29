from __future__ import annotations

from typing import Iterable, List, Protocol

from .models import RawAspectSignal, Review
from .normalization import split_sentences


class AspectExtractor(Protocol):
    def extract(self, reviews: Iterable[Review]) -> List[RawAspectSignal]:
        ...


class FakeExtractor:
    """Deterministic extractor for tests and demos.

    It behaves like a tiny PyABSA ATEPC substitute: it returns raw aspect terms
    and sentiment, while the real PyABSA adapter can be swapped in later.
    """

    def extract(self, reviews: Iterable[Review]) -> List[RawAspectSignal]:
        signals: List[RawAspectSignal] = []
        for review in reviews:
            for sentence in split_sentences(review.body):
                signals.extend(self._extract_sentence(review, sentence))
        return signals

    def _signal(self, review: Review, sentence: str, aspect: str, sentiment: str, evidence: str) -> RawAspectSignal:
        return RawAspectSignal(
            review_id=review.id,
            asin=review.asin,
            sentence=sentence,
            aspect_term=aspect,
            sentiment=sentiment,
            confidence=1.0,
            evidence=evidence,
        )

    def _extract_sentence(self, review: Review, sentence: str) -> List[RawAspectSignal]:
        text = sentence.lower()
        out: List[RawAspectSignal] = []

        if "flavor" in text or "taste" in text:
            sentiment = "negative" if any(term in text for term in ["chemical", "aftertaste", "bad"]) else "positive"
            evidence = sentence
            aspect = "flavor" if "flavor" in text else "taste"
            out.append(self._signal(review, sentence, aspect, sentiment, evidence))

        if "sweet" in text or "sugary" in text:
            out.append(self._signal(review, sentence, "sweet", "negative", sentence))

        if "teeth" in text or "chew" in text:
            out.append(self._signal(review, sentence, "teeth" if "teeth" in text else "chew", "negative", sentence))

        if "strength gain" in text or "strength gains" in text or "pump" in text or "pumps" in text:
            sentiment = "negative" if "didn't" in text or "no " in text else "positive"
            aspect = "strength gains" if "gain" in text else "pumps"
            out.append(self._signal(review, sentence, aspect, sentiment, sentence))

        if "bottle" in text:
            out.append(self._signal(review, sentence, "bottle", "negative", sentence))

        if "clump" in text or "melt" in text:
            out.append(self._signal(review, sentence, "clump", "negative", sentence))

        if "seal" in text:
            sentiment = "positive" if "fine" in text or "intact" in text else "negative"
            out.append(self._signal(review, sentence, "safety seal", sentiment, sentence))

        if "mixing powder" in text or "no mixing" in text or "convenient" in text or "easy" in text:
            out.append(self._signal(review, sentence, "mixing powder", "positive", sentence))

        if "serving" in text or "six gummies" in text:
            out.append(self._signal(review, sentence, "serving", "negative", sentence))

        if "value" in text:
            out.append(self._signal(review, sentence, "value", "positive", sentence))

        if "expensive" in text or "month" in text or "supply" in text:
            out.append(self._signal(review, sentence, "supply", "negative", sentence))

        if "huge" in text or "large" in text:
            out.append(self._signal(review, sentence, "gummies", "negative", sentence))

        return out


class PyABSAExtractor:
    def __init__(self, checkpoint: str = "multilingual", auto_device: bool = False) -> None:
        try:
            from pyabsa import AspectTermExtraction as ATEPC
        except ImportError as exc:
            raise RuntimeError("Install PyABSA with `pip install pyabsa` to use PyABSAExtractor.") from exc
        self._extractor = ATEPC.AspectExtractor(checkpoint, auto_device=auto_device)

    def extract(self, reviews: Iterable[Review]) -> List[RawAspectSignal]:
        sentences = []
        owners = []
        for review in reviews:
            for sentence in split_sentences(review.body):
                sentences.append(sentence)
                owners.append(review)
        if not sentences:
            return []

        result = self._extractor.predict(sentences, print_result=False, ignore_error=True)
        if isinstance(result, dict):
            result = [result]

        signals: List[RawAspectSignal] = []
        for item, sentence, review in zip(result, sentences, owners):
            aspects = item.get("aspect", []) or item.get("aspect_terms", [])
            sentiments = item.get("sentiment", []) or item.get("polarity", [])
            confidences = item.get("confidence", []) or []
            if isinstance(aspects, str):
                aspects = [aspects]
            if isinstance(sentiments, str):
                sentiments = [sentiments]
            for index, aspect in enumerate(aspects):
                sentiment = sentiments[index] if index < len(sentiments) else "neutral"
                confidence = float(confidences[index]) if index < len(confidences) else 1.0
                signals.append(
                    RawAspectSignal(
                        review_id=review.id,
                        asin=review.asin,
                        sentence=sentence,
                        aspect_term=str(aspect),
                        sentiment=str(sentiment),
                        confidence=confidence,
                        evidence=sentence,
                    )
                )
        return signals

