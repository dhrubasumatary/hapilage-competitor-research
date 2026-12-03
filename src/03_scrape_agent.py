"""Step 3: ask a TinyFish web agent to read one product page and collect its reviews.

Usage: python src/03_scrape_agent.py --rank 1 --source amazon_in --url <product url>
Saves the untouched agent answer to data/02_raw/reviews/{rank:02d}_{slug}__{source}.json.
Rules: copy only what is on the page; use null when missing; never invent text.
"""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from tinyfish import BrowserProfile, TinyFish

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

SCHEMA = {
    "type": "object",
    "properties": {
        "product_name": {"type": "string", "nullable": True},
        "mrp_inr": {"type": "number", "nullable": True},
        "selling_price_inr": {"type": "number", "nullable": True},
        "pack_size": {"type": "string", "nullable": True},
        "key_ingredients": {"type": "string", "nullable": True},
        "rating_avg": {"type": "number", "nullable": True},
        "ratings_count": {"type": "integer", "nullable": True},
        "reviews_count": {"type": "integer", "nullable": True},
        "reviews_collected": {"type": "integer"},
        "stopped_because": {"type": "string"},
        "reviews": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "rating": {"type": "number", "nullable": True},
                    "date": {"type": "string", "nullable": True},
                    "verified_purchase": {"type": "boolean", "nullable": True},
                    "title": {"type": "string", "nullable": True},
                    "text": {"type": "string"},
                },
                "required": ["text"],
            },
        },
    },
    "required": ["reviews", "reviews_collected", "stopped_because"],
}

GOAL = (
    "Read this product page. Copy product facts exactly as shown (use null if not shown, never guess). "
    "Copy every review you can see, even if only some fields exist: use null for any field the page does not show, "
    "and copy partial or truncated text as shown. Never skip a review because a field is missing. "
    "Open the customer reviews: click 'See more reviews' / 'All reviews' / next / load more until "
    "there are no more reviews or the site stops you (login wall, captcha, block). Copy rating, date, "
    "verified-purchase flag, title and text exactly, without rewording. "
    "In stopped_because say briefly why you stopped (for example 'no more reviews', 'login required', 'blocked'). "
    "reviews_collected must equal the number of items in reviews."
)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rank", type=int, required=True)
    ap.add_argument("--source", required=True)
    ap.add_argument("--url", required=True)
    ap.add_argument("--stealth", action="store_true")
    args = ap.parse_args()

    brands = json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))["brands"]
    brand = next(b for b in brands if b["rank"] == args.rank)

    kwargs = {"goal": GOAL, "url": args.url, "output_schema": SCHEMA}
    if args.stealth:
        kwargs["browser_profile"] = BrowserProfile.STEALTH
    run = TinyFish().agent.run(**kwargs)

    payload = run.model_dump() if hasattr(run, "model_dump") else {"raw": str(run)}
    record = {"rank": brand["rank"], "brand": brand["name"], "source": args.source,
              "source_url": args.url, "scraped_at": datetime.now(timezone.utc).isoformat(),
              "agent_run": payload}
    dest = ROOT / "data" / "02_raw" / "reviews" / f'{brand["rank"]:02d}_{brand["slug"]}__{args.source}.json'
    dest.write_text(json.dumps(record, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    print("saved", dest)
    print("status:", payload.get("status"), "| error:", payload.get("error"))
    res = payload.get("result") or {}
    if isinstance(res, dict):
        print("reviews_collected:", res.get("reviews_collected"), "| stopped_because:", res.get("stopped_because"))


if __name__ == "__main__":
    main()

