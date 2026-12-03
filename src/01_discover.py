"""Step 1: find candidate product/review links for one brand with Exa.

Usage: python src/01_discover.py --rank 1
Writes data/01_urls/{rank:02d}_{slug}.json. Nothing is guessed: every URL comes from Exa.
"""
import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from exa_py import Exa

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

SOURCES = {
    "amazon_in": ["amazon.in"],
    "flipkart": ["flipkart.com"],
    "tata_1mg": ["1mg.com"],
    "youtube": ["youtube.com"],
    "instagram": ["instagram.com"],
}
MARKETPLACES = ["amazon.in", "flipkart.com", "1mg.com", "youtube.com", "instagram.com"]


def search(exa, query, num=5, include=None, exclude=None):
    kwargs = {"num_results": num}
    if include:
        kwargs["include_domains"] = include
    if exclude:
        kwargs["exclude_domains"] = exclude
    res = exa.search(query, **kwargs)
    return [{"url": r.url, "title": getattr(r, "title", None)} for r in res.results]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rank", type=int, required=True)
    args = ap.parse_args()

    brands = json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))["brands"]
    brand = next(b for b in brands if b["rank"] == args.rank)
    exa = Exa(api_key=os.environ["EXA_API_KEY"])

    out = {"rank": brand["rank"], "brand": brand["name"],
           "found_at": datetime.now(timezone.utc).isoformat(), "sources": {}, "errors": []}
    base = f'{brand["name"]} knee joint pain supplement'
    plan = {k: (base + (" reviews" if k in ("youtube", "instagram") else ""), v, None)
            for k, v in SOURCES.items()}
    plan["brand_website"] = (f'{brand["name"]} official site joint support', None, MARKETPLACES)

    for key, (query, include, exclude) in plan.items():
        try:
            out["sources"][key] = search(exa, query, include=include, exclude=exclude)
        except Exception as e:  # log, never hide
            out["sources"][key] = []
            out["errors"].append({"source": key, "error": f"{type(e).__name__}: {e}"})

    dest = ROOT / "data" / "01_urls" / f'{brand["rank"]:02d}_{brand["slug"]}.json'
    dest.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"saved {dest}")
    for k, v in out["sources"].items():
        print(f"{k}: {len(v)} links")
    for e in out["errors"]:
        print("ERROR", e)


if __name__ == "__main__":
    main()
