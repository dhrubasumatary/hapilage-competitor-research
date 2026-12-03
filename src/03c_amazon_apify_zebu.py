"""Amazon India reviews via Apify actor delicious_zebu/amazon-reviews-scraper-with-advanced-filters
(reads amazon.in reviews without a login). Needs APIFY_API_TOKEN in .env (never printed).

Usage:
  python src/03c_amazon_apify_zebu.py save-last 17        # save the owner's last run (Shallaki) for a rank
  python src/03c_amazon_apify_zebu.py run 25 24 21 ...    # one paid run per rank, each capped at $0.90
  python src/03c_amazon_apify_zebu.py merge               # add Apify rows to the main jsonl (only when no local run is active)

Raw output: data/02_raw/reviews/{rank:02d}_{slug}__amazon_in_apify.jsonl (review text unchanged, full actor item in `apify_item`).
Log: data/logs/apify_zebu.jsonl. When credit runs out (402 / charge limit) it stops with exit code 4.
"""
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from apify_keys import Apify

ROOT = Path(__file__).resolve().parent.parent
REV = ROOT / "data" / "02_raw" / "reviews"
LOG = ROOT / "data" / "logs" / "apify_zebu.jsonl"
ACTOR = "delicious_zebu/amazon-reviews-scraper-with-advanced-filters"
MAX_CHARGE = 0.9
INPUT = {"country": "India", "max_reviews": 300, "unique_only": True, "sort_reviews_by": ["helpful", "recent"],
         "filter_by_verified_purchase_only": ["all_reviews", "avp_only_reviews"],
         "filter_by_ratings": ["all_stars", "five_star", "four_star", "three_star", "two_star", "one_star", "positive", "critical"],
         "filter_by_mediaType": ["all_contents"], "variant_scope": "all_variants", "get_customers_say": False,
         "include_personal_data": False}


def now():
    return datetime.now(timezone.utc).isoformat()


def g(o, *names):
    for n in names:
        v = o.get(n) if isinstance(o, dict) else getattr(o, n, None)
        if v is not None:
            return v


def brands():
    return {b["rank"]: b for b in json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))["brands"]}


def asins():
    spec = __import__("importlib.util").util.spec_from_file_location("runner", ROOT / "src" / "run_amazon_local.py")
    m = __import__("importlib.util").util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.asins()


def out_path(rank):
    return REV / f'{rank:02d}_{brands()[rank]["slug"]}__amazon_in_apify.jsonl'


def save(rank, asin, items, note):
    b = brands()[rank]
    p = out_path(rank)
    seen = {json.loads(l)["review_id"] for l in p.read_text(encoding="utf-8").splitlines()} if p.exists() else set()
    n = 0
    with p.open("a", encoding="utf-8") as f:
        for i in items:
            rid = i.get("ReviewId")
            if not rid or rid in seen or not (i.get("ReviewContent") or "").strip():
                continue
            seen.add(rid)
            try:
                rating = float(i.get("ReviewScore"))
            except (TypeError, ValueError):
                rating = None
            f.write(json.dumps({
                "review_id": rid, "rating": rating, "date_text": i.get("ReviewDate"),
                "verified_purchase": str(i.get("Verified")).lower() == "true", "title": i.get("ReviewTitle"),
                "text": i.get("ReviewContent"), "variant": "; ".join(i.get("Variant") or []) or None,
                "rank": rank, "brand": b["name"], "source": "amazon_in", "asin": asin, "collector": "apify_zebu",
                "source_url": i.get("ReviewUrl"), "scraped_at": now(), "apify_item": i}, ensure_ascii=False) + "\n")
            n += 1
    return n, len(items), len(seen)


def log(row):
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": now(), **row}) + "\n")
    print({k: v for k, v in row.items() if k != "run_id"}, flush=True)


def client():
    return Apify()  # APIFY_API_TOKEN first, APIFY_API_TOKEN_2 when the first is spent (src/apify_keys.py)


def merge():
    for p in sorted(REV.glob("*__amazon_in_apify.jsonl")):
        main = REV / p.name.replace("__amazon_in_apify", "__amazon_in")
        rows = [json.loads(l) for l in main.read_text(encoding="utf-8").splitlines()] if main.exists() else []
        for r in rows:
            r.setdefault("collector", "local_chrome")
        seen = {r["review_id"] for r in rows}
        add = 0
        for l in p.read_text(encoding="utf-8").splitlines():
            r = json.loads(l)
            if r["review_id"] in seen:
                continue
            r.pop("apify_item", None)  # full raw item stays in the _apify.jsonl file
            r["star_filter"] = "apify_zebu"
            rows.append(r)
            seen.add(r["review_id"])
            add += 1
        tmp = main.with_suffix(".tmp")
        tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        tmp.replace(main)
        print(f"{main.name}: +{add} from apify, total {len(rows)}")


def main():
    cmd = sys.argv[1]
    cap, max_reviews = MAX_CHARGE, INPUT["max_reviews"]
    args = sys.argv[2:]
    if cmd == "run-alt":  # different filter slice: star filters only, newest first. python ... run-alt 1.3 2 17
        cap, max_reviews, args, cmd = float(args[0]), 500, args[1:], "run"
        INPUT.update(sort_reviews_by=["recent"], filter_by_ratings=["five_star", "four_star", "three_star", "two_star", "one_star"],
                     filter_by_verified_purchase_only=["avp_only_reviews", "all_reviews"])
    if cmd == "run-full":  # full filter set, bigger cap: python src/03c_amazon_apify_zebu.py run-full 1.3 12 5 1 8
        cap, max_reviews, args = float(args[0]), 500, args[1:]
        cmd = "run"
    if cmd == "save-dataset":  # python src/03c_amazon_apify_zebu.py save-dataset <rank> <dataset_id>
        c = client()
        rank = int(args[0])
        items = c.dataset_items(args[1])
        a = asins()
        assert items and items[0]["ASIN"] == a[rank], "dataset ASIN does not match rank"
        log({"cmd": "save-dataset", "rank": rank, "asin": a[rank], "dataset": args[1], "saved_new/items/total": save(rank, a[rank], items, "dataset"),
             "amazon_says": items[0].get("RatingTypeTotalReviews")})
        return
    ranks = [int(x) for x in args]
    if cmd == "merge":
        return merge()
    c = client()
    a = asins()
    if cmd == "save-last":
        r = c.client.actor(ACTOR).last_run().get()
        items = list(c.client.dataset(g(r, "defaultDatasetId", "default_dataset_id")).iterate_items())
        asin = items[0]["ASIN"]
        rank = ranks[0]
        assert a[rank] == asin, f"last run ASIN {asin} is not rank {rank}'s {a[rank]}"
        log({"cmd": "save-last", "rank": rank, "asin": asin, "saved_new/items/total": save(rank, asin, items, "last_run"),
             "run_cost_usd": g(r, "usageTotalUsd", "usage_total_usd"), "run_id": g(r, "id")})
        return
    for rank in ranks:
        asin = a[rank]
        try:
            r, items = c.call(ACTOR, {**INPUT, "max_reviews": max_reviews, "ASIN_or_URL": [f"https://www.amazon.in/dp/{asin}"]}, cap)
            status = str(g(r, "status"))
        except Exception as e:
            log({"rank": rank, "asin": asin, "error": f"{type(e).__name__}: {str(e)[:200]}", "stopped": True})
            sys.exit(4)
        log({"rank": rank, "asin": asin, "status": status, "items": len(items), "saved_new/items/total": save(rank, asin, items, "run"),
             "amazon_says": items[0].get("RatingTypeTotalReviews") if items else None,
             "amazon_says_count": items[0].get("RatingTypeTotalReviewsCount") if items else None,
             "run_cost_usd": g(r, "usageTotalUsd", "usage_total_usd"), "run_id": g(r, "id")})
        if "SUCCEEDED" not in status:  # charge limit reached or failed: stop cleanly
            log({"stopped": True, "reason": f"run status {status}"})
            sys.exit(4)


if __name__ == "__main__":
    main()
