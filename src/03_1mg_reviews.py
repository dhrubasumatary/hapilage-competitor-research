"""Step 3a: read Tata 1mg reviews from the saved product page (no AI, no guessing).

Usage: python src/03_1mg_reviews.py --rank 16
Page must already be saved by 02_fetch_pages.py (URL in data/01_urls/other_batch1_picks.json).
1mg embeds `reviewsData` (all written reviews) and `ratingsInfo.header` ("48 ratings & 6 reviews")
in the page. Writes data/02_raw/reviews/{rank}_{slug}__tata_1mg.json.
Rank with no 1mg product (pick is null) is logged in data/logs/review_log.jsonl as no_product_on_1mg.
"""
import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
LOGS = ROOT / "data" / "logs"


def load_module(name):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, ROOT / "src" / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def log(entry):
    LOGS.mkdir(parents=True, exist_ok=True)
    with (LOGS / "review_log.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rank", type=int, required=True)
    a = ap.parse_args()
    site = load_module("03_site_reviews")
    brands = json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))["brands"]
    b = next(x for x in brands if x["rank"] == a.rank)
    url = json.loads((ROOT / "data" / "01_urls" / "other_batch1_picks.json").read_text(encoding="utf-8-sig"))[str(a.rank)]["tata_1mg"]
    now = datetime.now(timezone.utc).isoformat()
    dest = ROOT / "data" / "02_raw" / "reviews" / f'{b["rank"]:02d}_{b["slug"]}__tata_1mg.json'
    if not url:
        log({"rank": a.rank, "source": "tata_1mg", "at": now, "status": "no_product_on_1mg"})
        dest.write_text(json.dumps({"rank": a.rank, "brand": b["name"], "source": "tata_1mg", "source_url": None,
                                    "scraped_at": now, "stop_reason": "no_product_on_1mg", "reviews": []},
                                   indent=2), encoding="utf-8")
        return print(a.rank, "no 1mg product")
    pp = site.page_path(b["rank"], b["slug"], url)
    h = pp.read_text(encoding="utf-8") if pp.exists() else ""
    scraped_at = None
    for line in (LOGS / "fetch_log.jsonl").read_text(encoding="utf-8").splitlines():
        e = json.loads(line)
        if e.get("ok") and e["url"] == url:
            scraped_at = e["at"]
    # The product page shows only 3 reviews; the page's own API lists all written reviews.
    sku = re.search(r"otc(\d+)$", url).group(1)
    api = f"https://www.1mg.com/pwa-dweb-api/api/v5/skus/{sku}/reviews"
    rows, hdr, stop = [], None, None
    scraped_at = datetime.now(timezone.utc).isoformat()
    try:
        r = requests.get(api, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
        d = r.json()
        if r.status_code == 200:
            rr = d["data"]["ratings_and_reviews"]
            hdr = rr["overview"]["display_text"]
            for x in rr["reviews"]["values"]:
                rows.append({"rating": x.get("value"), "author": x.get("reviewer_name"),
                             "date": x.get("display_text"), "date_iso": x.get("rating_created_at"),
                             "title": None, "verified_purchase": x.get("is_verified"),
                             "text": x.get("review_description"), "source_review_id": x.get("id"),
                             "source_url": url, "scraped_at": scraped_at})
            stop = "api returned all written reviews"
        elif r.status_code == 400 and "No ratings found" in r.text:
            stop = "platform reports no ratings for this product"
        else:
            stop = f"blocked_or_error http {r.status_code}"
    except Exception as e:
        stop = f"blocked_or_error {type(e).__name__}: {str(e)[:100]}"
    if stop.startswith("blocked"):
        log({"rank": a.rank, "source": "tata_1mg", "url": api, "at": now, "status": stop})
    agg = next((x.get("aggregateRating") for x in site.ld_nodes(h) if x.get("aggregateRating")), None) if h else None
    out = {"rank": b["rank"], "brand": b["name"], "source": "tata_1mg", "source_url": url, "api_url": api,
           "scraped_at": scraped_at, "platform_header": hdr, "platform_aggregate": agg,
           "stop_reason": stop, "reviews_collected": len(rows), "reviews": rows}
    dest.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(a.rank, "reviews", len(rows), "| header:", out["platform_header"], "| stop:", stop)


if __name__ == "__main__":
    main()
