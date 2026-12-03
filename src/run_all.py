"""Run the whole Amazon review collection unattended, in your own terminal.

Usage (from the project folder):
    .venv\\Scripts\\python.exe src\\run_all.py

What it does, forever until every product is complete:
- Goes through config/flagships.json, one product at a time.
- Runs src/03_amazon_reviews.py for each. That script resumes where it stopped
  (done filters are saved in *.status.json, reviews are deduped by id).
- If Amazon throttles (503) or the session ends, it waits 20 minutes and tries again.
- Writes a one-line progress log to data/logs/run_all.log.
Safe to stop with Ctrl+C and start again at any time. Nothing is lost.
"""
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable
LOG = ROOT / "data" / "logs" / "run_all.log"
COOL_DOWN_MIN = 20
MAX_TRIES_PER_PRODUCT = 8


def log(msg):
    line = f"{datetime.now():%Y-%m-%d %H:%M} {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def status_of(rank):
    brands = json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))["brands"]
    b = next(x for x in brands if x["rank"] == rank)
    f = ROOT / "data" / "02_raw" / "reviews" / f'{rank:02d}_{b["slug"]}__amazon_in.status.json'
    return json.loads(f.read_text()) if f.exists() else {}


def main():
    flags = json.loads((ROOT / "config" / "flagships.json").read_text(encoding="utf-8"))["amazon_in"]
    todo = [(int(r), v["asin"]) for r, v in flags.items() if v]
    log(f"start: {len(todo)} Amazon products")
    for rank, asin in todo:
        for attempt in range(1, MAX_TRIES_PER_PRODUCT + 1):
            if status_of(rank).get("complete"):
                break
            log(f"rank {rank} {asin}: run {attempt}")
            res = subprocess.run([PY, str(ROOT / "src" / "03_amazon_reviews.py"), "--rank", str(rank),
                                  "--asin", asin, "--max-pages", "40"], cwd=ROOT)
            st = status_of(rank)
            log(f"rank {rank}: saved {st.get('total_saved')} | filters "
                f"{len(st.get('done_filters', []))}/{st.get('filters_total')} | exit {res.returncode}")
            if st.get("complete"):
                break
            log(f"rank {rank}: not complete, cooling down {COOL_DOWN_MIN} min")
            time.sleep(COOL_DOWN_MIN * 60)
        else:
            log(f"rank {rank}: gave up after {MAX_TRIES_PER_PRODUCT} runs (see amazon_log.jsonl)")
    log("all Amazon products processed")


if __name__ == "__main__":
    main()
