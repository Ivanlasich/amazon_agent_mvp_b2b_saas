from __future__ import annotations

import hashlib
import html
import json
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Dict, Iterable, List, Optional, Sequence

from .models import Review


class WootReviewProvider:
    """Fetch Amazon review JSON exposed through Woot's review endpoint."""

    def __init__(
        self,
        base_url: str = "https://www.woot.com/review/Reviews",
        request_delay_seconds: float = 0.1,
        expand_star_filters: bool = True,
        include_helpful_sort: bool = True,
        max_sort_values: Optional[Sequence[int]] = None,
        progress=None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.request_delay_seconds = request_delay_seconds
        self.expand_star_filters = expand_star_filters
        self.include_helpful_sort = include_helpful_sort
        self.max_sort_values = list(max_sort_values or [0, 1, 2, 3])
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
            asin_reviews = self._fetch_asin(
                asin,
                max_reviews_per_product=max_reviews_per_product,
                sort=sort,
                filter_by_stars=filter_by_stars,
            )
            reviews.extend(asin_reviews)
        return reviews

    def _fetch_asin(
        self,
        asin: str,
        max_reviews_per_product: int,
        sort: str,
        filter_by_stars: str,
    ) -> List[Review]:
        use_max_mode = max_reviews_per_product <= 0
        filters = _woot_filters(filter_by_stars, expand=self.expand_star_filters and use_max_mode)
        sorts = _woot_sorts(
            sort,
            include_helpful=self.include_helpful_sort and use_max_mode,
            max_sort_values=self.max_sort_values if self.include_helpful_sort and use_max_mode else None,
        )
        reviews_by_id: Dict[str, Review] = {}

        for filter_value in filters:
            for sort_value in sorts:
                sequence_reviews = self._fetch_asin_sequence(asin, max_reviews_per_product, filter_value, sort_value)
                before = len(reviews_by_id)
                for review in sequence_reviews:
                    reviews_by_id.setdefault(review.id, review)
                    if max_reviews_per_product > 0 and len(reviews_by_id) >= max_reviews_per_product:
                        return list(reviews_by_id.values())
                if self.progress:
                    self.progress.info(
                        f"Woot combo completed for {asin}: filter={filter_value}, sort={sort_value}, "
                        f"fetched={len(sequence_reviews)}, new={len(reviews_by_id) - before}, "
                        f"unique_total={len(reviews_by_id)}."
                    )

        all_reviews = list(reviews_by_id.values())
        if self.progress:
            self.progress.info(f"Woot completed {asin}: {len(all_reviews)} unique reviews.")
        return all_reviews

    def _fetch_asin_sequence(
        self,
        asin: str,
        max_reviews_per_product: int,
        filter_value: Optional[int],
        sort_value: int,
    ) -> List[Review]:
        sequence_reviews: List[Review] = []
        paging_next: Optional[str] = None
        seen_tokens = set()
        page = 0

        while True:
            page += 1
            payload = self._request_page(asin, paging_next, filter_value=filter_value, sort_value=sort_value)
            page_reviews = payload.get("Reviews") or []
            if not page_reviews:
                if self.progress:
                    self.progress.info(
                        f"Woot returned no reviews for {asin} filter={filter_value} sort={sort_value} "
                        f"on page {page}; stopping."
                    )
                break

            for index, item in enumerate(page_reviews):
                sequence_reviews.append(_review_from_woot_item(asin, item, page=page, index=index))
                if max_reviews_per_product > 0 and len(sequence_reviews) >= max_reviews_per_product:
                    if self.progress:
                        self.progress.info(
                            f"Woot fetched {len(sequence_reviews)} reviews for {asin}; requested limit reached."
                        )
                    return sequence_reviews

            if self.progress and (page == 1 or page % 25 == 0):
                self.progress.info(
                    f"Woot fetched {len(sequence_reviews)} reviews for {asin} "
                    f"filter={filter_value} sort={sort_value} after {page} page(s)."
                )

            next_token = payload.get("PagingNext")
            if not next_token or next_token in seen_tokens:
                break
            seen_tokens.add(next_token)
            paging_next = str(next_token)
            if self.request_delay_seconds:
                time.sleep(self.request_delay_seconds)

        return sequence_reviews

    def _request_page(
        self,
        asin: str,
        paging_next: Optional[str],
        filter_value: Optional[int] = None,
        sort_value: int = 0,
    ) -> Dict:
        url = f"{self.base_url}/{urllib.parse.quote(asin)}"
        params: Dict[str, object] = {
            "filter": filter_value if filter_value is not None else 0,
            "isVerified": "false",
            "sort": sort_value,
        }
        if filter_value is not None:
            params["filter"] = filter_value
        if paging_next:
            params["pagingNext"] = paging_next
        else:
            params["page"] = 1
        url = f"{url}?{urllib.parse.urlencode(params)}"
        request = urllib.request.Request(
            url,
            headers={
                "Accept": "application/json, text/javascript, */*; q=0.01",
                "User-Agent": "Mozilla/5.0",
                "X-Requested-With": "XMLHttpRequest",
                "Referer": f"https://www.woot.com/review/{asin}",
            },
        )
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.loads(response.read().decode("utf-8"))


def _review_from_woot_item(asin: str, item: Dict, page: int, index: int) -> Review:
    title = html.unescape(str(item.get("Title") or "")).strip()
    body = html.unescape(str(item.get("Text") or "")).strip()
    date = _extract_iso_date(str(item.get("OriginDescription") or ""))
    review_hash = hashlib.sha1(
        json.dumps(
            {
                "asin": asin,
                "title": title,
                "body": body,
                "date": date,
                "author": item.get("Author"),
                "rating": item.get("OverallRating"),
            },
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()[:16]
    return Review(
        id=str(item.get("Id") or f"woot-{asin}-{review_hash}"),
        asin=asin,
        rating=float(item.get("OverallRating") or 0.0),
        body=body,
        title=title,
        date=date,
        variant=str(item.get("Variant") or "") or None,
        verified=bool(item.get("IsVerifiedPurchase")) if item.get("IsVerifiedPurchase") is not None else None,
        helpful_votes=int(item.get("HelpfulVotes") or 0),
    )


def _extract_iso_date(origin_description: str) -> Optional[str]:
    match = re.search(r" on ([A-Za-z]+ \d{1,2}, \d{4})", origin_description)
    if not match:
        return None
    try:
        return datetime.strptime(match.group(1), "%B %d, %Y").date().isoformat()
    except ValueError:
        return None


def _woot_filters(filter_by_stars: str, expand: bool) -> List[Optional[int]]:
    if filter_by_stars in {"all", "all_stars"}:
        return [0, 1, 2, 3, 4, 5] if expand else [0]
    return {
        "one_star": [1],
        "two_star": [2],
        "three_star": [3],
        "four_star": [4],
        "five_star": [5],
        "critical": [1, 2, 3],
        "positive": [4, 5],
    }.get(filter_by_stars, [None])


def _woot_sorts(sort: str, include_helpful: bool, max_sort_values: Optional[Sequence[int]] = None) -> List[int]:
    primary = 1 if sort == "helpful" else 0
    if max_sort_values:
        ordered = [primary] + [value for value in max_sort_values if value != primary]
        return _unique_ints(ordered)
    if not include_helpful:
        return [primary]
    return [primary, 1 - primary]


def _unique_ints(values: Sequence[int]) -> List[int]:
    seen = set()
    unique = []
    for value in values:
        int_value = int(value)
        if int_value not in seen:
            seen.add(int_value)
            unique.append(int_value)
    return unique
