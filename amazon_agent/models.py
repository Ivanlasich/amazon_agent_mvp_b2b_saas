from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass(frozen=True)
class Review:
    id: str
    asin: str
    rating: float
    body: str
    title: str = ""
    date: Optional[str] = None
    variant: Optional[str] = None
    verified: Optional[bool] = None
    helpful_votes: int = 0


@dataclass(frozen=True)
class RawAspectSignal:
    review_id: str
    asin: str
    sentence: str
    aspect_term: str
    sentiment: str
    confidence: float = 1.0
    evidence: str = ""


@dataclass(frozen=True)
class NormalizedSignal:
    review_id: str
    asin: str
    rating: float
    sentence: str
    raw_aspect_term: str
    normalized_aspect: str
    topic: str
    sentiment: str
    confidence: float
    evidence: str


@dataclass(frozen=True)
class TopicCluster:
    asin: str
    normalized_aspect: str
    topic: str
    mention_count: int
    representative_evidence: List[str] = field(default_factory=list)


@dataclass(frozen=True)
class AspectStats:
    asin: str
    normalized_aspect: str
    mentions: int
    positive_count: int
    negative_count: int
    neutral_count: int
    positive_share: float
    negative_share: float
    avg_rating_when_positive: Optional[float]
    avg_rating_when_negative: Optional[float]
    avg_rating_when_mentioned: Optional[float]
    performance_score: float


@dataclass(frozen=True)
class KanoResult:
    normalized_aspect: str
    positive_impact: float
    negative_impact: float
    importance_score: float
    importance_level: str
    kano_type: str


@dataclass(frozen=True)
class CompetitorComparison:
    normalized_aspect: str
    own_performance: Optional[float]
    competitor_performance: Optional[float]
    competitor_delta: Optional[float]


@dataclass(frozen=True)
class KWIPCAResult:
    normalized_aspect: str
    importance_score: float
    importance_level: str
    kano_type: str
    own_performance: Optional[float]
    competitor_performance: Optional[float]
    competitor_delta: Optional[float]
    decision: str
    topics: List[TopicCluster] = field(default_factory=list)
    evidence: List[str] = field(default_factory=list)


@dataclass(frozen=True)
class ProductComparisonReport:
    own_asin: str
    competitor_asin: str
    overall_avg_rating: float
    raw_signals: List[RawAspectSignal]
    normalized_signals: List[NormalizedSignal]
    topic_clusters: List[TopicCluster]
    aspect_stats: Dict[str, Dict[str, AspectStats]]
    kano_results: Dict[str, KanoResult]
    competitor_comparison: Dict[str, CompetitorComparison]
    kwipca_results: List[KWIPCAResult]
    markdown_report: str
    aspect_schema: Optional[Dict] = None


@dataclass(frozen=True)
class ProductSearchResult:
    asin: str
    title: str
    url: str = ""
    price: Optional[float] = None
    price_text: str = ""
    rating: Optional[float] = None
    reviews_count: int = 0
    brand: str = ""
    image_url: str = ""
    query: str = ""
    raw: Dict = field(default_factory=dict)


@dataclass(frozen=True)
class ProductProfile:
    asin: str
    title: str
    primary_form: str
    forms: List[str]
    jobs: List[str]
    claims: List[str]
    price: Optional[float]
    rating: Optional[float]
    reviews_count: int


@dataclass(frozen=True)
class CompetitorCandidate:
    product: ProductSearchResult
    relation: str
    score: float
    score_breakdown: Dict[str, float]
    match_reasons: List[str] = field(default_factory=list)
    risk_flags: List[str] = field(default_factory=list)
    semantic_judgment: Optional["CompetitorJudgment"] = None


@dataclass(frozen=True)
class CompetitorJudgment:
    asin: str
    relation: str
    buyer_substitution_likelihood: float
    confidence: float
    reason: str = ""
    shared_purchase_intent: str = ""
    key_differences: List[str] = field(default_factory=list)
    model: str = ""


@dataclass(frozen=True)
class CompetitorSearchReport:
    seed_product: ProductSearchResult
    seed_profile: ProductProfile
    queries: List[str]
    candidates: List[CompetitorCandidate]
    direct_competitors: List[CompetitorCandidate]
    adjacent_benchmarks: List[CompetitorCandidate]
    rejected_count: int
    markdown_report: str
    query_generation_method: str = "rules"
    llm_model: str = ""
    judging_method: str = "heuristic"
    judge_model: str = ""
