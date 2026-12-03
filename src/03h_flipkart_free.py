"""Flipkart reviews with plain requests (no Apify, no browser). Fills the gap left by the Apify actor's ~200 cap.

Usage: python src/03h_flipkart_free.py [rank ...]      (default: ranks whose saved count is below Flipkart's own written count)
Reads Flipkart's /product-reviews/ page (window.__INITIAL_STATE__ JSON), 10 reviews per page, for 4 sort orders
(default, MOST_RECENT, POSITIVE_FIRST, NEGATIVE_FIRST). Each order is walked page by page until Flipkart returns an empty page (about page 11).
Appends new rows to data/02_raw/reviews/{rank:02d}_{slug}__flipkart.jsonl (dedupe by Flipkart review id, text unchanged).
Own written count comes from data/01_urls/flipkart_counts_r4b.json. Log: data/logs/flipkart_free.jsonl.
Network error or block = logged as failed, never as 0 reviews. 2-4 s between requests.
shortcut: Flipkart serves only the pages its sort order exposes; if all 4 orders stall below the written count, the rest is not reachable anonymously.
"""
import importlib.util
import json
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
REV = ROOT / "data" / "02_raw" / "reviews"
H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36",
     "Accept-Language": "en-IN"}
ORDERS = [None, "MOST_RECENT", "POSITIVE_FIRST", "NEGATIVE_FIRST"]
MAX_PAGES = 12  # Flipkart serves 10 pages x 10 reviews per sort order to anonymous requests (checked: page 11 is empty)


def now():
    return datetime.now(timezone.utc).isoformat()


def find(o, out):
    if isinstance(o, dict):
        if "certifiedBuyer" in o and "text" in o:
            out.append(o)
        for v in o.values():
            find(v, out)
    elif isinstance(o, list):
        for v in o:
            find(v, out)


def page(url):
    r = requests.get(url, headers=H, timeout=40)
    r.raise_for_status()
    k = "__INITIAL_STATE__ = "
    i = r.text.find(k)
    if i < 0:
        raise RuntimeError("no __INITIAL_STATE__ (blocked or layout changed)")
    out = []
    find(json.JSONDecoder().raw_decode(r.text[i + len(k):])[0], out)
    return out


def log(e):
    with (ROOT / "data" / "logs" / "flipkart_free.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": now(), **e}, ensure_ascii=False) + "\n")
    print(e, flush=True)


def main():
    s = importlib.util.spec_from_file_location("fk", ROOT / "src" / "03d_flipkart_apify.py")
    fk = importlib.util.module_from_spec(s)
    s.loader.exec_module(fk)
    table = fk.table()
    counts = json.loads((ROOT / "data" / "01_urls" / "flipkart_counts_r4b.json").read_text(encoding="utf-8"))
    brands = {b["rank"]: b for b in json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))["brands"]}
    table[23] = ("https://www.flipkart.com/pure-nutrition-glucosamine-tablets-msm-boswellia-joint-support-supplements/p/itm520f6370bce2f", "search")
    want = [int(x) for x in sys.argv[1:]]
    for rank, (url, _) in table.items():
        c = counts.get(str(rank)) or {}
        path = next(iter(REV.glob(f"{rank:02d}_*__flipkart.jsonl")), None) or REV / f'{rank:02d}_{brands[rank]["slug"]}__flipkart.jsonl'
        seen = {json.loads(l)["review_id"] for l in path.read_text(encoding="utf-8").splitlines()} if path.exists() else set()
        written = c.get("written")
        if not url or (want and rank not in want) or (not want and (written is None or len(seen) >= 0.95 * written)):
            continue
        base = fk.reviews_url(url)
        new = 0
        stop = {}
        for order in ORDERS:
            for pn in range(1, MAX_PAGES + 1):
                q = f"?page={pn}" + (f"&sortOrder={order}" if order else "")
                try:
                    items = page(base + q)
                except Exception as e:
                    log({"rank": rank, "order": order, "page": pn, "failed": f"{type(e).__name__}: {str(e)[:120]}"})
                    stop[str(order)] = "failed: " + type(e).__name__
                    break
                fresh = [i for i in items if i.get("id") and i["id"] not in seen and (i.get("text") or "").strip()]
                at = now()
                with path.open("a", encoding="utf-8") as f:
                    for i in fresh:
                        seen.add(i["id"])
                        f.write(json.dumps({"review_id": i["id"], "rating": i.get("rating"), "date": i.get("created"),
                                            "title": i.get("title"), "text": i.get("text"), "author": i.get("author"),
                                            "verified_purchase": i.get("certifiedBuyer"), "likes": i.get("helpfulCount"),
                                            "rank": rank, "brand": brands[rank]["name"], "source": "flipkart",
                                            "product_name": None, "source_url": base + q, "scraped_at": at,
                                            "collector": "flipkart_plain_requests"}, ensure_ascii=False) + "\n")
                new += len(fresh)
                if not items:
                    stop[str(order)] = f"empty page {pn}"
                    break
                time.sleep(random.uniform(2, 4))
            if written and len(seen) >= written:
                break
        log({"rank": rank, "flipkart_written_count": written, "new": new, "total_now": len(seen), "stops": stop})


if __name__ == "__main__":
    main()
