"""Write data/02_raw/reviews/all_sources_audit_r4b.json from the rebuilt data/03_final/coverage.csv.

Usage: python src/04_all_sources_audit_r4b.py      (run after src/04_build_deliverable.py)
Per source x rank: site count, got before (snapshot data/logs/all_sources_got_before_r4b.json), got after, tool used, spend, status.
Also lists every Apify actor tried this round with result and cost. Nothing here is estimated: site_total comes from coverage.csv.
"""
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
TOOL = {"amazon_in": "local Chrome + Apify delicious_zebu (earlier rounds; no new run in 4b)",
        "flipkart": "Apify shahidirfan (earlier) + free plain requests src/03h_flipkart_free.py",
        "tata_1mg": "1mg reviews API (free, src/03e_other_batch2.py)",
        "brand_website": "Judge.me / JSON-LD readers (free, src/03_site_reviews.py, 03e_other_batch2.py)",
        "youtube_comments": "yt-dlp (free, src/03i_youtube_more.py adds up to 6 videos per brand)",
        "instagram_comments": "Apify apify/instagram-scraper + comment scraper (earlier); no 4b run, all keys over limit"}
ACTORS = [
    {"actor": "natanielsantos/flipkart-reviews-scraper", "tried_for": "Flipkart rank 25, 2 sort orders", "reviews_per_run": 10,
     "cost_usd": 0.0001, "result": "only 10 reviews per run, does not lift the cap"},
    {"actor": "shahidirfan/flipkart-reviews-scraper", "tried_for": "Flipkart rank 25 sortOrder probes", "reviews_per_run": None,
     "cost_usd": 0, "result": "refused: all Apify keys over the $5 monthly limit"},
    {"actor": "Apify Store search (flipkart, instagram, youtube, 1mg, judge.me, amazon)", "tried_for": "candidate list only", "cost_usd": 0,
     "result": "candidates found (e.g. apidojo/instagram-comments-scraper-api, scrapesmith, memo23/judge-me-reviews-scraper); not run, no credit"},
    {"actor": "2 alternative Amazon actors for ranks 2, 12, 17", "tried_for": "not run", "cost_usd": 0,
     "result": "skipped: all keys over limit until 2026-12-31. Plain-request Flipkart-style paging does not exist for Amazon"},
]


def main():
    cov = pd.read_csv(ROOT / "data" / "03_final" / "coverage.csv", encoding="utf-8-sig")
    before = json.loads((ROOT / "data" / "logs" / "all_sources_got_before_r4b.json").read_text())
    rows = []
    for _, r in cov.iterrows():
        rows.append({"source": r["source"], "rank": int(r["rank"]), "brand": r["brand"],
                     "site_count": None if pd.isna(r["site_total"]) else str(r["site_total"]),
                     "got_before": before.get(f'{int(r["rank"])}|{r["source"]}'), "got_after": int(r["got"]),
                     "tool": TOOL[r["source"]], "spend_usd_this_round": 0.0, "status": r["status"], "reason": r["reason"]})
    by = {}
    for x in rows:
        s = by.setdefault(x["source"], {"asked_brands": 0, "brands_with_reviews": 0, "got_before": 0, "got_after": 0, "failed_or_unreachable": 0})
        s["asked_brands"] += 1
        s["brands_with_reviews"] += x["got_after"] > 0
        s["got_before"] += x["got_before"] or 0
        s["got_after"] += x["got_after"]
        s["failed_or_unreachable"] += x["status"] in ("unknown", "partial", "no candidate videos", "not collected")
    res = {"generated_at": datetime.now(timezone.utc).isoformat(), "apify": "all 4 keys over the $5 monthly limit (live check 2026-12-02 15:44 IST); spend this round about $0.0001",
           "per_source_summary": by, "actors_tried": ACTORS, "rows": rows}
    (ROOT / "data" / "02_raw" / "reviews" / "all_sources_audit_r4b.json").write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(by))


if __name__ == "__main__":
    main()
