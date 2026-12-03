"""Spot-check reviews added by the gap push against the live amazon.in page: re-walk the same filter URL (show-more pages) and look for the review id and the text.
Writes data/logs/amazon_gap_spot_check.json."""
import importlib.util
import json
import re
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT = Path(__file__).resolve().parent.parent
s = importlib.util.spec_from_file_location("rv", ROOT / "src" / "03_amazon_reviews.py")
rv = importlib.util.module_from_spec(s)
s.loader.exec_module(rv)
rows = [json.loads(l) for f in (ROOT / "data/02_raw/reviews").glob("*__amazon_in.jsonl") for l in f.read_text(encoding="utf-8").splitlines()]
new = [r for r in rows if r["scraped_at"] >= "2026-12-02T17:30" and "filterByKeyword" in (r.get("star_filter") or "")][:5]
out = []
with sync_playwright() as p:
    ctx = p.chromium.launch_persistent_context(str(ROOT / ".browser_profile"), channel="chrome", headless=True)
    pg = ctx.pages[0] if ctx.pages else ctx.new_page()
    for r in new:
        hit = None
        for n in range(1, 11):
            if n == 1:
                pg.goto(f"https://www.amazon.in/product-reviews/{r['asin']}/?{r['star_filter']}&pageNumber=1", wait_until="domcontentloaded")
            elif not pg.evaluate(rv.JS_NEXT):
                break
            pg.wait_for_timeout(3000)
            hit = next((x for x in rv.parse_reviews(pg) if x["review_id"] == r["review_id"]), None)
            if hit:
                break
        out.append({"review_id": r["review_id"], "asin": r["asin"], "found_live": bool(hit), "text_same": bool(hit) and hit["text"] == r["text"],
                    "text_start": r["text"][:60]})
    ctx.close()
(ROOT / "data/logs/amazon_gap_spot_check.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
print(sum(o["found_live"] for o in out), "found live,", sum(o["text_same"] for o in out), "same text, of", len(out))
