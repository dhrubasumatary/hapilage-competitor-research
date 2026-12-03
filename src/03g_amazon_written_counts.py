"""Read Amazon's OWN written-review count per ASIN (signed-in local Chrome, one tab, images blocked).

Usage: python src/03g_amazon_written_counts.py [rank ...]
Opens /product-reviews/{asin}/?reviewerType=all_reviews and copies the text of the filter-info line
("1,172 global ratings | 153 global reviews" style). Parses the written count from that text only; null if unreadable.
Also searches amazon.in for ranks 15, 18, 19, 22 (no ASIN yet) and logs the top hits, never guessing an ASIN.
Writes data/01_urls/amazon_written_counts.json. Log: data/logs/amazon_written_counts.log.
"""
import importlib.util
import json
import random
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "01_urls" / "amazon_written_counts.json"
SEARCH = {15: "Apollo Life joint health tablets", 18: "Abbott Durajoint Plus capsule", 19: "Dr Reddys Cartilox sachet",
          22: "MRL Cartioflex tablet"}


def load(name):
    s = importlib.util.spec_from_file_location(name, ROOT / "src" / f"{name}.py")
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def num(s):
    return int(s.replace(",", "")) if s else None


def parse(txt):
    """Return (ratings, written) from text such as '2,759 global ratings | 268 global reviews'."""
    t = txt or ""
    r = re.search(r"([\d,]+)\s+(?:global\s+)?ratings?", t, re.I)
    w = re.search(r"([\d,]+)\s+(?:global\s+|customer\s+)?reviews?", t, re.I)
    return (num(r.group(1)) if r else None), (num(w.group(1)) if w else None)


JS = """() => {
  const q = s => { const n = document.querySelector(s); return n ? n.innerText.trim() : null; };
  return {info: q('[data-hook="cr-filter-info-review-rating-count"]'), total: q('[data-hook="total-review-count"]'),
          avg: q('[data-hook="rating-out-of-text"]'), title: q('[data-hook="product-link"]'),
          body_head: document.body.innerText.slice(0, 400)};
}"""


def main():
    rv = load("03_amazon_reviews")
    runner = load("run_amazon_local")
    asins = runner.asins()
    ranks = [int(x) for x in sys.argv[1:]] or sorted(asins)
    res = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {"counts": {}, "search": {}}
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(str(rv.PROFILE), channel="chrome", headless=True,
                                                   viewport={"width": 1100, "height": 800})
        ctx.route("**/*", lambda r: r.abort() if r.request.resource_type in ("image", "media", "font") else r.continue_())
        pg = ctx.pages[0] if ctx.pages else ctx.new_page()
        for rank in ranks:
            if rank in SEARCH and rank not in asins:
                url = "https://www.amazon.in/s?k=" + SEARCH[rank].replace(" ", "+")
                pg.goto(url, wait_until="domcontentloaded", timeout=60000)
                pg.wait_for_timeout(2500)
                hits = pg.evaluate("""() => Array.from(document.querySelectorAll('[data-asin]')).filter(e => e.dataset.asin)
                    .slice(0, 8).map(e => ({asin: e.dataset.asin, title: (e.querySelector('h2') || {}).innerText || null}))""")
                res["search"][str(rank)] = {"query": SEARCH[rank], "url": url, "top_hits": hits,
                                            "scraped_at": datetime.now(timezone.utc).isoformat()}
                print(rank, "search hits", [h["title"][:40] for h in hits if h["title"]][:5], flush=True)
                continue
            asin = asins[rank]
            url = f"https://www.amazon.in/product-reviews/{asin}/?reviewerType=all_reviews"
            e = {"asin": asin, "source_url": url, "scraped_at": datetime.now(timezone.utc).isoformat()}
            try:
                pg.goto(url, wait_until="domcontentloaded", timeout=60000)
                pg.wait_for_timeout(2000)
                state = rv.page_state(pg)
                e["page_state"] = state
                if state == "ok":
                    d = pg.evaluate(JS)
                    txt = d["info"] or d["total"]
                    ratings, written = parse(txt)
                    e.update(text_on_page=txt, ratings_count=ratings, written_count=written, product_title=d["title"])
                    if txt is None:
                        e["body_head"] = d["body_head"]
            except Exception as ex:
                e["error"] = f"{type(ex).__name__}: {str(ex)[:150]}"
            res["counts"][str(rank)] = e
            print(rank, asin, e.get("page_state"), e.get("text_on_page"), "->", e.get("written_count"), e.get("error", ""), flush=True)
            if e.get("page_state") in ("captcha", "signin_wall"):
                print("STOP:", e["page_state"])
                break
            pg.wait_for_timeout(int(random.uniform(4, 8) * 1000))
        ctx.close()
    OUT.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
