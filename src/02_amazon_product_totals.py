"""Read title, brand byline and ratings total from each Amazon product page (public, no login).
Usage: python src/02_amazon_product_totals.py [ASIN ...]   (default: every ASIN in config/flagships.json)
Writes data/01_urls/amazon_product_totals.json. A missing value stays null; failures are logged."""
import json
import re
import sys
import time
import html as H
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
OUT = ROOT / "data" / "01_urls" / "amazon_product_totals.json"
LOG = ROOT / "data" / "logs" / "amazon_log.jsonl"


def grab(pattern, s):
    m = re.search(pattern, s)
    return H.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip() if m else None


def main():
    asins = sys.argv[1:] or [v["asin"] for v in json.loads(
        (ROOT / "config" / "flagships.json").read_text(encoding="utf-8"))["amazon_in"].values() if v and v.get("asin")]
    data = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    for asin in asins:
        url = f"https://www.amazon.in/dp/{asin}"
        r = requests.get(url, headers={"User-Agent": UA, "Accept-Language": "en-IN,en;q=0.9"}, timeout=30)
        page = r.text
        ok = r.status_code == 200 and 'id="productTitle"' in page
        rec = {"asin": asin, "source_url": url, "scraped_at": datetime.now(timezone.utc).isoformat(),
               "http_status": r.status_code, "ok": ok,
               "title": grab(r'id="productTitle"[^>]*>([\s\S]*?)</span>', page) if ok else None,
               "byline": grab(r'id="bylineInfo"[^>]*>([\s\S]*?)</a>', page) if ok else None,
               "ratings_total_text": grab(r'id="acrCustomerReviewText"[^>]*>([\s\S]*?)</span>', page) if ok else None,
               "average_text": grab(r'id="acrPopover"[^>]*title="([^"]+)"', page) if ok else None}
        t = rec["ratings_total_text"]
        rec["ratings_total"] = int(re.sub(r"\D", "", t)) if t and re.search(r"\d", t) else None
        data[asin] = rec
        with LOG.open("a", encoding="utf-8") as fl:
            fl.write(json.dumps({"at": rec["scraped_at"], "asin": asin, "kind": "product_page", "url": url,
                                 "state": "ok" if ok else f"http {r.status_code} / no title"}) + "\n")
        print(asin, r.status_code, rec["ratings_total"], "|", rec["byline"], "|", (rec["title"] or "")[:90])
        time.sleep(4)
    OUT.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
