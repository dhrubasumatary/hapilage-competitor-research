"""Watchdog for src/03_amazon_bulk.py reviews.

Usage: python src/watchdog_amazon_bulk.py
Every 60 s: if the heartbeat (data/logs/amazon_bulk_heartbeat.json) is older than 5 min, or no 03_amazon_bulk.py process runs,
the stuck process (if any) is stopped and `03_amazon_bulk.py reviews` is started again (it resumes from saved pages).
Does nothing while state is "captcha" (the scraper itself is waiting, up to 20 min) unless the heartbeat is older than 30 min.
Up to 5 restarts, then it stops and writes state=gave_up to data/logs/amazon_bulk_watchdog.json. Stops when state is "finished".
"""
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HB = ROOT / "data" / "logs" / "amazon_bulk_heartbeat.json"
WD = ROOT / "data" / "logs" / "amazon_bulk_watchdog.json"
LOG = ROOT / "data" / "logs" / "amazon_bulk_reviews.log"
MAX_RESTARTS = 5


def now():
    return datetime.now(timezone.utc)


def pids():
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object { $_.CommandLine -match '03_amazon_bulk.py reviews' } "
                          "| ForEach-Object { $_.ProcessId }"], capture_output=True, text=True).stdout.split()
    return [int(x) for x in out]


def beat():
    try:
        d = json.loads(HB.read_text(encoding="utf-8"))
        return (now() - datetime.fromisoformat(d["time"])).total_seconds(), d.get("state")
    except Exception:
        return 1e9, None


def note(**kw):
    WD.write_text(json.dumps({"time": now().isoformat(), **kw}), encoding="utf-8")


def start():
    f = LOG.open("a", encoding="utf-8")
    subprocess.Popen([sys.executable, "-u", str(ROOT / "src" / "03_amazon_bulk.py"), "reviews"], cwd=ROOT, stdout=f, stderr=subprocess.STDOUT,
                     creationflags=0x00000008 | 0x00000200)  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP


def main():
    restarts = 0
    while True:
        age, state = beat()
        running = pids()
        if state == "finished" and not running:
            note(state="done", restarts=restarts)
            return
        limit = 1800 if state == "captcha" else 300
        if not running or age > limit:
            if restarts >= MAX_RESTARTS:
                note(state="gave_up", restarts=restarts, heartbeat_age_s=int(age), last_state=state)
                return
            for p in running:
                subprocess.run(["taskkill", "/PID", str(p), "/F", "/T"], capture_output=True)
            time.sleep(5)
            start()
            restarts += 1
            note(state="restarted", restarts=restarts, reason="no process" if not running else f"heartbeat {int(age)} s old", last_state=state)
            time.sleep(120)
            continue
        note(state="watching", restarts=restarts, heartbeat_age_s=int(age), last_state=state)
        time.sleep(60)


if __name__ == "__main__":
    main()
