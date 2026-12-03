"""Tata 1mg: read ALL written reviews by paging the reviews API (?page=N), free.

Usage: python src/03j_1mg_pages.py [rank ...]     (default: every saved *__tata_1mg.json that has a source_url and reviews)
The first pass read only page 1 (10 reviews). The API gives the next 10 per page; paging stops at an empty page.
New reviews are appended to the existing data/02_raw/reviews/{rank:02d}_{slug}__tata_1mg.json (dedupe by 1mg review id,
text unchanged, source_url + scraped_at per row). Network error = logged as failed, never as 0 reviews. 1 s between calls.
Log: data/logs/onemg_pages.jsonl.
"""
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
REV = ROOT / "data" / "02_raw" / "reviews"
H = {"User-Agent": "Mozilla/5.0"}
MAX_PAGES = 60


def now():
    return datetime.now(timezone.utc).isoformat()


def main():
    want = {int(x) for x in sys.argv[1:]}
    for f in sorted(REV.glob("*__tata_1mg.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        rank = d["rank"]
        if (want and rank not in want) or not d.get("source_url") or not d.get("reviews"):
            continue
        m = re.search(r"(\d+)$", d["source_url"])
        api = f"https://www.1mg.com/pwa-dweb-api/api/v5/skus/{m.group(1)}/reviews"
        have = {r.get("source_review_id") for r in d["reviews"]}
        new, failed, stop = [], None, "empty page"
        for pn in range(2, MAX_PAGES + 1):
            try:
                r = requests.get(api, params={"page": pn}, headers=H, timeout=30)
                r.raise_for_status()
                vals = r.json()["data"]["ratings_and_reviews"]["reviews"]["values"]
            except Exception as e:
                failed, stop = f"{type(e).__name__}: {str(e)[:100]}", "failed"
                break
            if not vals:
                break
            at = now()
            fresh = [x for x in vals if x.get("id") not in have and (x.get("review_description") or "").strip()]
            for x in fresh:
                have.add(x["id"])
                new.append({"rating": x.get("value"), "author": x.get("reviewer_name"), "date": x.get("display_text"),
                            "date_iso": x.get("rating_created_at"), "title": None, "verified_purchase": x.get("is_verified"),
                            "text": x.get("review_description"), "source_review_id": x.get("id"),
                            "source_url": d["source_url"], "scraped_at": at})
            time.sleep(1)
        if new:
            d["reviews"].extend(new)
            d["reviews_collected"] = len(d["reviews"])
            d["stop_reason"] = "api paged with ?page=N until an empty page" + (f" (then {failed})" if failed else "")
            f.write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")
        e = {"at": now(), "rank": rank, "new": len(new), "total": len(d["reviews"]), "stop": stop, "failed": failed}
        with (ROOT / "data" / "logs" / "onemg_pages.jsonl").open("a", encoding="utf-8") as fl:
            fl.write(json.dumps(e) + "\n")
        print(e, flush=True)


if __name__ == "__main__":
    main()
