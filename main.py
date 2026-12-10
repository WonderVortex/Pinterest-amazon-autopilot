import argparse
import json
import os
import subprocess
from datetime import datetime, timezone

from src.pinterest_client import PinterestClient
from src.stage0_amazon_discovery import discover_top_amazon_product
from src.stage1_copy import generate_pin_copy, select_eligible_product
from src.stage2_render import render_pin_image
from src.stage3_qa import compute_image_hashes, run_qa

CATALOG_PATH = "state/url_catalog.json"
LEDGER_PATH = "state/pin_ledger.json"
TEMP_IMG_PATH = "tmp/pin_candidate.png"
MAX_QA_ATTEMPTS = 3


def load_json(path: str, default: dict | None = None) -> dict:
    if not os.path.exists(path):
        return default if default is not None else {}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: str, data: dict) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def count_published_today(ledger: dict) -> int:
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return sum(1 for p in ledger.get("pins", []) if p.get("published_at", "").startswith(today_str))


def run_publish(pins_count: int) -> None:
    ledger = load_json(LEDGER_PATH, {"daily_cap": 3, "url_cooldown_days": 7, "pins": []})
    catalog = load_json(CATALOG_PATH, {"products": []})
    client = PinterestClient()

    daily_cap = int(ledger.get("daily_cap", 3))
    already_today = count_published_today(ledger)
    remaining_today = max(0, daily_cap - already_today)
    to_publish = min(pins_count, remaining_today)

    if to_publish == 0:
        print(f"[Main] Daily cap reached ({already_today}/{daily_cap}). Skipping run.")
        return

    for idx in range(to_publish):
        product = discover_top_amazon_product(ledger)
        if not product:
            print("[Main] Auto-discovery returned no fresh ASIN; checking backup state/url_catalog.json.")
            product = select_eligible_product(catalog, ledger)
        if not product:
            print("[Main] No eligible products found. Stopping.")
            break

        print(
            f"[Main] Selected [{product['id']}] {product['product_name']} "
            f"(source: {product.get('discovery_source', 'catalog')}) : {product['affiliate_url']}"
        )

        qa_feedback = None
        approved_bundle = None

        for attempt in range(1, MAX_QA_ATTEMPTS + 1):
            print(f"[Main] Pin {idx + 1}/{to_publish} | Attempt {attempt}/{MAX_QA_ATTEMPTS}")
            copy_data = generate_pin_copy(product, qa_feedback=qa_feedback)
            img_path, template_id = render_pin_image(product, copy_data, TEMP_IMG_PATH, attempt=attempt)
            qa_result = run_qa(img_path, copy_data, product["affiliate_url"], ledger)

            if qa_result["passed"]:
                approved_bundle = (copy_data, img_path, template_id)
                break
            qa_feedback = qa_result["feedback"]
            print(f"[Main] QA rejected attempt {attempt}: {qa_feedback}")

        if not approved_bundle:
            print(f"[Main] Quarantined {product['id']} after {MAX_QA_ATTEMPTS} failed QA attempts.")
            continue

        copy_data, img_path, template_id = approved_bundle
        pin_resp = client.create_image_pin(
            board_id=product["board_id"],
            title=copy_data["title"],
            description=copy_data["description"],
            alt_text=copy_data["alt_text"],
            link=product["affiliate_url"],
            image_path=img_path,
        )

        sha256_hex, phash_hex = compute_image_hashes(img_path)
        ledger["pins"].append(
            {
                "pin_id": pin_resp.get("id", "unknown"),
                "product_id": product["id"],
                "asin": product.get("asin", ""),
                "published_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                "destination_url": product["affiliate_url"],
                "board_id": product["board_id"],
                "template_id": template_id,
                "primary_keyword": copy_data["primary_keyword"],
                "image_sha256": sha256_hex,
                "image_phash": phash_hex,
            }
        )
        save_json(LEDGER_PATH, ledger)
        print(f"[Main] Published Pin ID: {pin_resp.get('id')} | Link: {product['affiliate_url']}")


def run_refresh_token() -> None:
    client = PinterestClient()
    tokens = client.refresh_access_token(
        client_id=os.environ["PINTEREST_CLIENT_ID"],
        client_secret=os.environ["PINTEREST_CLIENT_SECRET"],
        refresh_token=os.environ["PINTEREST_REFRESH_TOKEN"],
    )
    subprocess.run(["gh", "secret", "set", "PINTEREST_ACCESS_TOKEN", "--body", tokens["access_token"]], check=True)
    if tokens.get("refresh_token"):
        subprocess.run(["gh", "secret", "set", "PINTEREST_REFRESH_TOKEN", "--body", tokens["refresh_token"]], check=True)
    print("[Auth] Rotated Pinterest OAuth tokens in GitHub Secrets successfully.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["publish", "refresh-token"], default="publish")
    parser.add_argument("--count", type=int, default=1)
    args = parser.parse_args()

    if args.mode == "publish":
        run_publish(args.count)
    else:
        run_refresh_token()
