"""One-time: open a cloud browser so the USER signs in to Amazon India themselves.

Usage: python src/00_amazon_login.py
- Creates (or reuses) a Browserbase Context named 'amazon-in-login'. A context keeps cookies.
- Starts a 15-minute session with that context and prints a Live View link.
- You open the link, sign in to amazon.in yourself, then close the tab or wait for it to time out.
- When the session ends, Browserbase saves the login into the context.
The context id is stored in config/browserbase_context.json (an id, not a secret).
No password ever passes through this script.
"""
import json
from pathlib import Path

from browserbase import Browserbase
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
CTX_FILE = ROOT / "config" / "browserbase_context.json"


def main():
    bb = Browserbase()
    if CTX_FILE.exists():
        ctx_id = json.loads(CTX_FILE.read_text())["amazon_in"]
    else:
        ctx_id = bb.contexts.create().id
        CTX_FILE.write_text(json.dumps({"amazon_in": ctx_id}, indent=2))

    session = bb.sessions.create(
        browser_settings={"context": {"id": ctx_id, "persist": True}},
        api_timeout=900,
    )
    # Open the Amazon sign-in page so the user lands on it directly.
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(session.connect_url)
        page = browser.contexts[0].pages[0]
        page.goto("https://www.amazon.in/ap/signin?openid.return_to=https%3A%2F%2Fwww.amazon.in%2F"
                  "&openid.identity=http%3A%2F%2Fspecs.openid.net%2Fauth%2F2.0%2Fidentifier_select"
                  "&openid.assoc_handle=inflex&openid.mode=checkid_setup"
                  "&openid.claimed_id=http%3A%2F%2Fspecs.openid.net%2Fauth%2F2.0%2Fidentifier_select"
                  "&openid.ns=http%3A%2F%2Fspecs.openid.net%2Fauth%2F2.0",
                  wait_until="domcontentloaded")
        live = bb.sessions.debug(session.id)
        print("Session:", f"https://www.browserbase.com/sessions/{session.id}")
        print("OPEN THIS AND SIGN IN TO AMAZON:", live.debugger_fullscreen_url)
        print("Waiting up to 15 minutes. Press Ctrl+C here after you see your name on Amazon.")
        # Real proof of sign-in: Amazon sets the 'at-acbin' auth cookie only after login.
        signed_in = False
        try:
            for _ in range(180):
                page.wait_for_timeout(5000)
                names = {c["name"] for c in browser.contexts[0].cookies() if "amazon" in c["domain"]}
                if "at-acbin" in names:
                    signed_in = True
                    page.wait_for_timeout(5000)  # let the last cookies settle
                    break
        except KeyboardInterrupt:
            pass
        browser.close()
    # Ending the session is what saves cookies into the context.
    bb.sessions.update(session.id, status="REQUEST_RELEASE")
    print("Signed in and saved." if signed_in else "NOT signed in. Nothing useful was saved. Run again.")


if __name__ == "__main__":
    main()
