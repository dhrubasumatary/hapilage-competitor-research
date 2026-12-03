"""Write data/02_raw/reviews/amazon_batch1_coverage.json: one entry per Batch 1 rank.

Counts come from the saved files only (reviews jsonl, *.status.json, amazon_product_totals.json,
amazon_spot_check.jsonl). stop_reason text is passed in per run (what actually stopped collection).
Usage: python src/04_amazon_coverage.py "<stop reason for incomplete ranks>"
"""
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RANKS = [1, 2, 3, 4, 5, 7, 8, 11, 12, 16, 23]
FILTERS_TOTAL = 28


def main():
    reason = sys.argv[1]
    brands = {b["rank"]: b for b in json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))["brands"]}
    flags = json.loads((ROOT / "config" / "flagships.json").read_text(encoding="utf-8"))["amazon_in"]
    totals = json.loads((ROOT / "data" / "01_urls" / "amazon_product_totals.json").read_text(encoding="utf-8"))
    checks = {}
    sc = ROOT / "data" / "logs" / "amazon_spot_check.jsonl"
    for line in sc.read_text(encoding="utf-8").splitlines() if sc.exists() else []:
        c = json.loads(line)
        checks[c["rank"]] = c  # latest per rank
    out = []
    for rank in RANKS:
        b, f = brands[rank], flags[str(rank)]
        base = ROOT / "data" / "02_raw" / "reviews" / f'{rank:02d}_{b["slug"]}__amazon_in'
        rows = [json.loads(l) for l in base.with_suffix(".jsonl").read_text(encoding="utf-8").splitlines()] \
            if base.with_suffix(".jsonl").exists() else []
        st = json.loads(base.with_suffix(".status.json").read_text()) if base.with_suffix(".status.json").exists() else {}
        done = len(st.get("done_filters", []))
        t = totals.get(f["asin"], {}) if f else {}
        c = checks.get(rank)
        out.append({
            "rank": rank, "brand": b["name"], "asin": f["asin"] if f else None, "title": f["title"] if f else None,
            "amazon_ratings_total": t.get("ratings_total"),
            "amazon_ratings_total_source": {"text": t.get("ratings_total_text"), "url": t.get("source_url"),
                                            "scraped_at": t.get("scraped_at")} if t else None,
            "written_reviews_collected": len(rows),
            "collected_by_source": dict(Counter(
                "product_page_top" if r["star_filter"] == "product_page_top" else "signed_in_review_list"
                for r in rows)),
            "filters_done": f"{done}/{FILTERS_TOTAL}" + (
                " (signed-in rows come from the earlier 5-star-filter version, which kept no status file)"
                if done == 0 and any(r["star_filter"] != "product_page_top" for r in rows) else ""),
            "complete": done >= FILTERS_TOTAL,
            "stop_reason": None if done >= FILTERS_TOTAL else reason,
            "spot_check": {"n_checked": c["n_checked"], "n_matched": c["n_matched"],
                           "n_text_exact": c["n_text_exact"], "against": c["url"], "at": c["at"]} if c else
                          {"n_checked": 0, "n_matched": 0, "note": "not spot-checked (3 brands were checked: ranks 1, 2, 5)"},
        })
    p = ROOT / "data" / "02_raw" / "reviews" / "amazon_batch1_coverage.json"
    p.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    for e in out:
        print(e["rank"], e["brand"], e["amazon_ratings_total"], e["written_reviews_collected"], e["collected_by_source"], e["filters_done"])


if __name__ == "__main__":
    main()
