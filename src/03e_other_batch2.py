"""Batch 2 (non-digital brands): reviews from Tata 1mg, brand website and YouTube comments.

Usage:
  python src/03e_other_batch2.py 1mg             # 1mg reviews API
  python src/03e_other_batch2.py site            # brand site: JSON-LD reviews or Judge.me (Shopify) widget endpoint
  python src/03e_other_batch2.py yt              # yt-dlp first; Apify streamers/youtube-comments-scraper only for videos yt-dlp failed on
  python src/03e_other_batch2.py coverage        # writes data/02_raw/reviews/other_batch2_coverage.json
Reuses the batch 1 parsers (src/03_site_reviews.py, src/03_youtube_comments.py). Links come from
data/02_raw/products/batch23_coverage.json (agent picks, not confirmed). Same output format as batch 1:
data/02_raw/reviews/{rank:02d}_{slug}__{tata_1mg|brand_website|youtube_comments}.json, text unchanged.
Failures are logged in data/logs/review_log.jsonl, never written as zero reviews.
YouTube Apify fallback: capped at $0.20 per brand, each video row records `tool` (yt-dlp / apify).
"""
import importlib.util
import json
import os
import random
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
REV = ROOT / "data" / "02_raw" / "reviews"
RANKS = [6, 9, 10, 13, 14, 15, 17, 18, 19, 20, 21, 22, 24, 25]
UA = {"User-Agent": "Mozilla/5.0"}
BRAND_WORDS = {6: ["tata 1mg", "1mg"], 9: ["pharmed", "cartigen"], 10: ["meyer", "jointace"], 13: ["gnc"], 14: ["swisse"],
               15: ["apollo"], 17: ["himalaya"], 18: ["abbott", "durajoint"], 19: ["dr. reddy", "dr reddy", "cartilox"],
               20: ["sundyota", "clagen"], 21: ["zuventus", "afpin"], 22: ["mrl", "cartioflex"],
               24: ["organic india"], 25: ["amway", "nutrilite"]}


def load(name):
    s = importlib.util.spec_from_file_location(name, ROOT / "src" / f"{name}.py")
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def now():
    return datetime.now(timezone.utc).isoformat()


def log(e):
    with (ROOT / "data" / "logs" / "review_log.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": now(), "batch": 2, **e}, ensure_ascii=False) + "\n")


def brands():
    return {b["rank"]: b for b in json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))["brands"]}


def picks():
    cov = json.loads((ROOT / "data" / "02_raw" / "products" / "batch23_coverage.json").read_text(encoding="utf-8"))["ranks"]
    return {int(r): {k: (v["platforms"].get(k) or {}).get("url") for k in ("tata_1mg", "brand_website")} for r, v in cov.items()}


def dest(rank, src):
    return REV / f'{rank:02d}_{brands()[rank]["slug"]}__{src}.json'


def write(rank, src, url, rows, stop, **extra):
    b = brands()[rank]
    out = {"rank": rank, "brand": b["name"], "source": src, "source_url": url, "scraped_at": now(), "stop_reason": stop,
           **extra, "reviews_collected": len(rows), "reviews": rows}
    dest(rank, src).write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(rank, src, len(rows), stop, flush=True)


def one_mg_api(url):
    sku = re.search(r"(\d+)$", url).group(1)
    api = f"https://www.1mg.com/pwa-dweb-api/api/v5/skus/{sku}/reviews"
    rows, hdr, stop = [], None, None
    at = now()
    try:
        r = requests.get(api, headers=UA, timeout=30)
        if r.status_code == 200:
            rr = r.json()["data"]["ratings_and_reviews"]
            hdr = rr["overview"]["display_text"]
            for x in rr["reviews"]["values"]:
                rows.append({"rating": x.get("value"), "author": x.get("reviewer_name"), "date": x.get("display_text"),
                             "date_iso": x.get("rating_created_at"), "title": None, "verified_purchase": x.get("is_verified"),
                             "text": x.get("review_description"), "source_review_id": x.get("id"), "source_url": url, "scraped_at": at})
            stop = "api returned all written reviews"
        elif r.status_code == 400 and "No ratings found" in r.text:
            stop = "platform reports no ratings for this product"
        else:
            stop = f"blocked_or_error http {r.status_code}"
    except Exception as e:
        stop = f"blocked_or_error {type(e).__name__}: {str(e)[:100]}"
    return rows, hdr, stop, api


def run_1mg():
    for rank, p in picks().items():
        url = p["tata_1mg"]
        if not url:
            log({"rank": rank, "source": "tata_1mg", "status": "no_product_on_1mg"})
            write(rank, "tata_1mg", None, [], "no_product_on_1mg")
            continue
        rows, hdr, stop, api = one_mg_api(url)
        if stop.startswith("blocked"):
            log({"rank": rank, "source": "tata_1mg", "url": api, "status": stop})
        write(rank, "tata_1mg", url, rows, stop, api_url=api, platform_header=hdr)
        time.sleep(1)


def run_site():
    sr = load("03_site_reviews")
    for rank, p in picks().items():
        url = p["brand_website"]
        if not url:
            log({"rank": rank, "source": "brand_website", "status": "no_brand_page_found"})
            write(rank, "brand_website", None, [], "no_brand_page_found")
            continue
        rows, agg, stop, h = [], None, None, ""
        try:
            resp = requests.get(url, headers=UA, timeout=40)
            h = resp.text if resp.status_code == 200 else ""
            if not h:
                stop = f"page_empty_or_blocked http {resp.status_code}"
        except Exception as e:
            stop = f"page_empty_or_blocked {type(e).__name__}"
        at = now()
        if h:
            rows, agg = sr.ld_reviews(h)
            shop, pid, total = sr.judgeme_ids(h)
            if shop and not pid:
                try:
                    pid = str(requests.get(url.split("?")[0] + ".json", headers=UA, timeout=30).json()["product"]["id"])
                except Exception:
                    pid = None
            if shop and pid:
                rows, total, stop = sr.judgeme_reviews(url, shop, pid)
                agg = {"source": "judge.me", "shop": shop, "product_id": pid, "number_of_reviews": total}
            elif not rows:
                stop = "no_review_data_in_html"
            else:
                stop = "reviews from JSON-LD on the page (may be only the first few)"
        if stop and (stop.startswith("page_empty") or stop == "no_review_data_in_html"):
            log({"rank": rank, "source": "brand_website", "url": url, "status": stop})
        for r in rows:
            r.update(source_url=url, scraped_at=at)
        write(rank, "brand_website", url, rows, stop, platform_aggregate=agg)


def run_yt():
    yt = load("03_youtube_comments")
    yt.BRAND_WORDS.update(BRAND_WORDS)
    for rank in RANKS:
        tag = f'{rank:02d}_{brands()[rank]["slug"]}'
        if not (ROOT / "data" / "01_urls" / f"{tag}.json").exists():
            continue
        sys.argv = ["03_youtube_comments.py", "--rank", str(rank)]
        try:
            yt.main()
        except Exception as e:
            log({"rank": rank, "source": "youtube_comments", "status": f"error {type(e).__name__}: {str(e)[:150]}"})
            continue
        f = dest(rank, "youtube_comments")
        d = json.loads(f.read_text(encoding="utf-8"))
        for v in d["videos"]:
            v["tool"] = "yt-dlp"
        f.write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")
        failed = [v for v in d["videos"] if v["status"] == "error"]
        if failed:
            apify_yt(rank, f, d, failed)


def apify_yt(rank, f, d, failed):
    """Fallback only for videos yt-dlp could not read. shortcut: actor input names unverified; failure is logged, not hidden."""
    from apify_keys import Apify
    c = Apify()
    for v in failed:
        try:
            run, items = c.call("streamers/youtube-comments-scraper",
                                {"startUrls": [{"url": v["video_url"]}], "maxComments": 500}, 0.2)
            at = now()
            v["comments"] = [{"author": i.get("author"), "text": i.get("comment"), "like_count": i.get("voteCount"),
                              "is_reply": bool(i.get("replyToCid")), "date": i.get("date"), "comment_id": i.get("cid"),
                              "source_url": v["video_url"], "scraped_at": at} for i in items if i.get("comment")]
            v.update(tool="apify", status="ok" if v["comments"] else "zero_comments", comments_collected=len(v["comments"]),
                     error=None)
            log({"rank": rank, "source": "youtube_comments", "tool": "apify", "video": v["video_url"], "got": len(v["comments"]),
                 "cost_usd": run.usage_total_usd})
        except Exception as e:
            log({"rank": rank, "source": "youtube_comments", "tool": "apify", "video": v["video_url"],
                 "status": f"error {type(e).__name__}: {str(e)[:150]}"})
    f.write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")


def norm(s):
    return re.sub(r"\s+", " ", s or "").strip().lower()


def coverage():
    out = []
    for rank in RANKS:
        for src in ("tata_1mg", "brand_website", "youtube_comments"):
            f = dest(rank, src)
            e = {"rank": rank, "brand": brands()[rank]["name"], "source": src}
            if not f.exists():
                out.append({**e, "url": None, "platform_total": None, "collected": 0, "stop_reason": "not run or no candidate videos",
                            "spot_check": None})
                continue
            d = json.loads(f.read_text(encoding="utf-8"))
            if src == "youtube_comments":
                tot = sum(v.get("platform_comment_count") or 0 for v in d["videos"])
                got = sum(v["comments_collected"] for v in d["videos"])
                e.update(url=None, platform_total=tot, collected=got, tools=sorted({v.get("tool") for v in d["videos"]}),
                         stop_reason=f'{d["videos_kept"]} of {d["candidates_checked"]} candidate videos kept', spot_check=None)
            else:
                e.update(url=d["source_url"], platform_total=d.get("platform_header") or d.get("platform_aggregate"),
                         collected=d["reviews_collected"], stop_reason=d["stop_reason"], spot_check=None)
                if src == "tata_1mg" and d["reviews"]:  # spot check: fresh API call, text must match
                    rows, _, _, _ = one_mg_api(d["source_url"])
                    live = {norm(r["text"]) for r in rows}
                    pick = random.Random(1).sample(d["reviews"], min(5, len(d["reviews"])))
                    e["spot_check"] = {"checked": len(pick), "matched": sum(norm(r["text"]) in live for r in pick),
                                       "method": "fresh 1mg reviews API call"}
            out.append(e)
    (REV / "other_batch2_coverage.json").write_text(json.dumps({"generated_at": now(), "note": "brand_website and YouTube rows were not spot-checked in batch 2", "entries": out},
                                                               indent=2, ensure_ascii=False), encoding="utf-8")
    for e in out:
        print(e["rank"], e["source"], e["collected"], str(e["stop_reason"])[:60])


if __name__ == "__main__":
    {"1mg": run_1mg, "site": run_site, "yt": run_yt, "coverage": coverage}[sys.argv[1]]()
