import json
import os
import random
from datetime import datetime, timedelta, timezone
from src.stage0_amazon_discovery import build_affiliate_url

DISCLOSURE_PREFIX = "#ad #affiliate | As an Amazon Associate I earn from qualifying purchases. "
DEFAULT_GEMINI_MODELS = ["gemini-3.8-flash", "gemini-3.6-flash"]


def select_eligible_product(catalog: dict, ledger: dict) -> dict | None:
    cooldown_days = int(ledger.get("url_cooldown_days", 7))
    cutoff = datetime.now(timezone.utc) - timedelta(days=cooldown_days)

    recent_urls = set()
    for pin in ledger.get("pins", []):
        try:
            pub_dt = datetime.fromisoformat(pin["published_at"].replace("Z", "+00:00"))
            if pub_dt >= cutoff:
                recent_urls.add(pin["destination_url"])
        except Exception:
            continue

    env_board = os.environ.get("PINTEREST_BOARD_ID", "").strip()
    env_tag = os.environ.get("AMAZON_ASSOCIATE_TAG", "").strip()
    env_domain = os.environ.get("AMAZON_DOMAIN", "amazon.com").strip().lower()

    eligible = []
    for raw_p in catalog.get("products", []):
        p = dict(raw_p)
        if p.get("board_id") in ("", "YOUR_BOARD_ID", "USE_ENV_BOARD_ID") and env_board:
            p["board_id"] = env_board
        if p.get("affiliate_url") == "USE_AUTO_TAG" and p.get("asin") and env_tag:
            p["affiliate_url"] = build_affiliate_url(p["asin"], env_domain, env_tag)

        if (
            p.get("affiliate_url")
            and p.get("affiliate_url") != "USE_AUTO_TAG"
            and p.get("affiliate_url") not in recent_urls
            and p.get("board_id") not in ("", "YOUR_BOARD_ID", "USE_ENV_BOARD_ID")
            and "EXAMPLE" not in p.get("asin", "")
        ):
            eligible.append(p)

    return random.choice(eligible) if eligible else None


def _deterministic_fallback(product: dict, keyword: str) -> dict:
    benefits = ", ".join(product.get("benefits", [])[:2])
    hook = keyword.title()[:42]
    title = f"{keyword.title()} | {product['product_name']}"[:100]
    body = (
        f"Upgrade your {product['niche']} with the {product['product_name']}. "
        f"Highlights: {benefits}. Save this pin for inspiration and tap to view full details on Amazon."
    )
    description = (DISCLOSURE_PREFIX + body)[:800]
    alt_text = f"Lifestyle photo for {keyword} featuring {product['product_name']}."[:500]
    return {
        "overlay_headline": hook,
        "overlay_subtext": "Tap to View on Amazon",
        "title": title,
        "description": description,
        "alt_text": alt_text,
        "primary_keyword": keyword,
    }


def generate_pin_copy(product: dict, qa_feedback: str | None = None) -> dict:
    keyword = random.choice(product.get("keywords", [product["product_name"]]))
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return _deterministic_fallback(product, keyword)

    from google import genai
    from google.genai import types

    models_env = os.environ.get("GEMINI_MODELS", "").strip()
    models = [m.strip() for m in models_env.split(",") if m.strip()] or DEFAULT_GEMINI_MODELS

    client = genai.Client(api_key=api_key)
    prompt = f"""
You are a Pinterest SEO copywriter creating an Amazon affiliate Pin.
Return STRICT JSON with keys: overlay_headline, overlay_subtext, title, description, alt_text.

Product: {product['product_name']}
Niche: {product['niche']}
Target Keyword: {keyword}
Key Benefits: {', '.join(product.get('benefits', []))}
Previous QA fix instruction (if any): {qa_feedback or 'None'}

Rules:
1. NEVER mention any price, number with currency, percentage off, or discount (strict Amazon Associates rule).
2. overlay_headline: 3 to 5 punchy words (max 38 characters) for large Pin typography.
3. overlay_subtext: 3 to 5 words (max 28 characters), e.g., "Smart Amazon Home Find".
4. title: Natural Pinterest SEO title under 95 characters with target keyword near the front.
5. description: 220 to 360 characters, helpful and natural, weaving in the target keyword. Do NOT include the disclosure prefix (code prepends it).
6. alt_text: Concise visual description under 200 characters.
"""

    for model_name in models:
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.8,
                ),
            )
            data = json.loads(response.text)
            raw_desc = str(data.get("description", "")).strip()
            full_desc = raw_desc if raw_desc.lower().startswith("#ad") else (DISCLOSURE_PREFIX + raw_desc)

            return {
                "overlay_headline": str(data["overlay_headline"]).strip()[:42],
                "overlay_subtext": str(data.get("overlay_subtext", "Tap for Amazon Details")).strip()[:32],
                "title": str(data["title"]).strip()[:100],
                "description": full_desc[:800],
                "alt_text": str(data.get("alt_text", keyword)).strip()[:500],
                "primary_keyword": keyword,
            }
        except Exception as exc:
            print(f"[Stage 1] {model_name} warning: {exc}")

    return _deterministic_fallback(product, keyword)
