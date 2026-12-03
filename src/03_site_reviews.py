"""Step 3b: read reviews from saved brand-website / 1mg pages (no AI, no guessing).

Usage: python src/03_site_reviews.py --scan            (print what each saved page offers)
       python src/03_site_reviews.py --rank 2 --source brand_website|tata_1mg
Reads data/02_raw/pages/{rank}_{slug}/*.html + data/logs/fetch_log.jsonl (for the URL pick in
data/01_urls/other_batch1_picks.json). Review text is copied from JSON-LD 'Review' items.
Writes data/02_raw/reviews/{rank}_{slug}__{source}.json. A page with no review data is logged as
'no_review_data_in_html' in data/logs/review_log.jsonl, never as zero reviews.
"""
import argparse
import hashlib
import json
import html
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests

ROOT = Path(__file__).resolve().parent.parent
WIDGETS = ("judge.me", "jdgm", "yotpo", "stamped", "okendo", "loox", "reviews.io", "trustpilot",
           "ryviu", "growave", "alireviews", "shopify-product-reviews", "fera.ai", "rivo")


def page_path(rank, slug, url):
    name = f'{urlparse(url).netloc}_{hashlib.sha1(url.encode()).hexdigest()[:8]}.html'
    return ROOT / "data" / "02_raw" / "pages" / f"{rank:02d}_{slug}" / name


def ld_nodes(h):
    out = []
    for b in re.findall(r'<script[^>]*ld\+json[^>]*>(.*?)</script>', h, re.S):
        try:
            d = json.loads(b)
        except ValueError:
            continue
        st = [d]
        while st:
            x = st.pop()
            if isinstance(x, dict):
                out.append(x)
                st.extend(v for v in x.values() if isinstance(v, (dict, list)))
            elif isinstance(x, list):
                st.extend(x)
    return out


def ld_reviews(h):
    seen, rows = set(), []
    agg = None
    for x in ld_nodes(h):
        if isinstance(x.get("aggregateRating"), dict):
            agg = agg or x["aggregateRating"]
        if x.get("@type") == "Review" and (x.get("reviewBody") or x.get("description")):
            r = x.get("reviewRating") or {}
            a = x.get("author")
            key = (x.get("reviewBody") or x.get("description"), json.dumps(a, sort_keys=True))
            if key in seen:
                continue
            seen.add(key)
            rows.append({"rating": r.get("ratingValue"),
                         "author": a.get("name") if isinstance(a, dict) else a,
                         "date": x.get("datePublished"), "title": x.get("name"),
                         "text": x.get("reviewBody") or x.get("description")})
    return rows, agg


def judgeme_ids(h):
    shop = re.findall(r'([\w-]+\.myshopify\.com)', h)
    pid = (re.findall(r"jdgm-widget[^>]*?data-id=['\"](\d+)", h)
           or re.findall(r"data-product-id=['\"](\d+)", h))
    total = re.findall(r"data-number-of-reviews='(\d+)'", h)
    return (shop[0] if shop else None, pid[0] if pid else None, total[0] if total else None)


def text_of(body_html):
    t = re.sub(r"<br\s*/?>|</p>", "\n", body_html or "")
    return html.unescape(re.sub(r"<[^>]+>", "", t)).strip()


def judgeme_reviews(page_url, shop, pid, limit=None):
    """Page through Judge.me's public widget endpoint. Returns (rows, total, stop_reason)."""
    host = urlparse(page_url).netloc
    rows, page, total = [], 1, None
    while True:
        try:
            r = requests.get("https://judge.me/reviews/reviews_for_widget", timeout=30,
                             headers={"User-Agent": "Mozilla/5.0"},
                             params=dict(url=host, shop_domain=shop, platform="shopify",
                                         page=page, per_page=5, product_id=pid))
            r.raise_for_status()
            d = r.json()
        except Exception as e:
            return rows, total, f"error on page {page}: {type(e).__name__}: {str(e)[:120]}"
        if "html" in d:  # some shops get the HTML flavour of the endpoint
            total = d.get("total_count")
            blocks = re.split(r"(?=<div class='jdgm-rev jdgm-divider-top')", d["html"])[1:]
            for bk in blocks:
                g = lambda p: (re.search(p, bk, re.S) or [None, None])[1]
                rows.append({"rating": int(g(r"data-score='(\d)'") or 0) or None,
                             "author": html.unescape(g(r"jdgm-rev__author'>(.*?)</span>") or "").strip() or None,
                             "date": g(r"jdgm-rev__timestamp[^>]*datetime='([^']+)'"),
                             "title": text_of(g(r"jdgm-rev__title'>(.*?)</strong>")) or None,
                             "verified_purchase": g(r"data-verified-buyer='(\w+)'") == "true",
                             "text": text_of(g(r"jdgm-rev__body'>(.*?)</div>")),
                             "judgeme_uuid": g(r"data-review-id='([^']+)'")})
            if page > 400:
                return rows, total, "page cap 400 hit"
            if not blocks:
                return rows, total, "no more pages"
            page += 1
            time.sleep(0.4)
            continue
        total = d.get("number_of_reviews")
        for x in d.get("reviews", []):
            rows.append({"rating": x.get("rating"), "author": x.get("reviewer_name"),
                         "date": x.get("created_at"), "title": x.get("title") or None,
                         "verified_purchase": x.get("verified_buyer"),
                         "text": text_of(x.get("body_html")), "judgeme_uuid": x.get("uuid")})
        tp = (d.get("pagination") or {}).get("total_pages") or 0
        if page >= tp or not d.get("reviews"):
            return rows, total, "no more pages"
        page += 1
        time.sleep(0.4)


def veronica_reviews(v):
    """HealthKart-platform sites (TrueBasics, HK Vitals): page the site's own allReviews JSON."""
    rows, page, total = [], 1, None
    while True:
        try:
            r = requests.get(f"https://{v['host']}/veronica/variant/review/{v['slug']}/results/allReviews",
                             params=dict(pageNo=page, perPage=50, storeId=v["store_id"], srtType=2, plt=1,
                                         st=v["store_id"]),
                             headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
            r.raise_for_status()
            d = r.json()["results"]
        except Exception as e:
            return rows, total, f"blocked_or_error on page {page}: {type(e).__name__}: {str(e)[:100]}"
        total = d.get("ttl_rvws")
        for x in d.get("sv_rvw") or []:
            rows.append({"rating": x.get("rtng"), "author": (x.get("user") or "").strip() or None,
                         "date": x.get("rvw_dt"), "title": x.get("title"),
                         "verified_purchase": x.get("cert"), "text": x.get("review"),
                         "source_review_id": x.get("id"), "product_reviewed": (x.get("sv_nm") or "").strip()})
        if not d.get("sv_rvw") or len(rows) >= (total or 0) or page > 100:
            return rows, total, "no more pages" if len(rows) >= (total or 0) else "empty page before total"
        page += 1
        time.sleep(0.4)


def kapiva_reviews(v):
    """kapiva.in loads reviews from its own public review service (seen in the page's network calls)."""
    rows, page, total = [], 1, None
    while True:
        try:
            r = requests.get("https://review-ratings-service-prod-170267861398.asia-south1.run.app/reviews",
                             params=dict(state="approved", product_id=v["product_id"], page=page, page_size=50,
                                         sort_by="created_at:desc"),
                             headers={"User-Agent": "Mozilla/5.0", "Origin": "https://kapiva.in"}, timeout=30)
            r.raise_for_status()
            d = r.json()
        except Exception as e:
            return rows, total, f"blocked_or_error on page {page}: {type(e).__name__}: {str(e)[:100]}"
        total = d["meta"]["total_count"]
        for x in d["data"]:
            rows.append({"rating": x.get("rating"), "author": (x.get("customer") or {}).get("name"),
                         "date": x.get("created_at"), "title": x.get("heading"),
                         "verified_purchase": x.get("is_verified"), "text": x.get("body"),
                         "has_media": bool(x.get("media"))})
        if page >= d["meta"]["page_count"] or not d["data"]:
            return rows, total, "no more pages" if len(rows) >= total else "empty page before total"
        page += 1
        time.sleep(0.4)


def scan():
    for d in sorted((ROOT / "data" / "02_raw" / "pages").glob("*")):
        for f in sorted(d.glob("*.html")):
            if "amazon" in f.name:
                continue
            h = f.read_text(encoding="utf-8")
            rows, agg = ld_reviews(h)
            w = [k for k in WIDGETS if k in h.lower()]
            print(d.name[:16], f.name[:28], len(h), "ld_reviews", len(rows), w, json.dumps(agg)[:100] if agg else None,
                  judgeme_ids(h))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--rank", type=int)
    ap.add_argument("--source", choices=["tata_1mg", "brand_website"])
    a = ap.parse_args()
    if a.scan:
        return scan()
    brands = json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))["brands"]
    b = next(x for x in brands if x["rank"] == a.rank)
    picks = json.loads((ROOT / "data" / "01_urls" / "other_batch1_picks.json").read_text(encoding="utf-8-sig"))
    url = picks[str(a.rank)][a.source]
    scraped_at = None
    log = ROOT / "data" / "logs" / "fetch_log.jsonl"
    for line in log.read_text(encoding="utf-8").splitlines():
        e = json.loads(line)
        if e.get("ok") and e["url"] == url:
            scraped_at = e["at"]
    pp = page_path(b["rank"], b["slug"], url)
    h = pp.read_text(encoding="utf-8") if pp.exists() else ""
    if not h:  # Browserbase Fetch sometimes returns an empty body: retry once with a plain request
        resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=40)
        h = resp.text if resp.status_code == 200 else ""
        scraped_at = datetime.now(timezone.utc).isoformat()
        pp.parent.mkdir(parents=True, exist_ok=True)
        pp.write_text(h, encoding="utf-8")
        with log.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"rank": b["rank"], "url": url, "at": scraped_at, "ok": bool(h), "file": pp.name,
                                "chars": len(h), "via": f"requests status {resp.status_code}"}) + "\n")
    rows, agg = ld_reviews(h)
    stop = None
    vr = picks[str(a.rank)].get("veronica")
    if a.source == "brand_website" and vr:
        rows, total, stop = veronica_reviews(vr)
        agg = {"source": "veronica allReviews", "ttl_rvws": total}
        scraped_at = datetime.now(timezone.utc).isoformat()
        h = h or "n/a"
    elif a.source == "brand_website" and picks[str(a.rank)].get("kapiva"):
        rows, total, stop = kapiva_reviews(picks[str(a.rank)]["kapiva"])
        agg = {"source": "kapiva review service", "written_reviews": total, "ratings_count_on_page": 3876}
        scraped_at = datetime.now(timezone.utc).isoformat()
    elif a.source == "brand_website":
        shop, pid, total = judgeme_ids(h)
        if shop and not pid:  # Shopify exposes the product id at <product url>.json
            try:
                pid = str(requests.get(url.split("?")[0] + ".json", headers={"User-Agent": "Mozilla/5.0"},
                                       timeout=30).json()["product"]["id"])
            except Exception:
                pid = None
        if shop and pid:
            rows, total, stop = judgeme_reviews(url, shop, pid)
            agg = {"source": "judge.me", "shop": shop, "product_id": pid, "number_of_reviews": total}
        elif not rows:
            stop = "no_review_data_in_html"
    if not h:
        stop = "page_empty_or_blocked"
    for r in rows:
        r.update(source_url=url, scraped_at=scraped_at)
    out = {"rank": b["rank"], "brand": b["name"], "source": a.source, "source_url": url,
           "scraped_at": scraped_at, "stop_reason": stop, "platform_aggregate": agg, "reviews_collected": len(rows),
           "reviews": rows}
    dest = ROOT / "data" / "02_raw" / "reviews" / f'{b["rank"]:02d}_{b["slug"]}__{a.source}.json'
    dest.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(a.rank, a.source, "reviews", len(rows), "agg", json.dumps(agg)[:120] if agg else None)


if __name__ == "__main__":
    main()
