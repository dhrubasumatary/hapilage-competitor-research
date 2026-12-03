"""Sign in to Amazon India ONCE in a local Chrome. The profile is saved in .browser_profile\\.

Run in your own Command Prompt (from the project folder):
    .venv\\Scripts\\python.exe src\\00_amazon_login_local.py

A Chrome window opens on the amazon.in sign-in page. You type your own email, password and
any OTP. This script never sees or stores them. It waits for Amazon's real auth cookie
(at-acbin, same check as 00_check_login.py), then prints 'Signed in and saved.'
Add --check to test the saved profile without a visible window.
"""
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
PROFILE = ROOT / ".browser_profile"
SIGNIN = ("https://www.amazon.in/ap/signin?openid.pape.max_auth_age=0&openid.return_to="
          "https%3A%2F%2Fwww.amazon.in%2F&openid.identity=http%3A%2F%2Fspecs.openid.net%2Fauth%2F2.0%2Fidentifier_select"
          "&openid.assoc_handle=inflex&openid.mode=checkid_setup&openid.claimed_id="
          "http%3A%2F%2Fspecs.openid.net%2Fauth%2F2.0%2Fidentifier_select&openid.ns=http%3A%2F%2Fspecs.openid.net%2Fauth%2F2.0")


def has_auth(ctx):
    return "at-acbin" in {c["name"] for c in ctx.cookies() if "amazon.in" in c["domain"]}


def main():
    check = "--check" in sys.argv
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(str(PROFILE), channel="chrome", headless=check,
                                                   viewport={"width": 1100, "height": 800})
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        if check:
            page.goto("https://www.amazon.in/", wait_until="domcontentloaded")
            ok = has_auth(ctx)
            print("auth cookie present:", ok)
            ctx.close()
            sys.exit(0 if ok else 1)
        page.goto(SIGNIN, wait_until="domcontentloaded")
        print("Sign in in the Chrome window. Waiting up to 10 minutes...")
        deadline = time.time() + 600
        while time.time() < deadline and not has_auth(ctx):
            time.sleep(2)
        if has_auth(ctx):
            time.sleep(3)  # let Amazon finish writing cookies
            print("Signed in and saved.")
        else:
            print("Timed out. Not signed in.")
        ctx.close()


if __name__ == "__main__":
    main()
