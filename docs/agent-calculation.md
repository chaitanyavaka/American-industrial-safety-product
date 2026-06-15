# Quest Safety Pricing Agent Calculation

## Agent Name

The backend uses the `Quest Price Intelligence Agent` version `QPIA-1.0`.

This is a rule-and-market pricing agent that uses Quest catalog data, Amazon-only
competitor observations, user demand input, inventory pressure, strategy
selection, margin guardrails, and approval routing rules.

## Sub-Agents

| Agent | What It Does | Basis |
| --- | --- | --- |
| Catalog Matcher Agent | Matches the entered SKU or MPN to the Quest catalog. | SKU, MPN, product title, brand, category, UOM, current price, cost, stock, source URL. |
| Market Intelligence Agent | Reads Amazon competitor price observations. | Amazon title, brand, price, availability, ASIN, seller, image, URL, package quantity, UOM, and match score. |
| Demand Signal Agent | Converts demand units into a price factor. | Low, stable, rising, high. |
| Margin Guardrail Agent | Prevents unsafe pricing below margin floor. | Product cost and minimum margin. |
| Risk Router Agent | Decides low, medium, or high risk. | Confidence, price movement, inventory/supply flags, respiratory/safety category flags, and missing Amazon data. |
| Approval Agent | Chooses the review lane. | Low risk auto approval, medium risk bulk review, high risk exception review. |

## User Inputs

The React frontend sends catalog-wide requests to Flask:

```json
{
  "strategy": "balanced",
  "overrides": {
    "PR501M": {
      "strategy": "protect_margin",
      "demand_units": "7"
    }
  }
}
```

Single-SKU analysis is also supported:

```json
{
  "sku": "PR501M",
  "strategy": "protect_margin",
  "stock_override": 7
}
```

## Amazon Competitor Extraction

The live market provider is Amazon.

The backend files are:

```text
market_data.py
services/amazon_sandbox.py
services/amazon_scraper.py
data/amazon_sandbox_market.json
```

Demo mode reads `data/amazon_sandbox_market.json` first. Each SKU in the
40-product catalog has a stored Quest Amazon listing and 12 Amazon competitor
offers. Live scraper refresh remains available when sandbox mode is disabled.

The live scraper searches Amazon for the exact Quest catalog product using:

- SKU.
- MPN.
- Brand.
- Product title.
- Package quantity.
- Unit of measure.

If the exact Quest product cannot be verified on Amazon, the market result is
marked `Amazon Product Not Found` and no competitor fallback is used.

If the exact product is found, the scraper discovers competing Amazon products
from Amazon search results and related product areas. The market adapter returns:

- Product title.
- Brand.
- Price.
- Availability.
- ASIN.
- Product URL.
- Image URL.
- Package quantity.
- Seller name when visible.
- Normalized price.
- Match score.
- Exclusion reason for rejected rows.

The default comparable competitor cap is 12. Catalog-wide runs use faster
Amazon result-card extraction, while optional detail-page enrichment can be
enabled for deeper single-product lookups.

## Unit Normalization and Exclusions

Safety products are difficult to price-match because offers can appear as:

- 1 pair.
- 1 each.
- 1 box of 12.
- 1 case of 144.
- Different size.
- Different color.
- Different dimension.
- Different protection rating.

The market service separates rows into two groups:

| Group | Used For Pricing | UI Behavior |
| --- | --- | --- |
| Comparable Amazon offers | Yes | Used in the normalized market check. |
| Excluded Amazon offers | No | Returned with an exclusion reason. |

The pricing engine uses `normalized_price` when available:

```text
normalized_price = raw_offer_price adjusted to Quest UOM
```

Examples:

```text
Quest UOM = EA, Amazon offer = box of 12
normalized_price = raw_offer_price / 12

Quest UOM = CS of 30, Amazon offer = each
normalized_price = raw_offer_price * 30
```

## Pricing Formula

The agent calculates market metrics from competitor prices:

```text
market_min = min(competitor_prices)
market_max = max(competitor_prices)
market_average = average(competitor_prices)
market_anchor = median(competitor_prices)
```

It then applies demand, inventory, and strategy factors:

```text
raw_price = market_anchor * (1 + demand_factor + inventory_factor + strategy_factor)
margin_floor = cost / (1 - minimum_margin)
recommended_price = max(raw_price, margin_floor)
```

The recommended price is rounded to USD cents.

## Demand Factors

| Demand | Factor |
| --- | --- |
| Low | -4.0% |
| Stable | 0.0% |
| Rising | +3.0% |
| High | +5.5% |

## Inventory Factors

| Inventory or Supply State | Factor |
| --- | --- |
| Stock <= 10 or constrained supply | +4.0% |
| Stock <= 25 or limited supply | +2.0% |
| Stock >= 200 | -2.0% |
| Normal stock | 0.0% |

## Strategy Factors

| Strategy | Factor |
| --- | --- |
| Balanced | 0.0% |
| Protect margin | +2.0% |
| Win share | -1.8% |
| Clear inventory | -3.5% |

## Confidence Score

The confidence score is based on:

- Number of competitor sources.
- Market price spread.
- Source freshness.
- Product match score.
- Size of the recommended price movement.

No comparable Amazon observations produces low confidence and routes to exception
review.

## Risk Routing

| Risk | Basis | Route |
| --- | --- | --- |
| Low | Confidence >= 85%, price movement <= 7%, no policy flags. | Auto approve |
| Medium | Confidence >= 65%, movement <= 20%, no policy flags. | Bulk review |
| High | Confidence < 65%, no comparable Amazon competitors, movement > 20%, low stock, restricted category, or policy flag. | Exception review |

## Policy Flags

The agent raises policy flags for:

- Low stock or constrained supply.
- Projected margin below minimum.
- Low confidence.
- Safety-critical respiratory categories.
- Unknown SKU.

Any policy flag routes the recommendation to high risk and exception review.

## Example

For SKU `PR501M` with high demand and low stock:

1. Catalog Matcher Agent finds the Quest record.
2. Market Intelligence Agent checks Amazon for the exact Quest product.
3. If Amazon verifies the Quest product, Amazon competitor products are collected.
4. Demand Signal Agent applies a `+5.5%` demand factor.
5. Inventory pressure applies an additional stock factor.
6. Margin Guardrail Agent checks the cost floor.
7. Risk Router Agent evaluates confidence, movement, and policy flags.
8. Approval Agent routes the item to auto approval, bulk review, or exception review.
