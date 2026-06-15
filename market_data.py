from __future__ import annotations

import re
import os
from dataclasses import dataclass, field
from typing import Any

from services.amazon_sandbox import AmazonSandboxMarketStore
from services.amazon_scraper import (
    AmazonProduct,
    AmazonScraper,
    AmazonScraperBlocked,
    AmazonScraperError,
    AmazonScraperUnavailable,
    RobotsDisallowed,
)


SIZE_TOKENS = ("xs", "s", "m", "l", "xl", "2xl", "3xl", "4xl", "small", "medium", "large")
COLOR_TOKENS = (
    "black",
    "white",
    "blue",
    "clear",
    "gray",
    "grey",
    "green",
    "orange",
    "red",
    "yellow",
    "lime",
)


@dataclass(frozen=True)
class MarketFetchResult:
    status: str
    provider: str
    query: str
    observations: list[dict[str, Any]]
    message: str
    rejected_observations: list[dict[str, Any]] = field(default_factory=list)


class LiveMarketDataService:
    """Fetch Amazon-only competitor price observations for the pricing agent."""

    provider_name = "Amazon"

    def __init__(
        self,
        scraper: AmazonScraper | None = None,
        max_observations: int | None = None,
        include_competitor_details: bool | None = None,
        use_sandbox: bool | None = None,
    ):
        self.max_observations = max_observations or self._env_int("QUEST_AMAZON_MAX_COMPETITORS", 12)
        self.use_sandbox = self._sandbox_enabled() if use_sandbox is None else use_sandbox
        self.sandbox_store = (
            AmazonSandboxMarketStore(max_competitors=self.max_observations)
            if self.use_sandbox
            else None
        )
        self.scraper = scraper or AmazonScraper(
            max_competitors=self.max_observations,
            include_competitor_details=include_competitor_details,
        )

    def fetch_for_product(self, sku: str, product: dict[str, Any] | None) -> MarketFetchResult:
        if not product:
            return MarketFetchResult(
                status="catalog_not_found",
                provider=self.provider_name,
                query=sku,
                observations=[],
                message="SKU was not found in the Quest catalog, so Amazon competitor lookup was not run.",
            )

        if self.sandbox_store is not None:
            sandbox_result = self._fetch_from_sandbox(sku, product)
            if sandbox_result is not None:
                return sandbox_result

        try:
            discovery = self.scraper.discover_for_product(sku, product)
        except AmazonScraperUnavailable as exc:
            return self._empty_result("unavailable", sku, str(exc))
        except RobotsDisallowed as exc:
            return self._empty_result("robots_disallowed", sku, str(exc))
        except AmazonScraperBlocked as exc:
            return self._empty_result("verification_required", sku, str(exc))
        except AmazonScraperError as exc:
            return self._empty_result("error", sku, f"Amazon lookup could not complete: {exc}")

        if discovery.quest_listing is None:
            return MarketFetchResult(
                status="amazon_product_not_found",
                provider=self.provider_name,
                query=discovery.query,
                observations=[],
                message="Amazon Product Not Found. No fallback competitor data was used.",
                rejected_observations=discovery.rejected,
            )

        observations: list[dict[str, Any]] = []
        rejected = list(discovery.rejected)
        seen_keys: set[tuple[str, float, str]] = set()
        for candidate in discovery.competitors:
            observation = self._build_observation(candidate, product, discovery.quest_listing)
            key = (
                str(observation.get("asin") or observation.get("source", "")).lower(),
                float(observation.get("price", 0) or 0),
                str(observation.get("title", "")).lower(),
            )
            if key in seen_keys:
                continue
            seen_keys.add(key)
            if observation["comparable"]:
                observations.append(observation)
            else:
                rejected.append(observation)

        observations.sort(key=lambda item: (-item["match_score"], item["normalized_price"]))
        rejected.sort(key=lambda item: (-float(item.get("match_score", 0) or 0), float(item.get("price", 0) or 0)))
        observations = observations[: self.max_observations]
        rejected = rejected[: max(self.max_observations, 8)]

        if observations:
            status = "live"
            message = (
                f"Using {len(observations)} comparable Amazon competitor observations; "
                f"{len(rejected)} Amazon offers were excluded."
            )
        else:
            status = "no_comparable_competitors"
            message = "Quest product was found on Amazon, but no comparable Amazon competitors were found."

        return MarketFetchResult(
            status=status,
            provider=self.provider_name,
            query=discovery.query,
            observations=observations,
            message=message,
            rejected_observations=rejected,
        )

    def _fetch_from_sandbox(self, sku: str, product: dict[str, Any]) -> MarketFetchResult | None:
        if self.sandbox_store is None:
            return None

        record = self.sandbox_store.record_for_sku(sku)
        if record is None:
            return MarketFetchResult(
                status="amazon_product_not_found",
                provider=self.provider_name,
                query=sku,
                observations=[],
                message="Amazon Product Not Found. No fallback competitor data was used.",
                rejected_observations=[],
            )

        quest_listing = self.sandbox_store.quest_listing_for_record(record)
        if quest_listing is None:
            return MarketFetchResult(
                status="amazon_product_not_found",
                provider=self.provider_name,
                query=self.sandbox_store.query_for_record(record),
                observations=[],
                message="Amazon Product Not Found. No fallback competitor data was used.",
                rejected_observations=[],
            )

        observations: list[dict[str, Any]] = []
        rejected: list[dict[str, Any]] = []
        for candidate in self.sandbox_store.competitors_for_record(record):
            observation = self._build_observation(candidate, product, quest_listing)
            if observation["comparable"]:
                observations.append(observation)
            else:
                rejected.append(observation)

        observations.sort(key=lambda item: (-item["match_score"], item["normalized_price"]))
        observations = observations[: self.max_observations]
        rejected = rejected[: max(self.max_observations, 8)]

        if observations:
            status = "live"
            message = (
                f"Using {len(observations)} comparable Amazon competitor observations; "
                f"{len(rejected)} Amazon offers were excluded."
            )
        else:
            status = "no_comparable_competitors"
            message = "Quest product was found on Amazon, but no comparable Amazon competitors were found."

        return MarketFetchResult(
            status=status,
            provider=self.provider_name,
            query=self.sandbox_store.query_for_record(record),
            observations=observations,
            message=message,
            rejected_observations=rejected,
        )

    def _empty_result(self, status: str, query: str, message: str) -> MarketFetchResult:
        return MarketFetchResult(
            status=status,
            provider=self.provider_name,
            query=query,
            observations=[],
            message=message,
            rejected_observations=[],
        )

    @staticmethod
    def _env_int(name: str, default: int) -> int:
        try:
            return int(os.getenv(name, str(default)))
        except ValueError:
            return default

    @staticmethod
    def _sandbox_enabled() -> bool:
        return os.getenv("QUEST_MARKET_DATA_MODE", "sandbox").strip().lower() == "sandbox"

    def _build_observation(
        self,
        candidate: AmazonProduct,
        product: dict[str, Any],
        quest_listing: AmazonProduct,
    ) -> dict[str, Any]:
        price = float(candidate.price or 0)
        package = self._package_info(candidate.title)
        normalized_price = self._normalized_price(price, package, product) if price > 0 else 0
        match_score = self._competitor_match_score(candidate, product)
        exclusion_reason = self._exclusion_reason(candidate, product, package, match_score)

        seller = candidate.seller_name.strip()
        brand = candidate.brand.strip() or self._brand_from_title(candidate.title)
        source = seller or brand or "Amazon"

        return {
            "source": source,
            "brand": brand,
            "seller_name": seller,
            "price": round(price, 2),
            "normalized_price": round(normalized_price, 2),
            "normalized_uom": product.get("uom", "EA"),
            "package_quantity": package["quantity"],
            "package_type": package["type"],
            "package_confidence": package["confidence"],
            "stock": candidate.availability or "Available",
            "availability": candidate.availability or "Available",
            "freshness_hours": 0,
            "match_score": match_score,
            "title": candidate.title,
            "offer_sku": candidate.asin,
            "asin": candidate.asin,
            "image": candidate.image_url,
            "link": candidate.url,
            "provider": self.provider_name,
            "quest_amazon_asin": quest_listing.asin,
            "quest_amazon_url": quest_listing.url,
            "comparable": exclusion_reason is None,
            "exclusion_reason": exclusion_reason,
        }

    @staticmethod
    def _brand_from_title(title: str) -> str:
        words = re.findall(r"[A-Za-z0-9&.-]+", title)
        return " ".join(words[:2]) if words else ""

    def _normalized_price(self, price: float, package: dict[str, Any], product: dict[str, Any]) -> float:
        expected = self._expected_package(product)
        offer_qty = max(float(package["quantity"]), 1.0)
        expected_qty = max(float(expected["quantity"]), 1.0)
        expected_uom = str(product.get("uom", "EA")).upper()

        if expected_uom == "EA":
            return price / offer_qty
        if expected_uom in {"CS", "CASE"}:
            return price * (expected_qty / offer_qty)
        return price

    def _exclusion_reason(
        self,
        candidate: AmazonProduct,
        product: dict[str, Any],
        package: dict[str, Any],
        match_score: float,
    ) -> str | None:
        if candidate.price is None or candidate.price <= 0:
            return "Amazon offer did not expose a usable price."
        if match_score < 0.55:
            return "Low Amazon competitor relevance score."

        mismatch = self._attribute_mismatch(product, candidate.title)
        if mismatch:
            return mismatch

        expected = self._expected_package(product)
        if expected["type"] == "case" and expected["quantity"] > 1 and package["confidence"] == "unknown":
            return "Package quantity could not be normalized to Quest case UOM."

        if str(candidate.availability).lower() in {"out of stock", "currently unavailable"}:
            return "Amazon offer is not currently available."

        return None

    @staticmethod
    def _expected_package(product: dict[str, Any]) -> dict[str, Any]:
        title = str(product.get("product", ""))
        detected = LiveMarketDataService._package_info(title)
        uom = str(product.get("uom", "EA")).upper()
        if uom in {"CS", "CASE"}:
            detected["type"] = "case"
            if detected["confidence"] == "unknown":
                detected["confidence"] = "uom"
        return detected

    @staticmethod
    def _package_info(title: str) -> dict[str, Any]:
        text = title.lower()
        patterns = [
            (r"(?:case|cs)\s*(?:of|pack)?\s*(\d{1,4})", "case"),
            (r"(\d{1,4})\s*(?:per|/)\s*(?:case|cs)", "case"),
            (r"(?:box|bx)\s*(?:of)?\s*(\d{1,4})", "box"),
            (r"(\d{1,4})\s*(?:per|/)\s*(?:box|bx)", "box"),
            (r"(?:pack|pk)\s*(?:of)?\s*(\d{1,4})", "pack"),
            (r"(\d{1,4})\s*[- ]?(?:pack|pk)\b", "pack"),
            (r"(\d{1,4})\s*(?:pair|pairs)\b", "pair"),
        ]
        for pattern, package_type in patterns:
            match = re.search(pattern, text)
            if match:
                quantity = int(match.group(1))
                return {
                    "quantity": max(quantity, 1),
                    "type": package_type,
                    "confidence": "title",
                }
        if "case" in text:
            return {"quantity": 1, "type": "case", "confidence": "label"}
        if "box" in text:
            return {"quantity": 1, "type": "box", "confidence": "label"}
        if "pair" in text:
            return {"quantity": 1, "type": "pair", "confidence": "label"}
        return {"quantity": 1, "type": "each", "confidence": "unknown"}

    @staticmethod
    def _attribute_mismatch(product: dict[str, Any], offer_title: str) -> str | None:
        product_text = str(product.get("product", "")).lower()
        offer_text = offer_title.lower()

        product_dim = LiveMarketDataService._first_dimension(product_text)
        offer_dim = LiveMarketDataService._first_dimension(offer_text)
        if product_dim and offer_dim and product_dim != offer_dim:
            return f"Dimension mismatch: expected {product_dim}, found {offer_dim}."

        product_size = LiveMarketDataService._first_token(product_text, SIZE_TOKENS)
        offer_size = LiveMarketDataService._first_token(offer_text, SIZE_TOKENS)
        if product_size and offer_size and product_size != offer_size:
            return f"Size mismatch: expected {product_size}, found {offer_size}."

        product_color = LiveMarketDataService._first_token(product_text, COLOR_TOKENS)
        offer_color = LiveMarketDataService._first_token(offer_text, COLOR_TOKENS)
        if product_color and offer_color and product_color != offer_color:
            return f"Color mismatch: expected {product_color}, found {offer_color}."

        return None

    @staticmethod
    def _first_dimension(text: str) -> str:
        match = re.search(r"\b\d+(?:\.\d+)?\s*x\s*\d+(?:\.\d+)?(?:\s*x\s*\d+(?:\.\d+)?)?\b", text)
        return re.sub(r"\s+", "", match.group(0)) if match else ""

    @staticmethod
    def _first_token(text: str, options: tuple[str, ...]) -> str:
        for token in options:
            if re.search(rf"\b{re.escape(token)}\b", text):
                return token
        return ""

    @staticmethod
    def _competitor_match_score(candidate: AmazonProduct, product: dict[str, Any]) -> float:
        product_tokens = LiveMarketDataService._normalized_tokens(product.get("product", ""))
        category_tokens = LiveMarketDataService._normalized_tokens(product.get("category", ""))
        offer_tokens = LiveMarketDataService._normalized_tokens(candidate.title)
        if not offer_tokens:
            return 0.0

        title_overlap = len(product_tokens & offer_tokens) / max(len(product_tokens), 1)
        category_overlap = len(category_tokens & offer_tokens) / max(len(category_tokens), 1) if category_tokens else 0
        score = 0.45 + min(0.28, title_overlap * 0.28) + min(0.16, category_overlap * 0.16)
        if candidate.price and candidate.price > 0:
            score += 0.05
        if candidate.sponsored:
            score += 0.02
        if str(product.get("brand", "")).lower() in candidate.title.lower():
            score += 0.04
        return round(min(score, 0.98), 2)

    @staticmethod
    def _normalized_tokens(value: Any) -> set[str]:
        stop = {
            "the",
            "and",
            "with",
            "for",
            "from",
            "series",
            "safety",
            "product",
            "products",
            "quest",
        }
        text = str(value or "").lower().replace("&", " and ")
        return {token for token in re.findall(r"[a-z0-9]+", text) if len(token) >= 4 and token not in stop}
