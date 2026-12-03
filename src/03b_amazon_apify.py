"""Amazon India reviews through the Apify actor web_wanderer/amazon-reviews-extractor.

Usage (token APIFY_API_TOKEN must be in .env; it is never printed):
    python src/03b_amazon_apify.py test                      # one product: Carbamide Forte B0CN1GSQLD, sort recent
    python src/03b_amazon_apify.py run  [--sort recent|helpful] [--keywords] [--ranks 1 2 ...]
    python src/03b_amazon_apify.py merge                     # ONLY after the local Chrome run has ended

- Raw actor output is saved untouched to data/02_raw/reviews/apify/{asin}__{sort}[__kw].json.
- Every run logs reviews got + cost to data/logs/apify_usage.jsonl. Stops before spend reaches the cap.
- merge: adds Apify reviews to {rank:02d}_{slug}__amazon_in.jsonl, deduped by review id, with a
  `collector` field (local_chrome / apify). Never run it while src/03_amazon_reviews.py is running.
"""
import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from apify_client import ApifyClient
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "02_raw" / "reviews" / "apify"
USAGE_LOG = ROOT / "data" / "logs" / "apify_usage.jsonl"
ACTOR = "web_wanderer/amazon-reviews-extractor"
# Owner ruling 2026-12-01: no card on the account, run until the free credit is gone (no self-imposed cap).
KEYWORDS = ["pain", "knee", "relief", "price", "costly", "smell", "size", "tablet", "side effect",
            "stomach", "fake", "result", "doctor", "month", "weeks", "taste", "packaging", "expiry"]


def now():
    return datetime.now(timezone.utc).isoformat()


def targets():
    """rank -> asin for the 11 digital-first + the non-digital ASINs found in flagships_batch23.json."""
    out = {}
    for r, v in json.loads((ROOT / "config" / "flagships.json").read_text(encoding="utf-8"))["amazon_in"].items():
        if v:
            out[int(r)] = v["asin"]
    b23 = json.loads((ROOT / "config" / "flagships_batch23.json").read_text(encoding="utf-8"))
    for r, v in b23.items():
        if not r.isdigit():
            continue
        u = ((v.get("platforms") or {}).get("amazon_in") or {}).get("url")
        m = re.search(r"/(?:dp|product-reviews)/([A-Z0-9]{10})", u or "")
        if m:
            out[int(r)] = m.group(1)
    return dict(sorted(out.items()))


def get(o, *names):
    for n in names:
        v = o.get(n) if isinstance(o, dict) else getattr(o, n, None)
        if v is not None:
            return v
    return None


def month_usd(client):
    try:
        u = client.user().monthly_usage()
        return float(get(u, "totalUsageCreditsUsdAfterVolumeDiscount", "total_usage_credits_usd_after_volume_discount") or 0)
    except Exception:
        return None


def run_one(client, rank, asin, sort, keywords, spent):
    inp = {"products": [asin], "region": "amazon.in", "all_stars": True, "include_variants": True,
           "sort": sort, "limit": 10}
    if keywords:
        inp["keywords"] = KEYWORDS
    run = client.actor(ACTOR).call(run_input=inp)
    if str(get(run, "status")).upper().endswith("ABORTED") or str(get(run, "status")).upper().endswith("FAILED"):
        print("RUN NOT SUCCEEDED:", get(run, "status"), get(run, "statusMessage", "status_message"))
        return None
    ds = get(run, "defaultDatasetId", "default_dataset_id")
    items = list(client.dataset(ds).iterate_items())
    RAW.mkdir(parents=True, exist_ok=True)
    f = RAW / f"{asin}__{sort}{'__kw' if keywords else ''}.json"
    f.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    cost = get(run, "usageTotalUsd", "usage_total_usd")
    after = month_usd(client)
    row = {"at": now(), "rank": rank, "asin": asin, "sort": sort, "keywords": keywords, "reviews_got": len(items),
           "unique_ids": len({i.get("reviewId") for i in items}), "run_cost_usd": cost, "account_month_usd": after,
           "status": str(get(run, "status")), "run_id": get(run, "id"), "file": str(f.relative_to(ROOT))}
    with USAGE_LOG.open("a", encoding="utf-8") as fo:
        fo.write(json.dumps(row) + "\n")
    print({k: v for k, v in row.items() if k not in ("run_id",)})
    return float(cost or 0)


def local_ids(asin_rows):
    return {r["review_id"] for r in asin_rows}


def merge():
    brands = {b["rank"]: b for b in json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))["brands"]}
    for rank, asin in targets().items():
        files = sorted(RAW.glob(f"{asin}__*.json"))
        if not files:
            continue
        b = brands[rank]
        path = ROOT / "data" / "02_raw" / "reviews" / f'{rank:02d}_{b["slug"]}__amazon_in.jsonl'
        rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []
        for r in rows:
            r.setdefault("collector", "local_chrome")
        seen = {r["review_id"] for r in rows}
        added = 0
        for f in files:
            for i in json.loads(f.read_text(encoding="utf-8")):
                rid = i.get("reviewId")
                if not rid or not i.get("reviewText") or ("customer_review-" + rid) in seen or rid in seen:
                    continue
                seen.add(rid)
                rows.append({"review_id": "customer_review-" + rid, "rating": i.get("rating"),
                             "date_text": i.get("reviewedIn"), "verified_purchase": i.get("verifiedPurchase"),
                             "title": i.get("reviewTitle"), "text": i.get("reviewText"),
                             "variant": "; ".join(i.get("variantSpecs") or []) or None, "rank": rank,
                             "brand": b["name"], "source": "amazon_in", "asin": asin,
                             "star_filter": f"apify:{f.stem.split('__', 1)[1]}", "source_url": i.get("reviewUrl"),
                             "scraped_at": i.get("scrapedAt") or now(), "collector": "apify"})
                added += 1
        tmp = path.with_suffix(".tmp")
        tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        tmp.replace(path)
        print(f"rank {rank} {asin}: +{added} apify, total {len(rows)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["test", "run", "merge"])
    ap.add_argument("--sort", default="recent", choices=["recent", "helpful"])
    ap.add_argument("--keywords", action="store_true")
    ap.add_argument("--ranks", type=int, nargs="*")
    a = ap.parse_args()
    if a.cmd == "merge":
        return merge()
    load_dotenv(ROOT / ".env")
    token = os.environ.get("APIFY_API_TOKEN")
    if not token:
        sys.exit("APIFY_API_TOKEN is not in .env yet.")
    client = ApifyClient(token)
    t = targets()
    todo = {2: "B0CN1GSQLD"} if a.cmd == "test" else {r: x for r, x in t.items() if not a.ranks or r in a.ranks}
    spent = 0.0
    for rank, asin in todo.items():
        try:
            c = run_one(client, rank, asin, a.sort, a.keywords, spent)
        except Exception as e:  # credit exhausted / limit reached: stop, keep what is saved
            print(f"STOPPED at rank {rank}: {type(e).__name__}: {str(e)[:200]}")
            sys.exit(3)
        if c is None:
            sys.exit(3)
        spent += c
    print(f"session spend ${spent:.3f}")


if __name__ == "__main__":
    main()
