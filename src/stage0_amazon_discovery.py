import json
import os
import random
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
import requests

ASIN_FROM_URL_RE = re.compile(r"/(?:product|dp|gp/product)/([A-Z0-9]{10})(?:[/?#]|$)")
PRICE_STRIP_RE = re.compile(
    r"\s*[-–|]\s*(?:down|save|up to|only|rs\.?|inr|usd|\$|₹|€|£).*$|(\$|₹|€|£)\s?\d+(?:[.,]\d+)?|\b(?:rs\.?|inr|usd)\s?\d+",
    re.IGNORECASE,
)

CCC_REGIONS = {
    "amazon.com": "https://camelcamelcamel.com",
    "amazon.ca": "https://ca.camelcamelcamel.com",
    "amazon.co.uk": "https://uk.camelcamelcamel.com",
    "amazon.de": "https://de.camelcamelcamel.com",
    "amazon.com.au": "https://au.camelcamelcamel.com",
}

DEFAULT_GEMINI_MODELS = ["gemini-3.8-flash", "gemini-3.6-flash"]


def build_affiliate_url(asin: str, domain: str, associate_tag: str) -> str:
    clean_domain = (
        domain.lower()
        .replace("https://", "")
        .replace("http://", "")
        .replace("www.", "")
        .strip("/")
    )
    return f"https://www.{clean_domain}/dp/{asin}/ref=nosim?tag={associate_tag}"


def _clean_product_title(raw_title: str) -> str:
    cleaned = PRICE_STRIP_RE.sub("", raw_title).strip(" -–|,")
    return cleaned[:110].strip()


def _recent_asins(ledger: dict) -> set[str]:
    cooldown_days = int(ledger.get("url_cooldown_days", 7))
    cutoff = datetime.now(timezone.utc) - timedelta(days=cooldown_days)
    asins = set()

    for pin in ledger.get("pins", []):
        try:
            pub_dt = datetime.fromisoformat(pin["published_at"].replace("Z", "+00:00"))
            if pub_dt < cutoff:
                continue
        except Exception:
            pass

        if pin.get("asin"):
            asins.add(pin["asin"].upper())
        match = ASIN_FROM_URL_RE.search(pin.get("destination_url", ""))
        if match:
            asins.add(match.group(1).upper())

    return asins


def _fetch_from_camel_rss(domain: str, category_slug: str, used_asins: set[str]) -> list[dict]:
    base = CCC_REGIONS.get(domain)
    if not base:
        return []

    feed_urls = [f"{base}/popular.xml"]
    if category_slug:
        feed_urls.insert(0, f"{base}/top_drops/feed?bn={category_slug}&t=recent")
    else:
        feed_urls.insert(0, f"{base}/top_drops/feed?t=recent")

    products = []
    headers = {"User-Agent": "Mozilla/5.0 (compatible; PinterestRSSReader/1.0)"}

    for url in feed_urls:
        try:
            resp = requests.get(url, headers=headers, timeout=20)
            if not resp.ok:
                continue
            root = ET.fromstring(resp.content)
            for item in root.findall(".//item"):
                raw_title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                match = ASIN_FROM_URL_RE.search(link)
                if not match:
                    continue
                asin = match.group(1).upper()
                if asin in used_asins:
                    continue
                clean_name = _clean_product_title(raw_title)
                if len(clean_name) < 8:
                    continue
                products.append({"asin": asin, "product_name": clean_name, "source": "camel_rss"})
        except Exception as exc:
            print(f"[Stage 0] RSS fetch warning ({url}): {exc}")

    return products


def _fetch_from_gemini_search(niche: str, domain: str, used_asins: set[str]) -> list[dict]:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return []

    from google import genai
    from google.genai import types

    models_env = os.environ.get("GEMINI_MODELS", "").strip()
    models = [m.strip() for m in models_env.split(",") if m.strip()] or DEFAULT_GEMINI_MODELS

    client = genai.Client(api_key=api_key)
    prompt = f"""
Use Google Search to find 5 real, currently popular best-selling products listed on {domain} in the niche: "{niche}".
Return ONLY a raw JSON array of objects (no markdown fences, no commentary). Each object must have:
- "asin": exact 10-character Amazon ASIN found in the real {domain}/dp/ASIN URL
- "product_name": clean product name (NO prices, NO discounts, NO currency symbols)
- "keywords": list of 3 high-intent Pinterest search keywords for this item
- "pexels_query": 3 to 5 word lifestyle photo search query for Pexels (e.g., "modern minimalist kitchen shelf")
- "benefits": list of 3 short practical benefits
"""

    for model_name in models:
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    tools=[types.Tool(google_search=types.GoogleSearch())],
                    temperature=0.4,
                ),
            )
            text = (resp.text or "").strip()
            start = text.find("[")
            end = text.rfind("]")
            if start == -1 or end == -1:
                continue
            items = json.loads(text[start : end + 1])

            valid = []
            for item in items:
                asin = str(item.get("asin", "")).strip().upper()
                if not re.fullmatch(r"[A-Z0-9]{10}", asin) or asin in used_asins:
                    continue
                clean_name = _clean_product_title(str(item.get("product_name", "")))
                if len(clean_name) < 6:
                    continue
                valid.append(
                    {
                        "asin": asin,
                        "product_name": clean_name,
                        "keywords": item.get("keywords") or [f"{niche} ideas", f"best {niche} finds"],
                        "pexels_query": str(item.get("pexels_query") or f"{niche} aesthetic lifestyle"),
                        "benefits": item.get("benefits") or ["top-rated everyday essential", "space-saving design"],
                        "source": "gemini_search",
                    }
                )
            if valid:
                return valid
        except Exception as exc:
            print(f"[Stage 0] Gemini Search discovery ({model_name}) warning: {exc}")

    return []


def discover_top_amazon_product(ledger: dict) -> dict | None:
    associate_tag = os.environ.get("AMAZON_ASSOCIATE_TAG", "").strip()
    if not associate_tag:
        raise RuntimeError("Missing AMAZON_ASSOCIATE_TAG secret (e.g., yourtag-20 or yourtag-21).")

    board_id = os.environ.get("PINTEREST_BOARD_ID", "").strip()
    if not board_id:
        raise RuntimeError("Missing PINTEREST_BOARD_ID secret.")

    domain = os.environ.get("AMAZON_DOMAIN", "amazon.com").strip().lower()
    niche = os.environ.get("AMAZON_NICHE", "home organization").strip()
    category_slug = os.environ.get("AMAZON_CCC_CATEGORY", "home-garden").strip()

    used_asins = _recent_asins(ledger)

    candidates = _fetch_from_gemini_search(niche=niche, domain=domain, used_asins=used_asins)
    if not candidates:
        candidates = _fetch_from_camel_rss(domain=domain, category_slug=category_slug, used_asins=used_asins)

    if not candidates:
        return None

    chosen = random.choice(candidates)
    asin = chosen["asin"]
    affiliate_url = build_affiliate_url(asin=asin, domain=domain, associate_tag=associate_tag)

    return {
        "id": f"amz_{asin}",
        "asin": asin,
        "product_name": chosen["product_name"],
        "niche": niche,
        "keywords": chosen.get("keywords") or [f"{niche} must haves", f"best {niche} amazon finds"],
        "pexels_query": chosen.get("pexels_query") or f"{niche} aesthetic lifestyle",
        "board_id": board_id,
        "affiliate_url": affiliate_url,
        "benefits": chosen.get("benefits") or [
            "popular top-rated Amazon find",
            f"practical upgrade for {niche}",
        ],
        "discovery_source": chosen["source"],
    }
