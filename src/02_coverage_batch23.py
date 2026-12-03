"""Step 2c: coverage table for the 14 non-digital-first brands -> data/02_raw/products/batch23_coverage.json.

Per rank x platform: product found (yes / no / blocked), url, which facts are filled or null, and the
rating / review counts the platform shows (for planning the review round). Reads only saved data.
Run: python src/02_coverage_batch23.py
"""
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FACTS = ["product_name", "mrp_inr", "selling_price_inr", "pack_size", "price_per_unit", "ingredients",
         "rating_avg", "ratings_count", "reviews_count"]
HOST = {"amazon_in": "amazon.in", "flipkart": "flipkart.com", "tata_1mg": "1mg.com"}
MARKET = ("amazon.in", "flipkart.com", "1mg.com")


def host_of(rec):
    return (rec.get("source_url") or "//?/").split("/")[2]


def pick(recs, plat):
    if plat == "brand_website":
        c = [r for r in recs if not any(m in host_of(r) for m in MARKET)]
    else:
        c = [r for r in recs if HOST[plat] in host_of(r)]
    ok = [r for r in c if r["status"] == "ok"]
    return (max(ok, key=lambda r: r["scraped_at"]) if ok else None), c


def main():
    cfg = json.loads((ROOT / "config" / "flagships_batch23.json").read_text(encoding="utf-8"))
    brands = {b["rank"]: b for b in json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))["brands"]}
    out = {"generated_at": datetime.now(timezone.utc).isoformat(),
           "note": "Every number is copied from a saved page (data/02_raw/pages). null = not shown on that page. "
                   "Flipkart product pages return a high-traffic block page; the /product-reviews/ page works and "
                   "shows only title, ratings count, reviews count and star split (no price, pack, rating average).",
           "ranks": {}}
    for key, c in cfg.items():
        if key.startswith("_"):
            continue
        rank = int(key)
        slug = brands[rank]["slug"]
        recs = json.loads((ROOT / "data" / "02_raw" / "products" / f"{rank:02d}_{slug}.json").read_text(encoding="utf-8"))
        cur = {"brand": c["brand"], "flagship_pick": c["flagship"], "platforms": {}}
        for plat, info in c["platforms"].items():
            rec, tried = pick(recs, plat)
            e = {"product_found": "no", "url": info["url"], "note": info["note"] or None}
            if info["url"] is None:
                e["why_no"] = info["note"]
            elif rec is None:
                e["product_found"] = "blocked" if any(t["status"] == "blocked" for t in tried) else "no"
                e["why_no"] = "page fetched but product facts not readable: " + "; ".join(
                    sorted({t["status"] + (": " + t["block_reason"] if t.get("block_reason") else "") for t in tried}))
            else:
                e["product_found"] = "yes"
                e["fetched_url"] = rec["source_url"]
                e["scraped_at"] = rec["scraped_at"]
                e["page_title_as_shown"] = rec["product_name"]
                vals = dict(rec)
                vals["price_per_unit"] = rec.get("price_per_unit_shown") or rec.get("price_per_unit_calc")
                e["facts"] = {k: vals.get(k) for k in FACTS}
                e["facts_filled"] = [k for k in FACTS if vals.get(k) is not None]
                e["facts_null"] = [k for k in FACTS if vals.get(k) is None]
                if rec.get("price_per_unit_shown") is None and rec.get("price_per_unit_calc") is not None:
                    e["price_per_unit_basis"] = "calculated: selling price / pack count, both copied from the page"
                e["review_count_shown"] = {"ratings_count": rec.get("ratings_count"), "reviews_count": rec.get("reviews_count")}
                if plat == "flipkart":
                    pdp = [t for t in tried if t["status"] == "blocked"]
                    e["flipkart_product_page"] = "blocked (high-traffic page)" if pdp else "not tried"
                    e["rating_distribution"] = rec.get("rating_distribution")
                for extra in ("pack_options", "selling_price_note"):
                    if rec.get(extra):
                        e[extra] = rec[extra]
            cur["platforms"][plat] = e
        out["ranks"][key] = cur
    n = [(p["product_found"]) for r in out["ranks"].values() for p in r["platforms"].values()]
    out["totals"] = {"asked": len(n), "yes": n.count("yes"), "no": n.count("no"), "blocked": n.count("blocked")}
    dest = ROOT / "data" / "02_raw" / "products" / "batch23_coverage.json"
    dest.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print("saved", dest, out["totals"])


if __name__ == "__main__":
    main()
