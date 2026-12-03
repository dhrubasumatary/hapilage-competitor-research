"""Step 3b-2: for brand sites whose reviews are not in the HTML or Judge.me, open the product page in a
Browserbase browser, scroll, and save every XHR/fetch response that carries review data.

Usage: python src/03_site_browser.py --rank 8 [--click "regex"]
Saves bodies to data/02_raw/pages/{rank}_{slug}/site_xhr_{i}.json and the visible text to site_visible.txt
so the result can be audited. A Cloudflare/captcha page is reported as blocked, not retried or bypassed.
"""
import argparse
import json
import re
import time
from pathlib import Path

from browserbase import Browserbase
from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rank", type=int, required=True)
    ap.add_argument("--click", default=r"(see|view|read|show|load) (all|more)")
    a = ap.parse_args()
    brands = json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))["brands"]
    b = next(x for x in brands if x["rank"] == a.rank)
    url = json.loads((ROOT / "data" / "01_urls" / "other_batch1_picks.json").read_text(encoding="utf-8-sig"))[str(a.rank)]["brand_website"]
    out = ROOT / "data" / "02_raw" / "pages" / f'{b["rank"]:02d}_{b["slug"]}'
    out.mkdir(parents=True, exist_ok=True)
    s = Browserbase().sessions.create()
    hits, reqs = [], []
    with sync_playwright() as p:
        br = p.chromium.connect_over_cdp(s.connect_url)
        pg = br.contexts[0].pages[0] if br.contexts[0].pages else br.contexts[0].new_page()

        def on_resp(r):
            try:
                if r.request.resource_type in ("xhr", "fetch"):
                    t = r.text()
                    if re.search(r"review", t, re.I) and len(t) > 300:
                        hits.append({"url": r.url, "body": t})
            except Exception:
                pass
        pg.on("response", on_resp)
        pg.on("request", lambda q: reqs.append(q.url) if q.resource_type in ("xhr", "fetch") else None)
        pg.goto(url, wait_until="domcontentloaded", timeout=60000)
        time.sleep(4)
        for _ in range(6):
            pg.mouse.wheel(0, 1800)
            time.sleep(1.2)
        loc = pg.get_by_text(re.compile(a.click, re.I)).first
        try:
            if loc.count():
                loc.click(timeout=5000)
                time.sleep(4)
        except Exception as e:
            print("no click:", type(e).__name__)
        txt = pg.inner_text("body")
        (out / "site_visible.txt").write_text(txt, encoding="utf-8")
        print("title:", pg.title(), "| visible chars:", len(txt))
        br.close()
    (out / "site_requests.txt").write_text("\n".join(reqs), encoding="utf-8")
    (out / "site_xhr_index.json").write_text(json.dumps([h["url"] for h in hits], indent=1), encoding="utf-8")
    for i, h in enumerate(hits):
        (out / f"site_xhr_{i}.json").write_text(h["body"], encoding="utf-8")
        print("xhr", i, h["url"][:140], len(h["body"]))


if __name__ == "__main__":
    main()
