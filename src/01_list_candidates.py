"""Print found links for one source across brands, so a human can pick the flagship product.

Usage: python src/01_list_candidates.py --source amazon_in
"""
import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default="amazon_in")
    args = ap.parse_args()
    for f in sorted((ROOT / "data" / "01_urls").glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        print(f"== {d['rank']:02d} {d['brand']}")
        for r in d["sources"].get(args.source, []):
            asin = re.search(r"/dp/([A-Z0-9]{10})", r["url"])
            print(f"   {asin.group(1) if asin else '-':10}  {(r['title'] or '')[:95]}")


if __name__ == "__main__":
    main()
