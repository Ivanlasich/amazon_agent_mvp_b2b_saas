from __future__ import annotations

import json
from dataclasses import asdict

from .analytics import compare_products_from_reviews
from .extractors import FakeExtractor
from .models import Review


OWN_ASIN = "OUR_CREATINE_GUMMIES"
COMPETITOR_ASIN = "COMP_A_CREATINE_GUMMIES"


def build_demo_reviews():
    own_reviews = [
        Review(
            id="R1",
            asin=OWN_ASIN,
            rating=5,
            body="Great flavor and super convenient before the gym, no mixing powder.",
        ),
        Review(
            id="R2",
            asin=OWN_ASIN,
            rating=2,
            body="Way too sweet, sticks to my teeth, and I didn't notice any strength gains.",
        ),
        Review(
            id="R3",
            asin=OWN_ASIN,
            rating=1,
            body="Bottle arrived melted into one big clump and the safety seal was broken.",
        ),
    ]
    competitor_reviews = [
        Review(
            id="C1",
            asin=COMPETITOR_ASIN,
            rating=5,
            body="Taste is mild and I felt better pumps, but six gummies per serving is annoying.",
        ),
        Review(
            id="C2",
            asin=COMPETITOR_ASIN,
            rating=3,
            body="Good value, but the gummies are huge and hard to chew.",
        ),
        Review(
            id="C3",
            asin=COMPETITOR_ASIN,
            rating=2,
            body="The seal was fine, but the flavor has a chemical aftertaste.",
        ),
    ]
    return own_reviews, competitor_reviews


def main() -> None:
    own_reviews, competitor_reviews = build_demo_reviews()
    report = compare_products_from_reviews(own_reviews, competitor_reviews, extractor=FakeExtractor())

    print("STEP 1: Review Ingestion")
    print(json.dumps([asdict(review) for review in own_reviews + competitor_reviews], indent=2))
    print("\nSTEP 2: PyABSA ATEPC-like extraction")
    print(json.dumps([asdict(signal) for signal in report.raw_signals], indent=2))
    print("\nSTEP 3: Aspect Normalization")
    print(json.dumps([asdict(signal) for signal in report.normalized_signals], indent=2))
    print("\nSTEP 4: Topic Clustering")
    print(json.dumps([asdict(cluster) for cluster in report.topic_clusters], indent=2))
    print("\nSTEP 5: Aspect Aggregation")
    print(json.dumps({asin: {aspect: asdict(stats) for aspect, stats in aspects.items()} for asin, aspects in report.aspect_stats.items()}, indent=2))
    print("\nSTEP 6: Importance + Kano")
    print(json.dumps({aspect: asdict(kano) for aspect, kano in report.kano_results.items()}, indent=2))
    print("\nSTEP 7: Competitor Performance Comparison")
    print(json.dumps({aspect: asdict(comp) for aspect, comp in report.competitor_comparison.items()}, indent=2))
    print("\nSTEP 8: KWIPCA Matrix")
    print(json.dumps([asdict(result) for result in report.kwipca_results], indent=2))
    print("\nSTEP 9: Agent Report")
    print(report.markdown_report)


if __name__ == "__main__":
    main()

