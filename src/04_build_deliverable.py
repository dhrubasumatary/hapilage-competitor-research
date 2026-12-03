"""Build the client handover in data/03_final/ from the saved raw data. Rerunnable, no browser.

Usage: python src/04_build_deliverable.py
Outputs (UTF-8 with BOM, open in Google Sheets):
  competitor_products.csv, customer_reviews.csv, coverage.csv, findings.md
Also writes (outside 03_final): data/02_raw/excluded_rows.csv, data/02_raw/removed_duplicates.csv, and one backup of the
pre-fix customer_reviews.csv at data/02_raw/backup_customer_reviews_before_fix.csv (only if the backup does not exist yet).
Honesty: nothing is estimated. Missing values stay empty. Review text is copied unchanged.
Sentiment and theme columns are RULE-BASED (rating or keyword rules), not a model and not a human label.
"""
import hashlib
import importlib.util
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "02_raw"
REV = RAW / "reviews"
OUT = ROOT / "data" / "03_final"
SOURCES = ["amazon_in", "flipkart", "tata_1mg", "brand_website", "youtube_comments", "instagram_comments"]

THEMES = {  # rule-based keyword themes (lowercase regex)
    "pain relief": r"pain|relief|ache|stiff|mobility|swelling|climb|stairs|flexib",
    "side effects/digestion": r"side effect|stomach|acidity|gas\b|bloat|nausea|vomit|digest|allerg|rash|loose motion|constipat|burning",
    "price/value": r"price|costly|expensive|cheap|value for|worth|overpriced|discount|mrp",
    "size/taste/smell": r"\bsize\b|big tablet|large|smell|odou?r|taste|swallow|bitter|flavou?r",
    "trust/authenticity": r"fake|original|genuine|authentic|trust|certified|lab|clinical|doctor|fssai|expir|duplicate|scam|fraud",
    "delivery/packaging": r"deliver|packag|packed|seal|damaged|leak|courier|shipping",
}
NEG = r"worthless|waste|useless|no (effect|result|improvement)|not (work|help|effective)|didn.t (work|help)|fake|bad|worst|side effect|disappoint|fraud|scam|pain increased|nahi"
POS = r"good|great|excellent|best|love|effective|helped|works|working|relief|recommend|improve|better|happy|satisf|amazing|thank"


def now():
    return datetime.now(timezone.utc).isoformat()


def platform(url):
    h = urlparse(url or "").netloc.lower()
    for k, v in (("amazon", "amazon_in"), ("flipkart", "flipkart"), ("1mg", "tata_1mg")):
        if k in h:
            return v
    return "brand_website"


def jload(p):
    return json.loads(p.read_text(encoding="utf-8"))


def num(x):
    try:
        return None if x is None or x != x else float(x)
    except (TypeError, ValueError):
        return None


def products(brands):
    rows = []
    for f in sorted((RAW / "products").glob("[0-9][0-9]_*.json")):
        for e in jload(f):
            price, mrp = num(e.get("selling_price_inr")), num(e.get("mrp_inr"))
            rows.append({
                "rank": e.get("rank") or int(f.name[:2]), "brand": e.get("brand") or brands.get(int(f.name[:2]), {}).get("name"),
                "platform": platform(e.get("source_url")), "product_name": e.get("product_name"),
                "price_inr": price, "mrp_inr": mrp, "pack_size": e.get("pack_size"),
                "price_per_unit_inr": num(e.get("price_per_unit_calc")), "price_per_unit_shown": e.get("price_per_unit_shown"),
                "ingredients": e.get("ingredients"), "rating": num(e.get("rating_avg")),
                "ratings_count": num(e.get("ratings_count")), "status": e.get("status", "ok"),
                "block_reason": e.get("block_reason"), "source_url": e.get("source_url"), "scraped_at": e.get("scraped_at")})
    return pd.DataFrame(rows)


JOINT_VIDEO = r"joint|knee|arthrit|cartilage|glucosamine|chondroitin|orthop|bone|ghutn|jodo|\u0918\u0941\u091f\u0928|\u091c\u094b\u0921\u093c|\u0917\u0920\u093f\u092f\u093e"  # Hindi: ghutna, jod, gathiya
KNOWN_BRAND_HANDLES = {"powerofnutrition", "1mgofficial", "kapiva_official"}  # named in the audit's recommended fixes


def _norm(x):
    return re.sub(r"[^0-9a-z]", "", (x or "").lower())


def is_uploader(author, channel, brand):
    """True when the comment author is the video's channel or the brand itself. Name match only, nothing guessed beyond that."""
    a = _norm(author)
    if not a:
        return False
    c, b = _norm(channel), _norm(brand)
    return a == c or a in KNOWN_BRAND_HANDLES or (len(b) >= 4 and b[:8] in a)


def fix_mojibake(t):
    """Undo UTF-8 text that was decoded as cp1252 (the pattern A-circumflex, euro sign). Returns the repaired text, or None if it does not round-trip."""
    if not isinstance(t, str) or not re.search("\u00e2\u20ac|\u00c3|\u00c2", t):
        return None
    try:
        r = t.encode("cp1252").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return None
    return r if r != t else None


def fid(*parts):
    return hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:16]


def reviews():
    rows = []
    for f in sorted(REV.glob("*__amazon_in.jsonl")):
        for l in f.read_text(encoding="utf-8").splitlines():
            r = json.loads(l)
            rows.append({"rank": r["rank"], "brand": r["brand"], "source": "amazon_in", "review_id": r["review_id"],
                         "rating": r.get("rating"), "date": r.get("date_text"), "title": r.get("title"), "text": r.get("text"),
                         "verified_purchase": r.get("verified_purchase"), "author": None, "likes": None,
                         "collector": r.get("collector", "local_chrome"), "asin": r.get("asin"),
                         "listing_role": r.get("listing_role") or "flagship",  # rows saved before the bulk run are all flagship listings
                         "source_url": r.get("source_url"), "scraped_at": r.get("scraped_at")})
    for f in sorted(REV.glob("*__amazon_in_apify.jsonl")) + sorted(REV.glob("*__flipkart.jsonl")):
        for l in f.read_text(encoding="utf-8").splitlines():  # Apify rows come after local rows, so local wins on duplicate ids
            r = json.loads(l)
            rows.append({"rank": r["rank"], "brand": r["brand"], "source": r["source"], "review_id": r["review_id"],
                         "rating": r.get("rating"), "date": r.get("date_text") or r.get("date"), "title": r.get("title"),
                         "text": r.get("text"), "verified_purchase": r.get("verified_purchase"), "author": r.get("author"),
                         "likes": r.get("likes"), "collector": r.get("collector"), "source_url": r.get("source_url"),
                         "scraped_at": r.get("scraped_at")})
    for f in sorted(REV.glob("*__brand_website.json")) + sorted(REV.glob("*__tata_1mg.json")):
        d = jload(f)
        for r in d.get("reviews", []):
            rid = r.get("judgeme_uuid") or r.get("source_review_id") or fid(r.get("author"), r.get("date"), r.get("text"))
            rows.append({"rank": d["rank"], "brand": d["brand"], "source": d["source"], "review_id": str(rid),
                         "rating": r.get("rating"), "date": r.get("date_iso") or r.get("date"), "title": r.get("title"),
                         "text": r.get("text"), "verified_purchase": r.get("verified_purchase"), "author": r.get("author"),
                         "likes": None, "collector": "script", "source_url": r.get("source_url") or d.get("source_url"),
                         "scraped_at": r.get("scraped_at") or d.get("scraped_at")})
    for f in sorted(REV.glob("*__youtube_comments.json")):
        d = jload(f)
        for v in d.get("videos", []):
            joint = "joint_video" if re.search(JOINT_VIDEO, v.get("title") or "", re.I) else "other"
            for c in v.get("comments", []):
                rows.append({"video_relevance": joint, "uploader_comment": is_uploader(c.get("author"), v.get("channel"), d["brand"]),
                             "is_reply": c.get("is_reply"),
                             "rank": d["rank"], "brand": d["brand"], "source": "youtube_comments",
                             "review_id": c.get("comment_id") or fid(c.get("author"), c.get("text")), "rating": None,
                             "date": c.get("date"), "title": v.get("title"), "text": c.get("text"), "verified_purchase": None,
                             "author": c.get("author"), "likes": c.get("like_count"), "collector": v.get("tool", "yt-dlp"),
                             "source_url": c.get("source_url") or v.get("video_url"), "scraped_at": c.get("scraped_at")})
    for f in sorted(REV.glob("*__instagram_comments.json")):
        d = jload(f)
        for pst in d.get("posts", []):
            for c in pst.get("comments", []):
                rows.append({"rank": d["rank"], "brand": d["brand"], "source": "instagram_comments",
                             "review_id": c.get("comment_id") or fid(c.get("author"), c.get("text")), "rating": None,
                             "date": c.get("date"), "title": (pst.get("caption") or "")[:80], "text": c.get("text"),
                             "verified_purchase": None, "author": c.get("author"), "likes": c.get("like_count"),
                             "collector": "apify_instagram", "source_url": c.get("source_url") or pst.get("post_url"),
                             "scraped_at": c.get("scraped_at")})
    df = pd.DataFrame(rows)
    df["text"] = df["text"].fillna("")  # empty texts are kept here and classified later (text_quality), not silently dropped
    df = df.drop_duplicates(subset=["source", "review_id"], keep="first").reset_index(drop=True)
    for col in ("video_relevance", "uploader_comment", "is_reply"):
        if col not in df:
            df[col] = None
    fixed = df["text"].apply(fix_mojibake)  # brand-site pages were saved as cp1252-misread UTF-8; the round trip is exact
    df["text_as_collected"] = df["text"].where(fixed.notna())
    df["text"] = fixed.where(fixed.notna(), df["text"])
    df["title"] = df["title"].apply(lambda t: fix_mojibake(t) or t)
    low = (df["title"].fillna("") + " " + df["text"]).str.lower()
    df["themes_rule_based"] = low.apply(lambda s: "; ".join(t for t, p in THEMES.items() if re.search(p, s)))

    def sent(row, s):
        r = row["rating"]
        if r is not None and r == r:
            return "positive" if r >= 4 else "neutral" if r >= 3 else "negative"
        neg, pos = bool(re.search(NEG, s)), bool(re.search(POS, s))
        return "negative" if neg and not pos else "positive" if pos and not neg else "unclear"
    df["sentiment_rule_based"] = [sent(r, s) for (_, r), s in zip(df.iterrows(), low)]
    df["sentiment_basis"] = df["rating"].apply(lambda r: "star rating" if r is not None and r == r else "keywords (no rating)")
    return df


PLACEHOLDERS = {".", "..", "...", "-", "--", "na", "n/a", "nil", "none", "no review provided.", "no review provided", "no video", "click to play video"}


def text_quality(df):
    """ok / placeholder / empty / too_short per row. The text itself is never changed."""
    t = df["text"].fillna("").str.strip()
    low = t.str.lower()
    names = df["title"].fillna("").str.strip().str.lower()
    # shortcut: product-title-as-text is detected by repetition (>=5 times per brand on a site, short, product words, no sentence
    # punctuation); upgrade to an exact match against site product titles if the scraper ever stores them.
    rep5 = t.groupby([df["brand"], df["source"], low]).transform("size") >= 5
    prodlike = (df["source"] == "brand_website") & rep5 & (t.str.len() <= 80) & low.str.contains(r"tablet|capsule") & ~t.str.contains(r"[.!?,]")
    q = pd.Series("ok", index=df.index)
    q[(t.str.count(r"\w") < 2)] = "too_short"
    q[low.isin(PLACEHOLDERS) | prodlike] = "placeholder"
    q[t == ""] = "empty"
    return q


def dedupe(df):
    """Split off exact repeats. Returns (kept, removed_with_reason).
    Same brand+source+text counts as a repeat when author/date/rating also match, or when the text is long (>=40 chars:
    not a coincidence). Short generic texts ('Good', 'Nice') with different review_id, date or rating are different customers
    and stay (dup_group_size shows them). Site rows whose long text also sits in the same brand's Amazon rows are copies of Amazon.
    The earliest scraped_at is kept."""
    df = df.copy()
    df["_k"] = df["text"].str.strip()
    df["dup_group_size"] = df.groupby(["brand", "source", "_k"])["review_id"].transform("size")
    df = df.assign(_s=df["scraped_at"].fillna("9")).sort_values("_s", kind="stable").drop(columns="_s")
    df["_m"] = df["author"].fillna("").astype(str) + "|" + df["date"].fillna("").astype(str) + "|" + df["rating"].fillna("").astype(str)
    long_ = df["_k"].str.len() >= 40
    drop = df.duplicated(["brand", "source", "_k", "_m"]) | (long_ & df.duplicated(["brand", "source", "_k"]))
    reason = pd.Series(None, index=df.index, dtype=object)
    reason[drop] = "same brand+source+text (earlier scraped_at kept)"
    am = df[df.source == "amazon_in"].groupby("brand")["_k"].agg(set).to_dict()
    cp = (df.source == "brand_website") & long_ & ~drop & df.apply(lambda r: r["_k"] in am.get(r["brand"], ()), axis=1)
    reason[cp] = "brand_website row copied from the same brand's Amazon reviews (Amazon row kept)"
    gone = reason.notna()
    removed = df[gone].assign(dup_reason=reason[gone]).drop(columns=["_k", "_m"])
    kept = df[~gone].drop(columns=["_k", "_m"])
    return kept.sort_index(), removed.sort_index()


def coverage(brands, rev, prod, final=None):
    got = rev.groupby(["rank", "source"]).size().to_dict()
    other = {(e["rank"], e["source"]): e for e in jload(REV / "other_batch1_coverage.json")["entries"]}
    b2 = REV / "other_batch2_coverage.json"
    if b2.exists():
        other.update({(e["rank"], e["source"]): e for e in jload(b2)["entries"]})
    ig = {}
    for f in REV.glob("*__instagram_comments.json"):
        d = jload(f)
        ig[d["rank"]] = f"@{d['handle']}: {d['posts_seen']} recent posts read, {d['joint_posts_kept']} joint posts kept"
    am = {}
    p = REV / "amazon_local_coverage.json"
    if p.exists():
        for e in jload(p).get("ranks", []):
            am[e["rank"]] = e
    for e in jload(REV / "amazon_batch1_coverage.json"):
        am.setdefault(e["rank"], e)
    wc = jload(ROOT / "data" / "01_urls" / "amazon_written_counts.json")
    rcount = {int(r): v for r, v in prod[prod.platform == "amazon_in"].dropna(subset=["ratings_count"]).groupby("rank")["ratings_count"].max().items()}
    for e in am.values():  # ratings count read earlier from the Amazon product page wins when present
        if e.get("amazon_ratings_total"):
            rcount[e["rank"]] = float(e["amazon_ratings_total"])
    fkc = jload(ROOT / "data" / "01_urls" / "flipkart_counts_r4b.json")

    def grade(g, total, what, why):
        if total is None:
            return "unknown", f"{what}: own count not readable"
        if total == 0:
            return "none on site", f"{what}: site shows 0"
        if g >= 0.95 * total:
            return "complete", f"collected {g} of {total} {what} ({g / total:.0%})"
        return "partial", f"collected {g} of {total} {what} ({g / total:.0%}). {why}"
    rows = []
    spec = importlib.util.spec_from_file_location("fk", ROOT / "src" / "03d_flipkart_apify.py")
    fkm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fkm)
    fk = fkm.table()
    fk[23] = ("https://www.flipkart.com/pure-nutrition-glucosamine-tablets-msm-boswellia-joint-support-supplements/p/itm520f6370bce2f", "found by flipkart.com search 2026-12-02")
    digital = {e["rank"] for e in am.values()}
    for rank, b in brands.items():
        for s in SOURCES:
            g, total, status, reason = got.get((rank, s), 0), None, None, None
            ratings = None
            if s == "amazon_in" and str(rank) in wc["counts"]:
                w = wc["counts"][str(rank)].get("written_count")
                total = w
                fa = wc["counts"][str(rank)].get("asin")
                ar = rev[(rev["rank"] == rank) & (rev.source == "amazon_in")]
                extra = int((ar.asin != fa).sum()) if "asin" in ar else 0
                g = int(len(ar) - extra)  # flagship listing only; extra listings are reported next to it, never mixed in
                if w is None:
                    status, reason = "unknown", "Amazon's written-review count could not be read"
                elif w == 0:
                    status, reason = "none on Amazon", "Amazon shows 0 written reviews for this ASIN"
                elif g >= 0.95 * w:
                    status, reason = "complete", f"collected {g} of {w} written reviews ({g / w:.0%})"
                else:
                    status = "partial"
                    reason = (f"collected {g} of {w} written reviews ({g / w:.0%}). Local Chrome ran all 28 filters and Apify ran the full filter set "
                              "twice; the last top-up added 0 new reviews, so the rest is not reachable by those filters")
                ratings = rcount.get(rank)
                if extra:
                    reason += f". Plus {extra} reviews from extra listings of the same brand (listing_role other_*, see customer_reviews.csv)"
            elif s == "amazon_in" and str(rank) in wc["search"]:
                status, reason = "no ASIN", "no matching ASIN for the flagship on amazon.in search (see data/01_urls/amazon_written_counts.json)"
            elif s == "instagram_comments":
                total = None
                status = ("collected" if g else "none found") if rank in ig else "not collected"
                reason = ig.get(rank) or "no official Instagram handle found in saved brand pages, or brand not reached before Apify credit ran out (all 4 keys over limit until 2026-12-31)"
            elif s == "flipkart":
                url, why = fk.get(rank, (None, "no entry"))
                fc = fkc.get(str(rank)) or {}
                if not url:
                    status = "no joint SKU"
                    reason = (why or "") + "; flipkart.com search for the flagship found no joint SKU (data/01_urls/flipkart_search_r4b.json)"
                else:
                    total = fc.get("written")
                    status, reason = grade(g, total, "Flipkart written reviews",
                                           "Flipkart shows anonymous requests 10 pages x 10 per sort order; Apify plus 4 sort orders by plain requests (src/03h_flipkart_free.py) reached the ceiling")
            elif s == "youtube_comments":
                f = next(iter(REV.glob(f"{rank:02d}_*__youtube_comments.json")), None)
                vids = jload(f).get("videos", []) if f else []
                total = sum(v.get("platform_comment_count") or 0 for v in vids) or None
                status = "collected" if g else ("none found" if vids else "no candidate videos")
                reason = f"{len(vids)} videos kept; site_total = comments shown on those videos (not on every brand video); yt-dlp first, 6 extra videos per brand in round 4b"
            elif s == "tata_1mg" and (rank, s) in other:
                e = other[(rank, s)]
                hdr = e.get("platform_total")
                hdr = hdr if isinstance(hdr, str) else json.dumps(hdr)
                m = re.search(r"([\d,]+)\s+reviews?", hdr or "")
                total = int(m.group(1).replace(",", "")) if m else None
                if total is None:
                    status, reason = ("collected" if g else "none found"), e.get("stop_reason")
                else:
                    status, reason = grade(g, total, "1mg written reviews", "1mg API gives its own full list; this is all it shows")
            elif s == "brand_website" and (rank, s) in other and isinstance(other[(rank, s)].get("platform_total"), (int, float)) and other[(rank, s)]["platform_total"] > 0:
                e = other[(rank, s)]
                total = int(e["platform_total"])
                status, reason = grade(g, total, "brand-site widget reviews", e.get("stop_reason") or "")
            if rank == 17 and s == "amazon_in" and rank not in am:
                reason = "queued in the Amazon run after the 11 digital-first brands"
            rows.append({"rank": rank, "brand": b["name"], "source": s, "site_total": total, "ratings_count": ratings, "got": g,
                         "status": status, "reason": reason})
    cov = pd.DataFrame(rows)
    if final is not None:
        cov["collected_before_cleaning"] = [got.get((r, s), 0) for r, s in zip(cov["rank"], cov["source"])]  # all rows captured, before cleaning
        gk = final.groupby(["rank", "source"]).size().to_dict()
        fl = final[final.listing_role.fillna("flagship") == "flagship"].groupby(["rank", "source"]).size().to_dict()
        cov["got"] = [gk.get((r, s), 0) for r, s in zip(cov["rank"], cov["source"])]  # equals the row count in customer_reviews.csv
        cov["got_flagship"] = [fl.get((r, s), 0) if s == "amazon_in" else None for r, s in zip(cov["rank"], cov["source"])]
        cov["got_other_listings"] = [gk.get((r, s), 0) - fl.get((r, s), 0) if s == "amazon_in" else None for r, s in zip(cov["rank"], cov["source"])]
    return cov


def quote(text, n=150):
    t = re.sub(r"\s+", " ", text).strip()
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + "..."


def amazon_line(rev, cov):
    a = rev[rev.source == "amazon_in"]
    fl = int((a.listing_role.fillna("flagship") == "flagship").sum())
    ot = len(a) - fl
    none = sorted(cov[(cov.source == "amazon_in") & (cov.status == "none on Amazon")]["rank"])
    return (f"**Amazon:** {len(a)} reviews in the final file = {fl} from the flagship listings + {ot} from extra listings of the same brands "
            f"(column listing_role), across {a.brand.nunique()} brands. coverage.csv shows both numbers (got_flagship, got_other_listings) next to "
            f"Amazon's own written-review count (site_total, flagship only). Ranks with 0 written reviews on Amazon: {', '.join(map(str, none)) or 'none'}.")


def cleaning_section(rev, ctx):
    y = rev[rev.source == "youtube_comments"]
    ex, rm = ctx["excluded"], ctx["removed"]
    L = ["## Cleaning applied to the raw data", "",
         f"- Collected before cleaning: {ctx['n_collected']} rows. Final file: {len(rev)} rows.",
         f"- Excluded as not usable text: {len(ex)} rows (" + ", ".join(f"{k} {v}" for k, v in ex.text_quality.value_counts().items()) + "). "
         "Original text is unchanged; the rows are in data/02_raw/excluded_rows.csv.",
         f"- Removed as repeats: {len(rm)} rows (" + ", ".join(f"{k} {v}" for k, v in rm.source.value_counts().items()) + "), in data/02_raw/removed_duplicates.csv. "
         "Short generic texts such as 'Good' from different customers (different date or rating) are kept; dup_group_size shows how often a text repeats.",
         f"- Text repaired from cp1252-misread UTF-8: {int(rev.text_as_collected.notna().sum())} rows (the collected text is kept in text_as_collected).",
         f"- YouTube: {len(y)} comments. {int((y.video_relevance == 'joint_video').sum())} are under joint/knee videos, {int((y.video_relevance == 'other').sum())} under other videos "
         f"(kept and marked in video_relevance, matched on the video title). {int((y.uploader_comment == True).sum())} are by the channel owner or the brand (uploader_comment). "
         f"{int((y.is_reply == True).sum())} are replies.", ""]
    return L


def thin_section(prod, rev, cov):
    cells = cov.copy()
    under = cells[cells.got < 20]
    zero = cells[cells.got == 0]
    tot = cells.groupby(["rank", "brand"]).got.sum().reset_index()
    L = ["## What is thin", "",
         f"- {len(under)} of {len(cells)} brand-source cells have fewer than 20 reviews; {len(zero)} have none.",
         f"- Brands with 0 reviews in every source: {', '.join(f'rank {r} {n}' for r, n, t in tot.itertuples(index=False) if t == 0) or 'none'}."]
    for s in SOURCES:
        c = cells[(cells.source == s) & (cells.got == 0) & (cells.status != "not collected")]
        if len(c):
            L.append(f"- {s}: no reviews saved for {', '.join(sorted(c.brand))}.")
    nc = cells[cells.status == "not collected"]
    if len(nc):
        L.append(f"- {nc['rank'].nunique()} brands have at least one source not collected (see coverage.csv status).")
    mp = prod[prod.price_inr.isna()]
    L.append(f"- {len(mp)} of {len(prod)} product rows have no price (blocked or not shown).")
    L.append(f"- {int(rev.text.str.contains('\u00e2\u20ac|\u00c3').sum())} review texts still contain garbled characters that could not be repaired. They are kept unchanged.")
    L.append(f"- YouTube comments have no star rating; their sentiment label uses keywords only ({int((rev.source == 'youtube_comments').sum())} rows).")
    L.append("- Product picks (the flagship per brand) are ours and have not been confirmed by the client. Which brand sits in which effort group is also our assumption.")
    L.append("- The slide 6 Science + Emotion map is the client's hypothesis, not measured brand perception or a validated market gap. This data may support or challenge it; it does not prove it.")
    return L


def findings(prod, rev, cov, brands, ctx):
    L = ["# Hapilage competitor research: findings", "",
         f"Built {now()[:16]} UTC from saved data by `src/04_build_deliverable.py`. Sentiment and theme labels are rule-based "
         "(star rating or keywords), not a model and not a human read.", "",
         "Every number below is computed from the final CSVs by the build script. Nothing is typed by hand.", "",
         amazon_line(rev, cov), "",
         "## Asked / got / failed per source", "",
         "Reviews got = rows in customer_reviews.csv after cleaning. Collected = rows captured before duplicates and empty or placeholder texts were taken out.", "",
         "| Source | Brands asked | Brands with reviews | Reviews collected | Reviews got (final) | Brands not collected |", "|---|---|---|---|---|---|"]
    for s in SOURCES:
        c = cov[cov.source == s]
        L.append(f"| {s} | {len(c)} | {(c.got > 0).sum()} | {int(c.collected_before_cleaning.sum())} | {int(c.got.sum())} | {(c.status == 'not collected').sum()} |")
    L += ["", "Failures and blocks are listed in coverage.csv (column reason) and in data/logs/.", "",
          "## What customers praise and complain about", "",
          "Quotes are copied unchanged from rated reviews (4-5 stars for praise, 1-2 stars for complaints). "
          "They are picked by rule (theme keyword hit, then the longest short text), not hand-picked.", ""]
    rated = rev[rev.rating.notna()]
    used = set()
    for t in THEMES:
        sub = rated[rated.themes_rule_based.str.contains(re.escape(t))]
        L.append(f"**{t}**: {len(sub)} rated reviews mention it ({(sub.rating <= 2).sum()} are 1-2 stars, {(sub.rating >= 4).sum()} are 4-5 stars).")
        for lab, q in (("praise", sub[sub.rating >= 4]), ("complaint", sub[sub.rating <= 2])):
            q = q[q.text.str.len().between(40, 160) & ~q.index.isin(used)]
            if len(q):
                hits = q.text.str.lower().apply(lambda s: len(re.findall(THEMES[t], s)))
                r = q.loc[hits.sort_values(ascending=False, kind="stable").index[0]]
                used.add(r.name)
                L.append(f"- {lab}: \"{quote(r.text)}\" ({r.brand}, {r.source}, {int(r.rating)}-star)")
        L.append("")
    L += ["## Price comparison (as shown on each page, INR)", "",
          "| Brand | Platform | Price | MRP | Pack | Per unit | Rating | Ratings |", "|---|---|---|---|---|---|---|---|"]
    pp = prod[prod.price_inr.notna()].sort_values(["rank", "platform"])
    for _, r in pp.iterrows():
        f = lambda v: "" if v is None or v != v else (f"{v:g}")
        L.append(f"| {r.brand} | {r.platform} | {f(r.price_inr)} | {f(r.mrp_inr)} | {r.pack_size if isinstance(r.pack_size, str) else ''} | {f(r.price_per_unit_inr)} | {f(r.rating)} | {f(r.ratings_count)} |")
    L += ["", "Pack sizes differ, so compare the per-unit column only where it is filled. Empty means the page did not show it.", ""]
    sci = r"doctor|clinical|ingredient|certified|lab|glucosamine|chondroitin|collagen|dosage|ortho"
    emo = r"mother|father|mom|dad|parents|family|walk|happy|love|grateful|thank|confidence|independent|garden|play"
    low = (rev.title.fillna("") + " " + rev.text).str.lower()
    ns, ne = low.str.contains(sci).sum(), low.str.contains(emo).sum()
    L += ["## The Science + Emotion map (hypothesis, not a finding)", "",
          "The client's slide 6 map is a hypothesis, not measured brand perception. Our reviews can only hint at it. "
          f"Of {len(rev)} saved reviews/comments, {ns} use science or ingredient words and {ne} use emotion or family-life words "
          "(simple keyword counts, not a validated measure). This does not place any brand on the map.", ""]
    L += cleaning_section(rev, ctx)
    L += thin_section(prod, rev, cov)
    return "\n".join(L) + "\n"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    brands = {b["rank"]: b for b in jload(ROOT / "config" / "brands.json")["brands"]}
    prod, allrev = products(brands), reviews()
    allrev["text_quality"] = text_quality(allrev)
    bad = allrev.text_quality != "ok"
    excluded = allrev[bad].assign(exclusion_reason=allrev[bad].text_quality.map(
        {"placeholder": "placeholder text (for example '.', 'No video', product title as text)", "empty": "empty text", "too_short": "fewer than 2 letters or digits"}))
    rev, removed = dedupe(allrev[~bad])
    rev = rev.reset_index(drop=True)
    cov = coverage(brands, allrev, prod, final=rev)
    old = OUT / "customer_reviews.csv"
    bak = RAW / "backup_customer_reviews_before_fix.csv"
    if old.exists() and not bak.exists():
        bak.write_bytes(old.read_bytes())
    ex_n = excluded.groupby(["rank", "source"]).size().to_dict()
    rm_n = removed.groupby(["rank", "source"]).size().to_dict()
    cov["excluded_text_quality"] = [ex_n.get((r, s), 0) for r, s in zip(cov["rank"], cov["source"])]
    cov["removed_duplicates"] = [rm_n.get((r, s), 0) for r, s in zip(cov["rank"], cov["source"])]
    ctx = {"excluded": excluded, "removed": removed, "n_collected": len(allrev)}
    prod.to_csv(OUT / "competitor_products.csv", index=False, encoding="utf-8-sig")
    rev.to_csv(OUT / "customer_reviews.csv", index=False, encoding="utf-8-sig")
    cov.to_csv(OUT / "coverage.csv", index=False, encoding="utf-8-sig")
    excluded.to_csv(RAW / "excluded_rows.csv", index=False, encoding="utf-8-sig")
    removed.to_csv(RAW / "removed_duplicates.csv", index=False, encoding="utf-8-sig")
    (OUT / "findings.md").write_text(findings(prod, rev, cov, brands, ctx), encoding="utf-8-sig")
    print("products", len(prod), "collected", len(allrev), "final", len(rev), "excluded", len(excluded), "removed", len(removed), "coverage", len(cov))
    print(rev.groupby("source").size().to_dict())


if __name__ == "__main__":
    main()

