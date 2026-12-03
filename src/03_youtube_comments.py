"""Step 3c: collect YouTube comments on a brand's own product/review videos with yt-dlp (no AI, no guessing).

Usage: python src/03_youtube_comments.py --rank 1
1. Candidates = YouTube links Exa found (data/01_urls) + a YouTube search for the brand.
2. Keep a video only if the brand name is in its title or channel AND joint words are in title/description.
   Every candidate and the keep/skip reason is saved to data/logs/youtube_candidates_{rank}.json.
3. Fetch all comments (with replies) of kept videos. Comments off / zero comments are recorded per video.
Writes data/02_raw/reviews/{rank}_{slug}__youtube_comments.json. Text is copied unchanged.
"""
import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import yt_dlp

ROOT = Path(__file__).resolve().parent.parent
JOINT = re.compile(r"artho|joint|knee|arthrit|glucosamine|cartilage|ortho|घुटन|जोड़|uc-ii|pain", re.I)
# brand words that must appear in the video title or channel (our own mapping; see brands.json names)
OTHER_PRODUCT = re.compile(r"cream|\boil\b|spray|patch|biotin|multivit|omega|shilajit|\bhair\b|\bskin\b|protein|"
                           r"probiotic|ashwagandha|creatine|glutathione|calcium", re.I)  # always another product
SOFT_OTHER = re.compile(r"bone|calcium|collagen|\bmen\b", re.I)  # another product unless the title also says joint/knee
JOINT_TITLE = re.compile(r"artho|joint|knee|glucosamine|arthrit|cartilage|घुटन|जोड़", re.I)
BRAND_WORDS = {1: ["zanskar"], 2: ["carbamide"], 3: ["nature & thought", "nature and thought", "natureandthought"],
               4: ["truebasics", "true basics"], 5: ["nveda"], 7: ["hk vitals", "hkvitals", "healthkart"],
               8: ["kapiva"], 11: ["neuherbs", "neu herbs"], 12: ["healthyhey", "healthy hey"],
               16: ["himalayan organics", "himalayan-organics"], 23: ["pure nutrition", "purenutrition"]}


class Cap:
    def __init__(self):
        self.msgs = []

    def debug(self, m): pass
    def info(self, m): pass
    def warning(self, m): self.msgs.append(str(m))
    def error(self, m): self.msgs.append(str(m))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rank", type=int, required=True)
    a = ap.parse_args()
    brands = json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))["brands"]
    b = next(x for x in brands if x["rank"] == a.rank)
    tag = f'{b["rank"]:02d}_{b["slug"]}'
    exa = json.loads((ROOT / "data" / "01_urls" / f"{tag}.json").read_text(encoding="utf-8"))
    urls = [x["url"] for x in exa["sources"].get("youtube", [])]
    words = BRAND_WORDS[a.rank]
    cands = {}
    with yt_dlp.YoutubeDL({"quiet": True, "extract_flat": True, "logger": Cap()}) as y:
        for q in (f"{b['name']} joint supplement", f"{b['name']} glucosamine review", f"{b['name']} knee pain tablet review"):
            try:
                for e in y.extract_info(f"ytsearch10:{q}", download=False).get("entries", []):
                    urls.append(f"https://www.youtube.com/watch?v={e['id']}")
            except Exception:
                pass
    for u in dict.fromkeys(urls):
        m = re.search(r"(?:v=|shorts/)([\w-]{11})", u)
        if m:
            cands[m.group(1)] = f"https://www.youtube.com/watch?v={m.group(1)}"

    kept, audit = [], []
    meta_opts = {"quiet": True, "skip_download": True, "logger": Cap()}
    with yt_dlp.YoutubeDL(meta_opts) as y:
        for vid, u in cands.items():
            try:
                i = y.extract_info(u, download=False)
            except Exception as e:
                audit.append({"video": u, "decision": "skip", "reason": f"metadata_error {type(e).__name__}"})
                continue
            head = f'{i.get("title","")} {i.get("channel","")}'.lower()
            joint = bool(JOINT.search(f'{i.get("title","")} {(i.get("description") or "")[:500]}'))
            ti = i.get("title", "")
            other = bool(OTHER_PRODUCT.search(ti)) or (bool(SOFT_OTHER.search(ti)) and not JOINT_TITLE.search(ti))
            ok = any(w in head for w in words) and joint and not other
            audit.append({"video": u, "title": i.get("title"), "channel": i.get("channel"),
                          "decision": "keep" if ok else "skip",
                          "reason": "brand in title/channel + joint words" if ok else
                          ("brand not in title/channel" if not any(w in head for w in words) else
                           "title names another product (cream/oil/bone/...)" if other else "no joint words")})
            if ok:
                kept.append(i)
    (ROOT / "data" / "logs").mkdir(parents=True, exist_ok=True)
    (ROOT / "data" / "logs" / f"youtube_candidates_{a.rank}.json").write_text(
        json.dumps(audit, indent=1, ensure_ascii=False), encoding="utf-8")

    videos = []
    for i in kept:
        cap = Cap()
        o = {"quiet": True, "skip_download": True, "getcomments": True, "logger": cap,
             "extractor_args": {"youtube": {"max_comments": ["all", "all", "all", "all"], "comment_sort": ["new"]}}}
        url = f'https://www.youtube.com/watch?v={i["id"]}'
        now = datetime.now(timezone.utc).isoformat()
        try:
            with yt_dlp.YoutubeDL(o) as y:
                full = y.extract_info(url, download=False)
            cm = full.get("comments") or []
            note = " | ".join(cap.msgs)[:300] or None
            status = "comments_off" if note and "turned off" in note.lower() else ("zero_comments" if not cm else "ok")
            err = None
        except Exception as e:
            full, cm, status, note, err = i, [], "error", None, f"{type(e).__name__}: {str(e)[:200]}"
        videos.append({"video_url": url, "title": i.get("title"), "channel": i.get("channel"),
                       "platform_comment_count": i.get("comment_count"), "comments_collected": len(cm),
                       "status": status, "yt_dlp_note": note, "error": err, "scraped_at": now,
                       "comments": [{"author": c.get("author"), "text": c.get("text"), "like_count": c.get("like_count"),
                                     "is_reply": c.get("parent") not in (None, "root"), "date": c.get("timestamp"),
                                     "comment_id": c.get("id"), "source_url": url, "scraped_at": now} for c in cm]})
        print(url, status, len(cm), "of", i.get("comment_count"))
    out = {"rank": b["rank"], "brand": b["name"], "source": "youtube_comments", "candidates_checked": len(cands),
           "videos_kept": len(videos), "scraped_at": datetime.now(timezone.utc).isoformat(), "videos": videos}
    dest = ROOT / "data" / "02_raw" / "reviews" / f"{tag}__youtube_comments.json"
    dest.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(a.rank, "candidates", len(cands), "kept", len(videos), "comments", sum(v["comments_collected"] for v in videos))


if __name__ == "__main__":
    main()


