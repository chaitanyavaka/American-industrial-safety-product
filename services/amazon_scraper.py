from __future__ import annotations

import os
import re
import time
import urllib.parse
import urllib.robotparser
from dataclasses import dataclass, field
from typing import Any


class AmazonScraperError(RuntimeError):
    """Base exception for expected Amazon lookup failures."""


class AmazonScraperUnavailable(AmazonScraperError):
    """Raised when Playwright or its browser runtime is unavailable."""


class AmazonScraperBlocked(AmazonScraperError):
    """Raised when Amazon asks for manual verification."""


class RobotsDisallowed(AmazonScraperError):
    """Raised when robots.txt disallows the requested Amazon path."""


@dataclass(frozen=True)
class AmazonProduct:
    title: str
    price: float | None
    availability: str
    asin: str
    url: str
    image_url: str = ""
    brand: str = ""
    package_quantity: int = 1
    seller_name: str = ""
    sponsored: bool = False
    source_area: str = "search"


@dataclass(frozen=True)
class AmazonDiscoveryResult:
    query: str
    quest_listing: AmazonProduct | None
    competitors: list[AmazonProduct]
    rejected: list[dict[str, Any]] = field(default_factory=list)


class AmazonScraper:
    """Responsible Playwright scraper for Amazon-only market discovery."""

    provider_name = "Amazon"

    def __init__(
        self,
        base_url: str | None = None,
        headless: bool | None = None,
        timeout_ms: int | None = None,
        request_delay_seconds: float | None = None,
        retry_limit: int | None = None,
        max_pages: int | None = None,
        max_competitors: int | None = None,
        include_competitor_details: bool | None = None,
        respect_robots: bool | None = None,
    ):
        self.base_url = (base_url or os.getenv("QUEST_AMAZON_BASE_URL") or "https://www.amazon.com").rstrip("/")
        self.headless = self._env_bool("QUEST_AMAZON_HEADLESS", True) if headless is None else headless
        self.timeout_ms = timeout_ms or self._env_int("QUEST_AMAZON_TIMEOUT_MS", 8000)
        self.request_delay_seconds = (
            request_delay_seconds
            if request_delay_seconds is not None
            else self._env_float("QUEST_AMAZON_REQUEST_DELAY_SECONDS", 0.4)
        )
        self.retry_limit = retry_limit or self._env_int("QUEST_AMAZON_RETRY_LIMIT", 1)
        self.max_pages = max_pages or self._env_int("QUEST_AMAZON_MAX_PAGES", 1)
        self.max_competitors = max_competitors or self._env_int("QUEST_AMAZON_MAX_COMPETITORS", 12)
        self.include_competitor_details = (
            self._env_bool("QUEST_AMAZON_ENRICH_COMPETITOR_DETAILS", False)
            if include_competitor_details is None
            else include_competitor_details
        )
        self.respect_robots = (
            self._env_bool("QUEST_AMAZON_RESPECT_ROBOTS", True) if respect_robots is None else respect_robots
        )
        self._robots: urllib.robotparser.RobotFileParser | None = None

    def discover_for_product(self, sku: str, product: dict[str, Any]) -> AmazonDiscoveryResult:
        queries = self._quest_listing_queries(sku, product)
        if not queries:
            return AmazonDiscoveryResult(query=sku, quest_listing=None, competitors=[])

        with self._playwright() as playwright:
            try:
                browser = playwright.chromium.launch(headless=self.headless)
            except self._playwright_error as exc:
                raise AmazonScraperUnavailable(
                    "Playwright Chromium is not installed. Run `python -m playwright install chromium`."
                ) from exc
            try:
                context = browser.new_context()
                page = context.new_page()
                page.set_default_timeout(self.timeout_ms)

                rejected: list[dict[str, Any]] = []
                quest_listing = None
                used_query = queries[0]
                for query in queries:
                    used_query = query
                    results = self._search(page, query, max_pages=self.max_pages)
                    quest_listing, query_rejected = self._select_quest_listing(results, sku, product)
                    rejected.extend(query_rejected)
                    if quest_listing is not None:
                        break

                if quest_listing is None:
                    return AmazonDiscoveryResult(
                        query=" | ".join(queries),
                        quest_listing=None,
                        competitors=[],
                        rejected=rejected,
                    )

                competitor_query = self._competitor_query(product)
                competitor_rows = self._search(page, competitor_query, max_pages=self.max_pages)
                competitor_rows.extend(self._related_products_from_listing(page, quest_listing.url))
                competitors = self._dedupe_products(
                    [
                        row
                        for row in competitor_rows
                        if not self._same_listing(row, quest_listing)
                        and not self._looks_like_exact_quest_listing(row, sku, product)
                    ]
                )
                enriched = (
                    self._enrich_competitors(page, competitors[: self.max_competitors])
                    if self.include_competitor_details
                    else competitors[: self.max_competitors]
                )
                return AmazonDiscoveryResult(
                    query=f"{used_query} -> {competitor_query}",
                    quest_listing=quest_listing,
                    competitors=enriched,
                    rejected=rejected,
                )
            finally:
                browser.close()

    def _playwright(self):
        try:
            from playwright.sync_api import Error as PlaywrightError
            from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise AmazonScraperUnavailable(
                "Playwright is not installed. Install project dependencies and run `python -m playwright install chromium`."
            ) from exc

        self._playwright_error = PlaywrightError
        self._playwright_timeout_error = PlaywrightTimeoutError
        return sync_playwright()

    def _search(self, page: Any, query: str, max_pages: int) -> list[AmazonProduct]:
        products: list[AmazonProduct] = []
        for page_number in range(1, max_pages + 1):
            search_url = f"{self.base_url}/s?{urllib.parse.urlencode({'k': query, 'page': page_number})}"
            self._goto(page, search_url)
            products.extend(self._parse_search_results(page))
        return self._dedupe_products(products)

    def _related_products_from_listing(self, page: Any, url: str) -> list[AmazonProduct]:
        self._goto(page, url)
        products: list[AmazonProduct] = []
        for locator in page.locator("div[data-asin], li[data-asin]").all()[:30]:
            asin = (locator.get_attribute("data-asin") or "").strip()
            if not asin:
                continue
            title = self._first_text(
                locator,
                [
                    "span.a-size-base-plus",
                    "span.a-size-medium",
                    "span.a-truncate-full",
                    "a.a-link-normal",
                ],
            )
            href = self._first_attribute(locator, ["a.a-link-normal"], "href")
            if not title or not href:
                continue
            products.append(
                AmazonProduct(
                    title=title,
                    price=self._price_from_text(self._first_text(locator, [".a-price .a-offscreen", ".a-color-price"])),
                    availability="Available",
                    asin=asin,
                    url=self._absolute_url(href),
                    image_url=self._first_attribute(locator, ["img"], "src"),
                    package_quantity=self._package_quantity(title),
                    source_area="related",
                )
            )
        return self._dedupe_products(products)

    def _parse_search_results(self, page: Any) -> list[AmazonProduct]:
        self._raise_if_blocked(page)
        products: list[AmazonProduct] = []
        cards = page.locator("div[data-component-type='s-search-result'][data-asin]").all()
        for card in cards:
            asin = (card.get_attribute("data-asin") or "").strip()
            if not asin:
                continue
            title = self._first_text(card, ["h2 span", "h2 a span", "a.a-link-normal span"])
            if not title:
                continue
            href = self._first_attribute(card, ["h2 a", "a.a-link-normal"], "href")
            products.append(
                AmazonProduct(
                    title=title,
                    price=self._price_from_text(self._first_text(card, [".a-price .a-offscreen", ".a-color-price"])),
                    availability=self._availability_from_text(card.inner_text(timeout=1000)),
                    asin=asin,
                    url=self._absolute_url(href) if href else f"{self.base_url}/dp/{asin}",
                    image_url=self._first_attribute(card, ["img.s-image", "img"], "src"),
                    brand=self._brand_from_title(title),
                    package_quantity=self._package_quantity(title),
                    sponsored="sponsored" in card.inner_text(timeout=1000).lower(),
                    source_area="search",
                )
            )
        return products

    def _enrich_competitors(self, page: Any, products: list[AmazonProduct]) -> list[AmazonProduct]:
        enriched: list[AmazonProduct] = []
        for product in products:
            if len(enriched) >= self.max_competitors:
                break
            try:
                enriched.append(self._enrich_product(page, product))
            except AmazonScraperBlocked:
                raise
            except AmazonScraperError:
                enriched.append(product)
        return enriched

    def _enrich_product(self, page: Any, product: AmazonProduct) -> AmazonProduct:
        self._goto(page, product.url)
        title = self._text_or_default(page, "#productTitle", product.title)
        brand = self._brand_from_detail(page) or product.brand or self._brand_from_title(title)
        price = self._price_from_text(
            self._first_page_text(
                page,
                [
                    "#corePrice_feature_div .a-offscreen",
                    "#priceblock_ourprice",
                    "#priceblock_dealprice",
                    ".a-price .a-offscreen",
                ],
            )
        )
        availability = self._text_or_default(page, "#availability", product.availability or "Available")
        seller_name = self._first_page_text(page, ["#merchant-info", "#sellerProfileTriggerId", "#tabular-buybox-truncate-1"])
        image_url = self._first_page_attribute(page, ["#landingImage", "#imgTagWrapperId img"], "src") or product.image_url
        return AmazonProduct(
            title=title,
            price=price if price is not None else product.price,
            availability=availability,
            asin=product.asin,
            url=product.url,
            image_url=image_url,
            brand=brand,
            package_quantity=self._package_quantity(title),
            seller_name=seller_name,
            sponsored=product.sponsored,
            source_area=product.source_area,
        )

    def _goto(self, page: Any, url: str) -> None:
        self._assert_allowed(url)
        last_error: Exception | None = None
        for attempt in range(self.retry_limit + 1):
            if self.request_delay_seconds > 0:
                time.sleep(self.request_delay_seconds)
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=self.timeout_ms)
                self._raise_if_blocked(page)
                return
            except (self._playwright_timeout_error, self._playwright_error) as exc:
                last_error = exc
                if attempt >= self.retry_limit:
                    break
        raise AmazonScraperError(f"Amazon page load failed for {url}: {last_error}")

    def _assert_allowed(self, url: str) -> None:
        if not self.respect_robots:
            return
        parsed = urllib.parse.urlparse(url)
        robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
        if self._robots is None:
            parser = urllib.robotparser.RobotFileParser()
            parser.set_url(robots_url)
            try:
                parser.read()
            except OSError:
                self._robots = parser
                return
            self._robots = parser
        if self._robots.default_entry is None and not self._robots.entries:
            return
        if not self._robots.can_fetch("*", url):
            raise RobotsDisallowed(f"Amazon robots.txt disallows {urllib.parse.urlparse(url).path}")

    def _raise_if_blocked(self, page: Any) -> None:
        text = ""
        try:
            text = page.locator("body").inner_text(timeout=1000).lower()
        except Exception:
            return
        blocked_markers = (
            "enter the characters you see below",
            "robot check",
            "sorry, we just need to make sure you're not a robot",
            "captcha",
        )
        if any(marker in text for marker in blocked_markers):
            raise AmazonScraperBlocked("Amazon requested manual verification; lookup stopped without bypass attempts.")

    def _select_quest_listing(
        self,
        results: list[AmazonProduct],
        sku: str,
        product: dict[str, Any],
    ) -> tuple[AmazonProduct | None, list[dict[str, Any]]]:
        scored = [(self._quest_listing_score(row, sku, product), row) for row in results]
        scored.sort(key=lambda item: item[0], reverse=True)
        rejected = [
            {
                "source": "Amazon",
                "title": row.title,
                "price": row.price,
                "asin": row.asin,
                "link": row.url,
                "match_score": round(score, 2),
                "exclusion_reason": "Amazon search result did not verify the Quest catalog SKU, MPN, brand, title, and package.",
                "provider": self.provider_name,
                "comparable": False,
            }
            for score, row in scored[:8]
            if score < 0.78
        ]
        if scored and scored[0][0] >= 0.78:
            return scored[0][1], rejected
        return None, rejected

    def _quest_listing_score(self, row: AmazonProduct, sku: str, product: dict[str, Any]) -> float:
        text = self._normalize(f"{row.title} {row.brand} {row.asin}")
        sku_norm = self._normalize(sku)
        mpn_norm = self._normalize(product.get("mpn", ""))
        brand_norm = self._normalize(product.get("brand", ""))
        product_tokens = self._token_set(product.get("product", ""))
        row_tokens = self._token_set(row.title)

        score = 0.0
        if sku_norm and sku_norm in text:
            score += 0.28
        if mpn_norm and mpn_norm in text:
            score += 0.32
        if brand_norm and brand_norm in text:
            score += 0.16
        if product_tokens:
            score += min(0.2, len(product_tokens & row_tokens) / len(product_tokens) * 0.2)
        if self._package_quantity(row.title) == self._expected_package_quantity(product):
            score += 0.04
        return round(min(score, 0.98), 2)

    def _looks_like_exact_quest_listing(self, row: AmazonProduct, sku: str, product: dict[str, Any]) -> bool:
        return self._quest_listing_score(row, sku, product) >= 0.78

    @staticmethod
    def _same_listing(left: AmazonProduct, right: AmazonProduct) -> bool:
        return bool(left.asin and right.asin and left.asin == right.asin) or left.url == right.url

    def _quest_listing_queries(self, sku: str, product: dict[str, Any]) -> list[str]:
        candidates = [
            " ".join(str(part).strip() for part in [product.get("mpn"), product.get("brand"), product.get("product")] if str(part).strip()),
            " ".join(str(part).strip() for part in [sku, product.get("brand"), product.get("product")] if str(part).strip()),
            " ".join(str(part).strip() for part in [product.get("brand"), product.get("product")] if str(part).strip()),
        ]
        return [query for index, query in enumerate(candidates) if query and query not in candidates[:index]]

    def _competitor_query(self, product: dict[str, Any]) -> str:
        title_tokens = [
            token
            for token in re.findall(r"[A-Za-z0-9]+", str(product.get("product", "")))
            if len(token) >= 4 and token.lower() not in {"with", "and", "the", "for", "series"}
        ]
        selected = " ".join(title_tokens[:6])
        category = str(product.get("category", "")).strip()
        return " ".join(part for part in [category, selected] if part).strip() or str(product.get("product", "")).strip()

    @staticmethod
    def _dedupe_products(products: list[AmazonProduct]) -> list[AmazonProduct]:
        seen: set[tuple[str, str]] = set()
        unique: list[AmazonProduct] = []
        for product in products:
            key = (product.asin.lower(), product.url.lower() or product.title.lower())
            if key in seen:
                continue
            seen.add(key)
            unique.append(product)
        return unique

    def _absolute_url(self, href: str) -> str:
        if not href:
            return ""
        return urllib.parse.urljoin(f"{self.base_url}/", href)

    @staticmethod
    def _first_text(locator: Any, selectors: list[str]) -> str:
        for selector in selectors:
            try:
                text = locator.locator(selector).first.inner_text(timeout=1000).strip()
                if text:
                    return re.sub(r"\s+", " ", text)
            except Exception:
                continue
        return ""

    @staticmethod
    def _first_attribute(locator: Any, selectors: list[str], attribute: str) -> str:
        for selector in selectors:
            try:
                value = locator.locator(selector).first.get_attribute(attribute, timeout=1000)
                if value:
                    return value.strip()
            except Exception:
                continue
        return ""

    @staticmethod
    def _first_page_text(page: Any, selectors: list[str]) -> str:
        for selector in selectors:
            try:
                text = page.locator(selector).first.inner_text(timeout=1000).strip()
                if text:
                    return re.sub(r"\s+", " ", text)
            except Exception:
                continue
        return ""

    @staticmethod
    def _first_page_attribute(page: Any, selectors: list[str], attribute: str) -> str:
        for selector in selectors:
            try:
                value = page.locator(selector).first.get_attribute(attribute, timeout=1000)
                if value:
                    return value.strip()
            except Exception:
                continue
        return ""

    @classmethod
    def _text_or_default(cls, page: Any, selector: str, default: str) -> str:
        return cls._first_page_text(page, [selector]) or default

    @classmethod
    def _brand_from_detail(cls, page: Any) -> str:
        byline = cls._first_page_text(page, ["#bylineInfo", "tr.po-brand td:nth-child(2)", "tr:has-text('Brand') td:nth-child(2)"])
        byline = re.sub(r"^(visit the|brand:)\s+", "", byline, flags=re.I)
        byline = re.sub(r"\s+store$", "", byline, flags=re.I)
        return byline.strip()

    @staticmethod
    def _brand_from_title(title: str) -> str:
        words = re.findall(r"[A-Za-z0-9&.-]+", title)
        return " ".join(words[:2]) if words else ""

    @staticmethod
    def _availability_from_text(text: str) -> str:
        lowered = text.lower()
        if "out of stock" in lowered or "currently unavailable" in lowered:
            return "Out of stock"
        if "limited" in lowered:
            return "Limited"
        if "in stock" in lowered:
            return "In stock"
        return "Available"

    @staticmethod
    def _price_from_text(value: str) -> float | None:
        match = re.search(r"\$?\s*(\d+(?:,\d{3})*(?:\.\d{1,2})?)", value or "")
        if not match:
            return None
        return float(match.group(1).replace(",", ""))

    @staticmethod
    def _package_quantity(title: str) -> int:
        text = title.lower()
        patterns = [
            r"(?:case|cs)\s*(?:of|pack)?\s*(\d{1,4})",
            r"(\d{1,4})\s*(?:per|/)\s*(?:case|cs)",
            r"(?:box|bx)\s*(?:of)?\s*(\d{1,4})",
            r"(\d{1,4})\s*(?:per|/)\s*(?:box|bx)",
            r"(?:pack|pk)\s*(?:of)?\s*(\d{1,4})",
            r"(\d{1,4})\s*[- ]?(?:pack|pk)\b",
            r"(\d{1,4})\s*(?:pair|pairs)\b",
        ]
        for pattern in patterns:
            match = re.search(pattern, text)
            if match:
                return max(int(match.group(1)), 1)
        return 1

    @classmethod
    def _expected_package_quantity(cls, product: dict[str, Any]) -> int:
        quantity = cls._package_quantity(str(product.get("product", "")))
        return max(quantity, 1)

    @staticmethod
    def _normalize(value: Any) -> str:
        text = str(value or "").lower()
        text = text.replace("&", " and ")
        text = re.sub(r"[^a-z0-9]+", " ", text)
        return re.sub(r"\s+", " ", text).strip()

    @classmethod
    def _token_set(cls, value: Any) -> set[str]:
        stop = {"the", "and", "with", "for", "from", "into", "series", "safety"}
        return {token for token in cls._normalize(value).split() if len(token) >= 4 and token not in stop}

    @staticmethod
    def _env_bool(name: str, default: bool) -> bool:
        value = os.getenv(name)
        if value is None:
            return default
        return value.strip().lower() in {"1", "true", "yes", "on"}

    @staticmethod
    def _env_int(name: str, default: int) -> int:
        try:
            return int(os.getenv(name, str(default)))
        except ValueError:
            return default

    @staticmethod
    def _env_float(name: str, default: float) -> float:
        try:
            return float(os.getenv(name, str(default)))
        except ValueError:
            return default
