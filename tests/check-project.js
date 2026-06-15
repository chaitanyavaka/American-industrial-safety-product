const fs = require("node:fs");
const path = require("node:path");

const root = path.join(__dirname, "..");
const requiredFiles = [
  "app.py",
  "pricing_agent.py",
  "market_data.py",
  "services/amazon_sandbox.py",
  "services/amazon_scraper.py",
  "services/__init__.py",
  ".env",
  "index.html",
  "analyzer.html",
  "catalog.html",
  "competitor.html",
  "styles.css",
  "app.js",
  "data/catalog.json",
  "data/amazon_sandbox_market.json",
  "docs/workflow.md",
  "docs/agent-calculation.md",
  "README.md",
  "requirements.txt",
];

for (const file of requiredFiles) {
  const fullPath = path.join(root, file);
  if (!fs.existsSync(fullPath)) {
    throw new Error(`Missing required file: ${file}`);
  }
}

const catalog = JSON.parse(fs.readFileSync(path.join(root, "data/catalog.json"), "utf8"));
const sandboxMarket = JSON.parse(fs.readFileSync(path.join(root, "data/amazon_sandbox_market.json"), "utf8"));
if (catalog.currency !== "USD") throw new Error("Catalog currency must be USD.");
if (!Array.isArray(catalog.products) || catalog.products.length < 40) {
  throw new Error("Expected at least 40 Quest product examples.");
}
if (!catalog.sources.includes("Amazon")) {
  throw new Error("Catalog sources must include Amazon.");
}
if (sandboxMarket.schema_version !== "amazon-sandbox-market-v1") {
  throw new Error("Amazon sandbox market file must declare the expected schema.");
}
if (sandboxMarket.product_count !== catalog.products.length) {
  throw new Error("Amazon sandbox market product count must match the catalog.");
}
for (const disallowed of ["Grainger", "Zoro", "Fastenal", "Uline", "Manufacturer feeds", "Regional distributors"]) {
  if (catalog.sources.includes(disallowed)) {
    throw new Error(`Catalog sources must not include non-Amazon market source: ${disallowed}`);
  }
}

for (const product of catalog.products) {
  for (const field of ["sku", "mpn", "product", "category", "brand", "uom", "current_price", "cost", "stock"]) {
    if (product[field] === undefined || product[field] === null || product[field] === "") {
      throw new Error(`Product ${product.sku || "(missing SKU)"} is missing ${field}.`);
    }
  }
  if (product.current_price <= 0 || product.cost <= 0) {
    throw new Error(`Invalid price or cost for ${product.sku}.`);
  }
  if (!product.source_url.startsWith("https://www.questsafety.com/")) {
    throw new Error(`Product ${product.sku} must include a Quest Safety source URL.`);
  }
  for (const competitor of product.competitors || []) {
    if (competitor.source !== "Amazon") {
      throw new Error(`Stored competitor fixture for ${product.sku} must be Amazon-only.`);
    }
  }

  const sandboxRecord = sandboxMarket.products?.[product.sku];
  if (!sandboxRecord) {
    throw new Error(`Missing Amazon sandbox record for ${product.sku}.`);
  }
  const questListing = sandboxRecord.quest_listing;
  if (!questListing || !questListing.asin || !String(questListing.url || "").startsWith("https://www.amazon.com/")) {
    throw new Error(`Missing Quest Amazon listing record for ${product.sku}.`);
  }
  if (!Array.isArray(sandboxRecord.competitors) || sandboxRecord.competitors.length < 12) {
    throw new Error(`Expected at least 12 Amazon sandbox competitors for ${product.sku}.`);
  }
  for (const competitor of sandboxRecord.competitors) {
    if (!competitor.asin || !String(competitor.url || "").startsWith("https://www.amazon.com/")) {
      throw new Error(`Amazon competitor for ${product.sku} must include ASIN and Amazon URL.`);
    }
  }
}

const frontend = fs.readFileSync(path.join(root, "app.js"), "utf8");
if (!frontend.includes("React.createElement")) {
  throw new Error("Frontend must use React.");
}
if (!frontend.includes("/api/analyze-catalog")) {
  throw new Error("Frontend must call the Flask catalog analysis API.");
}
if (!frontend.includes("Human approval required") || !frontend.includes("Run pricing agent for all catalog SKUs")) {
  throw new Error("Frontend must support catalog-wide analysis and human approval.");
}
if (frontend.includes("Fetch live competitor prices") || frontend.includes("use_live_market")) {
  throw new Error("Frontend should not show a manual live-competitor toggle.");
}
if (!frontend.includes("American industrial safety product")) {
  throw new Error("Frontend must use the American industrial safety product name.");
}
if (!frontend.includes("CompetitorPage") || !frontend.includes("Latest agent run competitors") || !frontend.includes("competitor-price-chip")) {
  throw new Error("Competitor page must show competitor names and prices after an agent run.");
}
if (!frontend.includes('["/competitor", "Competitor", "competitor"]')) {
  throw new Error("Navigation must include the Competitor page.");
}
if (frontend.includes("Agent Basis") || frontend.includes('["/backend"') || frontend.includes('["/workflow"')) {
  throw new Error("Navigation should only include Dashboard, Analyzer, Catalog, and Competitor.");
}
if (frontend.includes("Live market data used") || frontend.includes("MarketStatus")) {
  throw new Error("Result cards must not show the live market data status banner.");
}
if (!frontend.includes("runSingleAction") || !frontend.includes("Approve all medium-risk") || !frontend.includes("Reject all medium-risk")) {
  throw new Error("Medium-risk review must support both bulk and individual approval/rejection.");
}

for (const page of ["index.html", "analyzer.html", "catalog.html", "competitor.html"]) {
  const html = fs.readFileSync(path.join(root, page), "utf8");
  if (!html.includes('src="/app.js"')) {
    throw new Error(`${page} must load the shared React app.`);
  }
  if (!html.includes("data-page=")) {
    throw new Error(`${page} must declare a data-page route.`);
  }
}

const backend = fs.readFileSync(path.join(root, "app.py"), "utf8");
if (!backend.includes("from flask import")) {
  throw new Error("Backend must use Flask.");
}
if (!backend.includes("fetch_for_product")) {
  throw new Error("Backend must support Amazon market lookup.");
}
if (!backend.includes("ThreadPoolExecutor") || !backend.includes("QUEST_CATALOG_ANALYSIS_WORKERS")) {
  throw new Error("Catalog analysis must use bounded parallel workers.");
}
if (!backend.includes("market_override_applied = True")) {
  throw new Error("Backend must run Amazon market lookup automatically.");
}
if (!backend.includes("/api/analyze-catalog")) {
  throw new Error("Backend must support catalog-wide analysis.");
}
if (!backend.includes('@app.get("/competitor")')) {
  throw new Error("Backend must serve the Competitor page.");
}
if (backend.includes('@app.get("/agents")') || backend.includes('@app.get("/backend")') || backend.includes('@app.get("/workflow")')) {
  throw new Error("Backend should only serve the four requested app pages.");
}
if (!backend.includes("latest_analysis_by_sku") || !backend.includes("catalog_summary_with_latest_analysis")) {
  throw new Error("Backend must cache latest analysis results for the catalog page.");
}
if (backend.includes("Quest catalog samples")) {
  throw new Error("Backend must not fall back to stored sample competitors.");
}

const marketData = fs.readFileSync(path.join(root, "market_data.py"), "utf8");
if (!marketData.includes("AmazonScraper") || !marketData.includes('provider_name = "Amazon"')) {
  throw new Error("Live market service must use the Amazon scraper.");
}
if (!marketData.includes("AmazonSandboxMarketStore") || !marketData.includes("QUEST_MARKET_DATA_MODE")) {
  throw new Error("Live market service must prefer the Amazon sandbox snapshot for demos.");
}
if (!marketData.includes("normalized_price") || !marketData.includes("exclusion_reason")) {
  throw new Error("Live market service must normalize prices and explain excluded offers.");
}
if (!marketData.includes("max_observations") || !marketData.includes("QUEST_AMAZON_MAX_COMPETITORS")) {
  throw new Error("Live market service must support configurable competitor count.");
}

const amazonScraper = fs.readFileSync(path.join(root, "services", "amazon_scraper.py"), "utf8");
for (const snippet of ["playwright", "headless", "retry_limit", "timeout_ms", "max_pages", "max_competitors", "robots.txt"]) {
  if (!amazonScraper.includes(snippet)) {
    throw new Error(`Amazon scraper must include ${snippet} support.`);
  }
}
for (const banned of ["proxy", "fingerprint", "captcha solver"]) {
  if (amazonScraper.toLowerCase().includes(banned)) {
    throw new Error(`Amazon scraper must not include ${banned} behavior.`);
  }
}

const requirements = fs.readFileSync(path.join(root, "requirements.txt"), "utf8");
if (!requirements.includes("playwright")) {
  throw new Error("requirements.txt must include playwright for Amazon lookup.");
}
if (requirements.includes("requests")) {
  throw new Error("requirements.txt must not include requests for SerpAPI calls.");
}
if (!requirements.includes("python-dotenv")) {
  throw new Error("requirements.txt must include python-dotenv for .env support.");
}

const envFile = fs.readFileSync(path.join(root, ".env"), "utf8");
if (!envFile.includes("QUEST_AMAZON_BASE_URL") || !envFile.includes("QUEST_AMAZON_MAX_PAGES")) {
  throw new Error(".env must include Amazon lookup configuration.");
}
if (!envFile.includes("QUEST_MARKET_DATA_MODE=sandbox") || !envFile.includes("QUEST_AMAZON_SANDBOX_FILE=data/amazon_sandbox_market.json")) {
  throw new Error(".env must enable Amazon sandbox market data for demos.");
}
if (!envFile.includes("QUEST_DEMO_PREVIEW_MODE=true")) {
  throw new Error(".env must enable demo preview mode to avoid mutating catalog files during demos.");
}
if (!envFile.includes("QUEST_AMAZON_MAX_COMPETITORS=12") || !envFile.includes("QUEST_CATALOG_ANALYSIS_WORKERS=2")) {
  throw new Error(".env must raise Amazon competitors to 12 and use bounded catalog workers.");
}

const projectText = [
  backend,
  marketData,
  amazonScraper,
  fs.readFileSync(path.join(root, "README.md"), "utf8"),
  fs.readFileSync(path.join(root, "docs", "workflow.md"), "utf8"),
  fs.readFileSync(path.join(root, "docs", "agent-calculation.md"), "utf8"),
  requirements,
  envFile,
].join("\n");
for (const banned of ["SERPAPI", "SerpAPI", "google_shopping", "Google Shopping", "serpapi.com"]) {
  if (projectText.includes(banned)) {
    throw new Error(`Project text must not contain removed provider reference: ${banned}`);
  }
}

console.log("Flask + React project structure and Amazon-only pricing data look good.");
