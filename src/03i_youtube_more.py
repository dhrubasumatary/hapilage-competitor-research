"""More YouTube comments per brand with yt-dlp (free). Adds videos the first pass did not keep.

Usage: python src/03i_youtube_more.py [rank ...]     (default: all 25 brands)
Extra searches per brand ("<brand> review", "<brand> side effects", "<brand> before after", "<brand> hindi review", "<brand> <product>").
A video is kept if the brand name is in its title or channel (product words not required, but another-product titles such as
cream/oil/hair are skipped). Up to 12 NEW videos per brand, up to 1000 comments per video (top comments, replies included).
Appends to data/02_raw/reviews/{rank:02d}_{slug}__youtube_comments.json (existing videos untouched; each new video has tool="yt-dlp-r4b").
Log: data/logs/youtube_more.jsonl. A failed video is recorded with status "error", never as zero comments.
"""
import importlib.util
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import yt_dlp

ROOT = Path(__file__).resolve().parent.parent
REV = ROOT / "data" / "02_raw" / "reviews"
NEW_PER_BRAND = 12
MAX_COMMENTS = 1000
SUFFIX = ["review", "side effects", "before after results", "hindi review", "joint pain tablet", "unboxing", "kaise use kare", "bangla review", "asomiya review", "benefits and price"]
OTHER = re.compile(r"cream|\boil\b|spray|patch|biotin|\bhair\b|\bskin\b|protein|probiotic|creatine|glutathione|shilajit", re.I)


def now():
    return datetime.now(timezone.utc).isoformat()


def load(name):
    s = importlib.util.spec_from_file_location(name, ROOT / "src" / f"{name}.py")
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def main():
    yt = load("03_youtube_comments")
    b2 = load("03e_other_batch2")
    words = {**yt.BRAND_WORDS, **b2.BRAND_WORDS}
    words.update({15: ["apollo"], 18: ["abbott", "durajoint"], 22: ["mrl", "cartioflex"], 6: ["tata 1mg", "1mg"]})
    brands = {b["rank"]: b for b in json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))["brands"]}
    ranks = [int(x) for x in sys.argv[1:]] or sorted(brands)
    for rank in ranks:
        b = brands[rank]
        f = REV / f'{rank:02d}_{b["slug"]}__youtube_comments.json'
        d = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {
            "rank": rank, "brand": b["name"], "source": "youtube_comments", "candidates_checked": 0, "videos_kept": 0,
            "scraped_at": now(), "videos": []}
        have = {v["video_url"] for v in d["videos"]}
        cands = {}
        with yt_dlp.YoutubeDL({"quiet": True, "extract_flat": True, "logger": yt.Cap()}) as y:
            for s in SUFFIX:
                try:
                    for e in y.extract_info(f"ytsearch10:{b['name']} {s}", download=False).get("entries", []):
                        cands[e["id"]] = e
                except Exception:
                    pass
        added, skipped = [], 0
        for vid, e in cands.items():
            url = f"https://www.youtube.com/watch?v={vid}"
            head = f'{e.get("title", "")} {e.get("channel", "") or e.get("uploader", "")}'.lower()
            if url in have or len(added) >= NEW_PER_BRAND:
                continue
            if not any(w in head for w in words[rank]) or OTHER.search(e.get("title", "")):
                skipped += 1
                continue
            cap = yt.Cap()
            o = {"quiet": True, "skip_download": True, "getcomments": True, "logger": cap,
                 "extractor_args": {"youtube": {"max_comments": [str(MAX_COMMENTS), "all", "all", "all"], "comment_sort": ["top"]}}}
            at = now()
            try:
                with yt_dlp.YoutubeDL(o) as y:
                    full = y.extract_info(url, download=False)
                cm = full.get("comments") or []
                note = " | ".join(cap.msgs)[:300] or None
                status = "comments_off" if note and "turned off" in note.lower() else ("zero_comments" if not cm else "ok")
                err = None
            except Exception as ex:
                full, cm, status, note, err = e, [], "error", None, f"{type(ex).__name__}: {str(ex)[:200]}"
            added.append({"video_url": url, "title": full.get("title") or e.get("title"), "channel": full.get("channel") or e.get("channel"),
                          "platform_comment_count": full.get("comment_count"), "comments_collected": len(cm), "status": status,
                          "yt_dlp_note": note, "error": err, "scraped_at": at, "tool": "yt-dlp-r4b",
                          "comments": [{"author": c.get("author"), "text": c.get("text"), "like_count": c.get("like_count"),
                                        "is_reply": c.get("parent") not in (None, "root"), "date": c.get("timestamp"),
                                        "comment_id": c.get("id"), "source_url": url, "scraped_at": at} for c in cm]})
        d["videos"].extend(added)
        d["videos_kept"] = len(d["videos"])
        d["candidates_checked"] = d.get("candidates_checked", 0) + len(cands)
        f.write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")
        e = {"at": now(), "rank": rank, "candidates": len(cands), "skipped_not_brand_or_other_product": skipped, "new_videos": len(added),
             "new_comments": sum(v["comments_collected"] for v in added), "errors": sum(v["status"] == "error" for v in added)}
        with (ROOT / "data" / "logs" / "youtube_more.jsonl").open("a", encoding="utf-8") as fl:
            fl.write(json.dumps(e) + "\n")
        print(e, flush=True)


if __name__ == "__main__":
    main()
