"""Amazon India fallback: the reviews shown on the public product page (no login needed).

Usage: python src/03_amazon_dp_reviews.py --rank 3 --asin B0HQNZQGLS

Why: the full review list (/product-reviews/) needs a signed-in account. The product page
shows Amazon's top ~8 reviews to anyone. This saves those, copied from the page HTML
(tags removed, <br>/<p> kept as line breaks, nothing reworded).
Same file and schema as src/03_amazon_reviews.py; dedupes by Amazon review id.
star_filter = "product_page_top" marks where a row came from.
"""
import argparse
import html as H
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"


def clean(s):
    if s is None:
        return None
    s = re.sub(r"<br\s*/?>", "\n", s)
    s = re.sub(r"</p>\s*<p[^>]*>", "\n", s)
    s = H.unescape(re.sub(r"<[^>]+>", "", s))
    return s.strip() or None


def first(pattern, s):
    m = re.search(pattern, s)
    return m.group(1) if m else None


def parse(page):
    out = []
    for m in re.finditer(r'<div id="(R[A-Z0-9]+)"[^>]*data-hook="review"', page):
        nxt = page.find('data-hook="review"', m.end())
        block = page[m.start(): nxt if nxt > 0 else m.start() + 40000]
        stars = clean(first(r'data-hook="review-star-rating"[\s\S]*?<span class="a-icon-alt">([^<]+)</span>', block))
        out.append({
            "review_id": m.group(1),
            "rating": float(stars.split()[0]) if stars else None,
            "date_text": clean(first(r'data-hook="review-date"[^>]*>([\s\S]*?)</span>', block)),
            "verified_purchase": 'data-hook="avp-badge"' in block,
            "title": clean(first(r'data-hook="reviewTitle"[^>]*>([\s\S]*?)</h5>', block)),
            "text": clean(first(r'data-hook="reviewRichContentContainer"[^>]*>([\s\S]*?)</div>', block)),
            "variant": clean(first(r'data-hook="format-strip"[^>]*>([\s\S]*?)</a>', block)),
        })
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rank", type=int, required=True)
    ap.add_argument("--asin", required=True)
    args = ap.parse_args()
    brand = next(b for b in json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))["brands"]
                 if b["rank"] == args.rank)
    out = ROOT / "data" / "02_raw" / "reviews" / f'{brand["rank"]:02d}_{brand["slug"]}__amazon_in.jsonl'
    seen = {json.loads(l)["review_id"] for l in out.read_text(encoding="utf-8").splitlines()} if out.exists() else set()
    url = f"https://www.amazon.in/dp/{args.asin}"
    r = requests.get(url, headers={"User-Agent": UA, "Accept-Language": "en-IN,en;q=0.9"}, timeout=30)
    ok = r.status_code == 200 and 'id="productTitle"' in r.text
    reviews = parse(r.text) if ok else []
    fresh = 0
    with out.open("a", encoding="utf-8") as fo:
        for rv in reviews:
            if rv["review_id"] in seen or not rv["text"]:
                continue
            seen.add(rv["review_id"])
            rv.update(rank=brand["rank"], brand=brand["name"], source="amazon_in", asin=args.asin,
                      star_filter="product_page_top", source_url=url, scraped_at=datetime.now(timezone.utc).isoformat())
            fo.write(json.dumps(rv, ensure_ascii=False) + "\n")
            fresh += 1
    entry = {"at": datetime.now(timezone.utc).isoformat(), "asin": args.asin, "kind": "product_page_reviews",
             "url": url, "state": "ok" if ok else f"http {r.status_code} / no product title",
             "on_page": len(reviews), "new": fresh}
    with (ROOT / "data" / "logs" / "amazon_log.jsonl").open("a", encoding="utf-8") as fl:
        fl.write(json.dumps(entry) + "\n")
    print(entry)
    if not ok:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
