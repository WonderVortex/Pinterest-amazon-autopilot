# Pinterest Amazon Affiliate Autopilot

A zero-cost, fully automated Python and GitHub Actions pipeline that discovers popular Amazon products, builds tagged Amazon Associates links, generates SEO-optimized Pinterest copy, renders unique `1000 x 1500` Fresh Pins, validates compliance via automated QA, and publishes directly through the official **Pinterest API v5**.

## How It Works

1. **Product Discovery (`src/stage0_amazon_discovery.py`)** – Finds trending Amazon products using Gemini with Google Search grounding (with CamelCamelCamel public RSS fallback) and constructs canonical Amazon Associates links (`/dp/{ASIN}/ref=nosim?tag={TAG}`), requiring zero sales to start.
2. **SEO Copywriting (`src/stage1_copy.py`)** – Generates Pin headlines, titles, descriptions, and alt text using the Gemini API (`gemini-3.8-flash` with `gemini-3.6-flash` fallback) and automatically prepends mandatory Amazon Associates disclosures.
3. **Fresh Pin Rendering (`src/stage2_render.py`)** – Pulls portrait lifestyle photography from the free Pexels API and renders unique `1000 x 1500` PNG templates using Python Pillow with rotating layouts, palettes, and subtle crop jitter.
4. **Automated QA Gate (`src/stage3_qa.py`)** – Runs deterministic checks (dimensions, perceptual hash uniqueness, affiliate tag validation, banned shortener blocking, static-price blocking, disclosure presence) plus Gemini Vision QA with up to 3 automatic regeneration attempts.
5. **Paced Publishing & OAuth Rotation (`main.py`, `src/pinterest_client.py`)** – Publishes approved Pins via `POST /v5/pins`, enforces daily caps and 7-day URL cooldowns in `state/pin_ledger.json`, and rotates Pinterest OAuth 2.0 tokens automatically every 14 days via GitHub Actions.

## Repository Structure

```text
├── .github/workflows/pinterest_autopilot.yml   # Scheduled publishing & OAuth refresh
├── scripts/auth_local.py                       # One-time local Pinterest OAuth setup
├── src/
│   ├── pinterest_client.py                     # Pinterest API v5 client & backoff
│   ├── stage0_amazon_discovery.py              # Trending Amazon ASIN & link builder
│   ├── stage1_copy.py                          # Gemini SEO copy & disclosure injector
│   ├── stage2_render.py                        # Pexels + Pillow 1000x1500 Pin renderer
│   └── stage3_qa.py                            # Deterministic + Vision QA compliance gate
├── state/
│   ├── pin_ledger.json                         # Published Pin history, hashes & cooldowns
│   └── url_catalog.json                        # Optional manual backup product list
├── main.py                                     # Pipeline orchestrator
└── requirements.txt
