from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from services.amazon_scraper import AmazonProduct


class AmazonSandboxMarketStore:
    """Loads the pre-fetched Amazon market snapshot used for deterministic demos."""

    def __init__(self, path: str | Path | None = None, max_competitors: int = 12):
        base_dir = Path(__file__).resolve().parents[1]
        configured_path = path or os.getenv("QUEST_AMAZON_SANDBOX_FILE") or "data/amazon_sandbox_market.json"
        candidate = Path(configured_path)
        self.path = candidate if candidate.is_absolute() else base_dir / candidate
        self.max_competitors = max_competitors
        self._payload: dict[str, Any] | None = None

    def record_for_sku(self, sku: str) -> dict[str, Any] | None:
        payload = self._load()
        products = payload.get("products", {})
        if isinstance(products, dict):
            return products.get(str(sku))
        return None

    def query_for_record(self, record: dict[str, Any]) -> str:
        return str(record.get("query") or record.get("sku") or "")

    def quest_listing_for_record(self, record: dict[str, Any]) -> AmazonProduct | None:
        listing = record.get("quest_listing")
        if not isinstance(listing, dict):
            return None
        return self._amazon_product_from_row(listing)

    def competitors_for_record(self, record: dict[str, Any]) -> list[AmazonProduct]:
        rows = record.get("competitors") or []
        if not isinstance(rows, list):
            return []
        return [self._amazon_product_from_row(row) for row in rows[: self.max_competitors] if isinstance(row, dict)]

    def _load(self) -> dict[str, Any]:
        if self._payload is None:
            with self.path.open("r", encoding="utf-8") as handle:
                self._payload = json.load(handle)
        return self._payload

    @staticmethod
    def _amazon_product_from_row(row: dict[str, Any]) -> AmazonProduct:
        return AmazonProduct(
            title=str(row.get("title", "")),
            price=float(row["price"]) if row.get("price") not in (None, "") else None,
            availability=str(row.get("availability") or row.get("stock") or "Available"),
            asin=str(row.get("asin", "")),
            url=str(row.get("url") or row.get("link") or ""),
            image_url=str(row.get("image_url") or row.get("image") or ""),
            brand=str(row.get("brand", "")),
            package_quantity=int(row.get("package_quantity") or 1),
            seller_name=str(row.get("seller_name", "")),
            sponsored=bool(row.get("sponsored", False)),
            source_area=str(row.get("source_area", "sandbox")),
        )
