"""Use Exa (key EXA_API_KEY in .env, never printed) to find EXTRA review sources for each brand, then read only real customer text.

Usage: python src/03l_exa_sources.py [rank ...]     (default: all 25)
Per brand, Exa searches: Reddit, Quora, pharmacy/e-commerce pages (netmeds, pharmeasy, healthkart, nykaa, jiomart, purplle) and the open web.
Kept as review rows ONLY when the text is a real customer review/comment:
  - pharmacy/e-commerce page: JSON-LD "Review" items found on the fetched page (original text, rating, author, date)
  - Reddit thread: comments from <thread>.json (post body excluded unless it is a first-person experience post is NOT judged here: only comments are kept)
Everything else (blogs, forums, Quora, pages with no review markup) is logged as a URL with a reason, not turned into rows.
Output: data/02_raw/reviews/{rank:02d}_{slug}__web_other.json (source_url + scraped_at per row).
Log: data/logs/exa_sources.jsonl (per brand and domain: urls found, reviews kept, reason).
shortcut: no judgement of blog text as reviews; add a parser per site if a source proves rich.
"""
import importlib.util
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv
from exa_py import Exa

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
REV = ROOT / "data" / "02_raw" / "reviews"
H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36", "Accept-Language": "en-IN"}
GROUPS = {"reddit": ["reddit.com"], "quora": ["quora.com"],
          "pharmacy": ["netmeds.com", "pharmeasy.in", "healthkart.com", "nykaa.com", "jiomart.com", "purplle.com", "apollopharmacy.in", "bigbasket.com"],
          "web": None}
SKIP = ["amazon.in", "flipkart.com", "1mg.com", "youtube.com", "instagram.com"]


def now():
    return datetime.now(timezone.utc).isoformat()


def log(e):
    with (ROOT / "data" / "logs" / "exa_sources.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": now(), **e}, ensure_ascii=False) + "\n")


def reddit_comments(url):
    r = requests.get(url.split("?")[0].rstrip("/") + ".json", headers={**H, "User-Agent": "hapilage-research/0.1"}, timeout=30)
    r.raise_for_status()
    out = []

    def walk(n):
        if isinstance(n, dict):
            if n.get("kind") == "t1" and n["data"].get("body"):
                d = n["data"]
                out.append({"rating": None, "author": d.get("author"), "date": d.get("created_utc"), "title": None, "text": d["body"],
                            "comment_id": d.get("id")})
            for v in n.values():
                walk(v)
        elif isinstance(n, list):
            for v in n:
                walk(v)
    walk(r.json())
    return out


def words():
    yt = importlib.util.module_from_spec(importlib.util.spec_from_file_location("yt", ROOT / "src" / "03_youtube_comments.py"))
    yt.__spec__.loader.exec_module(yt)
    b2 = importlib.util.module_from_spec(importlib.util.spec_from_file_location("b2", ROOT / "src" / "03e_other_batch2.py"))
    b2.__spec__.loader.exec_module(b2)
    w = {**yt.BRAND_WORDS, **b2.BRAND_WORDS}
    w[6] = ["tata 1mg", "tata-1mg"]  # plain "1mg" would match every 1mg page
    w[17] = ["himalaya shallaki", "shallaki", "himalaya-wellness"]
    return w


def owner(text, W):
    """Rank whose brand words appear in the page URL/title, or None. Keeps other brands' product pages out of this brand's file."""
    t = text.lower()
    hits = [r for r, ws in W.items() if any(w in t or w.replace(" ", "-") in t for w in ws)]
    return hits[0] if len(hits) == 1 else None


def main():
    W = words()
    by_rank = {}
    sr = importlib.util.module_from_spec(importlib.util.spec_from_file_location("sr", ROOT / "src" / "03_site_reviews.py"))
    sr.__spec__.loader.exec_module(sr)
    exa = Exa(api_key=os.environ["EXA_API_KEY"])
    brands = {b["rank"]: b for b in json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))["brands"]}
    for rank in [int(x) for x in sys.argv[1:]] or sorted(brands):
        b = brands[rank]
        name = b["name"]
        rows, per = [], {}
        for grp, doms in GROUPS.items():
            q = f"{name} joint supplement customer review" if grp != "reddit" else f"{name} joint tablet review experience"
            kw = {"num_results": 8}
            if doms:
                kw["include_domains"] = doms
            else:
                kw["exclude_domains"] = SKIP + sum([v for k, v in GROUPS.items() if v], [])
            try:
                urls = [r.url for r in exa.search(q, **kw).results]
            except Exception as e:
                log({"rank": rank, "group": grp, "error": f"{type(e).__name__}: {str(e)[:150]}"})
                per[grp] = {"urls": 0, "kept": 0, "reason": "exa error"}
                continue
            kept, reasons = 0, []
            for u in urls:
                at = now()
                try:
                    own = owner(u, W)
                    if grp in ("pharmacy", "reddit") and own is None:
                        reasons.append(f"{urlparse(u).netloc}: page not matched to one of the 25 brands by URL (skipped, not a review row)")
                        continue
                    if grp == "reddit" and "/comments/" in u:
                        got = reddit_comments(u)
                    elif grp == "pharmacy":
                        h = requests.get(u, headers=H, timeout=30)
                        h.raise_for_status()
                        got, _ = sr.ld_reviews(h.text)
                    else:
                        got = []
                        reasons.append(f"{urlparse(u).netloc}: not parsed as reviews")
                except Exception as e:
                    got = []
                    reasons.append(f"{urlparse(u).netloc}: failed {type(e).__name__} {str(e)[:60]}")
                for r in got:
                    r.update(source_url=u, scraped_at=at, domain=urlparse(u).netloc)
                    rows.append(r)
                    by_rank.setdefault(own or rank, []).append(r)
                kept += len(got)
                time.sleep(1)
            per[grp] = {"urls": len(urls), "kept": kept, "notes": reasons[:6]}
            log({"rank": rank, "brand": name, "group": grp, "urls_found": len(urls), "reviews_kept": kept, "notes": reasons[:6]})
        per_all = locals().setdefault("per_all", {})
        per_all[rank] = per
        print(rank, name, {g: (v["urls"], v["kept"]) for g, v in per.items()}, flush=True)
    for rk, rs in by_rank.items():  # write after the loop; dedupe by (url, text)
        seen, uniq = set(), []
        for r in rs:
            k = (r["source_url"], r["text"])
            if k not in seen:
                seen.add(k)
                uniq.append(r)
        (REV / f'{rk:02d}_{brands[rk]["slug"]}__web_other.json').write_text(json.dumps(
            {"rank": rk, "brand": brands[rk]["name"], "source": "web_other", "scraped_at": now(), "reviews_collected": len(uniq),
             "reviews": uniq}, indent=2, ensure_ascii=False), encoding="utf-8")
        print("wrote", rk, len(uniq), flush=True)


if __name__ == "__main__":
    main()
