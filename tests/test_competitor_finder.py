import unittest

from amazon_agent.apify_client import _product_from_apify_item
from amazon_agent.competitors import (
    LLMCompetitorJudge,
    LLMCompetitorQueryGenerator,
    build_product_profile,
    find_competitors,
    generate_competitor_queries,
)
from amazon_agent.llm_client import _parse_json_content
from amazon_agent.models import ProductSearchResult


class FakeProductProvider:
    def __init__(self, seed, products):
        self.seed = seed
        self.products = products
        self.search_calls = []

    def get_product(self, asin, marketplace="US"):
        self.marketplace = marketplace
        return self.seed if asin == self.seed.asin else None

    def search_products(self, queries, marketplace="US", max_results_per_query=50):
        self.search_calls.append((list(queries), marketplace, max_results_per_query))
        return self.products


class FakeLLMClient:
    model = "fake-llm"

    def complete_json(self, messages, max_tokens=500, temperature=0.0):
        self.messages = messages
        self.max_tokens = max_tokens
        self.temperature = temperature
        user_content = messages[-1]["content"]
        if "Classify whether each candidate" in user_content:
            return {
                "candidates": [
                    {
                        "asin": "B0LLMTEST",
                        "relation": "direct",
                        "buyer_substitution_likelihood": 0.92,
                        "confidence": 0.86,
                        "shared_purchase_intent": "teeth whitening powder for sensitive teeth",
                        "key_differences": ["hydroxyapatite positioning"],
                        "reason": "Same powder format and same whitening intent.",
                    },
                    {
                        "asin": "B0BSRFKKZJ",
                        "relation": "irrelevant",
                        "buyer_substitution_likelihood": 0.2,
                        "confidence": 0.8,
                        "shared_purchase_intent": "general whitening oral care",
                        "key_differences": ["toothpaste format"],
                        "reason": "It is a toothpaste, not a powder substitute.",
                    },
                ]
            }
        return {
            "queries": [
                "hydroxyapatite whitening powder",
                "sensitive teeth whitening powder",
                "best whitening powder",
                "https://example.com/not-valid",
            ]
        }


class CompetitorFinderTest(unittest.TestCase):
    def setUp(self):
        self.seed = ProductSearchResult(
            asin="B09HH8T8XD",
            title=(
                "MySweetSmile Teeth Whitening Powder 6 Month Supply Removes Years of Coffee, "
                "Tea, Smoking & Ageing Stains Dentist-Approved & Enamel-Safe Fresh Mint Flavour"
            ),
            price=17.99,
            price_text="$17.99",
            rating=3.8,
            reviews_count=7058,
        )

    def test_build_product_profile_extracts_form_jobs_and_claims(self):
        product = ProductSearchResult(
            asin="B0TEST",
            title="Hydroxyapatite Purple Teeth Whitening Powder - Enamel-Safe, No Sensitivity",
            rating=4.5,
            reviews_count=300,
        )

        profile = build_product_profile(product)

        self.assertEqual(profile.primary_form, "powder")
        self.assertIn("whitening", profile.jobs)
        self.assertIn("sensitivity", profile.jobs)
        self.assertIn("hydroxyapatite", profile.claims)
        self.assertIn("purple_color_correction", profile.claims)
        self.assertIn("enamel_safe", profile.claims)

    def test_generate_queries_from_seed_profile(self):
        profile = build_product_profile(self.seed)

        queries = generate_competitor_queries(profile)

        self.assertIn("teeth whitening powder", queries)
        self.assertIn("tooth whitening powder", queries)
        self.assertIn("enamel safe powder", queries)

    def test_llm_query_generator_extends_rules_with_sanitized_queries(self):
        profile = build_product_profile(self.seed)
        llm_generator = LLMCompetitorQueryGenerator(FakeLLMClient())

        queries = generate_competitor_queries(profile, query_generator=llm_generator, max_queries=8)

        self.assertIn("teeth whitening powder", queries)
        self.assertIn("hydroxyapatite whitening powder", queries)
        self.assertIn("sensitive teeth whitening powder", queries)
        self.assertNotIn("best whitening powder", queries)
        self.assertTrue(llm_generator.client.messages[0]["content"].startswith("You generate"))

    def test_find_competitors_ranks_direct_and_adjacent_products(self):
        products = [
            self.seed,
            ProductSearchResult(
                asin="B078YFQZK7",
                title=(
                    "OraWellness Shine Remineralizing Tooth Powder, Mint - Microcrystalline "
                    "Hydroxyapatite, Natural Teeth Whitening Powder, Polish & Stain Remover"
                ),
                url="https://www.amazon.com/dp/B078YFQZK7",
                price=29.94,
                price_text="$29.94",
                rating=4.4,
                reviews_count=1700,
            ),
            ProductSearchResult(
                asin="B0CSZCWVYN",
                title="Remineralizing Tooth Powder - Fluoride-Free Oral Care - Gently Cleans & Whitens",
                price=34.99,
                price_text="$34.99",
                rating=4.5,
                reviews_count=1300,
            ),
            ProductSearchResult(
                asin="B0BSRFKKZJ",
                title="Boka Fluoride Free Toothpaste, Nano Hydroxyapatite Toothpaste - Whitening Refresh Mint",
                price=11.62,
                price_text="$11.62",
                rating=4.5,
                reviews_count=64800,
            ),
            ProductSearchResult(
                asin="LOWRATING",
                title="Teeth Whitening Powder with Mint",
                rating=3.9,
                reviews_count=3000,
            ),
            ProductSearchResult(
                asin="LOWREVIEWS",
                title="Teeth Whitening Powder with Hydroxyapatite",
                rating=5.0,
                reviews_count=3,
            ),
        ]
        provider = FakeProductProvider(self.seed, products)

        report = find_competitors(
            "B09HH8T8XD",
            provider=provider,
            min_rating=4.2,
            min_reviews=100,
            top_n=5,
        )

        direct_asins = [candidate.product.asin for candidate in report.direct_competitors]
        adjacent_asins = [candidate.product.asin for candidate in report.adjacent_benchmarks]

        self.assertIn("B078YFQZK7", direct_asins)
        self.assertIn("B0CSZCWVYN", direct_asins)
        self.assertIn("B0BSRFKKZJ", adjacent_asins)
        self.assertNotIn("LOWRATING", direct_asins)
        self.assertNotIn("LOWREVIEWS", direct_asins)
        self.assertGreaterEqual(report.rejected_count, 2)
        self.assertIn("teeth whitening powder", provider.search_calls[0][0])
        self.assertIn("Direct Competitors", report.markdown_report)

    def test_find_competitors_can_use_llm_query_generator(self):
        products = [
            self.seed,
            ProductSearchResult(
                asin="B0LLMTEST",
                title="Hydroxyapatite Whitening Powder for Sensitive Teeth",
                price=19.99,
                price_text="$19.99",
                rating=4.6,
                reviews_count=600,
            ),
        ]
        provider = FakeProductProvider(self.seed, products)
        llm_generator = LLMCompetitorQueryGenerator(FakeLLMClient())

        report = find_competitors(
            "B09HH8T8XD",
            provider=provider,
            query_generator=llm_generator,
            min_reviews=100,
        )

        self.assertEqual(report.query_generation_method, "rules+llm")
        self.assertEqual(report.llm_model, "fake-llm")
        self.assertIn("hydroxyapatite whitening powder", provider.search_calls[0][0])
        self.assertIn("B0LLMTEST", [candidate.product.asin for candidate in report.direct_competitors])

    def test_find_competitors_can_use_llm_judge(self):
        products = [
            self.seed,
            ProductSearchResult(
                asin="B0LLMTEST",
                title="Hydroxyapatite Whitening Powder for Sensitive Teeth",
                price=19.99,
                price_text="$19.99",
                rating=4.6,
                reviews_count=600,
            ),
            ProductSearchResult(
                asin="B0BSRFKKZJ",
                title="Boka Fluoride Free Toothpaste, Nano Hydroxyapatite Toothpaste - Whitening Refresh Mint",
                price=11.62,
                price_text="$11.62",
                rating=4.5,
                reviews_count=64800,
            ),
        ]
        provider = FakeProductProvider(self.seed, products)
        judge = LLMCompetitorJudge(FakeLLMClient())

        report = find_competitors(
            "B09HH8T8XD",
            provider=provider,
            competitor_judge=judge,
            min_reviews=100,
        )

        direct = {candidate.product.asin: candidate for candidate in report.direct_competitors}
        adjacent = {candidate.product.asin: candidate for candidate in report.adjacent_benchmarks}

        self.assertEqual(report.judging_method, "heuristic+llm")
        self.assertEqual(report.judge_model, "fake-llm")
        self.assertIn("B0LLMTEST", direct)
        self.assertNotIn("B0BSRFKKZJ", adjacent)
        self.assertIsNotNone(direct["B0LLMTEST"].semantic_judgment)
        self.assertIn("llm_relevance", direct["B0LLMTEST"].score_breakdown)
        self.assertGreaterEqual(report.rejected_count, 1)


class ProductApifyMappingTest(unittest.TestCase):
    def test_maps_product_search_fields(self):
        product = _product_from_apify_item(
            {
                "asin": "B000TEST",
                "title": "Test Teeth Whitening Powder",
                "price": "$19.99",
                "rating": "4.4",
                "reviews_count": "1.2K",
                "url": "https://www.amazon.com/dp/B000TEST",
            }
        )

        self.assertEqual(product.asin, "B000TEST")
        self.assertEqual(product.price, 19.99)
        self.assertEqual(product.rating, 4.4)
        self.assertEqual(product.reviews_count, 1200)


class LLMClientParsingTest(unittest.TestCase):
    def test_parses_json_from_fenced_llm_content(self):
        parsed = _parse_json_content('```json\n{"queries":["teeth whitening powder"]}\n```')

        self.assertEqual(parsed["queries"], ["teeth whitening powder"])


if __name__ == "__main__":
    unittest.main()
