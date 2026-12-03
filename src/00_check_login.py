"""Check: is the saved Amazon context signed in? Read-only (persist=False).

Usage: python src/00_check_login.py
Prints running sessions count, the Amazon greeting, and whether the auth cookie exists.
"""
import json
from pathlib import Path

from browserbase import Browserbase
from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def main():
    bb = Browserbase()
    running = [s for s in bb.sessions.list(status="RUNNING")]
    print("running sessions:", len(running))
    if running:
        print("A session is still running (maybe the login one). Wait for it to end first.")
        return
    ctx = json.loads((ROOT / "config" / "browserbase_context.json").read_text())["amazon_in"]
    s = bb.sessions.create(browser_settings={"context": {"id": ctx, "persist": False}}, timeout=300)
    with sync_playwright() as p:
        b = p.chromium.connect_over_cdp(s.connect_url)
        pg = b.contexts[0].pages[0]
        pg.goto("https://www.amazon.in/", wait_until="domcontentloaded")
        pg.wait_for_timeout(2000)
        g = pg.query_selector("#nav-link-accountList-nav-line-1")
        names = {c["name"] for c in b.contexts[0].cookies() if "amazon" in c["domain"]}
        print("greeting:", g.inner_text() if g else None)
        print("auth cookie present:", "at-acbin" in names)
        b.close()
    bb.sessions.update(s.id, status="REQUEST_RELEASE")


if __name__ == "__main__":
    main()
