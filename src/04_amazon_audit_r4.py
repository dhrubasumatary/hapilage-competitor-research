"""Write data/02_raw/reviews/amazon_audit_r4.json: per rank, Amazon's written count, got before, got after, spend, status.
Also spot-checks 10 Apify-collected reviews on the live page (local signed-in Chrome, one tab).

Usage: python src/04_amazon_audit_r4.py [--no-spot]
Inputs: data/01_urls/amazon_written_counts.json (03g), data/logs/amazon_got_before_r4.json (snapshot taken before the top-up),
data/logs/apify_zebu.jsonl (spend), data/02_raw/reviews/*__amazon_in.jsonl.
"""
import importlib.util
import json
import random
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REV = ROOT / "data" / "02_raw" / "reviews"
ROUND_START = "2026-12-01T11:50"  # UTC: first zebu run of this round (rank 12/17/2 top-ups)


def load(name):
    s = importlib.util.spec_from_file_location(name, ROOT / "src" / f"{name}.py")
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def main():
    wc = json.loads((ROOT / "data" / "01_urls" / "amazon_written_counts.json").read_text(encoding="utf-8"))
    before = {int(k): v for k, v in json.loads((ROOT / "data" / "logs" / "amazon_got_before_r4.json").read_text()).items()}
    brands = {b["rank"]: b for b in json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))["brands"]}
    spend = {}
    zl = ROOT / "data" / "logs" / "apify_zebu.jsonl"
    for l in zl.read_text(encoding="utf-8").splitlines():
        x = json.loads(l)
        if x.get("rank") and x["at"] >= ROUND_START and x.get("run_cost_usd") is not None:
            spend[x["rank"]] = spend.get(x["rank"], 0) + float(x["run_cost_usd"])
    out, rows_all = [], {}
    for rank in sorted(brands):
        base = next(iter(REV.glob(f"{rank:02d}_*__amazon_in.jsonl")), None)
        rows = [json.loads(l) for l in base.read_text(encoding="utf-8").splitlines()] if base else []
        rows_all[rank] = [r for r in rows if r.get("collector") == "apify_zebu"]
        c = wc["counts"].get(str(rank))
        written = c.get("written_count") if c else None
        after = len(rows)
        if c is None:
            status, why = "no ASIN", "no matching ASIN found on amazon.in search" + (
                "; search shows Durajoint GM (B085J56LJJ), a different product from the Durajoint Plus flagship, so not scraped" if rank == 18 else "")
        elif written is None:
            status, why = "unknown", "written count unreadable"
        elif written == 0:
            status, why = "none on Amazon", "Amazon shows 0 written reviews"
        elif after >= 0.95 * written:
            status, why = "complete", f"{after / written:.0%} of written count"
        else:
            status, why = "partial", f"{after / written:.0%} of written count; top-up with local filters and Apify full filter set added 0 new"
        out.append({"rank": rank, "brand": brands[rank]["name"], "asin": (c or {}).get("asin"), "amazon_written_count": written,
                    "got_before": before.get(rank), "got_after": after, "apify_spend_usd_this_round": round(spend.get(rank, 0), 4),
                    "status": status, "reason": why, "count_source": (c or {}).get("source_url")})
    spot = None
    if "--no-spot" not in sys.argv:
        pool = {r: v for r, v in rows_all.items() if v}
        spot = load("04_amazon_local_coverage").spot_check(pool)
    total = sum(o["apify_spend_usd_this_round"] for o in out)
    asked = [o for o in out if o["asin"]]
    res = {"generated_at": datetime.now(timezone.utc).isoformat(),
           "summary": {"ranks_total": len(out), "asin_found": len(asked), "ranks_complete": sum(o["status"] == "complete" for o in out),
                       "ranks_partial": sum(o["status"] == "partial" for o in out),
                       "none_on_amazon": sum(o["status"] == "none on Amazon" for o in out),
                       "no_asin": sum(o["status"] == "no ASIN" for o in out),
                       "written_total": sum(o["amazon_written_count"] or 0 for o in out),
                       "got_total": sum(o["got_after"] for o in out), "apify_spend_usd_this_round": round(total, 4),
                       "apify_keys": "key 2 then key 3 (key 1 spent); neither reported out of credit this round"},
           "ranks": out, "spot_check_apify_reviews": spot}
    (REV / "amazon_audit_r4.json").write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(res["summary"]))
    if spot:
        print("spot", spot["n_matched"], "/", spot["n_checked"])


if __name__ == "__main__":
    main()
