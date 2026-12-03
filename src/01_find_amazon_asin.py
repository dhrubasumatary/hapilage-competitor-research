"""Search amazon.in for a brand's joint products and print candidates (asin | brand | title).
Usage: python src/01_find_amazon_asin.py "Neuherbs joint"
Plain public search page from this computer (no login needed for search).
Prints what Amazon shows; the pick is made by reading the list. Nothing is guessed."""
import re
import sys
import html as H

import requests

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
r = requests.get("https://www.amazon.in/s", params={"k": sys.argv[1]}, headers={"User-Agent": UA}, timeout=30)
print("status", r.status_code)
for block in re.split(r'(?=<div role="listitem" data-asin=")', r.text)[1:]:
    asin = re.match(r'<div role="listitem" data-asin="([A-Z0-9]*)"', block).group(1)
    if not asin:
        continue
    h2 = re.findall(r"<h2[^>]*>([\s\S]*?)</h2>", block)
    parts = [H.unescape(re.sub(r"<[^>]+>", "", x)).strip() for x in h2]
    print(asin, "|", " | ".join(p for p in parts if p)[:220])
