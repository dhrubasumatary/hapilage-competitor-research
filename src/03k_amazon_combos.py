"""Amazon: try filter combinations the first run did not use, and report which ones still add NEW review ids.

Usage: python src/03k_amazon_combos.py <rank> [--keywords]
First run used: reviewerType=all_reviews x (filterByStar | filterByKeyword) x sortBy (recent | helpful), and no formatType.
New combos here: formatType=all_formats (merges all variants), mediaType=media_reviews_only, star x all_formats x sort,
and with --keywords: star x keyword (6 keywords) on top of all_formats.
Local signed-in Chrome (.browser_profile), one tab, images blocked, 4-8 s between pages. Appends only NEW ids to
{rank:02d}_{slug}__amazon_in.jsonl (collector local_chrome). Log: data/logs/amazon_combos.jsonl (per combo: on_page, new).
Stops on captcha / sign-in wall. A combo that errors is logged as failed, not as zero.
"""
import importlib.util
import json
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
s = importlib.util.spec_from_file_location("rv", ROOT / "src" / "03_amazon_reviews.py")
rv = importlib.util.module_from_spec(s)
s.loader.exec_module(rv)
STARS = rv.STARS
KW = ["pain", "knee", "relief", "price", "tablet", "result"]


def combos(with_kw):
    base = "reviewerType=all_reviews&formatType=all_formats"
    out = [f"{base}&mediaType=media_reviews_only&sortBy=recent", f"{base}&mediaType=media_reviews_only&sortBy=helpful"]
    for sort in ("recent", "helpful"):
        out.append(f"{base}&sortBy={sort}")
        out += [f"{base}&filterByStar={st}&sortBy={sort}" for st in STARS]
    if with_kw:
        out += [f"{base}&filterByStar={st}&filterByKeyword={k}&sortBy=recent" for st in STARS for k in KW]
    return out


def main():
    rank = int(sys.argv[1])
    runner = importlib.util.module_from_spec(importlib.util.spec_from_file_location("r", ROOT / "src" / "run_amazon_local.py"))
    runner.__spec__.loader.exec_module(runner)
    asin = runner.asins()[rank]
    brand = next(b for b in json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))["brands"] if b["rank"] == rank)
    out = ROOT / "data" / "02_raw" / "reviews" / f'{rank:02d}_{brand["slug"]}__amazon_in.jsonl'
    seen = {json.loads(l)["review_id"] for l in out.read_text(encoding="utf-8").splitlines()}
    log = ROOT / "data" / "logs" / "amazon_combos.jsonl"
    total_new = 0
    with sync_playwright() as p, out.open("a", encoding="utf-8") as fo, log.open("a", encoding="utf-8") as fl:
        ctx = p.chromium.launch_persistent_context(str(rv.PROFILE), channel="chrome", headless=True, viewport={"width": 1000, "height": 700})
        ctx.route("**/*", lambda r: r.abort() if r.request.resource_type in ("image", "media", "font") else r.continue_())
        pg = ctx.pages[0] if ctx.pages else ctx.new_page()
        for combo in combos("--keywords" in sys.argv):
            new_c, on_c, state = 0, 0, "ok"
            for n in range(1, 11):
                url = f"https://www.amazon.in/product-reviews/{asin}/?{combo}&pageNumber=1"
                try:
                    if n == 1:
                        pg.goto(url, wait_until="domcontentloaded", timeout=60000)
                        pg.wait_for_timeout(1500)
                    elif not pg.evaluate(rv.JS_NEXT):
                        break
                    else:
                        pg.wait_for_timeout(3000)
                    state = rv.page_state(pg)
                    revs = rv.parse_reviews(pg) if state == "ok" else []
                except Exception as e:
                    state, revs = f"failed: {type(e).__name__}: {str(e)[:80]}", []
                at = datetime.now(timezone.utc).isoformat()
                fresh = 0
                for r in revs:
                    if r["review_id"] and r["review_id"] not in seen and r["text"]:
                        seen.add(r["review_id"])
                        r.update(rank=rank, brand=brand["name"], source="amazon_in", asin=asin, star_filter=combo, source_url=pg.url,
                                 scraped_at=at, collector="local_chrome")
                        fo.write(json.dumps(r, ensure_ascii=False) + "\n")
                        fresh += 1
                fo.flush()
                new_c += fresh
                on_c = len(revs)
                if state != "ok" or not revs:
                    break
                time.sleep(random.uniform(4, 8))
            total_new += new_c
            fl.write(json.dumps({"at": datetime.now(timezone.utc).isoformat(), "rank": rank, "combo": combo, "on_page_last": on_c, "new": new_c, "state": state}) + "\n")
            fl.flush()
            print(new_c, state, combo, flush=True)
            if state in ("captcha", "signin_wall"):
                print("STOP", state)
                break
        ctx.close()
    print("total new", total_new)


if __name__ == "__main__":
    main()
