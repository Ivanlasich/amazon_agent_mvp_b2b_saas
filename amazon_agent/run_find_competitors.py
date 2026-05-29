from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from .competitors import LLMCompetitorJudge, LLMCompetitorQueryGenerator, find_competitors
from .progress import ProgressLogger


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Find stronger Amazon competitors for a seed ASIN using product-profile matching and Apify search.",
    )
    parser.add_argument("seed_asin", help="ASIN of the product being analyzed.")
    parser.add_argument("--marketplace", default="US", help="Amazon marketplace code. Default: US.")
    parser.add_argument("--top-n", type=int, default=8, help="Number of direct and adjacent results to show.")
    parser.add_argument(
        "--max-results-per-query",
        type=int,
        default=50,
        help="Maximum Amazon search results to request per generated query.",
    )
    parser.add_argument("--min-rating", type=float, default=None, help="Optional explicit minimum competitor rating.")
    parser.add_argument("--min-reviews", type=int, default=100, help="Minimum review count. Default: 100.")
    parser.add_argument(
        "--query-generator",
        choices=["rules", "llm"],
        default="rules",
        help="Query generation strategy. 'llm' uses VK ai-proxy plus deterministic rules.",
    )
    parser.add_argument(
        "--competitor-judge",
        choices=["heuristic", "llm"],
        default="heuristic",
        help="Candidate relevance judging strategy. 'llm' classifies direct/adjacent/irrelevant candidates.",
    )
    parser.add_argument("--llm-model", default="", help="Optional VK LLM model override. Default: deepseek-chat.")
    parser.add_argument(
        "--llm-base-url",
        default="",
        help="Optional OpenAI-compatible base URL override. Default: https://ai-proxy.vk.team/v1.",
    )
    parser.add_argument("--llm-timeout", type=int, default=30, help="LLM request timeout in seconds.")
    parser.add_argument("--llm-judge-batch-size", type=int, default=25, help="Maximum candidates per LLM judge call.")
    parser.add_argument("--quiet-progress", action="store_true", help="Disable stage progress logging.")
    parser.add_argument(
        "--allow-not-higher-rating",
        action="store_true",
        help="Allow competitors that do not beat the seed product rating.",
    )
    parser.add_argument(
        "--direct-only",
        action="store_true",
        help="Exclude adjacent category benchmarks and keep only direct competitors.",
    )
    parser.add_argument("--output-json", default="", help="Optional path to save the structured report as JSON.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    progress = ProgressLogger(total_stages=10, enabled=not args.quiet_progress)
    progress.stage(
        "Run setup",
        f"query_generator={args.query_generator}, competitor_judge={args.competitor_judge}, marketplace={args.marketplace}",
    )
    print(f"Finding competitors for {args.seed_asin} via Apify search.", file=sys.stderr)
    query_generator = _build_query_generator(args)
    competitor_judge = _build_competitor_judge(args)
    report = find_competitors(
        seed_asin=args.seed_asin,
        query_generator=query_generator,
        competitor_judge=competitor_judge,
        marketplace=args.marketplace,
        top_n=args.top_n,
        max_results_per_query=args.max_results_per_query,
        min_rating=args.min_rating,
        min_reviews=args.min_reviews,
        require_higher_rating=not args.allow_not_higher_rating,
        include_adjacent=not args.direct_only,
        progress=progress,
    )

    if args.output_json:
        progress.stage("Output persistence", args.output_json)
        output_path = Path(args.output_json)
        output_path.write_text(json.dumps(asdict(report), indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"Saved structured competitor report to {output_path}", file=sys.stderr)
    else:
        progress.stage("Output persistence", "no JSON output requested")
        progress.info("Structured competitor report was not written to disk.")

    progress.done("Competitor search completed")
    print(report.markdown_report)
    return 0


def _build_query_generator(args):
    if args.query_generator == "rules":
        return None
    client = _build_llm_client(args)
    return LLMCompetitorQueryGenerator(client)


def _build_competitor_judge(args):
    if args.competitor_judge == "heuristic":
        return None
    client = _build_llm_client(args)
    return LLMCompetitorJudge(client, batch_size=args.llm_judge_batch_size)


def _build_llm_client(args):
    from .llm_client import VKLLMClient

    return VKLLMClient(
        base_url=args.llm_base_url or None,
        model=args.llm_model or None,
        timeout_seconds=args.llm_timeout,
    )


if __name__ == "__main__":
    raise SystemExit(main())
