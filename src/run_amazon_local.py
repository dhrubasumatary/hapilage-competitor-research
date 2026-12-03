"""Run src/03_amazon_reviews.py for each flagship, one at a time, in order. Stops on exit 2
(captcha, sign-in wall, throttle that backoff could not clear) so a person can look.
Usage: python -u src/run_amazon_local.py [rank ...]
Default order: the 11 digital-first brands (config/flagships.json), then the non-digital ones
(config/flagships_batch23.json). Exit 3 from the scraper (some filters failed) does not stop the queue.
"""
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def asins():
    out = {int(r): v["asin"] for r, v in json.loads((ROOT / "config" / "flagships.json").read_text(encoding="utf-8"))["amazon_in"].items() if v}
    b23 = json.loads((ROOT / "config" / "flagships_batch23.json").read_text(encoding="utf-8"))
    for r, v in b23.items():
        url = ((v.get("platforms") or {}).get("amazon_in") or {}).get("url") or "" if r.isdigit() else ""
        m = re.search(r"/(?:dp|product-reviews)/([A-Z0-9]{10})", url)
        if m:
            out[int(r)] = m.group(1)
    extra = ROOT / "config" / "amazon_extra_asins.json"
    if extra.exists():
        out.update({int(r): v for r, v in json.loads(extra.read_text(encoding="utf-8")).items() if r.isdigit()})
    return out


def main():
    a = asins()
    order = [int(x) for x in sys.argv[1:]] or list(a)
    for r in order:
        if r not in a:
            continue
        print(f"=== rank {r} {a[r]} {datetime.now():%H:%M:%S}", flush=True)
        code = subprocess.run([sys.executable, "-u", str(ROOT / "src" / "03_amazon_reviews.py"),
                               "--rank", str(r), "--asin", a[r], "--max-pages", "40"], cwd=ROOT).returncode
        sf = next(iter((ROOT / "data" / "02_raw" / "reviews").glob(f"{r:02d}_*__amazon_in.status.json")), None)
        st = json.loads(sf.read_text()) if sf else {}
        print(f"=== rank {r} exit {code} filters_ok {st.get('filters_ok')} filters_failed {st.get('filters_failed')}", flush=True)
        if code == 2:
            print(f"STOPPED at rank {r}", flush=True)
            return
    print("ALLDONE", datetime.now().isoformat(), flush=True)


if __name__ == "__main__":
    main()
