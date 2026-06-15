<<<<<<< HEAD
# American Industrial Safety Product Flask + React Pricing Agent

This project is a Flask backend plus React frontend for the American Industrial
Safety Product AI pricing and human approval workflow.

The app analyzes the Quest catalog, checks Amazon-only competitor prices, and
keeps the existing recommendation, approval, and publishing workflow intact.

## Agent Used

The backend uses the `Quest Price Intelligence Agent` in `pricing_agent.py`.

It is a rule-and-market pricing agent made from these sub-agents:

- Catalog Matcher Agent.
- Market Intelligence Agent.
- Demand Signal Agent.
- Margin Guardrail Agent.
- Risk Router Agent.
- Approval Agent.

The calculation basis is documented in:

```text
docs/agent-calculation.md
```

## Run

Install Python 3.11 or newer if it is not already installed.

```powershell
cd "C:\Users\chait\Downloads\Quest 1\Quest"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m playwright install chromium
python app.py
```

Then open:

```text
http://127.0.0.1:5000
```

## Frontend Pages

The UI is split into separate HTML pages so each screen stays focused:

```text
index.html       Dashboard
analyzer.html    Full catalog pricing agent
catalog.html     Product-only catalog
competitor.html  Latest competitor names and prices after an agent run
```

Routes:

```text
/
/analyzer
/catalog
/competitor
```

## Test

```powershell
npm test
```

## Project Structure

```text
app.py                         Flask backend and API routes
pricing_agent.py               Pricing agent and calculation logic
market_data.py                 Amazon market-data adapter
services/amazon_scraper.py     Playwright Amazon discovery service
data/catalog.json              Quest SKU sample data
index.html                     Dashboard page
analyzer.html                  Catalog-wide analyzer page
catalog.html                   Product-only catalog page
competitor.html                Competitor price page
app.js                         Shared React frontend logic
styles.css                     Professional responsive UI
docs/workflow.md               Workflow document
docs/agent-calculation.md      Pricing formula document
requirements.txt               Flask, dotenv, gunicorn, Playwright dependencies
tests/check-project.js         Structural checks
assets/workflow-reference.png  Reference workflow image
```

## API

```text
GET  /api/health
GET  /api/catalog
POST /api/analyze
POST /api/analyze-catalog
POST /api/price-action
```

Example request:

```json
{
  "sku": "PR501M",
  "strategy": "protect_margin",
  "stock_override": 7
}
```

## Amazon-Only Competitor Prices

Competitor discovery now uses Amazon as the only market source.

Flow:

1. Search Amazon for the Quest catalog SKU using SKU, MPN, brand, title, package
   quantity, and UOM relevance.
2. If the exact Quest product is not found on Amazon, return `Amazon Product Not
   Found` and do not create fallback competitors.
3. If the Quest product is found, discover competing Amazon products from Amazon
   search results and related product areas.
4. Normalize competitor prices to the Quest product UOM before the existing
   pricing engine calculates recommendations.

Local Amazon lookup settings live in `.env`:

```text
QUEST_MARKET_DATA_MODE=sandbox
QUEST_DEMO_PREVIEW_MODE=true
QUEST_AMAZON_SANDBOX_FILE=data/amazon_sandbox_market.json
QUEST_AMAZON_BASE_URL=https://www.amazon.com
QUEST_AMAZON_HEADLESS=true
QUEST_AMAZON_TIMEOUT_MS=8000
QUEST_AMAZON_MAX_PAGES=1
QUEST_AMAZON_MAX_COMPETITORS=12
QUEST_AMAZON_REQUEST_DELAY_SECONDS=0.4
QUEST_AMAZON_RETRY_LIMIT=1
QUEST_AMAZON_ENRICH_COMPETITOR_DETAILS=false
QUEST_AMAZON_RESPECT_ROBOTS=true
QUEST_CATALOG_ANALYSIS_WORKERS=2
```

The service uses conservative pacing, retry limits, timeout handling, pagination,
and robots policy checks. It does not bypass authentication, CAPTCHA, or access
controls.

Catalog-wide runs use two bounded workers by default and skip per-competitor
detail-page enrichment so the analyzer can handle the 40-product sample catalog
without sitting in a long sequential scrape.

For demos, `data/amazon_sandbox_market.json` is the deterministic Amazon-only
snapshot used by the repricer. Each catalog SKU has a Quest Amazon listing record
and 12 Amazon competitor records with ASIN, Amazon URL, seller, price,
availability, and package fields.

`QUEST_DEMO_PREVIEW_MODE=true` prevents demo runs from rewriting catalog and
audit files while preserving the same approval workflow on screen.

## Production Note

The product catalog is still a local sample dataset. Before production use,
connect the Quest catalog, inventory, account pricing, approvals, audit trail,
and publishing steps to authenticated internal systems.
=======
# American-industrial-safety-product
>>>>>>> 8860cb00ffcab2cc7163a206d1f3787e028a4046
