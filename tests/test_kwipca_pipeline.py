import os
import tempfile
import unittest

from amazon_agent.analytics import compare_products_from_asins, compare_products_from_reviews
from amazon_agent.apify_client import (
    AUTOMATION_LAB_MAX_REVIEWS_PER_PRODUCT,
    AXESSO_AMAZON_REVIEWS_SCRAPER_ACTOR_ID,
    MAGICFINGERS_AMAZON_PRODUCT_SCRAPER_ACTOR_ID,
    PRO100CHOK_AMAZON_SCRAPER_ACTOR_ID,
    WEB_WANDERER_AMAZON_REVIEWS_EXTRACTOR_ACTOR_ID,
    WEBDATALABS_AMAZON_REVIEWS_SCRAPER_ACTOR_ID,
    ApifyReviewProvider,
    _load_amazon_cookies,
    _review_from_apify_item,
)
from amazon_agent.aspect_schema import LLMAspectSchemaGenerator, normalize_with_schema
from amazon_agent.demo_kwipca import COMPETITOR_ASIN, OWN_ASIN, build_demo_reviews
from amazon_agent.extractors import FakeExtractor
from amazon_agent.models import RawAspectSignal, Review
from amazon_agent.normalization import split_sentences
from amazon_agent.review_cache import CachedReviewProvider
from amazon_agent.unwrangle_client import (
    UnwrangleReviewProvider,
    _load_unwrangle_cookie_header,
    _load_unwrangle_token,
    _review_from_unwrangle_item,
)
from amazon_agent.woot_client import WootReviewProvider, _review_from_woot_item


class KWIPCAPipelineTest(unittest.TestCase):
    def setUp(self):
        own_reviews, competitor_reviews = build_demo_reviews()
        self.report = compare_products_from_reviews(own_reviews, competitor_reviews, extractor=FakeExtractor())

    def test_raw_extraction_runs_over_demo_reviews(self):
        raw_terms = {(signal.review_id, signal.aspect_term, signal.sentiment) for signal in self.report.raw_signals}
        self.assertIn(("R2", "sweet", "negative"), raw_terms)
        self.assertIn(("R3", "safety seal", "negative"), raw_terms)
        self.assertIn(("C1", "pumps", "positive"), raw_terms)

    def test_aspect_normalization_maps_business_categories(self):
        mapped = {(signal.review_id, signal.raw_aspect_term, signal.normalized_aspect) for signal in self.report.normalized_signals}
        self.assertIn(("R2", "sweet", "taste"), mapped)
        self.assertIn(("R2", "teeth", "texture"), mapped)
        self.assertIn(("R3", "safety seal", "packaging"), mapped)
        self.assertIn(("R2", "strength gains", "effectiveness"), mapped)
        self.assertIn(("C2", "value", "value"), mapped)

    def test_topic_clustering_groups_concrete_issues(self):
        topics = {(cluster.asin, cluster.normalized_aspect, cluster.topic) for cluster in self.report.topic_clusters}
        self.assertIn((OWN_ASIN, "taste", "excessive_sweetness"), topics)
        self.assertIn((OWN_ASIN, "texture", "sticky_or_hard_to_chew"), topics)
        self.assertIn((OWN_ASIN, "packaging", "melted_or_clumped"), topics)
        self.assertIn((OWN_ASIN, "packaging", "broken_safety_seal"), topics)

    def test_aggregation_dedupes_review_aspect(self):
        own_packaging = self.report.aspect_stats[OWN_ASIN]["packaging"]
        self.assertEqual(own_packaging.mentions, 1)
        self.assertEqual(own_packaging.negative_count, 1)
        self.assertEqual(own_packaging.performance_score, -1.0)

    def test_kano_classification(self):
        self.assertEqual(self.report.kano_results["packaging"].kano_type, "must_be")
        self.assertEqual(self.report.kano_results["taste"].kano_type, "performance")
        self.assertEqual(self.report.kano_results["convenience"].kano_type, "attractive")
        self.assertEqual(self.report.kano_results["dosage"].kano_type, "indifferent")

    def test_competitor_comparison(self):
        packaging = self.report.competitor_comparison["packaging"]
        self.assertEqual(packaging.own_performance, -1.0)
        self.assertEqual(packaging.competitor_performance, 1.0)
        self.assertEqual(packaging.competitor_delta, -2.0)

    def test_kwipca_decisions(self):
        decisions = {result.normalized_aspect: result.decision for result in self.report.kwipca_results}
        self.assertEqual(decisions["packaging"], "fix_first")
        self.assertEqual(decisions["convenience"], "maintain_or_promote")
        self.assertEqual(decisions["dosage"], "competitor_weakness")
        self.assertIn("packaging", self.report.markdown_report)


class SentenceSplitTest(unittest.TestCase):
    def test_split_sentences_keeps_coordinated_aspect_phrases(self):
        self.assertEqual(
            split_sentences("The flavor and texture are great. Safe and effective for daily use."),
            ["The flavor and texture are great", "Safe and effective for daily use"],
        )

    def test_split_sentences_splits_contrast_clauses(self):
        self.assertEqual(
            split_sentences("Flavor is great but the jar leaks and the lid is messy."),
            ["Flavor is great", "the jar leaks", "the lid is messy"],
        )

    def test_split_sentences_handles_abbreviations_acronyms_and_decimals(self):
        self.assertEqual(
            split_sentences("Dr. Smith said it works. I gave it 4.5 stars. The U.S. version is stronger."),
            ["Dr. Smith said it works", "I gave it 4.5 stars", "The U.S. version is stronger"],
        )

    def test_split_sentences_splits_however_without_breaking_decimal_rating(self):
        self.assertEqual(
            split_sentences("I gave it 4.5 stars, however the price is high."),
            ["I gave it 4.5 stars", "the price is high"],
        )


class ApifyMappingTest(unittest.TestCase):
    def test_maps_common_apify_review_fields(self):
        review = _review_from_apify_item(
            {
                "asin": "B000TEST",
                "reviewId": "RV1",
                "reviewText": "Great flavor.",
                "reviewTitle": "Good",
                "rating": "5.0 out of 5 stars",
                "isVerifiedPurchase": True,
                "helpfulVotes": "3",
            }
        )
        self.assertEqual(review.asin, "B000TEST")
        self.assertEqual(review.id, "RV1")
        self.assertEqual(review.rating, 5.0)
        self.assertEqual(review.body, "Great flavor.")
        self.assertTrue(review.verified)
        self.assertEqual(review.helpful_votes, 3)

    def test_unlimited_reviews_sends_large_actor_limit(self):
        class FakeActorClient:
            def run_actor(self, actor_id, payload):
                self.actor_id = actor_id
                self.payload = payload
                return []

        provider = ApifyReviewProvider(token="dummy")
        fake_client = FakeActorClient()
        provider.client = fake_client

        provider.fetch_reviews(["B000TEST"], max_reviews_per_product=0)

        self.assertEqual(fake_client.payload["maxReviewsPerProduct"], AUTOMATION_LAB_MAX_REVIEWS_PER_PRODUCT)

    def test_pro100chok_unlimited_reviews_payload_uses_zero_limit(self):
        class FakeActorClient:
            def run_actor(self, actor_id, payload):
                self.actor_id = actor_id
                self.payload = payload
                return []

        provider = ApifyReviewProvider(token="dummy", actor_id=PRO100CHOK_AMAZON_SCRAPER_ACTOR_ID)
        fake_client = FakeActorClient()
        provider.client = fake_client

        provider.fetch_reviews(["B000TEST"], marketplace="US", max_reviews_per_product=0)

        self.assertEqual(fake_client.payload["scrapeType"], "reviews")
        self.assertEqual(fake_client.payload["reviewProductUrls"], ["B000TEST"])
        self.assertEqual(fake_client.payload["marketplace"], "com")
        self.assertEqual(fake_client.payload["maxReviewsPerProduct"], 0)

    def test_magicfingers_unlimited_reviews_payload_uses_zero_limit(self):
        class FakeActorClient:
            def run_actor(self, actor_id, payload):
                self.actor_id = actor_id
                self.payload = payload
                return []

        provider = ApifyReviewProvider(token="dummy", actor_id=MAGICFINGERS_AMAZON_PRODUCT_SCRAPER_ACTOR_ID)
        fake_client = FakeActorClient()
        provider.client = fake_client

        provider.fetch_reviews(["B000TEST"], marketplace="US", max_reviews_per_product=0)

        self.assertEqual(fake_client.payload["mode"], "REVIEWS")
        self.assertEqual(fake_client.payload["asins"], ["B000TEST"])
        self.assertEqual(fake_client.payload["domain"], "amazon.com")
        self.assertEqual(fake_client.payload["maxReviews"], 0)

    def test_webdatalabs_payload_uses_amazon_cookies_for_unlimited_reviews(self):
        class FakeActorClient:
            def run_actor(self, actor_id, payload):
                self.actor_id = actor_id
                self.payload = payload
                return []

        with tempfile.NamedTemporaryFile("w", encoding="utf-8") as cookie_file:
            cookie_file.write(
                '[{"name":"session-id","value":"secret","domain":".amazon.com","path":"/"}]'
            )
            cookie_file.flush()
            provider = ApifyReviewProvider(
                token="dummy",
                actor_id=WEBDATALABS_AMAZON_REVIEWS_SCRAPER_ACTOR_ID,
                amazon_cookies_file=cookie_file.name,
            )
            fake_client = FakeActorClient()
            provider.client = fake_client

            provider.fetch_reviews(["B000TEST"], marketplace="US", max_reviews_per_product=0)

        self.assertEqual(fake_client.payload["productUrls"], [{"url": "https://www.amazon.com/dp/B000TEST"}])
        self.assertEqual(fake_client.payload["maxReviewsPerProduct"], 10000)
        self.assertEqual(fake_client.payload["starRatings"], ["1", "2", "3", "4", "5"])
        self.assertIn("amazonCookies", fake_client.payload)

    def test_axesso_unlimited_reviews_payload_expands_filters_and_sorts(self):
        class FakeActorClient:
            def run_actor(self, actor_id, payload):
                self.actor_id = actor_id
                self.payload = payload
                return []

        provider = ApifyReviewProvider(token="dummy", actor_id=AXESSO_AMAZON_REVIEWS_SCRAPER_ACTOR_ID)
        fake_client = FakeActorClient()
        provider.client = fake_client

        provider.fetch_reviews(["B000TEST"], marketplace="US", max_reviews_per_product=0)

        actor_inputs = fake_client.payload["input"]
        self.assertEqual(len(actor_inputs), 12)
        self.assertEqual(actor_inputs[0]["asin"], "B000TEST")
        self.assertEqual(actor_inputs[0]["domainCode"], "com")
        self.assertEqual(actor_inputs[0]["sortBy"], "recent")
        self.assertEqual(actor_inputs[0]["maxPages"], 10)
        self.assertNotIn("filterByStar", actor_inputs[0])
        self.assertEqual(actor_inputs[2]["filterByStar"], "one_star")
        self.assertEqual(actor_inputs[3]["sortBy"], "helpful")

    def test_axesso_mapping_and_dedupe(self):
        class FakeActorClient:
            def run_actor(self, actor_id, payload):
                return [
                    {
                        "productAsin": "B000TEST",
                        "reviewId": "RV1",
                        "ratingScore": 4,
                        "reviewTitle": "Useful",
                        "reviewDescription": "Works well.",
                        "reviewReaction": "12 people found this helpful",
                    },
                    {
                        "productAsin": "B000TEST",
                        "reviewId": "RV1",
                        "ratingScore": 4,
                        "reviewTitle": "Useful",
                        "reviewDescription": "Works well.",
                    },
                ]

        provider = ApifyReviewProvider(token="dummy", actor_id=AXESSO_AMAZON_REVIEWS_SCRAPER_ACTOR_ID)
        provider.client = FakeActorClient()

        reviews = provider.fetch_reviews(["B000TEST"], marketplace="US", max_reviews_per_product=10)

        self.assertEqual(len(reviews), 1)
        self.assertEqual(reviews[0].body, "Works well.")
        self.assertEqual(reviews[0].title, "Useful")
        self.assertEqual(reviews[0].rating, 4.0)
        self.assertEqual(reviews[0].helpful_votes, 12)

    def test_web_wanderer_payload_uses_all_stars_for_unlimited_reviews(self):
        class FakeActorClient:
            def run_actor(self, actor_id, payload):
                self.actor_id = actor_id
                self.payload = payload
                return []

        provider = ApifyReviewProvider(token="dummy", actor_id=WEB_WANDERER_AMAZON_REVIEWS_EXTRACTOR_ACTOR_ID)
        fake_client = FakeActorClient()
        provider.client = fake_client

        provider.fetch_reviews(["B000TEST"], marketplace="US", max_reviews_per_product=0, sort="recent")

        self.assertEqual(fake_client.payload["products"], ["B000TEST"])
        self.assertEqual(fake_client.payload["limit"], 10)
        self.assertEqual(fake_client.payload["sort"], "recent")
        self.assertEqual(fake_client.payload["rating"], "all")
        self.assertTrue(fake_client.payload["all_stars"])
        self.assertEqual(fake_client.payload["region"], "amazon.com")
        self.assertFalse(fake_client.payload["include_variants"])

    def test_web_wanderer_mapping_and_dedupe(self):
        class FakeActorClient:
            def run_actor(self, actor_id, payload):
                return [
                    {
                        "productAsin": "B000TEST",
                        "reviewId": "RV1",
                        "rating": "2",
                        "reviewTitle": "Not for me",
                        "reviewText": "Messy &amp; weak.",
                        "reviewDate": "2026-05-18",
                        "verifiedPurchase": "False",
                        "helpfulVoteCount": "7",
                    },
                    {
                        "productAsin": "B000TEST",
                        "reviewId": "RV1",
                        "rating": "2",
                        "reviewTitle": "Not for me",
                        "reviewText": "Messy &amp; weak.",
                    },
                ]

        provider = ApifyReviewProvider(token="dummy", actor_id=WEB_WANDERER_AMAZON_REVIEWS_EXTRACTOR_ACTOR_ID)
        provider.client = FakeActorClient()

        reviews = provider.fetch_reviews(["B000TEST"], marketplace="US", max_reviews_per_product=10)

        self.assertEqual(len(reviews), 1)
        self.assertEqual(reviews[0].body, "Messy & weak.")
        self.assertFalse(reviews[0].verified)
        self.assertEqual(reviews[0].helpful_votes, 7)

    def test_cookie_loader_rejects_non_amazon_cookie_exports(self):
        with tempfile.NamedTemporaryFile("w", encoding="utf-8") as cookie_file:
            cookie_file.write(
                '{"cookies":[{"name":"session","value":"secret","domain":"junookyo.gitbook.io"}]}'
            )
            cookie_file.flush()
            with self.assertRaisesRegex(RuntimeError, "No amazon.com cookies"):
                _load_amazon_cookies(cookie_file.name)

    def test_cookie_loader_normalizes_playwright_same_site_values(self):
        with tempfile.NamedTemporaryFile("w", encoding="utf-8") as cookie_file:
            cookie_file.write(
                """
                [
                  {"name":"session-id","value":"secret","domain":".amazon.com","path":"/","sameSite":"unspecified"},
                  {"name":"at-main","value":"secret","domain":".amazon.com","path":"/","sameSite":"no_restriction"},
                  {"name":"x-main","value":"secret","domain":".amazon.com","path":"/","sameSite":"lax"}
                ]
                """
            )
            cookie_file.flush()

            cookies = _load_amazon_cookies(cookie_file.name)

        by_name = {cookie["name"]: cookie for cookie in cookies}
        self.assertNotIn("sameSite", by_name["session-id"])
        self.assertEqual(by_name["at-main"]["sameSite"], "None")
        self.assertEqual(by_name["x-main"]["sameSite"], "Lax")


class CompareFromAsinsTest(unittest.TestCase):
    def test_compares_two_asins_through_review_provider(self):
        own_reviews, competitor_reviews = build_demo_reviews()

        class FakeProvider:
            def fetch_reviews(self, asins, marketplace="US", max_reviews_per_product=100):
                self.asins = list(asins)
                self.marketplace = marketplace
                self.max_reviews_per_product = max_reviews_per_product
                return own_reviews + competitor_reviews

        provider = FakeProvider()
        report = compare_products_from_asins(
            OWN_ASIN,
            COMPETITOR_ASIN,
            marketplace="US",
            max_reviews_per_product=3,
            extractor=FakeExtractor(),
            review_provider=provider,
        )

        self.assertEqual(provider.asins, [OWN_ASIN, COMPETITOR_ASIN])
        self.assertEqual(provider.max_reviews_per_product, 3)
        self.assertEqual(report.own_asin, OWN_ASIN)
        self.assertEqual(report.competitor_asin, COMPETITOR_ASIN)
        decisions = {result.normalized_aspect: result.decision for result in report.kwipca_results}
        self.assertEqual(decisions["packaging"], "fix_first")


class LLMAspectSchemaTest(unittest.TestCase):
    def test_schema_context_rules_disambiguate_same_raw_aspect(self):
        schema = {
            "aspects": [
                {
                    "id": "whitening_effectiveness",
                    "label": "Whitening effectiveness",
                    "keywords": ["whiten", "whitening", "stain"],
                    "topics": [{"id": "no_visible_whitening", "keywords": ["does not whiten", "no difference"]}],
                },
                {
                    "id": "sensitivity_gum_comfort",
                    "label": "Sensitivity and gum comfort",
                    "keywords": ["sensitive", "sensitivity", "gum"],
                    "topics": [{"id": "tooth_sensitivity", "keywords": ["sensitive", "sensitivity"]}],
                },
            ],
            "raw_aspect_mappings": {
                "teeth": {
                    "default_aspect": "whitening_effectiveness",
                    "context_rules": [
                        {
                            "when_keywords": ["sensitive", "sensitivity", "gums"],
                            "aspect": "sensitivity_gum_comfort",
                        }
                    ],
                }
            },
        }

        whitening = normalize_with_schema(
            RawAspectSignal("R1", "A", "It does not whiten teeth", "teeth", "negative"),
            schema,
        )
        sensitivity = normalize_with_schema(
            RawAspectSignal("R2", "A", "Made my teeth very sensitive", "teeth", "negative"),
            schema,
        )

        self.assertEqual(whitening, ("whitening_effectiveness", "no_visible_whitening"))
        self.assertEqual(sensitivity, ("sensitivity_gum_comfort", "tooth_sensitivity"))

    def test_compare_pipeline_can_generate_llm_schema(self):
        own_reviews = [
            Review("R1", "OWN", 1, "It does not whiten teeth."),
            Review("R2", "OWN", 2, "Made my teeth very sensitive."),
        ]
        competitor_reviews = [Review("C1", "COMP", 5, "Leaves teeth clean.")]

        class StaticExtractor:
            def extract(self, reviews):
                return [
                    RawAspectSignal("R1", "OWN", "It does not whiten teeth", "teeth", "negative"),
                    RawAspectSignal("R2", "OWN", "Made my teeth very sensitive", "teeth", "negative"),
                    RawAspectSignal("C1", "COMP", "Leaves teeth clean", "teeth", "positive"),
                ]

        class FakeClient:
            model = "fake-llm"

            def complete_json(self, messages, max_tokens=500, temperature=0.0):
                return {
                    "category": "oral_care",
                    "aspects": [
                        {
                            "id": "whitening_effectiveness",
                            "label": "Whitening effectiveness",
                            "description": "Visible whitening results.",
                            "keywords": ["whiten", "whitening"],
                            "topics": [{"id": "no_visible_whitening", "keywords": ["does not whiten"]}],
                        },
                        {
                            "id": "sensitivity_gum_comfort",
                            "label": "Sensitivity and gum comfort",
                            "description": "Sensitivity and oral comfort.",
                            "keywords": ["sensitive", "sensitivity"],
                            "topics": [{"id": "tooth_sensitivity", "keywords": ["sensitive"]}],
                        },
                        {
                            "id": "cleanliness_freshness",
                            "label": "Cleanliness and freshness",
                            "description": "Clean feel.",
                            "keywords": ["clean"],
                            "topics": [{"id": "clean_feel", "keywords": ["clean"]}],
                        },
                    ],
                    "raw_aspect_mappings": [
                        {
                            "raw_aspect": "teeth",
                            "default_aspect": "whitening_effectiveness",
                            "context_rules": [
                                {"when_keywords": ["sensitive", "sensitivity"], "aspect": "sensitivity_gum_comfort"},
                                {"when_keywords": ["clean"], "aspect": "cleanliness_freshness"},
                            ],
                        }
                    ],
                }

        report = compare_products_from_reviews(
            own_reviews,
            competitor_reviews,
            extractor=StaticExtractor(),
            aspect_schema_generator=LLMAspectSchemaGenerator(FakeClient()),
        )

        mapped = {(signal.review_id, signal.normalized_aspect, signal.topic) for signal in report.normalized_signals}
        self.assertIn(("R1", "whitening_effectiveness", "no_visible_whitening"), mapped)
        self.assertIn(("R2", "sensitivity_gum_comfort", "tooth_sensitivity"), mapped)
        self.assertIn(("C1", "cleanliness_freshness", "clean_feel"), mapped)
        self.assertEqual(report.aspect_schema["category"], "oral_care")


class WootReviewProviderTest(unittest.TestCase):
    def test_maps_woot_review_fields(self):
        review = _review_from_woot_item(
            "B000TEST",
            {
                "Author": "A",
                "HelpfulVotes": 2,
                "IsVerifiedPurchase": True,
                "OverallRating": 4,
                "OriginDescription": "Reviewed in the United States on May 16, 2026",
                "Text": "Works &amp; tastes fine.",
                "Title": "Good &amp; useful",
            },
            page=1,
            index=0,
        )

        self.assertEqual(review.asin, "B000TEST")
        self.assertEqual(review.rating, 4.0)
        self.assertEqual(review.body, "Works & tastes fine.")
        self.assertEqual(review.title, "Good & useful")
        self.assertEqual(review.date, "2026-05-16")
        self.assertTrue(review.verified)
        self.assertEqual(review.helpful_votes, 2)

    def test_woot_provider_paginates_until_next_token_stops(self):
        class FakeWootProvider(WootReviewProvider):
            def __init__(self):
                super().__init__(request_delay_seconds=0)
                self.calls = []

            def _request_page(self, asin, paging_next, filter_value=None, sort_value=0):
                self.calls.append((asin, paging_next, filter_value, sort_value))
                if paging_next is None:
                    return {
                        "PagingNext": "NEXT",
                        "Reviews": [
                            {"OverallRating": 5, "Text": "First", "Title": "A"},
                        ],
                    }
                return {
                    "PagingNext": None,
                    "Reviews": [
                        {"OverallRating": 1, "Text": "Second", "Title": "B"},
                    ],
                }

        provider = FakeWootProvider()
        reviews = provider.fetch_reviews(["B000TEST"], max_reviews_per_product=2)

        self.assertEqual([review.body for review in reviews], ["First", "Second"])
        self.assertEqual(provider.calls, [("B000TEST", None, 0, 0), ("B000TEST", "NEXT", 0, 0)])

    def test_woot_max_mode_uses_all_star_filters_and_four_sort_orders(self):
        class FakeWootProvider(WootReviewProvider):
            def __init__(self):
                super().__init__(request_delay_seconds=0)
                self.calls = []

            def _request_page(self, asin, paging_next, filter_value=None, sort_value=0):
                self.calls.append((filter_value, sort_value))
                return {"PagingNext": None, "Reviews": []}

        provider = FakeWootProvider()
        provider.fetch_reviews(["B000TEST"], max_reviews_per_product=0)

        self.assertEqual(
            provider.calls,
            [(filter_value, sort_value) for filter_value in [0, 1, 2, 3, 4, 5] for sort_value in [0, 1, 2, 3]],
        )


class UnwrangleReviewProviderTest(unittest.TestCase):
    def test_loads_lowercase_legacy_token_name_from_env_file(self):
        with tempfile.NamedTemporaryFile("w", encoding="utf-8") as env_file:
            env_file.write("unwrangle_TOKEN=secret-token\n")
            env_file.flush()

            self.assertEqual(_load_unwrangle_token(env_file.name), "secret-token")

    def test_loads_raw_cookie_header_for_unwrangle(self):
        with tempfile.NamedTemporaryFile("w", encoding="utf-8") as cookie_file:
            cookie_file.write("Cookie: session-id=abc; ubid-main=def; at-main=ghi\n")
            cookie_file.flush()

            self.assertEqual(
                _load_unwrangle_cookie_header(cookie_file.name),
                "session-id=abc; ubid-main=def; at-main=ghi",
            )

    def test_extracts_cookie_header_from_curl_for_unwrangle(self):
        with tempfile.NamedTemporaryFile("w", encoding="utf-8") as cookie_file:
            cookie_file.write(
                "curl 'https://www.amazon.com/dp/B000TEST' "
                "-H 'accept: text/html' "
                "-H 'cookie: session-id=abc; ubid-main=def; at-main=ghi'"
            )
            cookie_file.flush()

            self.assertEqual(
                _load_unwrangle_cookie_header(cookie_file.name),
                "session-id=abc; ubid-main=def; at-main=ghi",
            )

    def test_maps_unwrangle_review_fields(self):
        review = _review_from_unwrangle_item(
            "B000TEST",
            {
                "review_id": "RV1",
                "review_title": "Good &amp; useful",
                "review_text": "Works &amp; tastes fine.",
                "rating": "4.0 out of 5 stars",
                "date": "Reviewed in the United States on May 16, 2026",
                "verified_purchase": True,
                "helpful_count": "3 people found this helpful",
            },
        )

        self.assertEqual(review.asin, "B000TEST")
        self.assertEqual(review.id, "RV1")
        self.assertEqual(review.rating, 4.0)
        self.assertEqual(review.body, "Works & tastes fine.")
        self.assertEqual(review.title, "Good & useful")
        self.assertTrue(review.verified)
        self.assertEqual(review.helpful_votes, 3)

    def test_unwrangle_max_mode_expands_filters_sorts_and_dedupes(self):
        class FakeUnwrangleProvider(UnwrangleReviewProvider):
            def __init__(self):
                super().__init__(token="dummy", request_delay_seconds=0, max_pages=2)
                self.calls = []

            def _request_page(self, asin, marketplace, page, max_pages, sort_by, star_filter):
                self.calls.append((asin, marketplace, page, max_pages, sort_by, star_filter))
                return {
                    "pages_fetched": max_pages,
                    "reviews": [
                        {
                            "review_id": f"{star_filter}-{sort_by}",
                            "rating": 5,
                            "review_text": f"{star_filter} {sort_by}",
                        }
                    ],
                }

        provider = FakeUnwrangleProvider()
        reviews = provider.fetch_reviews(["B000TEST"], marketplace="US", max_reviews_per_product=0)

        expected_combos = [
            (sort_by, star_filter)
            for star_filter in ["all_stars", "one_star", "two_star", "three_star", "four_star", "five_star"]
            for sort_by in ["recent", "helpful"]
        ]
        first_page_calls = [(sort_by, star_filter) for _, _, page, _, sort_by, star_filter in provider.calls if page == 1]
        self.assertEqual(first_page_calls, expected_combos)
        self.assertEqual(len(reviews), 12)


class CachedReviewProviderTest(unittest.TestCase):
    def test_caches_reviews_and_reuses_them(self):
        class FakeProvider:
            def __init__(self):
                self.calls = 0

            def fetch_reviews(
                self,
                asins,
                marketplace="US",
                max_reviews_per_product=100,
                sort="recent",
                filter_by_stars="all",
            ):
                self.calls += 1
                reviews = []
                for asin in asins:
                    for index in range(max_reviews_per_product):
                        reviews.append(
                            Review(
                                id=f"{asin}-{index}",
                                asin=asin,
                                rating=5.0,
                                title="Good",
                                body=f"Review {index} for {asin}",
                            )
                        )
                return reviews

        with tempfile.TemporaryDirectory() as cache_dir:
            provider = FakeProvider()
            cached = CachedReviewProvider(provider, cache_dir=cache_dir)

            first = cached.fetch_reviews(["B000TEST"], marketplace="US", max_reviews_per_product=2)
            second = cached.fetch_reviews(["B000TEST"], marketplace="US", max_reviews_per_product=2)

            self.assertEqual(provider.calls, 1)
            self.assertEqual([review.id for review in first], ["B000TEST-0", "B000TEST-1"])
            self.assertEqual([review.id for review in second], ["B000TEST-0", "B000TEST-1"])
            self.assertEqual(cached.last_cache_stats.hits, 1)
            self.assertEqual(cached.last_cache_stats.misses, 0)

    def test_refresh_overwrites_cache(self):
        class FakeProvider:
            def __init__(self):
                self.calls = 0

            def fetch_reviews(self, asins, marketplace="US", max_reviews_per_product=100, sort="recent", filter_by_stars="all"):
                self.calls += 1
                return [
                    Review(
                        id=f"{asin}-{self.calls}",
                        asin=asin,
                        rating=5.0,
                        body=f"Fetched on call {self.calls}",
                    )
                    for asin in asins
                ]

        with tempfile.TemporaryDirectory() as cache_dir:
            provider = FakeProvider()
            CachedReviewProvider(provider, cache_dir=cache_dir).fetch_reviews(["B000TEST"])
            refreshed = CachedReviewProvider(provider, cache_dir=cache_dir, refresh=True).fetch_reviews(["B000TEST"])

            self.assertEqual(provider.calls, 2)
            self.assertEqual(refreshed[0].id, "B000TEST-2")

    def test_unlimited_request_does_not_reuse_partial_cache(self):
        class FakeProvider:
            def __init__(self):
                self.calls = 0

            def fetch_reviews(self, asins, marketplace="US", max_reviews_per_product=100, sort="recent", filter_by_stars="all"):
                self.calls += 1
                count = 2 if max_reviews_per_product > 0 else 3
                return [
                    Review(
                        id=f"{asin}-{self.calls}-{index}",
                        asin=asin,
                        rating=5.0,
                        body=f"Review {index}",
                    )
                    for asin in asins
                    for index in range(count)
                ]

        with tempfile.TemporaryDirectory() as cache_dir:
            provider = FakeProvider()
            cached = CachedReviewProvider(provider, cache_dir=cache_dir)

            cached.fetch_reviews(["B000TEST"], max_reviews_per_product=2)
            unlimited = cached.fetch_reviews(["B000TEST"], max_reviews_per_product=0)
            second_unlimited = cached.fetch_reviews(["B000TEST"], max_reviews_per_product=0)

            self.assertEqual(provider.calls, 2)
            self.assertEqual(len(unlimited), 3)
            self.assertEqual(len(second_unlimited), 3)
            self.assertEqual(cached.last_cache_stats.hits, 1)
            self.assertEqual(cached.last_cache_stats.misses, 0)


@unittest.skipUnless(os.environ.get("RUN_APIFY_TESTS") == "1", "set RUN_APIFY_TESTS=1 to run live Apify test")
class ApifyIntegrationTest(unittest.TestCase):
    def test_can_import_provider(self):
        from amazon_agent.apify_client import ApifyReviewProvider

        self.assertIsNotNone(ApifyReviewProvider)


if __name__ == "__main__":
    unittest.main()
