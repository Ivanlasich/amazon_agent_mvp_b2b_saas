from __future__ import annotations

from collections import defaultdict
from statistics import mean
from typing import Dict, Iterable, List, Optional, Protocol, Tuple

from .extractors import AspectExtractor, FakeExtractor
from .models import (
    AspectStats,
    CompetitorComparison,
    KanoResult,
    KWIPCAResult,
    NormalizedSignal,
    ProductComparisonReport,
    Review,
    TopicCluster,
)
from .normalization import normalize_signals


SENTIMENT_PRIORITY = {"negative": 3, "positive": 2, "mixed": 1, "neutral": 0}


class AspectSchemaGenerator(Protocol):
    model_name: str

    def generate(
        self,
        raw_signals,
        reviews,
        own_asin: str,
        competitor_asin: str,
        product_context: str = "",
    ) -> Dict:
        ...


def compare_products_from_reviews(
    own_reviews: Iterable[Review],
    competitor_reviews: Iterable[Review],
    extractor: Optional[AspectExtractor] = None,
    aspect_schema_generator: Optional[AspectSchemaGenerator] = None,
    product_context: str = "",
    own_asin: Optional[str] = None,
    competitor_asin: Optional[str] = None,
    progress=None,
) -> ProductComparisonReport:
    own_reviews = list(own_reviews)
    competitor_reviews = list(competitor_reviews)
    reviews = own_reviews + competitor_reviews
    if not reviews:
        raise ValueError("At least one review is required.")
    own_asin = own_asin or own_reviews[0].asin
    competitor_asin = competitor_asin or competitor_reviews[0].asin

    extractor = extractor or FakeExtractor()
    if progress:
        progress.stage("Aspect extraction", f"{len(reviews)} reviews")
    raw_signals = extractor.extract(reviews)
    if progress:
        progress.info(f"Extracted {len(raw_signals)} raw aspect-sentiment signals.")

    aspect_schema = None
    if aspect_schema_generator is not None:
        if progress:
            progress.stage("LLM aspect schema generation", "taxonomy from aggregated raw aspects")
        aspect_schema = aspect_schema_generator.generate(
            raw_signals=raw_signals,
            reviews=reviews,
            own_asin=own_asin,
            competitor_asin=competitor_asin,
            product_context=product_context,
        )
        if progress:
            progress.info(
                f"Generated dynamic aspect schema: category={aspect_schema.get('category')}, "
                f"aspects={len(aspect_schema.get('aspects', []))}, model={aspect_schema.get('model', '')}."
            )

    if progress:
        progress.stage("Aspect normalization", f"{len(raw_signals)} raw signals")
    normalized = normalize_signals(raw_signals, reviews, aspect_schema=aspect_schema)
    if progress:
        progress.info(f"Normalized into {len(normalized)} aspect signals.")

    if progress:
        progress.stage("Topic clustering", "grouping evidence phrases")
    topic_clusters = cluster_topics(normalized)
    if progress:
        progress.info(f"Built {len(topic_clusters)} topic clusters.")

    if progress:
        progress.stage("Aspect aggregation", "dedupe review/aspect pairs")
    deduped = dedupe_review_aspect_signals(normalized)
    aspect_stats = aggregate_aspects(deduped)
    if progress:
        aspect_count = len({signal.normalized_aspect for signal in deduped})
        progress.info(f"Aggregated {len(deduped)} deduped signals across {aspect_count} aspects.")

    if progress:
        progress.stage("Importance and Kano classification", "estimating asymmetric impact")
    overall_avg = mean(review.rating for review in reviews)
    kano_results = classify_kano(deduped, overall_avg)
    if progress:
        progress.info(f"Classified {len(kano_results)} aspects with overall avg rating {overall_avg:.2f}.")

    if progress:
        progress.stage("Competitor performance comparison", f"{own_asin} vs {competitor_asin}")
    competitor_comparison = compare_competitor_performance(own_asin, competitor_asin, aspect_stats)
    if progress:
        progress.info(f"Compared {len(competitor_comparison)} normalized aspects.")

    if progress:
        progress.stage("KWIPCA matrix", "mapping action priorities")
    kwipca_results = build_kwipca_results(
        own_asin=own_asin,
        competitor_asin=competitor_asin,
        kano_results=kano_results,
        competitor_comparison=competitor_comparison,
        topic_clusters=topic_clusters,
        normalized_signals=normalized,
    )
    if progress:
        progress.info(f"Generated {len(kwipca_results)} KWIPCA rows.")

    if progress:
        progress.stage("Agent report rendering", "markdown summary")
    markdown = render_agent_report(own_asin, competitor_asin, kwipca_results)
    if progress:
        progress.info("Markdown report is ready.")

    return ProductComparisonReport(
        own_asin=own_asin,
        competitor_asin=competitor_asin,
        overall_avg_rating=overall_avg,
        raw_signals=raw_signals,
        normalized_signals=normalized,
        topic_clusters=topic_clusters,
        aspect_stats=aspect_stats,
        kano_results=kano_results,
        competitor_comparison=competitor_comparison,
        kwipca_results=kwipca_results,
        markdown_report=markdown,
        aspect_schema=aspect_schema,
    )


def compare_products_from_asins(
    own_asin: str,
    competitor_asin: str,
    marketplace: str = "US",
    max_reviews_per_product: int = 100,
    extractor: Optional[AspectExtractor] = None,
    aspect_schema_generator: Optional[AspectSchemaGenerator] = None,
    product_context: str = "",
    review_provider=None,
    use_pyabsa: bool = True,
    progress=None,
) -> ProductComparisonReport:
    if review_provider is None:
        from .apify_client import ApifyReviewProvider

        review_provider = ApifyReviewProvider()
    if progress:
        max_label = max_reviews_per_product if max_reviews_per_product > 0 else "all available"
        progress.stage("Review ingestion", f"{own_asin} vs {competitor_asin}, max={max_label}/product")
    reviews = review_provider.fetch_reviews(
        [own_asin, competitor_asin],
        marketplace=marketplace,
        max_reviews_per_product=max_reviews_per_product,
    )
    own_reviews = [review for review in reviews if review.asin == own_asin]
    competitor_reviews = [review for review in reviews if review.asin == competitor_asin]
    if not own_reviews:
        raise ValueError(f"No reviews returned for own ASIN {own_asin}.")
    if not competitor_reviews:
        raise ValueError(f"No reviews returned for competitor ASIN {competitor_asin}.")
    if progress:
        progress.info(
            f"Loaded {len(reviews)} reviews: {own_asin}={len(own_reviews)}, "
            f"{competitor_asin}={len(competitor_reviews)}."
        )
    if extractor is None:
        if progress:
            progress.stage("Extractor initialization", "selecting backend")
        if use_pyabsa:
            from .extractors import PyABSAExtractor

            extractor = PyABSAExtractor()
        else:
            extractor = FakeExtractor()
        if progress:
            progress.info(f"Using extractor: {extractor.__class__.__name__}.")
    return compare_products_from_reviews(
        own_reviews=own_reviews,
        competitor_reviews=competitor_reviews,
        extractor=extractor,
        aspect_schema_generator=aspect_schema_generator,
        product_context=product_context,
        own_asin=own_asin,
        competitor_asin=competitor_asin,
        progress=progress,
    )


def dedupe_review_aspect_signals(signals: Iterable[NormalizedSignal]) -> List[NormalizedSignal]:
    selected: Dict[Tuple[str, str, str], NormalizedSignal] = {}
    for signal in signals:
        key = (signal.asin, signal.review_id, signal.normalized_aspect)
        current = selected.get(key)
        if current is None or SENTIMENT_PRIORITY[signal.sentiment] > SENTIMENT_PRIORITY[current.sentiment]:
            selected[key] = signal
    return list(selected.values())


def cluster_topics(signals: Iterable[NormalizedSignal]) -> List[TopicCluster]:
    grouped: Dict[Tuple[str, str, str], List[str]] = defaultdict(list)
    for signal in signals:
        grouped[(signal.asin, signal.normalized_aspect, signal.topic)].append(signal.evidence)

    clusters: List[TopicCluster] = []
    for (asin, aspect, topic), evidence in sorted(grouped.items()):
        clusters.append(
            TopicCluster(
                asin=asin,
                normalized_aspect=aspect,
                topic=topic,
                mention_count=len(evidence),
                representative_evidence=_unique_first(evidence, limit=3),
            )
        )
    return clusters


def aggregate_aspects(signals: Iterable[NormalizedSignal]) -> Dict[str, Dict[str, AspectStats]]:
    grouped: Dict[Tuple[str, str], List[NormalizedSignal]] = defaultdict(list)
    for signal in signals:
        grouped[(signal.asin, signal.normalized_aspect)].append(signal)

    stats_by_asin: Dict[str, Dict[str, AspectStats]] = defaultdict(dict)
    for (asin, aspect), aspect_signals in grouped.items():
        mentions = len(aspect_signals)
        positives = [signal.rating for signal in aspect_signals if signal.sentiment == "positive"]
        negatives = [signal.rating for signal in aspect_signals if signal.sentiment == "negative"]
        neutrals = [signal.rating for signal in aspect_signals if signal.sentiment not in {"positive", "negative"}]
        positive_count = len(positives)
        negative_count = len(negatives)
        neutral_count = len(neutrals)
        positive_share = positive_count / mentions if mentions else 0.0
        negative_share = negative_count / mentions if mentions else 0.0
        stats_by_asin[asin][aspect] = AspectStats(
            asin=asin,
            normalized_aspect=aspect,
            mentions=mentions,
            positive_count=positive_count,
            negative_count=negative_count,
            neutral_count=neutral_count,
            positive_share=positive_share,
            negative_share=negative_share,
            avg_rating_when_positive=_mean_or_none(positives),
            avg_rating_when_negative=_mean_or_none(negatives),
            avg_rating_when_mentioned=_mean_or_none([signal.rating for signal in aspect_signals]),
            performance_score=positive_share - negative_share,
        )
    return dict(stats_by_asin)


def classify_kano(
    signals: Iterable[NormalizedSignal],
    overall_avg_rating: float,
    impact_threshold: float = 0.5,
    high_importance_threshold: float = 0.2,
    medium_importance_threshold: float = 0.08,
) -> Dict[str, KanoResult]:
    grouped: Dict[str, List[NormalizedSignal]] = defaultdict(list)
    signals = list(signals)
    for signal in signals:
        grouped[signal.normalized_aspect].append(signal)
    total_mentions = len(signals) or 1

    results: Dict[str, KanoResult] = {}
    for aspect, aspect_signals in grouped.items():
        positive_ratings = [signal.rating for signal in aspect_signals if signal.sentiment == "positive"]
        negative_ratings = [signal.rating for signal in aspect_signals if signal.sentiment == "negative"]
        avg_positive = _mean_or_none(positive_ratings)
        avg_negative = _mean_or_none(negative_ratings)
        positive_impact = max(0.0, (avg_positive or overall_avg_rating) - overall_avg_rating)
        negative_impact = max(0.0, overall_avg_rating - (avg_negative or overall_avg_rating))
        mention_share = len(aspect_signals) / total_mentions
        importance_score = mention_share * max(positive_impact, negative_impact)

        positive_high = positive_impact >= impact_threshold
        negative_high = negative_impact >= impact_threshold
        if negative_high and not positive_high:
            kano_type = "must_be"
        elif negative_high and positive_high:
            kano_type = "performance"
        elif positive_high and not negative_high:
            kano_type = "attractive"
        else:
            kano_type = "indifferent"

        if importance_score >= high_importance_threshold:
            importance_level = "high"
        elif importance_score >= medium_importance_threshold:
            importance_level = "medium"
        else:
            importance_level = "low"

        results[aspect] = KanoResult(
            normalized_aspect=aspect,
            positive_impact=positive_impact,
            negative_impact=negative_impact,
            importance_score=importance_score,
            importance_level=importance_level,
            kano_type=kano_type,
        )
    return results


def compare_competitor_performance(
    own_asin: str,
    competitor_asin: str,
    aspect_stats: Dict[str, Dict[str, AspectStats]],
) -> Dict[str, CompetitorComparison]:
    aspects = set(aspect_stats.get(own_asin, {})) | set(aspect_stats.get(competitor_asin, {}))
    comparison: Dict[str, CompetitorComparison] = {}
    for aspect in sorted(aspects):
        own_stats = aspect_stats.get(own_asin, {}).get(aspect)
        competitor_stats = aspect_stats.get(competitor_asin, {}).get(aspect)
        own_perf = own_stats.performance_score if own_stats else None
        competitor_perf = competitor_stats.performance_score if competitor_stats else None
        delta = own_perf - competitor_perf if own_perf is not None and competitor_perf is not None else None
        comparison[aspect] = CompetitorComparison(
            normalized_aspect=aspect,
            own_performance=own_perf,
            competitor_performance=competitor_perf,
            competitor_delta=delta,
        )
    return comparison


def build_kwipca_results(
    own_asin: str,
    competitor_asin: str,
    kano_results: Dict[str, KanoResult],
    competitor_comparison: Dict[str, CompetitorComparison],
    topic_clusters: List[TopicCluster],
    normalized_signals: List[NormalizedSignal],
) -> List[KWIPCAResult]:
    clusters_by_aspect: Dict[str, List[TopicCluster]] = defaultdict(list)
    for cluster in topic_clusters:
        if cluster.asin == own_asin:
            clusters_by_aspect[cluster.normalized_aspect].append(cluster)

    evidence_by_aspect: Dict[str, List[str]] = defaultdict(list)
    for signal in normalized_signals:
        if signal.asin == own_asin:
            evidence_by_aspect[signal.normalized_aspect].append(signal.evidence)

    results: List[KWIPCAResult] = []
    for aspect, comparison in competitor_comparison.items():
        if aspect == "other":
            continue
        kano = kano_results.get(aspect)
        importance_level = kano.importance_level if kano else "low"
        kano_type = kano.kano_type if kano else "indifferent"
        importance_score = kano.importance_score if kano else 0.0
        decision = decide_kwipca(
            importance_level=importance_level,
            kano_type=kano_type,
            own_performance=comparison.own_performance,
            competitor_performance=comparison.competitor_performance,
            competitor_delta=comparison.competitor_delta,
        )
        results.append(
            KWIPCAResult(
                normalized_aspect=aspect,
                importance_score=importance_score,
                importance_level=importance_level,
                kano_type=kano_type,
                own_performance=comparison.own_performance,
                competitor_performance=comparison.competitor_performance,
                competitor_delta=comparison.competitor_delta,
                decision=decision,
                topics=sorted(clusters_by_aspect.get(aspect, []), key=lambda item: item.mention_count, reverse=True),
                evidence=_unique_first(evidence_by_aspect.get(aspect, []), limit=3),
            )
        )
    decision_rank = {
        "fix_first": 0,
        "improve_or_investigate": 1,
        "maintain_or_promote": 2,
        "competitor_weakness": 3,
        "low_priority": 4,
        "monitor": 5,
    }
    return sorted(results, key=lambda item: (decision_rank.get(item.decision, 99), -item.importance_score, item.normalized_aspect))


def decide_kwipca(
    importance_level: str,
    kano_type: str,
    own_performance: Optional[float],
    competitor_performance: Optional[float],
    competitor_delta: Optional[float],
) -> str:
    high_or_medium = importance_level in {"high", "medium"}
    if own_performance is None and competitor_performance is not None and competitor_performance < 0:
        return "competitor_weakness"
    if competitor_delta is None:
        if own_performance is not None and own_performance > 0 and kano_type in {"attractive", "performance"}:
            return "maintain_or_promote"
        if own_performance is not None and own_performance < 0 and high_or_medium:
            return "improve_or_investigate"
        return "monitor"
    if kano_type == "must_be" and competitor_delta < 0:
        return "fix_first"
    if importance_level == "high" and competitor_delta < 0:
        return "fix_first"
    if high_or_medium and competitor_delta < 0:
        return "improve_or_investigate"
    if high_or_medium and competitor_delta >= 0:
        return "maintain_or_promote"
    if competitor_delta < 0:
        return "low_priority"
    return "secondary_advantage"


def render_agent_report(own_asin: str, competitor_asin: str, results: List[KWIPCAResult]) -> str:
    lines = [f"# Amazon Review Comparison: {own_asin} vs {competitor_asin}", ""]
    for result in results:
        delta = "n/a" if result.competitor_delta is None else f"{result.competitor_delta:+.2f}"
        lines.append(
            f"- **{result.normalized_aspect}**: `{result.decision}`; "
            f"importance={result.importance_level}, kano={result.kano_type}, delta={delta}."
        )
        if result.topics:
            topic_names = ", ".join(cluster.topic for cluster in result.topics[:3])
            lines.append(f"  Topics: {topic_names}.")
        if result.evidence:
            lines.append(f"  Evidence: {result.evidence[0]}")
    return "\n".join(lines)


def _mean_or_none(values: List[float]) -> Optional[float]:
    return mean(values) if values else None


def _unique_first(values: Iterable[str], limit: int) -> List[str]:
    seen = set()
    output = []
    for value in values:
        normalized = value.strip()
        if normalized and normalized not in seen:
            seen.add(normalized)
            output.append(normalized)
        if len(output) >= limit:
            break
    return output
