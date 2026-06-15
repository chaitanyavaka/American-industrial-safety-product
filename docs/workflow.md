# Quest Safety Flask + React Pricing Workflow

## 1. Architecture Overview

This project uses a Flask backend and React frontend.

```text
React UI
  -> loads the Quest catalog
  -> runs catalog-wide pricing analysis for the 40-product sample catalog
  -> sends review and publishing actions to Flask

Flask API
  -> validates requests
  -> loads Quest catalog data
  -> calls the Amazon-only market-data adapter
  -> sends normalized Amazon observations to the pricing agent

Amazon Service Layer
  -> uses Playwright in headless mode
  -> prefers the pre-fetched Amazon sandbox snapshot for demos
  -> searches Amazon for the exact Quest catalog item
  -> discovers competing Amazon products
  -> returns price, availability, ASIN, seller, image, URL, package, and match data

Pricing Agent
  -> matches SKU
  -> calculates market metrics
  -> applies demand, inventory, strategy, and margin rules
  -> scores confidence
  -> routes to auto approval, bulk review, or exception review

React UI
  -> displays competitors, recommendations, risk, and approval controls
```

## 2. User Workflow

1. Open the application at `http://127.0.0.1:5000`.
2. Open the Analyzer page.
3. Adjust per-SKU demand units or strategy if needed.
4. Click `Run pricing agent for all catalog SKUs`.
5. Review auto-applied updates, bulk review items, and exception review items.
6. Approve, modify, or reject human-review recommendations.
7. Open the Competitor page to see latest competitor names and prices after a run.

## 3. Data Collection

The backend stores sample Quest product data in:

```text
data/catalog.json
```

Each catalog item includes:

- SKU.
- Manufacturer part number.
- Product name.
- Brand.
- Category.
- Unit of measure.
- Current Quest price in USD.
- Cost.
- Stock.
- Base demand.
- Supply state.
- Minimum margin.
- Quest product source URL.

Stored competitor fixture rows are Amazon-only reference rows. Live pricing runs
do not use stored competitors as fallback data.

## 4. Amazon-Only Market Flow

For every SKU analysis:

1. Flask matches the SKU to the Quest catalog.
2. `market_data.py` first checks `data/amazon_sandbox_market.json`.
3. If the SKU is in the snapshot, the repricer uses the stored Quest Amazon
   listing and Amazon competitor rows.
4. If the snapshot is disabled, the scraper searches Amazon for the exact Quest item using SKU, MPN, brand,
   title, package quantity, and UOM relevance.
5. If the exact Quest item cannot be verified, the result is marked `Amazon
   Product Not Found`.
6. If the exact item is found, the scraper discovers competing Amazon products
   from Amazon search results and related product sections.
7. The market adapter normalizes prices to the Quest UOM.
8. Non-comparable Amazon offers are returned with an `exclusion_reason`.
9. The pricing agent receives up to 12 comparable Amazon observations.

The backend does not use external shopping providers or fallback market sources.
Catalog-wide runs use a bounded two-worker pool and the faster Amazon result-card
mode to avoid long sequential browser sessions.

## 5. Flask Backend

Main files:

```text
app.py
market_data.py
services/amazon_scraper.py
pricing_agent.py
data/catalog.json
requirements.txt
```

API endpoints:

| Endpoint | Method | Purpose |
| --- | --- | --- |
| `/api/health` | GET | Confirms the Flask backend is running. |
| `/api/catalog` | GET | Returns Quest SKU data and latest cached analysis summaries. |
| `/api/analyze` | POST | Runs one SKU pricing analysis. |
| `/api/analyze-catalog` | POST | Runs catalog-wide pricing analysis. |
| `/api/price-action` | POST | Applies approve, reject, or modify actions. |

## 6. Calculation Flow

1. Match SKU or MPN to the Quest catalog.
2. Fetch Amazon-only competitor observations.
3. Normalize package quantity and Quest UOM before comparison.
4. Exclude rows with unusable price, unavailable stock, incompatible package,
   mismatched size, mismatched color, mismatched dimension, or low relevance.
5. Calculate market minimum, maximum, average, and median.
6. Use the market median as the market anchor.
7. Apply demand factor.
8. Apply inventory/supply factor.
9. Apply strategy factor.
10. Calculate margin floor from cost and minimum margin.
11. Recommend the higher of raw calculated price and margin floor.
12. Score confidence.
13. Add policy flags.
14. Route the SKU to auto approval, bulk review, or exception review.

Formula:

```text
raw_price = market_anchor * (1 + demand_factor + inventory_factor + strategy_factor)
margin_floor = cost / (1 - minimum_margin)
recommended_price = max(raw_price, margin_floor)
```

## 7. Risk Routing

| Risk | Basis | Route |
| --- | --- | --- |
| Low | Confidence >= 85%, movement <= 7%, no flags. | Auto approve |
| Medium | Confidence >= 65%, movement <= 20%, no flags. | Bulk review |
| High | Low confidence, no comparable Amazon data, large movement, low stock, restricted category, unknown SKU, or policy flag. | Exception review |

## 8. Compliance Controls

The Amazon service layer includes:

- Headless mode support.
- Robust selectors.
- Retry limits.
- Timeout handling.
- Pagination support.
- Reasonable request pacing.
- Robots policy checks where available.
- CAPTCHA/manual-verification stop behavior without bypass attempts.

It does not implement authentication bypass, CAPTCHA bypass, proxy rotation,
fingerprint spoofing, or firewall bypass behavior.

## 9. Human Approval Workflow

Recommended action by risk:

- Low risk: auto approve after audit logging.
- Medium risk: grouped bulk review by category, manufacturer, or change band.
- High risk: individual exception review before publishing.

Before publishing any price, the frontend and backend should show or store:

- SKU and MPN.
- Old price and new price.
- Cost and projected margin.
- Demand input.
- Amazon competitor market basis.
- Confidence score.
- Risk level and route.
- Policy flags.
- Approver identity and role.
- Approval timestamp.
- Reason code.
- Model or agent version.

## 10. Production Upgrade Path

1. Replace `data/catalog.json` with live API-backed Quest catalog data.
2. Connect Quest ERP, PIM, ecommerce, inventory, and account pricing systems.
3. Store recommendations and decisions in a database.
4. Add authenticated user login and role-based approval.
5. Add publish and rollback services.
6. Track sales, margin, conversion, win rate, and approval edits.
7. Feed outcomes back into the pricing rules and model.
