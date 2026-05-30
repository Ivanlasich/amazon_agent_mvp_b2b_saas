from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from .analytics import compare_products_from_asins
from .apify_client import DEFAULT_REVIEW_ACTOR_ID
from .extractors import FakeExtractor, PyABSAExtractor
from .progress import ProgressLogger


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run a real Amazon product review comparison through a review provider and the KWIPCA pipeline.",
    )
    parser.add_argument("own_asin", help="ASIN of the product being analyzed.")
    parser.add_argument("competitor_asin", help="ASIN of the competitor product.")
    parser.add_argument("--marketplace", default="US", help="Amazon marketplace code. Default: US.")
    parser.add_argument(
        "--max-reviews",
        type=int,
        default=20,
        help="Maximum reviews per product to fetch. Use 0 for all available reviews. Default: 20.",
    )
    parser.add_argument(
        "--extractor",
        choices=["fake", "pyabsa"],
        default="fake",
        help="Extraction backend. Use 'pyabsa' after installing PyABSA. Default: fake.",
    )
    parser.add_argument(
        "--normalization",
        choices=["static", "llm"],
        default="static",
        help="Aspect normalization backend. Use 'llm' to generate a category-specific schema. Default: static.",
    )
    parser.add_argument(
        "--llm-model",
        default="",
        help="Optional VK LLM model for --normalization llm. Defaults to LLM_PROXY_MODEL or deepseek-chat.",
    )
    parser.add_argument(
        "--product-context",
        default="",
        help="Optional product/category context to guide LLM aspect schema generation.",
    )
    parser.add_argument(
        "--review-actor-id",
        default=DEFAULT_REVIEW_ACTOR_ID,
        help=f"Apify actor for review ingestion. Default: {DEFAULT_REVIEW_ACTOR_ID}.",
    )
    parser.add_argument(
        "--review-source",
        choices=["apify", "woot", "unwrangle"],
        default="apify",
        help="Review ingestion backend. Use 'woot' to fetch Woot's Amazon review JSON endpoint. Default: apify.",
    )
    parser.add_argument(
        "--amazon-cookies-file",
        default="",
        help="Optional JSON cookie export from a logged-in Amazon session for actors that support authenticated reviews.",
    )
    parser.add_argument(
        "--output-json",
        default="",
        help="Optional path to save the full structured report as JSON.",
    )
    parser.add_argument(
        "--cache-reviews",
        action="store_true",
        help="Cache fetched reviews locally and reuse them on later runs with the same ASIN/marketplace/sort/star filter.",
    )
    parser.add_argument(
        "--review-cache-dir",
        default=".cache/amazon_agent/reviews",
        help="Directory for cached review JSONL files. Default: .cache/amazon_agent/reviews.",
    )
    parser.add_argument(
        "--refresh-review-cache",
        action="store_true",
        help="Fetch reviews from the selected source and overwrite the local review cache.",
    )
    parser.add_argument(
        "--unwrangle-max-pages",
        type=int,
        default=10,
        help="Maximum pages per Unwrangle filter/sort combo. Amazon caps review pages at 10. Default: 10.",
    )
    parser.add_argument(
        "--quiet-progress",
        action="store_true",
        help="Disable stage progress logging.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    progress = ProgressLogger(total_stages=12 if args.normalization == "llm" else 11, enabled=not args.quiet_progress)
    progress.stage(
        "Run setup",
        f"extractor={args.extractor}, marketplace={args.marketplace}, source={args.review_source}, "
        f"normalization={args.normalization}, {_review_source_label(args)}",
    )
    extractor = _build_extractor(args.extractor)
    aspect_schema_generator = _build_aspect_schema_generator(args)
    review_provider = _build_review_provider(args, progress)

    print(
        f"Fetching real Amazon reviews: "
        f"{args.own_asin} vs {args.competitor_asin}, marketplace={args.marketplace}, "
        f"source={args.review_source}, "
        f"{_review_source_label(args)}, "
        f"max_reviews={args.max_reviews if args.max_reviews > 0 else 'all available'}",
        file=sys.stderr,
    )
    report = compare_products_from_asins(
        own_asin=args.own_asin,
        competitor_asin=args.competitor_asin,
        marketplace=args.marketplace,
        max_reviews_per_product=args.max_reviews,
        extractor=extractor,
        aspect_schema_generator=aspect_schema_generator,
        product_context=args.product_context,
        review_provider=review_provider,
        use_pyabsa=args.extractor == "pyabsa",
        progress=progress,
    )

    if review_provider is not None and hasattr(review_provider, "last_cache_stats"):
        stats = review_provider.last_cache_stats
        print(
            f"Review cache: hits={stats.hits}, misses={stats.misses}, writes={stats.writes}, dir={stats.cache_dir}",
            file=sys.stderr,
        )

    if args.output_json:
        progress.stage("Output persistence", args.output_json)
        output_path = Path(args.output_json)
        output_path.write_text(json.dumps(asdict(report), indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"Saved structured report to {output_path}", file=sys.stderr)
    else:
        progress.stage("Output persistence", "no JSON output requested")
        progress.info("Structured report was not written to disk.")

    progress.done("Pipeline completed")
    print(report.markdown_report)
    return 0


def _build_extractor(name: str):
    if name == "fake":
        print(
            "Using FakeExtractor. This runs the full pipeline on real reviews, "
            "but extraction is rule-based. Use --extractor pyabsa for real PyABSA ATEPC.",
            file=sys.stderr,
        )
        return FakeExtractor()
    return PyABSAExtractor()


def _build_aspect_schema_generator(args):
    if args.normalization != "llm":
        return None
    from .aspect_schema import LLMAspectSchemaGenerator
    from .llm_client import VKLLMClient

    client = VKLLMClient(model=args.llm_model or None, timeout_seconds=60)
    return LLMAspectSchemaGenerator(client)


def _build_review_provider(args, progress):
    if args.review_source == "woot":
        from .woot_client import WootReviewProvider

        woot_provider = WootReviewProvider(progress=progress)
        if not args.cache_reviews and not args.refresh_review_cache:
            return woot_provider
        from .review_cache import CachedReviewProvider

        actor_cache_dir = Path(args.review_cache_dir) / "woot"
        return CachedReviewProvider(
            woot_provider,
            cache_dir=str(actor_cache_dir),
            refresh=args.refresh_review_cache,
            progress=progress,
        )

    if args.review_source == "unwrangle":
        from .unwrangle_client import UnwrangleReviewProvider

        unwrangle_provider = UnwrangleReviewProvider(
            amazon_cookies_file=args.amazon_cookies_file or None,
            max_pages=args.unwrangle_max_pages,
            progress=progress,
        )
        if not args.cache_reviews and not args.refresh_review_cache:
            return unwrangle_provider
        from .review_cache import CachedReviewProvider

        actor_cache_dir = Path(args.review_cache_dir) / "unwrangle"
        return CachedReviewProvider(
            unwrangle_provider,
            cache_dir=str(actor_cache_dir),
            refresh=args.refresh_review_cache,
            progress=progress,
        )

    from .apify_client import ApifyReviewProvider

    apify_provider = ApifyReviewProvider(
        actor_id=args.review_actor_id,
        amazon_cookies_file=args.amazon_cookies_file or None,
        progress=progress,
    )
    if not args.cache_reviews and not args.refresh_review_cache:
        return apify_provider
    from .review_cache import CachedReviewProvider

    actor_cache_dir = Path(args.review_cache_dir) / _safe_actor_cache_name(args.review_actor_id)
    return CachedReviewProvider(
        apify_provider,
        cache_dir=str(actor_cache_dir),
        refresh=args.refresh_review_cache,
        progress=progress,
    )


def _safe_actor_cache_name(actor_id: str) -> str:
    return actor_id.replace("/", "__").replace("~", "__")


def _review_source_label(args) -> str:
    if args.review_source == "woot":
        return "woot_filters=0..5, woot_sorts=0..3"
    if args.review_source == "unwrangle":
        cookie_label = "with_cookie" if args.amazon_cookies_file else "without_cookie"
        return f"unwrangle_filters=all+stars, sorts=recent+helpful, max_pages={args.unwrangle_max_pages}, {cookie_label}"
    return f"actor={args.review_actor_id}"


if __name__ == "__main__":
    raise SystemExit(main())
