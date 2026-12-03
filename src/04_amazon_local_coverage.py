"""Write data/02_raw/reviews/amazon_local_coverage.json and spot-check 10 random reviews live.

Usage: python src/04_amazon_local_coverage.py "<stop reason for incomplete ranks>" [--no-spot]
Counts come from saved files only (reviews jsonl, *.status.json, amazon_product_totals.json).
Spot check: opens 10 random saved reviews (across all brands) on amazon.in/gp/customer-reviews/{id}
in the local signed-in Chrome profile and compares rating, title and text (whitespace collapsed).
Run it only when the collection run is finished (one browser at a time).
"""
import importlib.util
import json
import random
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RANKS = [1, 2, 3, 4, 5, 7, 8, 11, 12, 16, 23, 17, 6, 9, 10, 13, 14, 20, 21, 24, 25]  # last 10 = non-digital flagships (batch23)
_s = importlib.util.spec_from_file_location("runner", ROOT / "src" / "run_amazon_local.py")
runner = importlib.util.module_from_spec(_s)
_s.loader.exec_module(runner)
NOTES = {16: "ASIN check: config picks B08Z7N3JDK (Vlado's Himalayan Organics Veg Glucosamine Tablets with Vitamin D3, 294 ratings on amazon.in). "
             "data/02_raw/products/16_himalayan_organics.json describes a different SKU, Glucosamine Chondroitin MSM with Boswellia, "
             "taken from 1mg and the brand site, not from Amazon. No other Himalayan Organics ASIN with more ratings was found, so B08Z7N3JDK was scraped. "
             "FLAG for the product-file owner: the SKU differs between Amazon and the product file."}
FILTERS_TOTAL = 28
ASIN_NOTES = {r: "Amazon shows no written reviews / product not found: Apify zebu returned 0 and the local Chrome run (28/28 filters ok) saved 0. "
              "ASIN re-checked once on its public product page (no review count shown)." for r in (9, 10, 20, 21)}
LOCAL_STOP = ("Local Chrome run (run_amazon_local.py) was stopped on purpose at about 16:34 IST on 2026-12-01 because Apify zebu covered every rank "
              "in its queue and local pages gave 0 new reviews. Saved local files were kept. Ranks 20 and 21 were not run locally to the end.")
spec = importlib.util.spec_from_file_location("rv", ROOT / "src" / "03_amazon_reviews.py")
rv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rv)


def ws(s):
    return re.sub(r"\s+", " ", s or "").strip()


def spot_check(rows_by_rank, n=10):
    from playwright.sync_api import sync_playwright
    pool = [r for rows in rows_by_rank.values() for r in rows]
    pick = random.sample(pool, min(n, len(pool)))
    out = []
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(str(rv.PROFILE), channel="chrome", headless=True)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        for s in pick:
            url = f"https://www.amazon.in/gp/customer-reviews/{s['review_id']}"
            res = {"rank": s["rank"], "review_id": s["review_id"], "url": url}
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(2000)
                state = rv.page_state(page)
                # The single-review page has a different layout, so compare against the page text instead of the list parser.
                body = ws(page.inner_text("body")) if state == "ok" else ""
                res.update(page_state=state, found=bool(body))
                if body:
                    res.update(rating=bool(page.query_selector("[data-hook='review-star-rating'], .a-icon-star, .review-rating")),
                               title=ws(s["title"]) in body, text=ws(s["text"]) in body, text_exact=s["text"] in page.inner_text("body"))
            except Exception as e:
                res.update(error=f"{type(e).__name__}: {str(e)[:120]}")
            out.append(res)
            page.wait_for_timeout(random.randint(4000, 8000))
        ctx.close()
    ok = [r for r in out if r.get("found") and r["rating"] and r["title"] and r["text"]]
    return {"at": datetime.now(timezone.utc).isoformat(), "n_checked": len(out), "n_matched": len(ok),
            "n_text_exact": sum(bool(r.get("text_exact")) for r in out), "rows": out}


def main():
    reason = sys.argv[1]
    brands = {b["rank"]: b for b in json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))["brands"]}
    flags = json.loads((ROOT / "config" / "flagships.json").read_text(encoding="utf-8"))["amazon_in"]
    totals = json.loads((ROOT / "data" / "01_urls" / "amazon_product_totals.json").read_text(encoding="utf-8"))
    entries, rows_by_rank = [], {}
    zl = ROOT / "data" / "logs" / "apify_zebu.jsonl"
    apify_got = {}
    says = {}
    for x in (json.loads(l) for l in zl.read_text(encoding="utf-8").splitlines()) if zl.exists() else []:
        if "rank" in x and "items" in x or x.get("cmd") == "save-last":
            apify_got[x["rank"]] = (x.get("saved_new/items/total") or [None, x.get("items")])[1]
            if x.get("amazon_says_count"):
                says[x["rank"]] = max(says.get(x["rank"], 0), x["amazon_says_count"])
    for rank in RANKS:
        b = brands[rank]
        f = {"asin": runner.asins()[rank]}
        base = ROOT / "data" / "02_raw" / "reviews" / f'{rank:02d}_{b["slug"]}__amazon_in'
        rows = [json.loads(l) for l in base.with_suffix(".jsonl").read_text(encoding="utf-8").splitlines()] \
            if base.with_suffix(".jsonl").exists() else []
        rows_by_rank[rank] = rows
        sf = base.with_suffix(".status.json")
        st = json.loads(sf.read_text()) if sf.exists() else {}
        done = len(st.get("done_filters", []))
        t = totals.get(f["asin"], {})
        if not t:  # non-digital ranks: totals from the product file (Amazon entry), if any
            pf = next(iter((ROOT / "data" / "02_raw" / "products").glob(f"{rank:02d}_*.json")))
            pj = json.loads(pf.read_text(encoding="utf-8"))
            a = next((e for e in pj if "amazon" in (e.get("source_url") or "")), {})
            t = {"ratings_total": a.get("ratings_count"), "ratings_total_text": f"rating {a.get('rating_avg')}",
                 "source_url": a.get("source_url"), "scraped_at": a.get("scraped_at")}
        entries.append({
            "rank": rank, "brand": b["name"], "asin": f["asin"],
            "amazon_ratings_total": t.get("ratings_total"),
            "amazon_ratings_total_source": {"text": t.get("ratings_total_text"), "url": t.get("source_url"),
                                            "scraped_at": t.get("scraped_at")} if t else None,
            "review_list_text_on_amazon": st.get("ratings_total_text"),
            "written_reviews_collected": len(rows),
            "filters_done": f"{done}/{FILTERS_TOTAL}",
            "complete": done >= FILTERS_TOTAL,
            "last_stop": st.get("last_stop"),
            "filters_ok": done, "filters_failed": len(st.get("failed_filters", [])),
            "stop_reason": None if done >= FILTERS_TOTAL else reason,
            "note": NOTES.get(rank),
            "collected_by": dict(__import__("collections").Counter(r.get("collector", "local_chrome") for r in rows)),
            "apify_zebu_got": apify_got.get(rank),
            "amazon_written_reviews_says": says.get(rank),
            "asin_check": ASIN_NOTES.get(rank),
        })
    spot = None if "--no-spot" in sys.argv else spot_check(rows_by_rank)
    ul = ROOT / "data" / "logs" / "apify_usage.jsonl"
    ap = [json.loads(x) for x in ul.read_text(encoding="utf-8").splitlines()] if ul.exists() else []
    zl2 = [json.loads(x) for x in zl.read_text(encoding="utf-8").splitlines()] if zl.exists() else []
    apify = {"web_wanderer/amazon-reviews-extractor": {"runs": ap, "reviews_got": sum(x["reviews_got"] for x in ap),
                                                       "verdict": "0 reviews on amazon.in (Carbamide B0CN1GSQLD; owner retest on Shallaki B006FE0LO0). Amazon India serves reviews only to signed-in users. Dropped."},
             "delicious_zebu/amazon-reviews-scraper-with-advanced-filters": {
                 "runs": zl2, "total_cost_usd": sum(float(x.get("run_cost_usd") or 0) for x in zl2),
                 "verdict": "Works without login. Main path for ranks 6, 13, 14, 17, 24, 25. 0 for ranks 9, 10, 20, 21."}}
    p = ROOT / "data" / "02_raw" / "reviews" / "amazon_local_coverage.json"
    p.write_text(json.dumps({"generated_at": datetime.now(timezone.utc).isoformat(),
                             "method": "local Playwright Chrome, owner's signed-in profile",
                             "local_chrome_stop": LOCAL_STOP, "ranks": entries, "apify": apify, "spot_check": spot}, indent=2, ensure_ascii=False), encoding="utf-8")
    for e in entries:
        print(e["rank"], e["brand"], e["amazon_ratings_total"], e["written_reviews_collected"], e["filters_done"])
    if spot:
        print("spot check:", spot["n_matched"], "/", spot["n_checked"])


if __name__ == "__main__":
    main()
