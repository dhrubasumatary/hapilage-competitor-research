"""Step 2a: download product pages for one brand with the Browserbase Fetch API.

Usage: python src/02_fetch_pages.py --rank 1 --url <url> [--url <url> ...]
Saves raw HTML to data/02_raw/pages/{rank:02d}_{slug}/{host}_{hash}.html and logs every result
to data/logs/fetch_log.jsonl. Nothing is parsed or guessed here.
"""
import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from browserbase import Browserbase
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rank", type=int, required=True)
    ap.add_argument("--url", action="append", required=True)
    args = ap.parse_args()

    brands = json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))["brands"]
    brand = next(b for b in brands if b["rank"] == args.rank)
    out_dir = ROOT / "data" / "02_raw" / "pages" / f'{brand["rank"]:02d}_{brand["slug"]}'
    out_dir.mkdir(parents=True, exist_ok=True)
    log = ROOT / "data" / "logs" / "fetch_log.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)

    client = Browserbase()
    for url in args.url:
        entry = {"rank": brand["rank"], "url": url,
                 "at": datetime.now(timezone.utc).isoformat()}
        try:
            r = client.fetch_api.create(url=url)
            html = r.content or ""
            name = f'{urlparse(url).netloc}_{hashlib.sha1(url.encode()).hexdigest()[:8]}.html'
            (out_dir / name).write_text(html, encoding="utf-8")
            entry.update(ok=True, file=name, chars=len(html))
        except Exception as e:
            entry.update(ok=False, error=f"{type(e).__name__}: {str(e)[:200]}")
        print(entry)
        with log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
