"""Spot check: compare saved Amazon reviews with the live public product page.

Usage: python src/04_amazon_spot_check.py --rank 1 --asin B0FLQFNQDS [--n 10]

Limit: single-review and review-list pages need a signed-in account. While the signed-in
session is throttled, only reviews shown on the public product page can be checked.
Picks up to n random saved reviews that are visible on the live page and compares rating,
title and text (exact, and with whitespace collapsed). Appends the result to
data/logs/amazon_spot_check.jsonl.
"""
import argparse
import importlib.util
import json
import random
import re
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("dp", ROOT / "src" / "03_amazon_dp_reviews.py")
dp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dp)


def ws(s):
    return re.sub(r"\s+", " ", s or "").strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rank", type=int, required=True)
    ap.add_argument("--asin", required=True)
    ap.add_argument("--n", type=int, default=10)
    args = ap.parse_args()
    brand = next(b for b in json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))["brands"]
                 if b["rank"] == args.rank)
    f = ROOT / "data" / "02_raw" / "reviews" / f'{brand["rank"]:02d}_{brand["slug"]}__amazon_in.jsonl'
    saved = {r["review_id"]: r for r in map(json.loads, f.read_text(encoding="utf-8").splitlines())}
    url = f"https://www.amazon.in/dp/{args.asin}"
    page = requests.get(url, headers={"User-Agent": dp.UA, "Accept-Language": "en-IN,en;q=0.9"}, timeout=30).text
    live = {r["review_id"]: r for r in dp.parse(page)}
    pool = [i for i in saved if i in live]
    pick = random.sample(pool, min(args.n, len(pool)))
    rows = []
    for i in pick:
        s, l = saved[i], live[i]
        rows.append({"review_id": i, "saved_via": s.get("star_filter"),
                     "rating": s["rating"] == l["rating"], "title": ws(s["title"]) == ws(l["title"]),
                     "text_exact": s["text"] == l["text"], "text_ws": ws(s["text"]) == ws(l["text"])})
    matched = sum(r["rating"] and r["title"] and r["text_ws"] for r in rows)
    res = {"at": datetime.now(timezone.utc).isoformat(), "rank": args.rank, "asin": args.asin, "url": url,
           "saved_total": len(saved), "visible_on_live_page": len(live), "checkable": len(pool),
           "n_checked": len(rows), "n_matched": matched,
           "n_text_exact": sum(r["text_exact"] for r in rows), "rows": rows}
    with (ROOT / "data" / "logs" / "amazon_spot_check.jsonl").open("a", encoding="utf-8") as fo:
        fo.write(json.dumps(res, ensure_ascii=False) + "\n")
    print({k: v for k, v in res.items() if k != "rows"})
    for r in rows:
        if not (r["rating"] and r["title"] and r["text_ws"]):
            print("MISMATCH", r)


if __name__ == "__main__":
    main()
