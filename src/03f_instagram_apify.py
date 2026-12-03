"""Instagram comments on each brand's official account, via Apify (apify/instagram-scraper, apify/instagram-comment-scraper).

Usage: python src/03f_instagram_apify.py run [rank ...]     # default: every rank with a handle
Steps per brand: read the last 12 posts, keep up to 10 whose caption mentions joints, read their comments.
Cap: $0.15 per Apify call, so at most $0.30 per brand. Keys: APIFY_API_TOKEN, then APIFY_API_TOKEN_2 (src/apify_keys.py).
Raw: data/02_raw/reviews/{rank:02d}_{slug}__instagram_comments.json (comment text unchanged, source_url + scraped_at per row).
Log: data/logs/apify_instagram.jsonl. Both keys spent: stops with exit code 4.
Handles were taken from instagram links found in each brand's own saved pages (not verified by a person). None = none found.
"""
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REV = ROOT / "data" / "02_raw" / "reviews"
LOG = ROOT / "data" / "logs" / "apify_instagram.jsonl"
HANDLES = {1: "zanskarofficial", 2: "carbamideforte", 3: "natureandthought", 4: "truebasics_in", 5: "nveda.shop",
           8: "kapiva_official", 9: "pharmedlimited", 11: "neuherbs", 12: "healthyheynutrition", 14: "swissein",
           15: "apollopharmacy", 16: "the_himalayan_organics", 17: "himalayapersonalcare", 21: "zuventushealthcare",
           23: "purenutrition_in", 24: "organicindiaofficial", 25: "amwayofficialindia"}
JOINT = re.compile(r"joint|knee|glucosamine|cartilage|arthr|flexib|mobility|bone|ortho|artho|shallaki|\bpain\b", re.I)


def now():
    return datetime.now(timezone.utc).isoformat()


def log(e):
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": now(), **e}, ensure_ascii=False) + "\n")
    print(e, flush=True)


def main():
    from apify_keys import Apify
    ranks = [int(x) for x in sys.argv[2:]]
    brands = {b["rank"]: b for b in json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))["brands"]}
    c = Apify()
    for rank in ranks or sorted(brands):
        b = brands[rank]
        h = HANDLES.get(rank)
        dest = REV / f'{rank:02d}_{b["slug"]}__instagram_comments.json'
        if not h:
            log({"rank": rank, "skipped": True, "reason": "no official Instagram handle found in saved brand pages"})
            continue
        try:
            run1, posts = c.call("apify/instagram-scraper", {"directUrls": [f"https://www.instagram.com/{h}/"],
                                 "resultsType": "posts", "resultsLimit": 12, "addParentData": False}, 0.15)
            joint = [p for p in posts if JOINT.search(p.get("caption") or "") and p.get("url")][:10]
            cost = float(run1.usage_total_usd or 0)
            out_posts = []
            if joint:
                run2, items = c.call("apify/instagram-comment-scraper",
                                     {"directUrls": [p["url"] for p in joint], "resultsLimit": 100}, 0.15)
                cost += float(run2.usage_total_usd or 0)
                at = now()
                by = {}
                for i in items:
                    by.setdefault(i.get("postUrl") or "", []).append(
                        {"author": i.get("ownerUsername"), "text": i.get("text"), "like_count": i.get("likesCount"),
                         "date": i.get("timestamp"), "comment_id": i.get("id"), "source_url": i.get("postUrl"), "scraped_at": at})
                for p in joint:
                    cm = [x for x in by.get(p["url"], []) if (x["text"] or "").strip()]
                    out_posts.append({"post_url": p["url"], "caption": p.get("caption"), "platform_comment_count": p.get("commentsCount"),
                                      "comments_collected": len(cm), "comments": cm})
            dest.write_text(json.dumps({"rank": rank, "brand": b["name"], "source": "instagram_comments", "handle": h,
                                        "posts_seen": len(posts), "joint_posts_kept": len(joint), "scraped_at": now(),
                                        "posts": out_posts}, indent=2, ensure_ascii=False), encoding="utf-8")
            log({"rank": rank, "handle": h, "posts_seen": len(posts), "joint_posts": len(joint),
                 "comments": sum(p["comments_collected"] for p in out_posts), "cost_usd": cost, "key": c.key_name})
        except Exception as e:
            log({"rank": rank, "handle": h, "error": f"{type(e).__name__}: {str(e)[:200]}", "stopped": type(e).__name__ == "OutOfCredit"})
            if type(e).__name__ == "OutOfCredit":
                sys.exit(4)


if __name__ == "__main__":
    main()
