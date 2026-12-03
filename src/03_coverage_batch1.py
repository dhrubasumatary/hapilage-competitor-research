"""Step 3d: spot-check saved reviews against the live page and write the Batch 1 coverage file.

Usage: python src/03_coverage_batch1.py
For each rank x source (tata_1mg, brand_website, youtube_comments) picks 5 saved reviews at random
(fixed seed) and looks for each one in the LIVE source again:
  tata_1mg       live product page HTML (top reviews), else a fresh call to 1mg's reviews API
  brand_website  live product page HTML, else the rendered page text saved by 03_site_browser.py,
                 else a fresh call to the site's review endpoint
  youtube        a fresh yt-dlp read of the video: same comment id and same text
Writes data/02_raw/reviews/other_batch1_coverage.json.
"""
import html
import json
import random
import re
from datetime import datetime, timezone
from pathlib import Path

import requests
import yt_dlp

ROOT = Path(__file__).resolve().parent.parent
REV = ROOT / "data" / "02_raw" / "reviews"
RANKS = [1, 2, 3, 4, 5, 7, 8, 11, 12, 16, 23]
UA = {"User-Agent": "Mozilla/5.0"}


def norm(s):
    s = html.unescape(re.sub(r"<[^>]+>", " ", s or ""))
    s = s.replace("\\n", " ").replace("\\u0026", "&")
    return re.sub(r"\s+", " ", s).strip().lower()


def live_html(url):
    try:
        r = requests.get(url, headers=UA, timeout=40)
        return norm(r.text) if r.status_code == 200 else ""
    except Exception:
        return ""


def sample(rows, k=5):
    rows = [r for r in rows if r.get("text")]
    return random.Random(7).sample(rows, min(k, len(rows)))


def main():
    brands = {b["rank"]: b for b in json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))["brands"]}
    picks = json.loads((ROOT / "data" / "01_urls" / "other_batch1_picks.json").read_text(encoding="utf-8-sig"))
    import importlib.util
    spec = importlib.util.spec_from_file_location("site", ROOT / "src" / "03_site_reviews.py")
    site = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(site)
    entries = []
    for rank in RANKS:
        b = brands[rank]
        tag = f'{rank:02d}_{b["slug"]}'
        # ---- 1mg
        d = json.loads((REV / f"{tag}__tata_1mg.json").read_text(encoding="utf-8"))
        rows = d.get("reviews", [])
        chk = {"checked": 0, "matched": 0, "method": None, "note": None}
        if rows:
            page = live_html(d["source_url"])
            fresh = None
            for r in sample(rows):
                chk["checked"] += 1
                t = norm(r["text"])
                if t in page:
                    chk["matched"] += 1
                else:
                    if fresh is None:
                        try:
                            fr = requests.get(d["api_url"], headers=UA, timeout=30).json()["data"]["ratings_and_reviews"]["reviews"]["values"]
                            fresh = {norm(x["review_description"]) for x in fr}
                        except Exception:
                            fresh = set()
                    chk["matched"] += t in fresh
            chk["method"] = "text found in live 1mg product page, else in a fresh call to 1mg reviews API"
        else:
            chk["note"] = "no reviews to check"
        entries.append({"rank": rank, "brand": b["name"], "source": "tata_1mg", "url": d.get("source_url"),
                        "platform_total": d.get("platform_header"), "collected": len(rows),
                        "stop_reason": d.get("stop_reason"), "spot_check": chk})
        # ---- brand website
        d = json.loads((REV / f"{tag}__brand_website.json").read_text(encoding="utf-8"))
        rows = d.get("reviews", [])
        agg = d.get("platform_aggregate") or {}
        total = (agg.get("number_of_reviews") or agg.get("written_reviews") or agg.get("ttl_rvws")
                 or agg.get("reviewCount") or agg.get("ratingCount"))
        chk = {"checked": 0, "matched": 0, "method": None, "note": None}
        if rows:
            page = live_html(d["source_url"])
            vis = pp = None
            vf = ROOT / "data" / "02_raw" / "pages" / tag / "site_visible.txt"
            vis = norm(vf.read_text(encoding="utf-8")) if vf.exists() else ""
            fresh = None
            for r in sample(rows):
                chk["checked"] += 1
                t = norm(r["text"])
                if t in page or t in vis:
                    chk["matched"] += 1
                    continue
                if fresh is None:  # fresh read of the site's review endpoint
                    v = picks[str(rank)]
                    if v.get("veronica"):
                        fr = site.veronica_reviews(v["veronica"])[0]
                    elif v.get("kapiva"):
                        fr = site.kapiva_reviews(v["kapiva"])[0]
                    else:
                        agg2 = d["platform_aggregate"]
                        fr = site.judgeme_reviews(d["source_url"], agg2["shop"], agg2["product_id"])[0] if agg2.get("shop") else []
                    fresh = {norm(x["text"]) for x in fr}
                chk["matched"] += t in fresh
            chk["method"] = "text found in live product page, else rendered page text, else fresh call to the site review endpoint"
        else:
            chk["note"] = "no reviews to check"
        entries.append({"rank": rank, "brand": b["name"], "source": "brand_website", "url": d.get("source_url"),
                        "platform_total": total, "collected": len(rows),
                        "stop_reason": d.get("stop_reason"), "spot_check": chk})
        # ---- youtube
        d = json.loads((REV / f"{tag}__youtube_comments.json").read_text(encoding="utf-8"))
        allc = [dict(c, video=v["video_url"]) for v in d["videos"] for c in v["comments"]]
        chk = {"checked": 0, "matched": 0, "method": None, "note": None}
        if allc:
            by_video = {}
            for c in sample(allc):
                by_video.setdefault(c["video"], []).append(c)
            for u, cs in by_video.items():
                try:
                    with yt_dlp.YoutubeDL({"quiet": True, "skip_download": True, "getcomments": True,
                                           "extractor_args": {"youtube": {"max_comments": ["all", "all", "all", "all"]}}}) as y:
                        live = {c["id"]: c["text"] for c in y.extract_info(u, download=False).get("comments") or []}
                except Exception:
                    live = {}
                for c in cs:
                    chk["checked"] += 1
                    chk["matched"] += live.get(c["comment_id"]) == c["text"]
            chk["method"] = "fresh yt-dlp read of the video: same comment id and identical text"
        else:
            chk["note"] = "no comments to check"
        vids = d["videos"]
        stop = (f'{len(vids)} videos kept of {d["candidates_checked"]} checked; ' +
                ", ".join(f'{s}={sum(v["status"] == s for v in vids)}' for s in ("ok", "zero_comments", "comments_off", "error")))
        entries.append({"rank": rank, "brand": b["name"], "source": "youtube_comments",
                        "url": [v["video_url"] for v in vids],
                        "platform_total": sum(v["platform_comment_count"] or 0 for v in vids),
                        "collected": len(allc), "stop_reason": stop if vids else "no own-product video found with comments in search",
                        "spot_check": chk})
        print(rank, [(e["source"], e["collected"], e["spot_check"]["matched"], "/", e["spot_check"]["checked"]) for e in entries[-3:]])
    out = {"generated_at": datetime.now(timezone.utc).isoformat(), "entries": entries}
    (REV / "other_batch1_coverage.json").write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print("wrote coverage", len(entries))


if __name__ == "__main__":
    main()
