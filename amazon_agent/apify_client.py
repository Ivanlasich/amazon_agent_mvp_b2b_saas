from __future__ import annotations

import json
import math
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import re
from typing import Dict, Iterable, List, Optional

from .models import ProductSearchResult, Review


DEFAULT_REVIEW_ACTOR_ID = "automation-lab/amazon-reviews-scraper"
PRO100CHOK_AMAZON_SCRAPER_ACTOR_ID = "pro100chok/amazon-scraper"
MAGICFINGERS_AMAZON_PRODUCT_SCRAPER_ACTOR_ID = "magicfingers/amazon-product-scraper"
WEBDATALABS_AMAZON_REVIEWS_SCRAPER_ACTOR_ID = "webdatalabs/amazon-reviews-scraper"
AXESSO_AMAZON_REVIEWS_SCRAPER_ACTOR_ID = "axesso_data/amazon-reviews-scraper"
WEB_WANDERER_AMAZON_REVIEWS_EXTRACTOR_ACTOR_ID = "web_wanderer/amazon-reviews-extractor"
DEFAULT_PRODUCT_SEARCH_ACTOR_ID = "thirdwatch/amazon-product-scraper"
AUTOMATION_LAB_MAX_REVIEWS_PER_PRODUCT = 100
WEBDATALABS_MAX_REVIEWS_PER_PRODUCT = 10_000
AXESSO_MAX_PAGES_PER_INPUT = 10
WEB_WANDERER_MAX_PAGES_PER_INPUT = 10


class ApifyActorClient:
    def __init__(
        self,
        token: Optional[str] = None,
        env_path: str = ".env.local",
        poll_interval_seconds: float = 3.0,
        timeout_seconds: int = 3600,
        progress=None,
    ) -> None:
        self.token = token or os.environ.get("APIFY_TOKEN") or _load_env_value(env_path, "APIFY_TOKEN")
        if not self.token:
            raise RuntimeError("APIFY_TOKEN is required. Set it in env or .env.local.")
        self.poll_interval_seconds = poll_interval_seconds
        self.timeout_seconds = timeout_seconds
        self.progress = progress

    def run_actor(self, actor_id: str, payload: Dict) -> List[Dict]:
        if self.progress:
            self.progress.info(f"Starting Apify actor {actor_id}.")
        run = self._request_json(
            "POST",
            f"https://api.apify.com/v2/acts/{urllib.parse.quote(actor_id, safe='')}/runs"
            f"?timeout={self.timeout_seconds}",
            payload,
        )
        run_id = run["data"]["id"]
        if self.progress:
            self.progress.info(f"Apify run created: {run_id}.")
        final_run = self._wait_for_run(run_id)
        dataset_id = final_run["data"]["defaultDatasetId"]
        if self.progress:
            self.progress.info(f"Reading Apify dataset: {dataset_id}.")
        items = self._request_json(
            "GET",
            f"https://api.apify.com/v2/datasets/{dataset_id}/items?format=json&clean=true",
        )
        if self.progress:
            self.progress.info(f"Apify dataset returned {len(items)} items.")
        return items

    def _wait_for_run(self, run_id: str) -> Dict:
        started = time.time()
        last_status = ""
        while True:
            run = self._request_json("GET", f"https://api.apify.com/v2/actor-runs/{run_id}")
            status = run["data"]["status"]
            if self.progress and status != last_status:
                self.progress.info(f"Apify run {run_id} status: {status}.")
                last_status = status
            if status in {"SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"}:
                if status != "SUCCEEDED":
                    raise RuntimeError(f"Apify run ended with status {status}.")
                return run
            if time.time() - started > self.timeout_seconds:
                raise TimeoutError(f"Timed out waiting for Apify run {run_id}.")
            time.sleep(self.poll_interval_seconds)

    def _request_json(self, method: str, url: str, payload: Optional[Dict] = None):
        separator = "&" if "?" in url else "?"
        url_with_token = f"{url}{separator}token={urllib.parse.quote(self.token)}"
        data = None
        headers = {"Accept": "application/json"}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url_with_token, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Apify request failed with HTTP {exc.code}: {body}") from exc


class ApifyReviewProvider:
    def __init__(
        self,
        token: Optional[str] = None,
        actor_id: str = DEFAULT_REVIEW_ACTOR_ID,
        env_path: str = ".env.local",
        poll_interval_seconds: float = 3.0,
        timeout_seconds: int = 3600,
        amazon_cookies_file: Optional[str] = None,
        progress=None,
    ) -> None:
        self.actor_id = actor_id
        self.amazon_cookies = _load_amazon_cookies(amazon_cookies_file) if amazon_cookies_file else []
        self.client = ApifyActorClient(
            token=token,
            env_path=env_path,
            poll_interval_seconds=poll_interval_seconds,
            timeout_seconds=timeout_seconds,
            progress=progress,
        )
        self.progress = progress

    def fetch_reviews(
        self,
        asins: Iterable[str],
        marketplace: str = "US",
        max_reviews_per_product: int = 100,
        sort: str = "recent",
        filter_by_stars: str = "all",
    ) -> List[Review]:
        asins = list(asins)
        payload = self._build_payload(
            asins=asins,
            marketplace=marketplace,
            max_reviews_per_product=max_reviews_per_product,
            sort=sort,
            filter_by_stars=filter_by_stars,
        )
        if self.progress:
            max_label = max_reviews_per_product if max_reviews_per_product > 0 else "all available"
            self.progress.info(
                f"Fetching reviews from Apify: asins={asins}, "
                f"marketplace={marketplace}, max={max_label}, sort={sort}, stars={filter_by_stars}, "
                f"actor_limit={payload.get('maxReviewsPerProduct', payload.get('maxReviews'))}."
            )
        items = self.client.run_actor(self.actor_id, payload)
        reviews = [_review_from_apify_item(item) for item in items]
        if self.actor_id == AXESSO_AMAZON_REVIEWS_SCRAPER_ACTOR_ID:
            reviews = _dedupe_reviews(reviews)
        if self.actor_id == WEB_WANDERER_AMAZON_REVIEWS_EXTRACTOR_ACTOR_ID:
            reviews = _dedupe_reviews(reviews)
        if self.progress:
            self.progress.info(f"Mapped {len(reviews)} Apify items into Review objects.")
        return reviews

    def _build_payload(
        self,
        asins: List[str],
        marketplace: str,
        max_reviews_per_product: int,
        sort: str,
        filter_by_stars: str,
    ) -> Dict:
        if self.actor_id == PRO100CHOK_AMAZON_SCRAPER_ACTOR_ID:
            return {
                "scrapeType": "reviews",
                "reviewProductUrls": asins,
                "marketplace": _marketplace_to_tld(marketplace),
                "reviewsSort": sort,
                "reviewsFilterByStar": _pro100chok_star_filter(filter_by_stars),
                "reviewsFilterByMedia": "all_contents",
                "reviewsFilterByVerified": False,
                "maxReviewsPerProduct": max_reviews_per_product if max_reviews_per_product > 0 else 0,
                "maxConcurrency": 4,
            }
        if self.actor_id == MAGICFINGERS_AMAZON_PRODUCT_SCRAPER_ACTOR_ID:
            return {
                "mode": "REVIEWS",
                "asins": asins,
                "domain": _marketplace_to_amazon_domain(marketplace),
                "maxReviews": max_reviews_per_product if max_reviews_per_product > 0 else 0,
                "reviewsSort": sort,
                "reviewsFilterStar": _magicfingers_star_filter(filter_by_stars),
                "reviewsVerifiedOnly": False,
                "proxyConfiguration": {
                    "useApifyProxy": True,
                    "apifyProxyGroups": ["RESIDENTIAL"],
                },
                "maxConcurrency": 3,
                "maxRetries": 5,
                "usePlaywrightFallback": True,
            }
        if self.actor_id == WEBDATALABS_AMAZON_REVIEWS_SCRAPER_ACTOR_ID:
            if max_reviews_per_product <= 0 and not self.amazon_cookies:
                raise RuntimeError(
                    f"{WEBDATALABS_AMAZON_REVIEWS_SCRAPER_ACTOR_ID} requires Amazon session cookies "
                    "for 100+ reviews. Pass --amazon-cookies-file with cookies exported from amazon.com."
                )
            requested_max_reviews = (
                max_reviews_per_product if max_reviews_per_product > 0 else WEBDATALABS_MAX_REVIEWS_PER_PRODUCT
            )
            payload = {
                "productUrls": [{"url": _amazon_product_url(asin, marketplace)} for asin in asins],
                "maxReviewsPerProduct": requested_max_reviews,
                "starRatings": _webdatalabs_star_ratings(filter_by_stars),
                "verifiedOnly": False,
                "sortBy": sort,
            }
            if self.amazon_cookies:
                payload["amazonCookies"] = json.dumps(self.amazon_cookies, ensure_ascii=False)
            return payload
        if self.actor_id == AXESSO_AMAZON_REVIEWS_SCRAPER_ACTOR_ID:
            max_pages = _axesso_max_pages(max_reviews_per_product)
            use_max_mode = max_reviews_per_product <= 0
            filters = _axesso_star_filters(filter_by_stars, expand=use_max_mode)
            sorts = _axesso_sorts(sort, expand=use_max_mode)
            actor_inputs = []
            for asin in asins:
                for star_filter in filters:
                    for sort_by in sorts:
                        actor_input = {
                            "asin": asin,
                            "domainCode": _marketplace_to_tld(marketplace),
                            "sortBy": sort_by,
                            "maxPages": max_pages,
                            "reviewerType": "all_reviews",
                            "formatType": "current_format",
                            "mediaType": "all_contents",
                        }
                        if star_filter:
                            actor_input["filterByStar"] = star_filter
                        actor_inputs.append(actor_input)
            return {"input": actor_inputs}
        if self.actor_id == WEB_WANDERER_AMAZON_REVIEWS_EXTRACTOR_ACTOR_ID:
            use_max_mode = max_reviews_per_product <= 0
            return {
                "products": asins,
                "limit": _web_wanderer_limit(max_reviews_per_product),
                "sort": _web_wanderer_sort(sort),
                "rating": _web_wanderer_rating(filter_by_stars),
                "all_stars": filter_by_stars in {"all", "all_stars"} and use_max_mode,
                "region": _marketplace_to_amazon_domain(marketplace),
                "include_variants": False,
                "avp_reviews": False,
                "scrape_image_reviews": False,
                "scrape_video_reviews": False,
                "personal_data": False,
                "language": "all",
            }

        requested_max_reviews = max_reviews_per_product
        if max_reviews_per_product <= 0:
            requested_max_reviews = AUTOMATION_LAB_MAX_REVIEWS_PER_PRODUCT
            if self.progress:
                self.progress.info(
                    f"{self.actor_id} caps maxReviewsPerProduct at {AUTOMATION_LAB_MAX_REVIEWS_PER_PRODUCT}; "
                    f"use {PRO100CHOK_AMAZON_SCRAPER_ACTOR_ID} for actor-level unlimited requests."
                )
        return {
            "asins": asins,
            "marketplace": marketplace,
            "sort": sort,
            "filterByStars": filter_by_stars,
            "maxReviewsPerProduct": requested_max_reviews,
        }


class ApifyProductSearchProvider:
    def __init__(
        self,
        token: Optional[str] = None,
        actor_id: str = DEFAULT_PRODUCT_SEARCH_ACTOR_ID,
        env_path: str = ".env.local",
        poll_interval_seconds: float = 3.0,
        timeout_seconds: int = 3600,
        progress=None,
    ) -> None:
        self.actor_id = actor_id
        self.client = ApifyActorClient(
            token=token,
            env_path=env_path,
            poll_interval_seconds=poll_interval_seconds,
            timeout_seconds=timeout_seconds,
            progress=progress,
        )
        self.progress = progress

    def get_product(self, asin: str, marketplace: str = "US") -> Optional[ProductSearchResult]:
        results = self.search_products([asin], marketplace=marketplace, max_results_per_query=10)
        asin_upper = asin.upper()
        for product in results:
            if product.asin.upper() == asin_upper:
                return product
        return None

    def search_products(
        self,
        queries: Iterable[str],
        marketplace: str = "US",
        max_results_per_query: int = 50,
    ) -> List[ProductSearchResult]:
        payload = {
            "queries": list(queries),
            "country": marketplace.lower(),
            "maxResults": max_results_per_query,
        }
        if self.progress:
            self.progress.info(
                f"Searching Amazon products through Apify: {len(payload['queries'])} queries, "
                f"marketplace={marketplace}, max_results={max_results_per_query}."
            )
        items = self.client.run_actor(self.actor_id, payload)
        products = [_product_from_apify_item(item) for item in items]
        if self.progress:
            self.progress.info(f"Mapped {len(products)} Apify items into ProductSearchResult objects.")
        return products


def _load_env_value(path: str, key: str) -> Optional[str]:
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name, value = line.split("=", 1)
            if name == key:
                return value.strip().strip('"').strip("'")
    return None


def _review_from_apify_item(item: Dict) -> Review:
    asin = _first_present(
        item,
        [
            "asin",
            "ASIN",
            "productAsin",
            "parentAsin",
            "product_asin",
            "productId",
            "productIdentifier",
            "asinCode",
        ],
    )
    asin = asin or _extract_asin_from_text(
        str(_first_present(item, ["productUrl", "product_url", "reviewUrl", "review_url", "url"]) or "")
    )
    review_id = _first_present(
        item,
        ["id", "reviewId", "review_id", "reviewUrl", "review_url", "url"],
    ) or f"{asin}-{hash(json.dumps(item, sort_keys=True))}"
    body = _first_present(
        item,
        [
            "body",
            "reviewBody",
            "review_body",
            "reviewText",
            "review_text",
            "reviewDescription",
            "review_description",
            "description",
            "text",
            "content",
        ],
    ) or ""
    title = _first_present(
        item,
        ["title", "reviewTitle", "review_title", "reviewHeadline", "review_headline", "headline", "reviewSummary"],
    ) or ""
    rating = _parse_rating(
        _first_present(
            item,
            ["rating", "stars", "score", "ratingScore", "reviewRating", "review_rating", "reviewStars"],
        )
    )
    date = _first_present(item, ["date", "reviewDate", "review_date", "publishedDate", "reviewedAt", "reviewedIn"])
    verified = _first_present(item, ["isVerifiedPurchase", "verifiedPurchase", "isVerified", "verified"])
    helpful_votes = _parse_int(
        _first_present(
            item,
            ["helpfulVotes", "helpful", "helpfulVoteCount", "helpful_count", "reviewReaction"],
        )
    )
    variant = _first_present(item, ["variant", "variation", "style", "productVariant", "variantText"])
    return Review(
        id=str(review_id),
        asin=str(asin),
        rating=rating,
        body=html_unescape(str(body)),
        title=html_unescape(str(title)),
        date=str(date) if date is not None else None,
        variant=str(variant) if variant is not None else None,
        verified=_parse_bool(verified),
        helpful_votes=helpful_votes,
    )


def _first_present(item: Dict, names: List[str]):
    for name in names:
        if name in item and item[name] not in (None, ""):
            return item[name]
    return None


def _extract_asin_from_text(text: str) -> str:
    match = re.search(r"(?:/dp/|/product-reviews/|asin=)([A-Z0-9]{10})", text)
    return match.group(1) if match else ""


def _parse_rating(value) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    if value is None:
        return 0.0
    text = str(value)
    for token in text.replace(",", ".").split():
        try:
            return float(token)
        except ValueError:
            continue
    return 0.0


def _parse_int(value) -> int:
    if isinstance(value, str):
        match = re.search(r"\d+", value.replace(",", ""))
        if match:
            return int(match.group(0))
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _parse_bool(value) -> Optional[bool]:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"true", "1", "yes", "y"}:
        return True
    if text in {"false", "0", "no", "n"}:
        return False
    return bool(value)


def html_unescape(value: str) -> str:
    return value.replace("&amp;", "&").replace("&#x27;", "'").replace("&quot;", '"').replace("&lt;", "<").replace("&gt;", ">")


def _marketplace_to_tld(marketplace: str) -> str:
    marketplace = marketplace.strip().lower()
    return {
        "us": "com",
        "uk": "co.uk",
        "mx": "com.mx",
        "br": "com.br",
        "jp": "co.jp",
        "au": "com.au",
        "tr": "com.tr",
    }.get(marketplace, marketplace)


def _marketplace_to_amazon_domain(marketplace: str) -> str:
    tld = _marketplace_to_tld(marketplace)
    return tld if tld.startswith("amazon.") else f"amazon.{tld}"


def _amazon_product_url(product: str, marketplace: str) -> str:
    product = product.strip()
    if product.startswith(("http://", "https://")):
        return product
    return f"https://www.{_marketplace_to_amazon_domain(marketplace)}/dp/{product}"


def _pro100chok_star_filter(filter_by_stars: str) -> str:
    return {
        "all": "all_stars",
        "all_stars": "all_stars",
        "five_star": "five_star",
        "four_star": "four_star",
        "three_star": "three_star",
        "two_star": "two_star",
        "one_star": "one_star",
        "positive": "positive",
        "critical": "critical",
    }.get(filter_by_stars, filter_by_stars)


def _magicfingers_star_filter(filter_by_stars: str) -> str:
    return {
        "all": "all",
        "all_stars": "all",
        "five_star": "5",
        "four_star": "4",
        "three_star": "3",
        "two_star": "2",
        "one_star": "1",
        "positive": "positive",
        "critical": "critical",
    }.get(filter_by_stars, filter_by_stars)


def _webdatalabs_star_ratings(filter_by_stars: str) -> List[str]:
    if filter_by_stars in {"all", "all_stars"}:
        return ["1", "2", "3", "4", "5"]
    return {
        "five_star": ["5"],
        "four_star": ["4"],
        "three_star": ["3"],
        "two_star": ["2"],
        "one_star": ["1"],
        "positive": ["4", "5"],
        "critical": ["1", "2", "3"],
    }.get(filter_by_stars, ["1", "2", "3", "4", "5"])


def _axesso_max_pages(max_reviews_per_product: int) -> int:
    if max_reviews_per_product <= 0:
        return AXESSO_MAX_PAGES_PER_INPUT
    return max(1, min(AXESSO_MAX_PAGES_PER_INPUT, math.ceil(max_reviews_per_product / 10)))


def _axesso_star_filters(filter_by_stars: str, expand: bool) -> List[Optional[str]]:
    if filter_by_stars in {"all", "all_stars"}:
        return [None, "one_star", "two_star", "three_star", "four_star", "five_star"] if expand else [None]
    return {
        "one_star": ["one_star"],
        "two_star": ["two_star"],
        "three_star": ["three_star"],
        "four_star": ["four_star"],
        "five_star": ["five_star"],
        "critical": ["one_star", "two_star", "three_star"],
        "positive": ["four_star", "five_star"],
    }.get(filter_by_stars, [None])


def _axesso_sorts(sort: str, expand: bool) -> List[str]:
    primary = "helpful" if sort == "helpful" else "recent"
    if not expand:
        return [primary]
    other = "recent" if primary == "helpful" else "helpful"
    return [primary, other]


def _web_wanderer_limit(max_reviews_per_product: int) -> int:
    if max_reviews_per_product <= 0:
        return WEB_WANDERER_MAX_PAGES_PER_INPUT
    return max(1, min(WEB_WANDERER_MAX_PAGES_PER_INPUT, math.ceil(max_reviews_per_product / 10)))


def _web_wanderer_sort(sort: str) -> str:
    return "recent" if sort == "recent" else "helpful"


def _web_wanderer_rating(filter_by_stars: str) -> str:
    return {
        "all": "all",
        "all_stars": "all",
        "five_star": "five_star",
        "four_star": "four_star",
        "three_star": "three_star",
        "two_star": "two_star",
        "one_star": "one_star",
        "positive": "positive",
        "critical": "critical",
    }.get(filter_by_stars, "all")


def _dedupe_reviews(reviews: Iterable[Review]) -> List[Review]:
    selected: Dict[str, Review] = {}
    for review in reviews:
        selected.setdefault(review.id, review)
    return list(selected.values())


def _load_amazon_cookies(path: str) -> List[Dict]:
    with open(path, "r", encoding="utf-8") as handle:
        payload = json.load(handle)
    cookies = _extract_cookie_list(payload)
    normalized = []
    for cookie in cookies:
        if not isinstance(cookie, dict):
            continue
        name = cookie.get("name")
        value = cookie.get("value")
        if name is None or value is None:
            continue
        normalized_cookie = {
            "name": str(name),
            "value": str(value),
        }
        for field in ("domain", "path", "expirationDate", "expires", "httpOnly", "secure"):
            if field in cookie and cookie[field] is not None:
                normalized_cookie[field] = cookie[field]
        same_site = _normalize_cookie_same_site(cookie.get("sameSite"))
        if same_site:
            normalized_cookie["sameSite"] = same_site
        normalized.append(normalized_cookie)

    amazon_cookies = [
        cookie
        for cookie in normalized
        if "amazon." in str(cookie.get("domain", "")).lower()
    ]
    if not amazon_cookies:
        raise RuntimeError(
            f"No amazon.com cookies found in {path}. Export cookies from a logged-in Amazon.com tab, "
            "not from a documentation or GitBook page."
        )
    return amazon_cookies


def _normalize_cookie_same_site(value) -> Optional[str]:
    if value is None:
        return None
    normalized = str(value).strip().lower()
    if normalized == "strict":
        return "Strict"
    if normalized == "lax":
        return "Lax"
    if normalized in {"none", "no_restriction"}:
        return "None"
    return None


def _extract_cookie_list(payload) -> List:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("cookies", "Cookie", "data"):
            value = payload.get(key)
            if isinstance(value, list):
                return value
    return []


def _product_from_apify_item(item: Dict) -> ProductSearchResult:
    asin = _first_present(item, ["asin", "ASIN"]) or ""
    title = _first_present(item, ["title", "name", "productTitle", "product_title"]) or ""
    price_text = str(_first_present(item, ["price", "price_text", "displayPrice"]) or "")
    rating = _parse_optional_rating(_first_present(item, ["rating", "stars", "score"]))
    reviews_count = _parse_compact_int(_first_present(item, ["reviews_count", "reviewsCount", "reviewCount", "reviews"]))
    return ProductSearchResult(
        asin=str(asin),
        title=str(title),
        url=str(_first_present(item, ["url", "productUrl", "product_url"]) or ""),
        price=_parse_price(price_text),
        price_text=price_text,
        rating=rating,
        reviews_count=reviews_count,
        brand=str(_first_present(item, ["brand", "manufacturer"]) or ""),
        image_url=str(_first_present(item, ["image_url", "imageUrl", "thumbnail"]) or ""),
        query=str(_first_present(item, ["query", "searchQuery"]) or ""),
        raw=dict(item),
    )


def _parse_optional_rating(value) -> Optional[float]:
    parsed = _parse_rating(value)
    return parsed if parsed > 0 else None


def _parse_compact_int(value) -> int:
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if value is None:
        return 0
    text = str(value).strip().replace(",", "")
    if not text:
        return 0
    match = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*([KkMm]?)", text)
    if not match:
        return 0
    number = float(match.group(1))
    suffix = match.group(2).lower()
    if suffix == "k":
        number *= 1_000
    elif suffix == "m":
        number *= 1_000_000
    return int(round(number))


def _parse_price(value) -> Optional[float]:
    if value is None:
        return None
    match = re.search(r"([0-9]+(?:[.,][0-9]+)?)", str(value).replace(",", ""))
    if not match:
        return None
    return float(match.group(1))
