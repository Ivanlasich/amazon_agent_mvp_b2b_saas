from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Dict, Iterable, List, Optional, Sequence

from .apify_client import (
    _extract_asin_from_text,
    _load_amazon_cookies,
    _load_env_value,
    _parse_bool,
    _parse_int,
    _parse_rating,
    html_unescape,
)
from .models import Review


DEFAULT_UNWRANGLE_BASE_URL = "https://data.unwrangle.com/api/getter/"
UNWRANGLE_TOKEN_KEYS = (
    "UNWRANGLE_API_KEY",
    "UNWRANGLE_TOKEN",
    "UNWRANGLE_API_TOKEN",
    "UNWRANGLE_KEY",
    "unwrangle_TOKEN",
)
UNWRANGLE_MAX_PAGES = 10
UNWRANGLE_STAR_FILTERS = (
    "all_stars",
    "one_star",
    "two_star",
    "three_star",
    "four_star",
    "five_star",
)
UNWRANGLE_SORTS = ("recent", "helpful")


class UnwrangleReviewProvider:
    """Fetch Amazon reviews through Unwrangle's amazon_reviews API."""

    def __init__(
        self,
        token: Optional[str] = None,
        env_path: str = ".env.local",
        base_url: str = DEFAULT_UNWRANGLE_BASE_URL,
        amazon_cookies_file: Optional[str] = None,
        request_delay_seconds: float = 0.3,
        max_pages: int = UNWRANGLE_MAX_PAGES,
        use_system_cookie_without_own_cookie: bool = True,
        progress=None,
    ) -> None:
        self.token = token or _load_unwrangle_token(env_path)
        if not self.token:
            keys = ", ".join(UNWRANGLE_TOKEN_KEYS)
            raise RuntimeError(f"Unwrangle API key is required. Set one of: {keys}.")
        self.base_url = base_url
        self.amazon_cookie = _load_unwrangle_cookie_header(amazon_cookies_file) if amazon_cookies_file else ""
        self.use_system_cookie_without_own_cookie = use_system_cookie_without_own_cookie
        self.request_delay_seconds = request_delay_seconds
        self.max_pages = max(1, min(UNWRANGLE_MAX_PAGES, int(max_pages)))
        self.progress = progress

    def fetch_reviews(
        self,
        asins: Iterable[str],
        marketplace: str = "US",
        max_reviews_per_product: int = 100,
        sort: str = "recent",
        filter_by_stars: str = "all",
    ) -> List[Review]:
        reviews: List[Review] = []
        for asin in [asin.strip().upper() for asin in asins if asin.strip()]:
            reviews.extend(
                self._fetch_asin(
                    asin=asin,
                    marketplace=marketplace,
                    max_reviews_per_product=max_reviews_per_product,
                    sort=sort,
                    filter_by_stars=filter_by_stars,
                )
            )
        return reviews

    def _fetch_asin(
        self,
        asin: str,
        marketplace: str,
        max_reviews_per_product: int,
        sort: str,
        filter_by_stars: str,
    ) -> List[Review]:
        use_max_mode = max_reviews_per_product <= 0
        filters = _unwrangle_star_filters(filter_by_stars, expand=use_max_mode)
        sorts = _unwrangle_sorts(sort, expand=use_max_mode)
        reviews_by_key: Dict[str, Review] = {}

        for star_filter in filters:
            for sort_by in sorts:
                sequence = self._fetch_asin_sequence(
                    asin=asin,
                    marketplace=marketplace,
                    max_reviews_per_product=max_reviews_per_product,
                    sort_by=sort_by,
                    star_filter=star_filter,
                )
                before = len(reviews_by_key)
                for review in sequence:
                    reviews_by_key.setdefault(_review_dedupe_key(review), review)
                    if max_reviews_per_product > 0 and len(reviews_by_key) >= max_reviews_per_product:
                        return list(reviews_by_key.values())
                if self.progress:
                    self.progress.info(
                        f"Unwrangle combo completed for {asin}: stars={star_filter}, sort={sort_by}, "
                        f"fetched={len(sequence)}, new={len(reviews_by_key) - before}, "
                        f"unique_total={len(reviews_by_key)}."
                    )

        all_reviews = list(reviews_by_key.values())
        if self.progress:
            self.progress.info(f"Unwrangle completed {asin}: {len(all_reviews)} unique reviews.")
        return all_reviews

    def _fetch_asin_sequence(
        self,
        asin: str,
        marketplace: str,
        max_reviews_per_product: int,
        sort_by: str,
        star_filter: str,
    ) -> List[Review]:
        sequence_reviews: List[Review] = []
        pages_to_fetch = self.max_pages if max_reviews_per_product <= 0 else min(
            self.max_pages,
            max(1, (max_reviews_per_product + 9) // 10),
        )
        payload = self._request_page(
            asin=asin,
            marketplace=marketplace,
            page=1,
            max_pages=pages_to_fetch,
            sort_by=sort_by,
            star_filter=star_filter,
        )
        page_reviews = _extract_unwrangle_reviews(payload)
        if not page_reviews:
            if self.progress:
                self.progress.info(
                    f"Unwrangle returned no reviews for {asin} stars={star_filter} sort={sort_by}; "
                    "stopping this combo."
                )
            return []

        for item in page_reviews:
            review = _review_from_unwrangle_item(asin, item)
            if review.body or review.title:
                sequence_reviews.append(review)
            if max_reviews_per_product > 0 and len(sequence_reviews) >= max_reviews_per_product:
                return sequence_reviews

        if self.progress:
            pages_fetched = payload.get("pages_fetched", pages_to_fetch)
            self.progress.info(
                f"Unwrangle fetched {len(sequence_reviews)} reviews for {asin} "
                f"stars={star_filter} sort={sort_by}, pages_fetched={pages_fetched}."
            )
        if self.request_delay_seconds:
            time.sleep(self.request_delay_seconds)

        return sequence_reviews

    def _request_page(
        self,
        asin: str,
        marketplace: str,
        page: int,
        max_pages: int,
        sort_by: str,
        star_filter: str,
    ) -> Dict:
        params = {
            "platform": "amazon_reviews",
            "asin": asin,
            "country_code": _unwrangle_country_code(marketplace),
            "page": page,
            "max_pages": max_pages,
            "sort_by": sort_by,
            "filter_by_star": star_filter,
            "api_key": self.token,
        }
        if self.amazon_cookie:
            params["cookie"] = self.amazon_cookie
        elif self.use_system_cookie_without_own_cookie:
            params["use_system_cookie"] = "true"
        url = f"{self.base_url}?{urllib.parse.urlencode(params)}"
        request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"})
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(_format_unwrangle_error(exc.code, body, self.token)) from exc


def _load_unwrangle_token(env_path: str) -> Optional[str]:
    for key in UNWRANGLE_TOKEN_KEYS:
        value = os.environ.get(key) or _load_env_value(env_path, key)
        if value:
            return value
    return None


def _load_unwrangle_cookie_header(path: str) -> str:
    with open(path, "r", encoding="utf-8") as handle:
        raw = handle.read().strip()
    if not raw:
        return ""

    curl_cookie = _extract_cookie_from_curl(raw)
    if curl_cookie:
        return curl_cookie

    inline_cookie = _normalize_raw_cookie_header(raw)
    if inline_cookie:
        return inline_cookie

    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return raw

    if isinstance(payload, dict):
        for key in ("cookie", "Cookie", "cookie_string", "cookieString"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return _strip_cookie_prefix(value.strip())

    cookies = _load_amazon_cookies(path)
    return "; ".join(f"{cookie['name']}={cookie['value']}" for cookie in cookies if cookie.get("name"))


def _normalize_raw_cookie_header(raw: str) -> str:
    one_line = " ".join(line.strip() for line in raw.splitlines() if line.strip())
    if one_line.lower().startswith("cookie:"):
        return _strip_cookie_prefix(one_line)
    if ";" in one_line and "=" in one_line and not one_line.lstrip().startswith(("{", "[")):
        return one_line
    return ""


def _strip_cookie_prefix(value: str) -> str:
    return re.sub(r"^cookie:\s*", "", value.strip(), flags=re.IGNORECASE)


def _extract_cookie_from_curl(raw: str) -> str:
    match = re.search(r"(?:-H|--header)\s+(['\"])cookie:\s*(.*?)\1", raw, flags=re.IGNORECASE | re.DOTALL)
    if match:
        return " ".join(match.group(2).split())
    return ""


def _extract_unwrangle_reviews(payload: Dict) -> List[Dict]:
    for key in ("reviews", "results", "items", "data"):
        value = payload.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
    return []


def _review_from_unwrangle_item(default_asin: str, item: Dict) -> Review:
    asin = _first_present(item, ["asin", "product_asin", "productAsin"]) or _extract_asin_from_text(
        str(_first_present(item, ["url", "review_url", "product_url", "productUrl"]) or "")
    )
    asin = str(asin or default_asin).upper()
    body = _first_present(
        item,
        ["review_text", "reviewText", "review_body", "reviewBody", "body", "text", "content"],
    ) or ""
    title = _first_present(
        item,
        ["review_title", "reviewTitle", "title", "headline", "review_headline", "reviewSummary"],
    ) or ""
    review_id = _first_present(
        item,
        ["review_id", "reviewId", "id", "review_url", "reviewUrl", "url"],
    ) or _fallback_review_id(asin, title, body, item)
    return Review(
        id=str(review_id),
        asin=asin,
        rating=_parse_rating(_first_present(item, ["rating", "stars", "score", "review_rating", "reviewRating"])),
        body=html_unescape(str(body)),
        title=html_unescape(str(title)),
        date=_string_or_none(_first_present(item, ["date", "review_date", "reviewDate", "published_date"])),
        variant=_string_or_none(_first_present(item, ["variant", "variation", "format", "style"])),
        verified=_parse_bool(_first_present(item, ["verified_purchase", "verifiedPurchase", "verified", "isVerified"])),
        helpful_votes=_parse_int(_first_present(item, ["helpful_count", "helpfulVotes", "helpful", "helpful_votes"])),
    )


def _unwrangle_star_filters(filter_by_stars: str, expand: bool) -> List[str]:
    normalized = "all_stars" if filter_by_stars == "all" else filter_by_stars
    if normalized == "all_stars":
        return list(UNWRANGLE_STAR_FILTERS) if expand else ["all_stars"]
    return {
        "one_star": ["one_star"],
        "two_star": ["two_star"],
        "three_star": ["three_star"],
        "four_star": ["four_star"],
        "five_star": ["five_star"],
        "positive": ["positive"] if not expand else ["four_star", "five_star", "positive"],
        "critical": ["critical"] if not expand else ["one_star", "two_star", "three_star", "critical"],
    }.get(normalized, ["all_stars"])


def _unwrangle_sorts(sort: str, expand: bool) -> List[str]:
    primary = "helpful" if sort == "helpful" else "recent"
    if not expand:
        return [primary]
    return [primary] + [value for value in UNWRANGLE_SORTS if value != primary]


def _unwrangle_country_code(marketplace: str) -> str:
    marketplace = marketplace.strip().lower()
    return {
        "us": "us",
        "usa": "us",
        "uk": "gb",
        "gb": "gb",
    }.get(marketplace, marketplace)


def _review_dedupe_key(review: Review) -> str:
    if review.id:
        return review.id
    return _fallback_review_id(review.asin, review.title, review.body, {"date": review.date, "rating": review.rating})


def _fallback_review_id(asin: str, title: str, body: str, item: Dict) -> str:
    digest = hashlib.sha1(
        json.dumps(
            {
                "asin": asin,
                "title": title,
                "body": body[:500],
                "date": _first_present(item, ["date", "review_date", "reviewDate"]),
                "rating": _first_present(item, ["rating", "stars", "score"]),
            },
            sort_keys=True,
            ensure_ascii=False,
        ).encode("utf-8")
    ).hexdigest()[:16]
    return f"unwrangle-{asin}-{digest}"


def _first_present(item: Dict, names: Sequence[str]):
    for name in names:
        if name in item and item[name] not in (None, ""):
            return item[name]
    return None


def _string_or_none(value) -> Optional[str]:
    return str(value) if value is not None else None


def _redact_token(text: str, token: str) -> str:
    return text.replace(token, "[REDACTED]") if token else text


def _format_unwrangle_error(status_code: int, body: str, token: str) -> str:
    redacted = _redact_token(body, token)
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        return f"Unwrangle request failed with HTTP {status_code}: {redacted}"

    error_code = payload.get("error_code")
    message = payload.get("message") or redacted
    if error_code == "USER_COOKIE_BLOCKED":
        return (
            "Unwrangle rejected the Amazon cookie as blocked after repeated failures. "
            "Export a fresh logged-in amazon.com cookie and pass it with --amazon-cookies-file. "
            f"Original message: {message}"
        )
    if error_code == "NO_SYSTEM_COOKIES_AVAILABLE":
        return (
            "Unwrangle has no system cookies available for this Amazon marketplace right now. "
            "Pass your own Amazon cookie with --amazon-cookies-file or retry later. "
            f"Original message: {message}"
        )
    return f"Unwrangle request failed with HTTP {status_code}: {redacted}"
