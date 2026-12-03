"""Spot-check 10 NEW non-Amazon rows against the live source (round 4b): 4 Tata 1mg, 3 Flipkart, 3 YouTube.

Usage: python src/04_spot_check_r4b.py
1mg: fresh API call with ?page=N, the saved review id must exist with identical text.
Flipkart: fresh /product-reviews/ page (same page and sort order as source_url), id and text must match.
YouTube: fresh yt-dlp read of the video, comment id must exist with identical text.
Writes data/logs/spot_check_r4b.json (and prints the result). Rows chosen with a fixed seed.
"""
import importlib.util
import json
import random
import re
from datetime import datetime, timezone
from pathlib import Path

import requests
import yt_dlp

ROOT = Path(__file__).resolve().parent.parent
REV = ROOT / "data" / "02_raw" / "reviews"
rnd = random.Random(4)


def load(name):
    s = importlib.util.spec_from_file_location(name, ROOT / "src" / f"{name}.py")
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def check_1mg(n):
    pool = []
    for f in REV.glob("*__tata_1mg.json"):
        d = json.loads(f.read_text(encoding="utf-8"))
        pool += [(d, r) for r in d["reviews"][10:]]  # rows added by paging
    out = []
    for d, r in rnd.sample(pool, n):
        sku = re.search(r"(\d+)$", d["source_url"]).group(1)
        found = False
        for pn in range(2, 40):
            vals = requests.get(f"https://www.1mg.com/pwa-dweb-api/api/v5/skus/{sku}/reviews", params={"page": pn},
                                headers={"User-Agent": "Mozilla/5.0"}, timeout=30).json()["data"]["ratings_and_reviews"]["reviews"]["values"]
            if not vals:
                break
            m = next((v for v in vals if v["id"] == r["source_review_id"]), None)
            if m:
                found = m["review_description"] == r["text"]
                break
        out.append({"source": "tata_1mg", "rank": d["rank"], "id": r["source_review_id"], "matched": found})
    return out


def check_flipkart(n):
    h = load("03h_flipkart_free")
    pool = []
    for f in REV.glob("*__flipkart.jsonl"):
        pool += [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if '"flipkart_plain_requests"' in l]
    out = []
    for r in rnd.sample(pool, n):
        items = h.page(r["source_url"])
        m = next((i for i in items if i["id"] == r["review_id"]), None)
        out.append({"source": "flipkart", "rank": r["rank"], "id": r["review_id"], "matched": bool(m) and m["text"] == r["text"]})
    return out


def check_youtube(n):
    pool = []
    for f in REV.glob("*__youtube_comments.json"):
        d = json.loads(f.read_text(encoding="utf-8"))
        for v in d["videos"]:
            if v.get("tool") == "yt-dlp-r4b" and v["comments"]:
                pool.append((d["rank"], v))
    out = []
    for rank, v in rnd.sample(pool, n):
        c = rnd.choice(v["comments"])
        o = {"quiet": True, "skip_download": True, "getcomments": True,
             "extractor_args": {"youtube": {"max_comments": ["300", "all", "all", "all"], "comment_sort": ["top"]}}}
        with yt_dlp.YoutubeDL(o) as y:
            live = y.extract_info(v["video_url"], download=False).get("comments") or []
        m = next((x for x in live if x.get("id") == c["comment_id"]), None)
        out.append({"source": "youtube_comments", "rank": rank, "id": c["comment_id"], "matched": bool(m) and m["text"] == c["text"]})
    return out


def main():
    rows = check_1mg(4) + check_flipkart(3) + check_youtube(3)
    res = {"at": datetime.now(timezone.utc).isoformat(), "n_checked": len(rows), "n_matched": sum(r["matched"] for r in rows), "rows": rows}
    (ROOT / "data" / "logs" / "spot_check_r4b.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(res["n_matched"], "/", res["n_checked"])
    for r in rows:
        print(r)


if __name__ == "__main__":
    main()
