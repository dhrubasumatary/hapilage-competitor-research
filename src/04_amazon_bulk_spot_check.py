"""Spot-check 10 NEW Amazon reviews (from extra listings, listing_role other_*) against the live single-review pages.

Usage: python src/04_amazon_bulk_spot_check.py
Opens amazon.in/gp/customer-reviews/{id} in the signed-in local Chrome (one tab), checks rating, title and text.
Result is added to data/02_raw/reviews/amazon_bulk_report_final.json under "spot_check_new_reviews" and printed.
Stops on a captcha (state recorded, not counted as a mismatch).
"""
import importlib.util
import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REV = ROOT / "data" / "02_raw" / "reviews"
s = importlib.util.spec_from_file_location("c", ROOT / "src" / "04_amazon_local_coverage.py")
c = importlib.util.module_from_spec(s)
s.loader.exec_module(c)


def main():
    random.seed(7)
    pool = {}
    for f in REV.glob("*__amazon_in.jsonl"):
        rows = [r for r in map(json.loads, f.read_text(encoding="utf-8").splitlines()) if str(r.get("listing_role", "")).startswith("other_")]
        if rows:
            pool[rows[0]["rank"]] = rows
    res = c.spot_check(pool, 10)
    p = REV / "amazon_bulk_report_final.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    d["spot_check_new_reviews"] = res
    p.write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")
    print(res["n_matched"], "/", res["n_checked"])
    for r in res["rows"]:
        print({k: v for k, v in r.items() if k != "url"})


if __name__ == "__main__":
    main()
