"""Step 1b: one targeted Exa search for a named product on one platform.

Usage: python src/01_discover_targeted.py --rank 15 --source amazon_in --query "Apollo Life joint health tablets"
Appends the results to data/01_urls/{rank:02d}_{slug}.json under "targeted" (nothing is guessed).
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
DOMAINS = {"amazon_in": ["amazon.in"], "flipkart": ["flipkart.com"], "tata_1mg": ["1mg.com"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rank", type=int, required=True)
    ap.add_argument("--source", required=True)  # amazon_in | flipkart | tata_1mg | brand_website
    ap.add_argument("--query", required=True)
    ap.add_argument("--domain", help="for brand_website: the site's domain")
    args = ap.parse_args()
    brands = json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))["brands"]
    brand = next(b for b in brands if b["rank"] == args.rank)
    dest = ROOT / "data" / "01_urls" / f'{brand["rank"]:02d}_{brand["slug"]}.json'
    data = json.loads(dest.read_text(encoding="utf-8-sig"))
    inc = [args.domain] if args.domain else DOMAINS.get(args.source)
    entry = {"source": args.source, "query": args.query, "at": datetime.now(timezone.utc).isoformat()}
    try:
        res = Exa(api_key=os.environ["EXA_API_KEY"]).search(args.query, num_results=5, include_domains=inc)
        entry["results"] = [{"url": r.url, "title": getattr(r, "title", None)} for r in res.results]
    except Exception as e:  # log, never hide
        entry.update(results=[], error=f"{type(e).__name__}: {e}")
    data.setdefault("targeted", []).append(entry)
    dest.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    print(args.rank, args.source, len(entry["results"]), entry.get("error", ""))
    for r in entry["results"]:
        print("  ", r["url"][:110], "|", (r["title"] or "")[:50])


if __name__ == "__main__":
    main()
