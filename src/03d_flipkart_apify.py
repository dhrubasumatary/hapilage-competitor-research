"""Flipkart reviews via Apify actor shahidirfan/flipkart-reviews-scraper. Needs APIFY_API_TOKEN in .env (never printed).

Usage:
  python src/03d_flipkart_apify.py run [rank ...]    # default: every rank that has a flagship Flipkart URL
  python src/03d_flipkart_apify.py urls               # print the rank -> URL table (with reasons for null)

Each run: results_wanted 1000, max_total_charge_usd 0.30. Raw output: data/02_raw/reviews/{rank:02d}_{slug}__flipkart.jsonl
(text unchanged, source_url + scraped_at per row, full actor item in `apify_item`). Log: data/logs/apify_flipkart.jsonl.
Out of credit / charge-limit error: stops with exit code 4.
URLs: digital-first ranks (1-5, 7, 8, 11, 12, 16, 23) are picked by the agent from data/01_urls/{rank}_*.json (joint SKU only);
other ranks come from config/flagships_batch23.json. NOT confirmed by the client.
"""
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
REV = ROOT / "data" / "02_raw" / "reviews"
LOG = ROOT / "data" / "logs" / "apify_flipkart.jsonl"
ACTOR = "shahidirfan/flipkart-reviews-scraper"
F = "https://www.flipkart.com/"
DIGITAL = {  # rank -> (url or None, reason)
    1: (F + "zanskar-joint-pain-cartilage-support-tablet-4500mg-glucosamine-100-veg/p/itmf9d61cfb489ef", "Zanskar joint pain cartilage support tablet"),
    2: (F + "carbamide-forte-joint-support-supplement-glucosamine-vitamins-3986mg/p/itmab3a84b08eec2", "Carbamide Forte joint support"),
    3: (None, "only a curcumin 'joint support' SKU on Flipkart, not the Triple Action Joint Formula flagship"),
    4: (F + "truebasics-advanced-joint-strength-uc-ii-collagen-support/p/itm55a144cd60320", "TrueBasics Advanced Joint Strength"),
    5: (F + "nveda-combo-pack-joint-support-60-tabs-calcium-magnesium-zinc-vit-d-b12/p/itm81bdeb91c80d3", "Nveda joint support combo (closest Flipkart listing)"),
    7: (F + "hk-vitals-glucosamine-chondroitin-msm-3750mg-collagen-vitamin-d3/p/itm1d3375cf27215", "HK Vitals glucosamine chondroitin MSM"),
    8: (F + "kapiva-artho-sure-juice-joint-pain-relief-ashwagandha-rasna-kutki-guduchi-other-herbs/p/itmbc9b4b088f7f2", "Kapiva Artho Sure juice"),
    11: (F + "neuherbs-glucosamine-chondroitin-msm-1500mg-tablets-cartilage-joint-support/p/itmb83d317e09d0a", "Neuherbs glucosamine chondroitin MSM"),
    12: (F + "healthyhey-nutrition-glucosamine-hcl-boswellia-support-joint-health-90-capsules/p/itm81623461b31fa", "HealthyHey glucosamine (closest to Amazon flagship)"),
    16: (F + "vlado-s-himalayan-organics-glucosamine-hcl-chondroitin-msm-boswellia-pack-1/p/itm8d9a7bc5c180f", "Himalayan Organics glucosamine chondroitin MSM boswellia"),
    23: (None, "no Pure Nutrition glucosamine/joint SKU on Flipkart (only calcium/magnesium and curcumin)"),
}


def now():
    return datetime.now(timezone.utc).isoformat()


def reviews_url(u):
    m = re.match(r"(https://www\.flipkart\.com/[^/]+)/(?:p|product-reviews)/(itm[0-9a-z]+)", u)
    return f"{m.group(1)}/product-reviews/{m.group(2)}"


def table():
    t = dict(DIGITAL)
    b23 = json.loads((ROOT / "config" / "flagships_batch23.json").read_text(encoding="utf-8"))
    for r, v in b23.items():
        if r.isdigit():
            fk = (v.get("platforms") or {}).get("flipkart") or {}
            t[int(r)] = (fk.get("url"), fk.get("note") or "flagship pick from flagships_batch23.json")
    return dict(sorted(t.items()))


def log(row):
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": now(), **row}) + "\n")
    print(row, flush=True)


def main():
    cmd, ranks = sys.argv[1], [int(x) for x in sys.argv[2:]]
    t = table()
    if cmd == "urls":
        for r, (u, why) in t.items():
            print(r, u, "|", why)
        return
    from apify_keys import Apify  # lazy: 04_build_deliverable imports this file just for table()
    c = Apify()  # APIFY_API_TOKEN first, APIFY_API_TOKEN_2 when the first is spent
    brands = {b["rank"]: b for b in json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))["brands"]}
    for rank in ranks or [r for r, (u, _) in t.items() if u]:
        url, why = t[rank]
        if not url:
            log({"rank": rank, "skipped": True, "reason": why})
            continue
        b = brands[rank]
        try:
            run, items = c.call(ACTOR, {"startUrl": reviews_url(url), "results_wanted": 1000, "max_pages": 200}, 0.3)
        except Exception as e:
            log({"rank": rank, "error": f"{type(e).__name__}: {str(e)[:200]}", "stopped": True})
            sys.exit(4)
        p = REV / f'{rank:02d}_{b["slug"]}__flipkart.jsonl'
        seen = {json.loads(l)["review_id"] for l in p.read_text(encoding="utf-8").splitlines()} if p.exists() else set()
        n = 0
        with p.open("a", encoding="utf-8") as f:
            for i in items:
                rid = i.get("review_id")
                if not rid or rid in seen or not (i.get("review_text") or "").strip():
                    continue
                seen.add(rid)
                f.write(json.dumps({"review_id": rid, "rating": i.get("rating"), "date": i.get("date"), "title": i.get("title"),
                                    "text": i.get("review_text"), "author": i.get("author"),
                                    "verified_purchase": i.get("verified_purchase"), "likes": i.get("helpful_count"),
                                    "rank": rank, "brand": b["name"], "source": "flipkart", "product_name": i.get("product_name"),
                                    "source_url": url, "scraped_at": now(), "collector": "apify_flipkart",
                                    "apify_item": i}, ensure_ascii=False) + "\n")
                n += 1
        log({"rank": rank, "url": url, "status": str(run.status), "items": len(items), "saved_new": n, "total_in_file": len(seen),
             "run_cost_usd": run.usage_total_usd, "run_id": run.id, "pick": why})


if __name__ == "__main__":
    main()
