"""Step 3 (Amazon India): collect reviews with a plain script, using the saved login.

Usage: python src/03_amazon_reviews.py --rank 1 --asin B0FLQFNQDS [--max-pages 10]

How it works:
- Opens one local Chrome (Playwright, persistent profile .browser_profile/, made by src/00_amazon_login_local.py).
- Visits review pages for each star filter (1 to 5 stars), newest first, because Amazon
  shows only about 10 pages per filter. Filters together reach more reviews.
- Reads each review straight from the page (no AI, no rewording).
- Dedupes by Amazon's own review id. Appends to data/02_raw/reviews/{rank:02d}_{slug}__amazon_in.jsonl.
- Logs every page (ok, empty, sign-in wall, captcha) to data/logs/amazon_log.jsonl.
"""
import argparse
import json
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
PROFILE = ROOT / ".browser_profile"  # local Chrome profile with the owner's own Amazon sign-in
STARS = ["one_star", "two_star", "three_star", "four_star", "five_star"]
# Amazon shows only ~100 reviews per list. Different filters show different slices, so we
# walk many filters and dedupe by review id. Keywords match what the client wants to learn.
KEYWORDS = ["pain", "knee", "relief", "price", "costly", "smell", "size", "tablet", "side effect",
            "stomach", "fake", "result", "doctor", "month", "weeks", "taste", "packaging", "expiry"]


def filter_list():
    out = []
    for sort in ("recent", "helpful"):
        for star in STARS:
            out.append(f"reviewerType=all_reviews&filterByStar={star}&sortBy={sort}")
    for kw in KEYWORDS:
        out.append(f"reviewerType=all_reviews&filterByKeyword={kw.replace(' ', '+')}&sortBy=recent")
    return out


def now():
    return datetime.now(timezone.utc).isoformat()


def text(el, sel):
    node = el.query_selector(sel)
    return node.inner_text().strip() if node else None


JS_PARSE = r"""
() => Array.from(document.querySelectorAll('[data-hook="review"]')).map(el => {
  const t = s => { const n = el.querySelector(s); return n ? n.innerText.trim() : null; };
  const stars = t('[data-hook="review-star-rating"]') || t('[data-hook="cmps-review-star-rating"]');
  let title = null;
  const te = el.querySelector('[data-hook="review-title"]');
  if (te) {
    const spans = Array.from(te.querySelectorAll('span')).map(s => s.innerText.trim())
      .filter(s => s && !s.includes('out of 5 stars'));
    title = spans.length ? spans[spans.length - 1] : te.innerText.trim();
  }
  return {
    review_id: el.id || null,
    rating: stars ? parseFloat(stars) : null,
    date_text: t('[data-hook="review-date"]'),
    verified_purchase: !!el.querySelector('[data-hook="avp-badge"]'),
    title: title,
    text: t('[data-hook="review-body"]'),
    variant: t('[data-hook="format-strip"]'),
  };
})
"""


JS_NEXT = r"""
() => {
  const pick = [
    ['next-link', 'li.a-last:not(.a-disabled) a'],
    ['show-more', '[data-hook="show-more-button"]'],
    ['show-more', 'span[data-action="reviews:page-action"] a'],
  ];
  for (const [name, sel] of pick) {
    const n = document.querySelector(sel);
    if (n && n.offsetParent !== null) { n.click(); return name; }
  }
  return null;
}
"""


def parse_reviews(page):
    # One call into the page instead of dozens of round trips to the cloud browser.
    return page.evaluate(JS_PARSE)


def page_state(page):
    if "/ap/signin" in page.url:
        return "signin_wall"
    if page.evaluate("() => !!document.querySelector('form[action*=\"validateCaptcha\"]')"):
        return "captcha"
    title = page.title()
    if "503" in title or "Service Unavailable" in title or "Sorry! Something went wrong" in title:
        return "throttled"
    return "ok"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rank", type=int, required=True)
    ap.add_argument("--asin", required=True)
    ap.add_argument("--max-pages", type=int, default=10)
    ap.add_argument("--headed", action="store_true", help="show the Chrome window (default: headless)")
    args = ap.parse_args()

    brands = json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))["brands"]
    brand = next(b for b in brands if b["rank"] == args.rank)

    out = ROOT / "data" / "02_raw" / "reviews" / f'{brand["rank"]:02d}_{brand["slug"]}__amazon_in.jsonl'
    log = ROOT / "data" / "logs" / "amazon_log.jsonl"
    seen = set()
    if out.exists():
        for line in out.read_text(encoding="utf-8").splitlines():
            seen.add(json.loads(line)["review_id"])
    start_count = len(seen)

    summary = {}
    with sync_playwright() as p, out.open("a", encoding="utf-8") as fo, log.open("a", encoding="utf-8") as fl:
        ctx = p.chromium.launch_persistent_context(str(PROFILE), channel="chrome", headless=not args.headed,
                                                   viewport={"width": 1100, "height": 800})
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        # Skip images, fonts and video: lighter pages. Text is untouched.
        ctx.route("**/*", lambda r: r.abort() if r.request.resource_type in
                                  ("image", "media", "font") else r.continue_())
        stop_all = False
        status_file = out.with_suffix(".status.json")
        status = json.loads(status_file.read_text()) if status_file.exists() else {"done_filters": []}
        status.setdefault("failed_filters", [])
        consecutive_failed = 0
        for star in [c for c in filter_list() if c not in status["done_filters"]]:
            new_for_star = 0
            prev_on_page = 0
            filter_failed = False
            for n in range(1, args.max_pages + 1):
                url = (f"https://www.amazon.in/product-reviews/{args.asin}/?{star}&pageNumber={n}")
                entry = {"at": now(), "asin": args.asin, "star": star, "page": n, "url": url}
                state, reviews = "error", []
                for attempt in range(4):  # retries: closed page, dropped connection, Amazon 503
                    try:
                        if page.is_closed():
                            page = ctx.pages[0] if ctx.pages else ctx.new_page()
                        if n == 1:
                            page.goto(url, wait_until="domcontentloaded", timeout=60000)
                            page.wait_for_timeout(1500)
                        else:
                            how = page.evaluate(JS_NEXT)
                            entry["next_by"] = how
                            if not how:
                                state, reviews = "no_more_pages", []
                                break
                            page.wait_for_timeout(3000)
                            entry["url"] = url = page.url
                        state = page_state(page)
                        if state == "throttled" and attempt < 3:
                            wait = 60 * (attempt + 1)
                            print(f"  Amazon 503 (throttled). Waiting {wait}s, then reloading.")
                            entry.setdefault("throttle_waits", []).append(wait)
                            page.wait_for_timeout(wait * 1000)
                            page.goto(url, wait_until="domcontentloaded", timeout=60000)
                            page.wait_for_timeout(2000)
                            if n > 1:
                                # reload resets "show more", so redo the clicks to get back here
                                for _ in range(n - 1):
                                    if not page.evaluate(JS_NEXT):
                                        break
                                    page.wait_for_timeout(3000)
                            continue
                        reviews = parse_reviews(page) if state == "ok" else []
                        if state == "ok" and n == 1 and "ratings_total_text" not in status:
                            # Amazon's own totals, e.g. "1,234 global ratings, 210 with reviews"
                            status["ratings_total_text"] = page.evaluate(
                                "() => { const n = document.querySelector('[data-hook=\"cr-filter-info-review-rating-count\"]')"
                                " || document.querySelector('[data-hook=\"total-review-count\"]'); return n ? n.innerText.trim() : null; }")
                            status["product_title_on_page"] = page.evaluate(
                                "() => { const n = document.querySelector('[data-hook=\"product-link\"]'); return n ? n.innerText.trim() : null; }")
                        break
                    except Exception as e:
                        state, reviews = f"error: {type(e).__name__}: {str(e)[:150]}", []
                        entry["page_url_at_error"] = None if page.is_closed() else page.url
                        if page.is_closed():
                            try:
                                page = ctx.new_page()
                            except Exception as e2:
                                state = f"session lost: {type(e2).__name__}: {str(e2)[:120]}"
                                break
                        if attempt < 3:  # backoff before retrying a failed load (e.g. net::ERR_FAILED)
                            entry.setdefault("error_waits", []).append(30 * (attempt + 1))
                            time.sleep(30 * (attempt + 1))
                fresh = 0
                for r in reviews:
                    if not r["review_id"] or r["review_id"] in seen or not r["text"]:
                        continue
                    seen.add(r["review_id"])
                    r.update(rank=brand["rank"], brand=brand["name"], source="amazon_in", asin=args.asin,
                             star_filter=star, source_url=url, scraped_at=now())
                    fo.write(json.dumps(r, ensure_ascii=False) + "\n")
                    fresh += 1
                fo.flush()
                entry.update(state=state, on_page=len(reviews), new=fresh)
                fl.write(json.dumps(entry) + "\n")
                fl.flush()
                print(star, n, state, "on page", len(reviews), "new", fresh)
                new_for_star += fresh
                if state.startswith("error"):  # an errored filter is FAILED, never done
                    filter_failed = True
                    break
                if state.startswith("session lost"):
                    stop_all = True
                    break
                if state in ("signin_wall", "captcha", "throttled"):
                    stop_all = True
                    break
                grew = len(reviews) > prev_on_page if entry.get("next_by") == "show-more" else fresh > 0
                prev_on_page = len(reviews)
                if state == "no_more_pages" or len(reviews) == 0 or (n > 1 and not grew):
                    break
                time.sleep(random.uniform(4.0, 8.0))  # go slow to protect the account and avoid 503s
            summary[star] = new_for_star
            if stop_all:
                status["last_stop"] = {"at": now(), "filter": star, "state": state}
                break
            if filter_failed:
                if star not in status["failed_filters"]:
                    status["failed_filters"].append(star)
                consecutive_failed += 1
                print("FILTER FAILED (will retry on next run):", star, flush=True)
                status_file.write_text(json.dumps(status, indent=2))
                if consecutive_failed >= 3:
                    stop_all = True
                    status["last_stop"] = {"at": now(), "filter": star, "state": "3 filters failed in a row: " + state[:100]}
                    break
                continue
            consecutive_failed = 0
            if star in status["failed_filters"]:
                status["failed_filters"].remove(star)
            status["done_filters"].append(star)
            status_file.write_text(json.dumps(status, indent=2))
        try:
            ctx.close()
        except Exception:
            pass
    status.update(total_saved=len(seen), filters_total=len(filter_list()),
                  filters_ok=len(status["done_filters"]), filters_failed=len(status["failed_filters"]),
                  complete=len(status["done_filters"]) >= len(filter_list()), updated_at=now())
    status_file.write_text(json.dumps(status, indent=2))
    print("new reviews per filter:", {k: v for k, v in summary.items() if v})
    print("total saved for this product:", len(seen), "(was", start_count, ")")
    print(f"filters ok: {len(status['done_filters'])}/{len(filter_list())}, failed: {len(status['failed_filters'])}")
    if status["failed_filters"] and not stop_all:
        print("FAILED FILTERS:", status["failed_filters"])
        sys.exit(3)
    if stop_all:
        print("STOPPED:", state[:120], "See data/logs/amazon_log.jsonl")
        sys.exit(2)


if __name__ == "__main__":
    main()
