from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, Iterable, List

from .models import Review


@dataclass(frozen=True)
class ReviewCacheStats:
    hits: int = 0
    misses: int = 0
    writes: int = 0
    cache_dir: str = ""


class CachedReviewProvider:
    def __init__(
        self,
        provider,
        cache_dir: str = ".cache/amazon_agent/reviews",
        refresh: bool = False,
        progress=None,
    ) -> None:
        self.provider = provider
        self.cache_dir = Path(cache_dir)
        self.refresh = refresh
        self.progress = progress
        self.last_cache_stats = ReviewCacheStats(cache_dir=str(self.cache_dir))

    def fetch_reviews(
        self,
        asins: Iterable[str],
        marketplace: str = "US",
        max_reviews_per_product: int = 100,
        sort: str = "recent",
        filter_by_stars: str = "all",
    ) -> List[Review]:
        asins = [asin.strip().upper() for asin in asins if asin.strip()]
        request_all = max_reviews_per_product <= 0
        reviews_by_asin: Dict[str, List[Review]] = {}
        missing_asins: List[str] = []
        hits = 0

        for asin in asins:
            cached_reviews = [] if self.refresh else self._load(asin, marketplace, sort, filter_by_stars)
            cache_complete = self._load_meta(asin, marketplace, sort, filter_by_stars).get("complete", False)
            cache_covers_request = (
                bool(cached_reviews) and cache_complete if request_all else len(cached_reviews) >= max_reviews_per_product
            )
            if cache_covers_request:
                reviews_by_asin[asin] = cached_reviews if request_all else cached_reviews[:max_reviews_per_product]
                hits += 1
                if self.progress:
                    self.progress.info(f"Cache hit for {asin}: {len(cached_reviews)} reviews available.")
            else:
                missing_asins.append(asin)
                if self.progress:
                    if self.refresh:
                        self.progress.info(f"Cache refresh requested for {asin}.")
                    else:
                        need_label = "complete cache" if request_all else str(max_reviews_per_product)
                        self.progress.info(
                            f"Cache miss for {asin}: {len(cached_reviews)} cached, "
                            f"need {need_label}."
                        )

        writes = 0
        if missing_asins:
            if self.progress:
                self.progress.info(f"Fetching {len(missing_asins)} ASIN(s) not covered by cache: {missing_asins}.")
            fetched_reviews = self._fetch_from_provider(
                missing_asins,
                marketplace=marketplace,
                max_reviews_per_product=max_reviews_per_product,
                sort=sort,
                filter_by_stars=filter_by_stars,
            )
            grouped = _group_by_asin(fetched_reviews)
            for asin in missing_asins:
                asin_reviews = grouped.get(asin, [])
                reviews_by_asin[asin] = asin_reviews if request_all else asin_reviews[:max_reviews_per_product]
                complete = request_all or len(asin_reviews) < max_reviews_per_product
                self._save(asin, marketplace, sort, filter_by_stars, asin_reviews, complete=complete)
                writes += 1
                if self.progress:
                    self.progress.info(f"Saved {len(asin_reviews)} reviews for {asin} into cache.")

        self.last_cache_stats = ReviewCacheStats(
            hits=hits,
            misses=len(missing_asins),
            writes=writes,
            cache_dir=str(self.cache_dir),
        )
        if self.progress:
            self.progress.info(
                f"Cache summary: hits={hits}, misses={len(missing_asins)}, writes={writes}, dir={self.cache_dir}."
            )
        return [review for asin in asins for review in reviews_by_asin.get(asin, [])]

    def _fetch_from_provider(
        self,
        asins: List[str],
        marketplace: str,
        max_reviews_per_product: int,
        sort: str,
        filter_by_stars: str,
    ) -> List[Review]:
        try:
            return self.provider.fetch_reviews(
                asins,
                marketplace=marketplace,
                max_reviews_per_product=max_reviews_per_product,
                sort=sort,
                filter_by_stars=filter_by_stars,
            )
        except TypeError:
            return self.provider.fetch_reviews(
                asins,
                marketplace=marketplace,
                max_reviews_per_product=max_reviews_per_product,
            )

    def _path(self, asin: str, marketplace: str, sort: str, filter_by_stars: str) -> Path:
        filename = f"{_safe_token(sort)}_{_safe_token(filter_by_stars)}.jsonl"
        return self.cache_dir / _safe_token(marketplace.upper()) / _safe_token(asin.upper()) / filename

    def _meta_path(self, asin: str, marketplace: str, sort: str, filter_by_stars: str) -> Path:
        return self._path(asin, marketplace, sort, filter_by_stars).with_suffix(".meta.json")

    def _load(self, asin: str, marketplace: str, sort: str, filter_by_stars: str) -> List[Review]:
        path = self._path(asin, marketplace, sort, filter_by_stars)
        if not path.exists():
            return []
        reviews: List[Review] = []
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                reviews.append(_review_from_json(json.loads(line)))
        return reviews

    def _save(
        self,
        asin: str,
        marketplace: str,
        sort: str,
        filter_by_stars: str,
        reviews: List[Review],
        complete: bool,
    ) -> None:
        path = self._path(asin, marketplace, sort, filter_by_stars)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as handle:
            for review in reviews:
                handle.write(json.dumps(asdict(review), ensure_ascii=False, sort_keys=True))
                handle.write("\n")
        self._save_meta(asin, marketplace, sort, filter_by_stars, {"complete": complete, "count": len(reviews)})

    def _load_meta(self, asin: str, marketplace: str, sort: str, filter_by_stars: str) -> Dict:
        path = self._meta_path(asin, marketplace, sort, filter_by_stars)
        if not path.exists():
            return {}
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)

    def _save_meta(self, asin: str, marketplace: str, sort: str, filter_by_stars: str, data: Dict) -> None:
        path = self._meta_path(asin, marketplace, sort, filter_by_stars)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")


def _review_from_json(data: Dict) -> Review:
    return Review(
        id=str(data["id"]),
        asin=str(data["asin"]),
        rating=float(data["rating"]),
        body=str(data["body"]),
        title=str(data.get("title", "")),
        date=data.get("date"),
        variant=data.get("variant"),
        verified=data.get("verified"),
        helpful_votes=int(data.get("helpful_votes", 0)),
    )


def _group_by_asin(reviews: Iterable[Review]) -> Dict[str, List[Review]]:
    grouped: Dict[str, List[Review]] = defaultdict(list)
    for review in reviews:
        grouped[review.asin.upper()].append(review)
    return dict(grouped)


def _safe_token(value: str) -> str:
    token = re.sub(r"[^A-Za-z0-9_.-]+", "_", value.strip())
    return token or "unknown"
