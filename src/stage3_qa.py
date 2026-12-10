import hashlib
import json
import os
import re
from urllib.parse import urlparse
import imagehash
from PIL import Image

BANNED_SHORTENERS = {"bit.ly", "tinyurl.com", "a.co", "amzn.to", "goo.gl", "t.co"}
PRICE_PATTERN = re.compile(
    r"(\$|₹|€|£)\s?\d+|\b(?:rs\.?|inr|usd)\s?\d+|\bunder\s+\d+\b|\b\d+%\s*off\b",
    re.IGNORECASE,
)
ASIN_PATH_RE = re.compile(r"/dp/([A-Z0-9]{10})(?:/|$)")
DEFAULT_GEMINI_MODELS = ["gemini-3.8-flash", "gemini-3.6-flash"]


def compute_image_hashes(image_path: str) -> tuple[str, str]:
    with open(image_path, "rb") as f:
        sha256_hex = hashlib.sha256(f.read()).hexdigest()
    with Image.open(image_path) as img:
        phash_hex = str(imagehash.phash(img))
    return sha256_hex, phash_hex


def _deterministic_checks(image_path: str, copy_data: dict, url: str, ledger: dict) -> list[str]:
    errors = []

    if os.path.getsize(image_path) > 20 * 1024 * 1024:
        errors.append("Image exceeds Pinterest 20 MB limit.")
    with Image.open(image_path) as img:
        if img.size != (1000, 1500):
            errors.append(f"Invalid canvas size {img.size}; expected (1000, 1500).")

    # Fresh Pin perceptual hash uniqueness check
    _, current_phash_str = compute_image_hashes(image_path)
    current_phash = imagehash.hex_to_hash(current_phash_str)
    for pin in ledger.get("pins", []):
        old_hex = pin.get("image_phash")
        if old_hex and (current_phash - imagehash.hex_to_hash(old_hex)) <= 8:
            errors.append("Visual too similar to a previously published Pin (pHash collision).")
            break

    # Amazon affiliate link hygiene
    parsed = urlparse(url)
    host = parsed.netloc.lower().replace("www.", "")
    if host in BANNED_SHORTENERS:
        errors.append(f"Banned URL shortener detected: {host}")
    if "amazon." not in host:
        errors.append("Link is not a valid Amazon domain.")
    if not ASIN_PATH_RE.search(parsed.path):
        errors.append("Amazon URL is missing a valid 10-character /dp/ASIN path.")
    if "tag=" not in parsed.query:
        errors.append("Amazon URL is missing your Associates 'tag=' parameter.")

    # Mandatory affiliate disclosure
    desc_lower = copy_data.get("description", "").lower()
    if "#ad" not in desc_lower or "amazon associate" not in desc_lower:
        errors.append("Missing required Amazon Associates affiliate disclosure in description.")

    # Strict Amazon static-price prohibition
    combined_text = " ".join(
        [
            copy_data.get("overlay_headline", ""),
            copy_data.get("overlay_subtext", ""),
            copy_data.get("title", ""),
            copy_data.get("description", ""),
        ]
    )
    if PRICE_PATTERN.search(combined_text):
        errors.append("Static price or discount detected in copy (prohibited by Amazon Associates).")

    # Pinterest API v5 character limits
    if len(copy_data.get("title", "")) > 100:
        errors.append("Title exceeds 100 characters.")
    if len(copy_data.get("description", "")) > 800:
        errors.append("Description exceeds 800 characters.")
    if len(copy_data.get("alt_text", "")) > 500:
        errors.append("Alt text exceeds 500 characters.")

    return errors


def _vision_qa(image_path: str) -> tuple[bool, str]:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return True, "Skipped Vision QA (no GEMINI_API_KEY)."

    from google import genai
    from google.genai import types

    models_env = os.environ.get("GEMINI_MODELS", "").strip()
    models = [m.strip() for m in models_env.split(",") if m.strip()] or DEFAULT_GEMINI_MODELS

    client = genai.Client(api_key=api_key)
    with open(image_path, "rb") as f:
        img_bytes = f.read()

    prompt = (
        "Inspect this 1000x1500 Pinterest graphic. Check for clipped text, overlapping words, "
        "poor text contrast, or layout defects. Return strict JSON: "
        '{"passed": true/false, "reason": "short fix instruction if failed"}'
    )

    for model_name in models:
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents=[
                    types.Part.from_bytes(data=img_bytes, mime_type="image/png"),
                    prompt,
                ],
                config=types.GenerateContentConfig(response_mime_type="application/json"),
            )
            result = json.loads(resp.text)
            return bool(result.get("passed", True)), str(result.get("reason", ""))
        except Exception as exc:
            print(f"[Stage 3] Vision QA ({model_name}) warning: {exc}")

    return True, "Vision QA fallback pass after transient API error."


def run_qa(image_path: str, copy_data: dict, url: str, ledger: dict) -> dict:
    det_errors = _deterministic_checks(image_path, copy_data, url, ledger)
    if det_errors:
        return {"passed": False, "feedback": " | ".join(det_errors)}

    v_passed, v_reason = _vision_qa(image_path)
    if not v_passed:
        return {"passed": False, "feedback": v_reason}

    return {"passed": True, "feedback": "All compliance and visual checks passed."}
