from __future__ import annotations

import math
import re
from dataclasses import replace
from typing import Dict, Iterable, List, Optional, Protocol, Sequence, Set

from .models import (
    CompetitorCandidate,
    CompetitorJudgment,
    CompetitorSearchReport,
    ProductProfile,
    ProductSearchResult,
)


class ProductSearchProvider(Protocol):
    def get_product(self, asin: str, marketplace: str = "US") -> Optional[ProductSearchResult]:
        ...

    def search_products(
        self,
        queries: Iterable[str],
        marketplace: str = "US",
        max_results_per_query: int = 50,
    ) -> List[ProductSearchResult]:
        ...


class CompetitorQueryGenerator(Protocol):
    model_name: str

    def generate_queries(
        self,
        profile: ProductProfile,
        rules_queries: Sequence[str],
        max_queries: int,
    ) -> List[str]:
        ...


class CompetitorJudge(Protocol):
    model_name: str

    def judge(
        self,
        seed_profile: ProductProfile,
        candidates: Sequence[CompetitorCandidate],
    ) -> Dict[str, CompetitorJudgment]:
        ...


FORM_KEYWORDS = [
    ("powder", ["tooth powder", "toothpowder", "whitening powder", "powder", "pwdr"]),
    ("toothpaste", ["toothpaste", "paste"]),
    ("strips", ["strips", "strip"]),
    ("kit", ["kit", "system", "set"]),
    ("gel", ["gel"]),
    ("pen", ["pen"]),
    ("mouthwash", ["mouthwash", "rinse"]),
    ("gummies", ["gummies", "gummy"]),
    ("capsules", ["capsules", "capsule", "pills", "pill"]),
]

JOB_KEYWORDS = [
    ("whitening", ["whitening", "whiten", "brighten", "brightening", "stain", "stains", "color correct", "purple"]),
    ("remineralizing", ["remineral", "mineral", "enamel support", "tooth repair", "restoration"]),
    ("sensitivity", ["sensitive", "sensitivity", "no sensitivity", "gentle on teeth"]),
    ("fresh_breath", ["fresh breath", "breath freshener", "freshness", "mint"]),
    ("gum_health", ["gum health", "healthy gums", "gum"]),
    ("cleaning", ["clean", "polish", "deep cleaning"]),
]

CLAIM_KEYWORDS = [
    ("hydroxyapatite", ["hydroxyapatite", "nha", "microcrystalline hydroxyapatite"]),
    ("niacinamide", ["niacinamide"]),
    ("pap", [" pap ", "pap+", "phthalimidoperoxycaproic"]),
    ("charcoal", ["charcoal", "coconut charcoal", "activated charcoal"]),
    ("bentonite", ["bentonite"]),
    ("kaolin", ["kaolin"]),
    ("fluoride_free", ["fluoride-free", "fluoride free", "flouride free", "flouride-free"]),
    ("enamel_safe", ["enamel-safe", "enamel safe", "safe for enamel", "safe for gums or enamel"]),
    ("vegan", ["vegan"]),
    ("natural", ["natural", "all natural"]),
    ("xylitol", ["xylitol"]),
    ("probiotic", ["probiotic", "probiotics"]),
    ("purple_color_correction", ["purple", "color correct", "colour correct"]),
]

QUERY_BY_JOB = {
    "whitening": "teeth whitening",
    "remineralizing": "remineralizing",
    "sensitivity": "sensitive teeth",
    "fresh_breath": "fresh breath",
    "gum_health": "gum health",
    "cleaning": "tooth cleaning",
}


class LLMCompetitorQueryGenerator:
    def __init__(self, client, max_llm_queries: int = 8) -> None:
        self.client = client
        self.max_llm_queries = max_llm_queries
        self.model_name = getattr(client, "model", "")

    def generate_queries(
        self,
        profile: ProductProfile,
        rules_queries: Sequence[str],
        max_queries: int,
    ) -> List[str]:
        messages = _build_llm_query_messages(
            profile=profile,
            rules_queries=rules_queries,
            max_queries=min(self.max_llm_queries, max_queries),
        )
        payload = self.client.complete_json(messages, max_tokens=600, temperature=0.0)
        queries = payload.get("queries", [])
        if not isinstance(queries, list):
            return []
        return _sanitize_llm_queries(queries, profile, max_queries=max_queries)


class LLMCompetitorJudge:
    def __init__(self, client, batch_size: int = 25) -> None:
        self.client = client
        self.batch_size = batch_size
        self.model_name = getattr(client, "model", "")

    def judge(
        self,
        seed_profile: ProductProfile,
        candidates: Sequence[CompetitorCandidate],
    ) -> Dict[str, CompetitorJudgment]:
        judgments: Dict[str, CompetitorJudgment] = {}
        for start in range(0, len(candidates), self.batch_size):
            batch = candidates[start : start + self.batch_size]
            payload = self.client.complete_json(
                _build_llm_judge_messages(seed_profile, batch),
                max_tokens=1200,
                temperature=0.0,
            )
            for judgment in _parse_llm_judgments(payload, model=self.model_name):
                judgments[judgment.asin.upper()] = judgment
        return judgments


def find_competitors(
    seed_asin: str,
    provider: Optional[ProductSearchProvider] = None,
    query_generator: Optional[CompetitorQueryGenerator] = None,
    competitor_judge: Optional[CompetitorJudge] = None,
    marketplace: str = "US",
    top_n: int = 8,
    max_results_per_query: int = 50,
    min_rating: Optional[float] = None,
    min_reviews: int = 100,
    require_higher_rating: bool = True,
    include_adjacent: bool = True,
    progress=None,
) -> CompetitorSearchReport:
    if provider is None:
        from .apify_client import ApifyProductSearchProvider

        provider = ApifyProductSearchProvider(progress=progress)

    if progress:
        progress.stage("Seed product retrieval", seed_asin)
    seed_product = provider.get_product(seed_asin, marketplace=marketplace)
    if seed_product is None:
        raise ValueError(f"Seed product {seed_asin} was not found by product search provider.")
    if progress:
        progress.info(
            f"Seed loaded: rating={seed_product.rating}, reviews={seed_product.reviews_count}, "
            f"title={seed_product.title[:90]}"
        )

    if progress:
        progress.stage("Seed profile extraction", "form, jobs, claims")
    seed_profile = build_product_profile(seed_product)
    if progress:
        progress.info(
            f"Profile: form={seed_profile.primary_form}, jobs={seed_profile.jobs}, claims={seed_profile.claims}."
        )

    if progress:
        progress.stage("Competitor query generation", "rules plus optional LLM expansion")
    queries = generate_competitor_queries(seed_profile, query_generator=query_generator)
    query_generation_method = "rules+llm" if query_generator is not None else "rules"
    llm_model = query_generator.model_name if query_generator is not None else ""
    if progress:
        progress.info(f"Generated {len(queries)} queries via {query_generation_method}: {queries}.")

    if progress:
        progress.stage("Amazon product search", f"{len(queries)} queries")
    products = provider.search_products(
        queries,
        marketplace=marketplace,
        max_results_per_query=max_results_per_query,
    )
    if progress:
        progress.info(f"Retrieved {len(products)} raw product candidates.")

    if progress:
        progress.stage("Candidate filtering", f"min_rating={min_rating or 'auto'}, min_reviews={min_reviews}")
    rating_floor = min_rating if min_rating is not None else _default_min_rating(seed_product.rating)
    deduped = _dedupe_products(products)
    candidates: List[CompetitorCandidate] = []
    rejected_count = 0
    for product in deduped:
        if product.asin.upper() == seed_asin.upper():
            continue
        candidate = evaluate_competitor(
            seed_profile=seed_profile,
            product=product,
            min_rating=rating_floor,
            min_reviews=min_reviews,
            require_higher_rating=require_higher_rating,
            include_adjacent=include_adjacent,
        )
        if candidate is None:
            rejected_count += 1
            continue
        candidates.append(candidate)
    if progress:
        progress.info(
            f"Deduped to {len(deduped)} products; kept {len(candidates)} heuristic candidates; "
            f"rejected {rejected_count}."
        )

    judging_method = "heuristic"
    judge_model = ""
    if progress:
        progress.stage("Semantic competitor judging", "heuristic or LLM judge")
    if competitor_judge is not None and candidates:
        candidates, rejected_by_judge, judging_applied = apply_competitor_judgments(
            seed_profile=seed_profile,
            candidates=candidates,
            competitor_judge=competitor_judge,
            include_adjacent=include_adjacent,
        )
        rejected_count += rejected_by_judge
        judging_method = "heuristic+llm" if judging_applied else "heuristic"
        judge_model = competitor_judge.model_name if judging_applied else ""
        if progress:
            progress.info(
                f"LLM judging applied={judging_applied}; rejected_by_judge={rejected_by_judge}; "
                f"remaining={len(candidates)}."
            )
    elif progress:
        progress.info("Using heuristic relation labels; no LLM judge configured.")

    if progress:
        progress.stage("Competitor ranking", "score, split direct vs adjacent")
    candidates = sorted(candidates, key=lambda candidate: candidate.score, reverse=True)
    direct = [candidate for candidate in candidates if candidate.relation == "direct"][:top_n]
    adjacent = [candidate for candidate in candidates if candidate.relation == "adjacent"][:top_n]
    if progress:
        progress.info(f"Ranked candidates: direct={len(direct)}, adjacent={len(adjacent)}.")

    if progress:
        progress.stage("Competitor report rendering", "markdown summary")
    report = CompetitorSearchReport(
        seed_product=seed_product,
        seed_profile=seed_profile,
        queries=queries,
        candidates=candidates,
        direct_competitors=direct,
        adjacent_benchmarks=adjacent,
        rejected_count=rejected_count,
        markdown_report="",
        query_generation_method=query_generation_method,
        llm_model=llm_model,
        judging_method=judging_method,
        judge_model=judge_model,
    )
    return CompetitorSearchReport(
        seed_product=report.seed_product,
        seed_profile=report.seed_profile,
        queries=report.queries,
        candidates=report.candidates,
        direct_competitors=report.direct_competitors,
        adjacent_benchmarks=report.adjacent_benchmarks,
        rejected_count=report.rejected_count,
        markdown_report=render_competitor_report(report),
        query_generation_method=report.query_generation_method,
        llm_model=report.llm_model,
        judging_method=report.judging_method,
        judge_model=report.judge_model,
    )


def build_product_profile(product: ProductSearchResult) -> ProductProfile:
    text = _normalize_text(product.title)
    forms = _detect_labels(text, FORM_KEYWORDS)
    jobs = _detect_labels(text, JOB_KEYWORDS)
    claims = _detect_labels(f" {text} ", CLAIM_KEYWORDS)
    if not jobs and any(term in text for term in ["teeth", "tooth", "oral", "dental"]):
        jobs = ["oral_care"]

    return ProductProfile(
        asin=product.asin,
        title=product.title,
        primary_form=forms[0] if forms else "unknown",
        forms=forms,
        jobs=jobs,
        claims=claims,
        price=product.price,
        rating=product.rating,
        reviews_count=product.reviews_count,
    )


def generate_competitor_queries(
    profile: ProductProfile,
    max_queries: int = 8,
    query_generator: Optional[CompetitorQueryGenerator] = None,
) -> List[str]:
    rules_queries = generate_rules_competitor_queries(profile, max_queries=max_queries)
    if query_generator is None:
        return rules_queries[:max_queries]

    try:
        llm_queries = query_generator.generate_queries(profile, rules_queries, max_queries=max_queries)
    except Exception:
        return rules_queries[:max_queries]

    core_rules = rules_queries[: min(3, len(rules_queries))]
    remaining_rules = rules_queries[len(core_rules) :]
    return _unique(core_rules + llm_queries + remaining_rules)[:max_queries]


def generate_rules_competitor_queries(profile: ProductProfile, max_queries: int = 8) -> List[str]:
    form = "" if profile.primary_form == "unknown" else profile.primary_form
    queries: List[str] = []

    if form == "powder" and "whitening" in profile.jobs:
        queries.extend(["teeth whitening powder", "tooth whitening powder", "whitening tooth powder"])
    elif form and profile.jobs:
        queries.append(f"{QUERY_BY_JOB.get(profile.jobs[0], profile.jobs[0])} {form}")

    if form == "powder" and "remineralizing" in profile.jobs:
        queries.append("remineralizing tooth powder")
    if "hydroxyapatite" in profile.claims:
        queries.extend(["hydroxyapatite teeth whitening powder", "nano hydroxyapatite tooth powder"])
    if "charcoal" in profile.claims:
        queries.append("charcoal teeth whitening powder")
    if "purple_color_correction" in profile.claims:
        queries.append("purple teeth whitening powder")
    if "sensitivity" in profile.jobs and form:
        queries.append(f"{QUERY_BY_JOB['sensitivity']} {form}")
    if "enamel_safe" in profile.claims and form:
        queries.append(f"enamel safe {form}")

    if not queries:
        fallback_terms = [QUERY_BY_JOB.get(job, job) for job in profile.jobs[:2]]
        if form:
            fallback_terms.append(form)
        queries.append(" ".join(fallback_terms or _important_title_terms(profile.title)))

    return _unique([query.strip() for query in queries if query.strip()])[:max_queries]


def evaluate_competitor(
    seed_profile: ProductProfile,
    product: ProductSearchResult,
    min_rating: float,
    min_reviews: int,
    require_higher_rating: bool = True,
    include_adjacent: bool = True,
) -> Optional[CompetitorCandidate]:
    candidate_profile = build_product_profile(product)
    if product.rating is None or product.rating < min_rating:
        return None
    if seed_profile.rating is not None and require_higher_rating and product.rating <= seed_profile.rating:
        return None
    if product.reviews_count < min_reviews:
        return None

    seed_forms = set(seed_profile.forms)
    candidate_forms = set(candidate_profile.forms)
    seed_jobs = set(seed_profile.jobs)
    candidate_jobs = set(candidate_profile.jobs)
    seed_claims = set(seed_profile.claims)
    candidate_claims = set(candidate_profile.claims)

    form_overlap = seed_forms & candidate_forms
    job_overlap = seed_jobs & candidate_jobs
    claim_overlap = seed_claims & candidate_claims
    if seed_jobs and not job_overlap:
        return None

    same_primary_form = (
        seed_profile.primary_form != "unknown" and candidate_profile.primary_form == seed_profile.primary_form
    )
    relation = "direct" if same_primary_form and job_overlap else "adjacent"
    if relation == "adjacent" and not include_adjacent:
        return None

    form_score = 30.0 if same_primary_form else 14.0 if form_overlap else 4.0
    job_score = 25.0 * _overlap_ratio(job_overlap, seed_jobs)
    claim_score = 15.0 * _overlap_ratio(claim_overlap, seed_claims) if seed_claims else min(5.0, len(candidate_claims) * 1.5)
    rating_score = 15.0 * ((product.rating or 0.0) / 5.0)
    if seed_profile.rating is not None and product.rating is not None:
        rating_score += min(max(product.rating - seed_profile.rating, 0.0), 1.0) * 5.0
    review_score = 10.0 * min(math.log10(product.reviews_count + 1) / math.log10(5000), 1.0)
    price_score = _price_similarity_score(seed_profile.price, product.price)
    score_breakdown = {
        "form": round(form_score, 2),
        "job": round(job_score, 2),
        "claims": round(claim_score, 2),
        "rating": round(rating_score, 2),
        "reviews": round(review_score, 2),
        "price": round(price_score, 2),
    }
    score = round(sum(score_breakdown.values()), 2)

    reasons = _build_match_reasons(
        seed_profile=seed_profile,
        candidate_profile=candidate_profile,
        product=product,
        form_overlap=form_overlap,
        job_overlap=job_overlap,
        claim_overlap=claim_overlap,
    )
    risk_flags = _build_risk_flags(seed_profile, candidate_profile, product, relation)

    return CompetitorCandidate(
        product=product,
        relation=relation,
        score=score,
        score_breakdown=score_breakdown,
        match_reasons=reasons,
        risk_flags=risk_flags,
    )


def apply_competitor_judgments(
    seed_profile: ProductProfile,
    candidates: Sequence[CompetitorCandidate],
    competitor_judge: CompetitorJudge,
    include_adjacent: bool = True,
) -> tuple[List[CompetitorCandidate], int, bool]:
    try:
        judgments = competitor_judge.judge(seed_profile, candidates)
    except Exception:
        return list(candidates), 0, False

    judged_candidates: List[CompetitorCandidate] = []
    rejected = 0
    for candidate in candidates:
        judgment = judgments.get(candidate.product.asin.upper())
        if judgment is None:
            judged_candidates.append(candidate)
            continue
        if judgment.relation == "irrelevant" or judgment.buyer_substitution_likelihood < 0.35:
            rejected += 1
            continue
        if judgment.relation == "adjacent" and not include_adjacent:
            rejected += 1
            continue
        judged_candidates.append(_candidate_with_judgment(candidate, judgment))
    return judged_candidates, rejected, True


def render_competitor_report(report: CompetitorSearchReport) -> str:
    seed = report.seed_product
    rating = "n/a" if seed.rating is None else f"{seed.rating:.1f}"
    lines = [
        f"# Competitor Search: {seed.asin}",
        "",
        f"Seed: {seed.title}",
        f"Seed rating: {rating}; reviews: {seed.reviews_count}",
        f"Query generation: {report.query_generation_method}"
        + (f" ({report.llm_model})" if report.llm_model else ""),
        f"Competitor judging: {report.judging_method}"
        + (f" ({report.judge_model})" if report.judge_model else ""),
        f"Profile: form={report.seed_profile.primary_form}; jobs={', '.join(report.seed_profile.jobs) or 'n/a'}; "
        f"claims={', '.join(report.seed_profile.claims) or 'n/a'}",
        "",
        "Queries:",
    ]
    lines.extend(f"- {query}" for query in report.queries)
    lines.append("")
    lines.append("## Direct Competitors")
    lines.extend(_render_candidate_lines(report.direct_competitors))
    lines.append("")
    lines.append("## Adjacent Benchmarks")
    lines.extend(_render_candidate_lines(report.adjacent_benchmarks))
    lines.append("")
    lines.append(f"Rejected products: {report.rejected_count}")
    return "\n".join(lines)


def _render_candidate_lines(candidates: Sequence[CompetitorCandidate]) -> List[str]:
    if not candidates:
        return ["- none"]
    lines: List[str] = []
    for candidate in candidates:
        product = candidate.product
        rating = "n/a" if product.rating is None else f"{product.rating:.1f}"
        price = product.price_text or ("n/a" if product.price is None else f"${product.price:.2f}")
        lines.append(
            f"- {product.asin}: score={candidate.score:.2f}, rating={rating}, "
            f"reviews={product.reviews_count}, price={price}; {product.title}"
        )
        if product.url:
            lines.append(f"  URL: {product.url}")
        if candidate.match_reasons:
            lines.append(f"  Reasons: {'; '.join(candidate.match_reasons[:4])}")
        if candidate.semantic_judgment:
            judgment = candidate.semantic_judgment
            lines.append(
                f"  LLM judgment: {judgment.relation}, "
                f"substitution={judgment.buyer_substitution_likelihood:.2f}; {judgment.reason}"
            )
        if candidate.risk_flags:
            lines.append(f"  Risks: {'; '.join(candidate.risk_flags[:3])}")
    return lines


def _detect_labels(text: str, keyword_groups: Sequence[tuple[str, Sequence[str]]]) -> List[str]:
    labels = []
    for label, keywords in keyword_groups:
        if any(keyword in text for keyword in keywords):
            labels.append(label)
    return labels


def _dedupe_products(products: Iterable[ProductSearchResult]) -> List[ProductSearchResult]:
    selected: Dict[str, ProductSearchResult] = {}
    for product in products:
        if not product.asin:
            continue
        current = selected.get(product.asin.upper())
        if current is None or _product_quality_tuple(product) > _product_quality_tuple(current):
            selected[product.asin.upper()] = product
    return list(selected.values())


def _product_quality_tuple(product: ProductSearchResult) -> tuple[float, int, int]:
    return (product.rating or 0.0, product.reviews_count, len(product.title))


def _default_min_rating(seed_rating: Optional[float]) -> float:
    if seed_rating is None:
        return 4.2
    return min(4.6, max(4.2, seed_rating + 0.2))


def _overlap_ratio(overlap: Set[str], reference: Set[str]) -> float:
    if not reference:
        return 0.0
    return min(len(overlap) / len(reference), 1.0)


def _price_similarity_score(seed_price: Optional[float], candidate_price: Optional[float]) -> float:
    if not seed_price or not candidate_price:
        return 0.0
    distance = abs(math.log(candidate_price / seed_price))
    return round(5.0 * max(0.0, 1.0 - min(distance, 1.0)), 2)


def _build_match_reasons(
    seed_profile: ProductProfile,
    candidate_profile: ProductProfile,
    product: ProductSearchResult,
    form_overlap: Set[str],
    job_overlap: Set[str],
    claim_overlap: Set[str],
) -> List[str]:
    reasons = []
    if candidate_profile.primary_form == seed_profile.primary_form and candidate_profile.primary_form != "unknown":
        reasons.append(f"same primary form: {candidate_profile.primary_form}")
    elif form_overlap:
        reasons.append(f"form overlap: {', '.join(sorted(form_overlap))}")
    if job_overlap:
        reasons.append(f"use-case overlap: {', '.join(sorted(job_overlap))}")
    if claim_overlap:
        reasons.append(f"claim overlap: {', '.join(sorted(claim_overlap))}")
    if seed_profile.rating is not None and product.rating is not None:
        reasons.append(f"higher rating: {product.rating:.1f} vs {seed_profile.rating:.1f}")
    reasons.append(f"review volume: {product.reviews_count}")
    return reasons


def _build_risk_flags(
    seed_profile: ProductProfile,
    candidate_profile: ProductProfile,
    product: ProductSearchResult,
    relation: str,
) -> List[str]:
    risks = []
    if relation == "adjacent":
        risks.append(f"not the same primary form: {candidate_profile.primary_form}")
    if product.reviews_count < 500:
        risks.append("review volume below 500")
    if product.price is None:
        risks.append("missing price")
    if seed_profile.primary_form == "powder" and candidate_profile.primary_form in {"strips", "kit", "gel"}:
        risks.append("whitening category benchmark, not a powder competitor")
    return risks


def _candidate_with_judgment(candidate: CompetitorCandidate, judgment: CompetitorJudgment) -> CompetitorCandidate:
    score_breakdown = dict(candidate.score_breakdown)
    llm_score = 20.0 * judgment.buyer_substitution_likelihood * judgment.confidence
    if judgment.relation == "direct":
        llm_score += 5.0
    score_breakdown["llm_relevance"] = round(llm_score, 2)

    risk_flags = list(candidate.risk_flags)
    if judgment.relation != candidate.relation:
        risk_flags.append(f"LLM changed relation from {candidate.relation} to {judgment.relation}")
    if judgment.buyer_substitution_likelihood < 0.6:
        risk_flags.append("low LLM substitution likelihood")

    match_reasons = list(candidate.match_reasons)
    if judgment.shared_purchase_intent:
        match_reasons.append(f"shared purchase intent: {judgment.shared_purchase_intent}")
    elif judgment.reason:
        match_reasons.append(f"LLM relevance: {judgment.reason}")

    return replace(
        candidate,
        relation=judgment.relation,
        score=round(sum(score_breakdown.values()), 2),
        score_breakdown=score_breakdown,
        match_reasons=match_reasons,
        risk_flags=risk_flags,
        semantic_judgment=judgment,
    )


def _build_llm_query_messages(
    profile: ProductProfile,
    rules_queries: Sequence[str],
    max_queries: int,
) -> List[Dict[str, str]]:
    return [
        {
            "role": "system",
            "content": (
                "You generate high-precision Amazon search queries for competitor discovery. "
                "Return only valid JSON."
            ),
        },
        {
            "role": "user",
            "content": (
                "Generate Amazon search queries for finding competing products.\n\n"
                "Seed product profile:\n"
                f"- title: {profile.title}\n"
                f"- primary_form: {profile.primary_form}\n"
                f"- forms: {', '.join(profile.forms) or 'n/a'}\n"
                f"- jobs: {', '.join(profile.jobs) or 'n/a'}\n"
                f"- claims: {', '.join(profile.claims) or 'n/a'}\n"
                f"- price: {profile.price if profile.price is not None else 'n/a'}\n"
                f"- rating: {profile.rating if profile.rating is not None else 'n/a'}\n"
                f"- reviews_count: {profile.reviews_count}\n\n"
                f"Existing safe baseline queries: {list(rules_queries)}\n\n"
                f"Return up to {max_queries} additional queries as JSON: "
                '{"queries":["query one","query two"]}.\n'
                "Constraints:\n"
                "- Use buyer-style Amazon search phrases, 2 to 8 words each.\n"
                "- Prefer the same product form and same job-to-be-done.\n"
                "- Include useful ingredient/claim variants only when they are relevant to the profile.\n"
                "- Do not include brand names, ASINs, URLs, or subjective words like best/top.\n"
                "- Do not invent medical, disease, or regulated treatment claims."
            ),
        },
    ]


def _build_llm_judge_messages(
    seed_profile: ProductProfile,
    candidates: Sequence[CompetitorCandidate],
) -> List[Dict[str, str]]:
    candidate_lines = []
    for candidate in candidates:
        product = candidate.product
        profile = build_product_profile(product)
        candidate_lines.append(
            {
                "asin": product.asin,
                "title": product.title,
                "heuristic_relation": candidate.relation,
                "forms": profile.forms,
                "jobs": profile.jobs,
                "claims": profile.claims,
                "price": product.price,
                "rating": product.rating,
                "reviews_count": product.reviews_count,
            }
        )
    return [
        {
            "role": "system",
            "content": (
                "You are judging Amazon product competitive relevance. "
                "Return only valid JSON. Do not browse. Use only the provided product data."
            ),
        },
        {
            "role": "user",
            "content": (
                "Classify whether each candidate is a real competitor for the seed product.\n\n"
                "Definitions:\n"
                "- direct: same product form and same buyer job-to-be-done; a buyer could substitute one for the other.\n"
                "- adjacent: same buyer job-to-be-done but meaningfully different form, positioning, or use occasion.\n"
                "- irrelevant: weak substitution; do not compare as a competitor.\n\n"
                "Seed product:\n"
                f"- title: {seed_profile.title}\n"
                f"- primary_form: {seed_profile.primary_form}\n"
                f"- forms: {seed_profile.forms}\n"
                f"- jobs: {seed_profile.jobs}\n"
                f"- claims: {seed_profile.claims}\n"
                f"- price: {seed_profile.price}\n"
                f"- rating: {seed_profile.rating}\n"
                f"- reviews_count: {seed_profile.reviews_count}\n\n"
                f"Candidates: {candidate_lines}\n\n"
                "Return JSON exactly in this shape:\n"
                "{"
                '"candidates":['
                "{"
                '"asin":"B000000000",'
                '"relation":"direct|adjacent|irrelevant",'
                '"buyer_substitution_likelihood":0.0,'
                '"confidence":0.0,'
                '"shared_purchase_intent":"short phrase",'
                '"key_differences":["short phrase"],'
                '"reason":"one concise sentence"'
                "}"
                "]"
                "}\n\n"
                "Use buyer_substitution_likelihood from 0 to 1. "
                "Be strict: a popular product is not a direct competitor unless a buyer would realistically choose it instead."
            ),
        },
    ]


def _parse_llm_judgments(payload: Dict, model: str) -> List[CompetitorJudgment]:
    raw_items = payload.get("candidates", payload.get("judgments", []))
    if not isinstance(raw_items, list):
        return []
    judgments: List[CompetitorJudgment] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        asin = str(item.get("asin", "")).strip().upper()
        if not asin:
            continue
        relation = _normalize_relation(str(item.get("relation", "")))
        likelihood = _clip01(item.get("buyer_substitution_likelihood", item.get("substitution_likelihood", 0.0)))
        confidence = _clip01(item.get("confidence", 0.7))
        judgments.append(
            CompetitorJudgment(
                asin=asin,
                relation=relation,
                buyer_substitution_likelihood=likelihood,
                confidence=confidence,
                reason=_clean_short_text(item.get("reason", "")),
                shared_purchase_intent=_clean_short_text(item.get("shared_purchase_intent", "")),
                key_differences=_clean_string_list(item.get("key_differences", []), limit=5),
                model=model,
            )
        )
    return judgments


def _sanitize_llm_queries(queries: Iterable, profile: ProductProfile, max_queries: int) -> List[str]:
    output: List[str] = []
    for value in queries:
        if not isinstance(value, str):
            continue
        query = re.sub(r"\s+", " ", value.strip().lower())
        query = re.sub(r"\b(?:best|top|cheap|amazon|asin)\b", "", query)
        query = re.sub(r"\bB0[A-Z0-9]{8}\b", "", query, flags=re.IGNORECASE)
        query = re.sub(r"\s+", " ", query).strip(" -_")
        if not _is_valid_llm_query(query, profile):
            continue
        output.append(query)
        if len(output) >= max_queries:
            break
    return _unique(output)


def _is_valid_llm_query(query: str, profile: ProductProfile) -> bool:
    if not query or len(query) > 80:
        return False
    if "http" in query or ".com" in query:
        return False
    tokens = re.findall(r"[a-z0-9]+", query)
    if not 2 <= len(tokens) <= 8:
        return False
    text = f" {query} "
    form_match = any(any(keyword in text for keyword in keywords) for _, keywords in FORM_KEYWORDS)
    job_match = any(any(keyword in text for keyword in keywords) for _, keywords in JOB_KEYWORDS)
    claim_match = any(any(keyword in text for keyword in keywords) for _, keywords in CLAIM_KEYWORDS)
    if profile.primary_form != "unknown" and profile.primary_form not in {"kit", "strips"}:
        seed_form_keywords = dict(FORM_KEYWORDS).get(profile.primary_form, [])
        if any(keyword in text for keyword in seed_form_keywords):
            return job_match or claim_match
    return form_match and (job_match or claim_match)


def _normalize_relation(value: str) -> str:
    relation = value.strip().lower()
    if relation in {"direct", "direct_competitor", "same"}:
        return "direct"
    if relation in {"adjacent", "benchmark", "indirect"}:
        return "adjacent"
    return "irrelevant"


def _clip01(value) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(number, 1.0))


def _clean_short_text(value) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text[:240]


def _clean_string_list(value, limit: int) -> List[str]:
    if not isinstance(value, list):
        return []
    output = []
    for item in value:
        text = _clean_short_text(item)
        if text:
            output.append(text)
        if len(output) >= limit:
            break
    return output


def _important_title_terms(title: str) -> List[str]:
    text = _normalize_text(title)
    stopwords = {"and", "with", "for", "the", "a", "an", "of", "to", "or", "in"}
    return [token for token in re.findall(r"[a-z0-9]+", text) if token not in stopwords][:6]


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower().replace("-", " ")).strip()


def _unique(values: Iterable[str]) -> List[str]:
    seen = set()
    output = []
    for value in values:
        normalized = re.sub(r"\s+", " ", value.strip().lower())
        if normalized and normalized not in seen:
            seen.add(normalized)
            output.append(normalized)
    return output
