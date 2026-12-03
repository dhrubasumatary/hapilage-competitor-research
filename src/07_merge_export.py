"""Merge the owner's non-Amazon export.xlsx into data/03_final (one rebuild). Offline, no browser, no scraping.

Usage: python src/07_merge_export.py
Reads : non  amazon part donw without kiro/export.xlsx (never edited), data/03_final/*.csv (via the backup, so reruns are safe)
Writes: data/03_final/{customer_reviews,coverage}.csv + findings.md, data/04_handover/*, data/02_raw/export_excluded_rows.csv,
        data/02_raw/export_removed_duplicates.csv, data/02_raw/merge_report.json, archive/backups/before_export_merge_*.
Rules : final_audit_report.md sections 9 and 10. Review text is copied byte for byte; repairs go in text_repaired.
        Nothing is invented: scraped_at stays empty for export rows, snapshot_date = 2026-12-03, origin = export.xlsx.
Location (Flipkart city) is read but never written. Reviewer names are public display names, as in our own files.
"""
import importlib.util
import json
import re
import shutil
import unicodedata
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import warnings

import openpyxl
import pandas as pd

warnings.filterwarnings("ignore", message="This pattern is interpreted")
ROOT = Path(__file__).resolve().parent.parent
RAW, FINAL, HAND = ROOT / "data" / "02_raw", ROOT / "data" / "03_final", ROOT / "data" / "04_handover"
BAK = ROOT / "archive" / "backups"
XLSX = next((ROOT / "non  amazon part donw without kiro").glob("export.xlsx"))
SNAPSHOT = "2026-12-03"
FINALS = ["customer_reviews.csv", "coverage.csv", "competitor_products.csv"]

_spec = importlib.util.spec_from_file_location("bd", ROOT / "src" / "04_build_deliverable.py")
bd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bd)

NEW_SOURCES = ["apollo_247", "healthkart", "nykaa", "pharmeasy", "reddit"]
ALL_SOURCES = bd.SOURCES + NEW_SOURCES
# sheet -> (source, kind). kind selects the column layout.
SHEETS = {"Flipkart": ("flipkart", "store"), "Brand sites": ("brand_website", "store"), "1mg": ("tata_1mg", "store"),
          "Apollo 247": ("apollo_247", "store"), "HealthKart": ("healthkart", "store"), "Nykaa": ("nykaa", "store"),
          "PharmEasy": ("pharmeasy", "store"), "Netmeds": ("netmeds", "store"), "Truemeds": ("truemeds", "store"),
          "Amazon India": ("amazon_in", "store"), "YouTube": ("youtube_comments", "yt"),
          "Instagram": ("instagram_comments", "ig"), "Reddit": ("reddit", "reddit")}
ALIASES = {"zanskar": 1, "cartigen": 9, "cartigenpharmed": 9, "healthyhey": 12, "himalaya": 17, "meyerjointace": 10,
           "abbottdurajoint": 18, "drreddyscartilox": 19, "sundyotaclagen": 20, "zuventusafpincl": 21, "mrlcartioflex": 22}
STORE_SCOPE = {"flipkart", "brand_website", "tata_1mg", "apollo_247", "healthkart", "nykaa", "pharmeasy"}  # D7/D15 apply here only
LEAD_GEN = {"link", "link please", "check dm", "check dm please", "mv", "dm", "dm me", "dm please"}
OFF_SCOPE = re.compile(r"omega|fish\s*oil|krill|flax|hadjod|\boil\b|\bgel\b|cream|ointment|spray|balm|roll[- ]?on|massage|lotion|\bpatch", re.I)
JOINTISH = re.compile(r"joint|knee|cartilage|glucosamine|chondroitin|collagen|flex|ortho|arth|bone", re.I)
DELIVERY = re.compile(r"deliver|shipment|shipped|courier|packag|parcel|dispatch|refund|customer (care|service|support)|seller", re.I)
PRODUCT_WORDS = re.compile(r"product|tablet|capsule|effect|pain|joint|knee|work|relief|quality|taste|result|bone|calcium|medicine|useful|recommend|benefit", re.I)
MOJI = re.compile("\u00e2\u20ac|\u00c3|\u00c2|\ufffd")
PHONE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def norm_name(s):
    return re.sub(r"[^a-z0-9]", "", (s if isinstance(s, str) else "").lower())


def norm_text(s):
    return re.sub(r"\W+", " ", (s if isinstance(s, str) else "").lower()).strip()


def letters(t):
    """Letters, digits and combining marks (so a short Hindi word is not counted as empty)."""
    return sum(unicodedata.category(c)[0] in "LMN" for c in t)


def blank(v):
    return v is None or (isinstance(v, str) and v.strip() == "")


def as_text(v):
    if v is None:
        return ""
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    return v if isinstance(v, str) else str(v)


def to_rating(v):
    try:
        r = float(v)
    except (TypeError, ValueError):
        return None
    return r if 1 <= r <= 5 else None


def parse_date(v):
    """-> (date string as in the file or None, kind, ISO date or None). Relative and month-year dates stay null in parsed."""
    if blank(v):
        return None, "missing", None
    if isinstance(v, datetime):
        return str(v), "iso", v.date().isoformat()
    if isinstance(v, (int, float)):
        if 20000 < v < 80000:
            return str(int(v)) if v == int(v) else str(v), "excel_serial", (date(1899, 12, 30) + timedelta(days=int(v))).isoformat()
        return str(v), "unknown", None
    s, t = str(v), str(v).strip()
    try:
        if re.match(r"\d{4}-\d{2}-\d{2}", t):
            return s, "iso", date.fromisoformat(t[:10]).isoformat()
        if re.fullmatch(r"\d{9,11}", t):
            return s, "epoch_seconds", datetime.fromtimestamp(int(t), timezone.utc).date().isoformat()
        if re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", t):
            return s, "dmy_slash", datetime.strptime(t, "%d/%m/%Y").date().isoformat()
        m = re.fullmatch(r"(?:Reviewed in India on |Updated on )?(\d{1,2} [A-Za-z]{3,9} \d{4}|[A-Za-z]{3,9} \d{1,2}, \d{4})", t)
        if m:
            for f in ("%d %B %Y", "%d %b %Y", "%B %d, %Y", "%b %d, %Y"):
                try:
                    return s, "text_date", datetime.strptime(m.group(1), f).date().isoformat()
                except ValueError:
                    pass
    except ValueError:
        return s, "unknown", None
    if re.search(r"\bago\b", t):
        return s, "relative", None
    if re.fullmatch(r"[A-Za-z]{3,9},? \d{4}", t):
        return s, "month_year", None
    return s, "unknown", None


def verified(v):
    t = (v or "").strip().lower() if isinstance(v, str) else ""
    if not t:
        return None
    if t.startswith(("yes", "certified", "verified")):
        return True
    return False if t.startswith("no") else None


# ---------------------------------------------------------------- read the export
def read_export(rank_of, brands):
    rows, blank_skipped, per_sheet = [], Counter(), {}
    wb = openpyxl.load_workbook(XLSX, read_only=True, data_only=True)
    for sheet, (source, kind) in SHEETS.items():
        n_rows = 0
        for i, r in enumerate(wb[sheet].iter_rows(min_row=1, values_only=True), 1):
            if i == 1:
                continue
            r = tuple(r) + (None,) * 14
            if all(blank(x) for x in r):
                blank_skipped[sheet] += 1
                continue
            n_rows += 1
            label = r[0].strip() if isinstance(r[0], str) else None
            d = {"export_sheet": sheet, "export_row": i, "source": source, "brand_label_in_export": label, "location_dropped": r[8] if kind == "store" else None}
            if kind == "store":
                note = as_text(r[11])
                m = re.search(r"review id (\d+)", note) if source in ("tata_1mg", "healthkart", "nykaa") else None  # ids exist only in these tabs' Note
                d.update(product=as_text(r[1]) or None, product_link=as_text(r[2]) or None, rating=to_rating(r[4]), title=as_text(r[5]) or None,
                         text=as_text(r[6]), author=as_text(r[7]) or None, date_raw=r[9], verified_purchase=verified(r[10]),
                         export_note=note or None, repeat_flag=as_text(r[12]) or None, review_id=m.group(1) if m else None,
                         source_url=as_text(r[3]).strip() or as_text(r[2]).strip() or None)
            elif kind == "yt":
                m = re.search(r"[?&]lc=([^&]+)", as_text(r[9]))
                ctype = (as_text(r[5]) or "comment").strip().lower()
                d.update(product=as_text(r[1]) or None, title=as_text(r[2]) or None, channel=as_text(r[3]), post_link=as_text(r[4]), comment_type=ctype,
                         author=as_text(r[6]) or None, text=as_text(r[7]), rating=to_rating(r[8]), date_raw=r[10], review_id=m.group(1) if m else None,
                         source_url=as_text(r[9]).strip() or as_text(r[4]).strip() or None, export_note=as_text(r[11]) or None)
            elif kind == "ig":
                link = as_text(r[6])
                m = re.search(r"/c/(\d+)(?:/r/(\d+))?", link)
                note = as_text(r[8])
                d.update(product=as_text(r[1]) or None, post_link=as_text(r[2]), post_by=as_text(r[3]) or None, author=as_text(r[4]) or None,
                         text=as_text(r[5]), review_id=(m.group(2) or m.group(1)) if m else None, source_url=link.strip() or as_text(r[2]).strip() or None,
                         truncated=as_text(r[7]).strip().lower(), export_note=note or None, date_raw=None, rating=None,
                         comment_type="reply" if note.lower().startswith("reply") else "comment")
            else:  # reddit
                link = as_text(r[8])
                m = re.search(r"/comments/\w+/[^/]*/(\w+)/?", link)
                d.update(product=as_text(r[1]) or None, title=as_text(r[3]) or None, post_link=as_text(r[4]), comment_type=(as_text(r[5]) or "comment").lower(),
                         author=as_text(r[6]) or None, text=as_text(r[7]), review_id=m.group(1) if m else None,
                         source_url=link.strip() or as_text(r[4]).strip() or None, date_raw=r[9], likes=r[10], export_note=as_text(r[11]) or None, rating=None)
            rows.append(d)
        per_sheet[sheet] = n_rows
    return pd.DataFrame(rows), dict(blank_skipped), per_sheet


def brand_rank(label, rank_of):
    if not label or re.search(r"multi|several| / ", label, re.I):
        return None
    return rank_of.get(norm_name(label))


def repeat_key(ex):
    """D3 key. Store tabs: brand, source, product, rating, title, text, reviewer, date, site review id. Social: same author, same post, same text
    (the comment id is ignored, so spam repeated by one account on one post counts as a repeat)."""
    st = ex.source.isin(STORE_SCOPE)
    return pd.Series([("S", b, s, p, str(r), ti, x, a, str(d), str(i)) if k else ("C", b, s, pl, a, x, ct)
                      for k, b, s, p, r, ti, x, a, d, i, pl, ct in zip(st, ex.brand_label_in_export, ex.source, ex["product"], ex.rating, ex.title, ex.text, ex.author,
                                                                       ex.date, ex.review_id, ex.post_link.fillna(""), ex.comment_type)], index=ex.index)


def self_check(ex, keep, merged, ours_before, rep):
    """Step 8. Returns a dict of check -> result. Re-reads the written CSV and the Excel file."""
    chk = {}
    back = pd.read_csv(FINAL / "customer_reviews.csv", encoding="utf-8-sig", dtype=str, keep_default_na=False, na_values=[""])
    chk["csv_rows_reread"] = len(back)
    chk["csv_has_bom"] = (FINAL / "customer_reviews.csv").read_bytes()[:3] == b"\xef\xbb\xbf"
    chk["rows_per_source_before"] = rep["final"]["per_source_before"]
    chk["rows_per_source_after"] = back.groupby("source").size().to_dict()
    t = back.text.fillna("").str.strip()
    chk["placeholder_rows_left_total"] = int((t.str.lower().isin(bd.PLACEHOLDERS) | t.str.fullmatch(r"[\s.?!,_*\-]+") | (t == "")).sum())
    chk["placeholder_rows_left_export"] = int(((t.str.lower().isin(bd.PLACEHOLDERS) | t.str.fullmatch(r"[\s.?!,_*\-]+") | (t == "")) & (back.origin == "export.xlsx")).sum())
    ek = keep[keep.source.isin(STORE_SCOPE | {"youtube_comments", "instagram_comments", "reddit"})]
    chk["exact_repeats_left_in_export_rows"] = int(repeat_key(ek).duplicated().sum())
    chk["duplicate_source_review_id_total"] = int(back.dropna(subset=["review_id"]).duplicated(["source", "review_id"]).sum())
    chk["rows_without_rank_and_without_brand_unassigned_tag"] = int((back["rank"].isna() & ~back.row_tags.fillna("").str.contains("brand_unassigned")).sum())
    chk["rows_without_source_url"] = int(back.source_url.isna().sum())
    chk["export_rows_with_scraped_at"] = int(back[back.origin == "export.xlsx"].scraped_at.notna().sum())
    chk["location_column_in_final"] = "location" in [c.lower() for c in back.columns]
    cols0 = [c for c in ours_before.columns if c in back.columns and c not in ("dup_group_size", "rank")]
    o = back[back.origin == "our_collection"]
    same = all((o[c].fillna("").values == ours_before[c].astype(str).replace("nan", "").fillna("").values[:len(o)]).all() for c in ("text", "review_id", "source", "author"))
    chk["our_rows_text_id_source_author_unchanged"] = bool(same) and len(o) == len(ours_before)
    # 10 random merged export rows traced to their Excel row
    sample = back[back.origin == "export.xlsx"].sample(10, random_state=7)
    wb = openpyxl.load_workbook(XLSX, read_only=True, data_only=True)
    tr = []
    for r in sample.itertuples():
        row = tuple(next(wb[r.export_sheet].iter_rows(min_row=int(r.export_row), max_row=int(r.export_row), values_only=True)))
        row = row + (None,) * 14
        cell_text = as_text(row[5] if r.source == "instagram_comments" else row[7] if r.source in ("youtube_comments", "reddit") else row[6])
        tr.append({"sheet": r.export_sheet, "excel_row": int(r.export_row), "source": r.source, "brand_label": row[0], "brand_in_csv": r.brand,
                   "text_matches_excel_byte_for_byte": cell_text == r.text, "brand_label_matches": row[0] == r.brand_label_in_export})
    chk["trace_10_random_export_rows"] = tr
    chk["trace_all_ok"] = all(x["text_matches_excel_byte_for_byte"] and x["brand_label_matches"] for x in tr)
    return chk


# ---------------------------------------------------------------- classify
def classify(ex, brands):
    """Adds columns: rank, brand, tags, text_repaired etc. Returns the frame; exclusion_code is set for removed rows."""
    rank_of = {norm_name(b["name"]): r for r, b in brands.items()}
    rank_of.update({norm_name(b["slug"]): r for r, b in brands.items()})
    rank_of.update(ALIASES)
    ex["rank"] = [brand_rank(l, rank_of) for l in ex.brand_label_in_export]
    ex["brand"] = [brands[r]["name"] if pd.notna(r) else None for r in ex["rank"]]
    ex["rank"] = ex["rank"].astype("Int64")
    for c in ("rating", "likes", "verified_purchase", "channel", "post_link", "post_by", "truncated", "comment_type", "repeat_flag", "export_note", "product", "title", "author", "product_link"):
        if c not in ex:
            ex[c] = None
    dd = [parse_date(v) for v in ex.date_raw]
    ex["date"], ex["date_kind"], ex["date_parsed"] = [x[0] for x in dd], [x[1] for x in dd], [x[2] for x in dd]
    ex["text_rep"] = ex.text.apply(bd.fix_mojibake)
    ex["text_repaired"] = ex["text_rep"]
    ex["text_flag"] = [("mojibake_repaired" if isinstance(rep, str) else "mojibake_unrepairable" if MOJI.search(t) else None) for t, rep in zip(ex.text, ex.text_rep)]
    t = ex.text.str.strip()
    low = t.str.lower()

    code = pd.Series(None, index=ex.index, dtype=object)

    def mark(mask, c):
        code[mask & code.isna()] = c
    mark(t == "", "D1_empty")
    mark(low.isin(bd.PLACEHOLDERS) | t.str.fullmatch(r"[\s.?!,_*\-]+"), "D1_placeholder")
    mark(t.map(letters) < 2, "D1_too_short")
    # D2 product name as text: equals a product name of that tab+brand, or a short repeated tablet/capsule title (same rule as 04_build_deliverable)
    pn = ex["product"].fillna("").map(norm_text)
    names = set(zip(ex.export_sheet, ex.brand_label_in_export.fillna(""), pn)) - {(s, b, "") for s, b in zip(ex.export_sheet, ex.brand_label_in_export.fillna(""))}
    eq = pd.Series([(s, b, norm_text(x)) in names for s, b, x in zip(ex.export_sheet, ex.brand_label_in_export.fillna(""), ex.text)], index=ex.index)
    rep5 = t.groupby([ex.brand_label_in_export.fillna(""), ex.source, low]).transform("size") >= 5
    prodlike = (ex.source == "brand_website") & rep5 & (t.str.len() <= 120) & low.str.contains(r"tablet|capsule|pack of|combo") & ~t.str.contains(r"[.!?]")
    mark(eq & (t.str.len() >= 15) | prodlike, "D2_product_name_as_text")
    # D7 off-scope products (store tabs only: the owner already moved off-topic social rows to their own tabs)
    prod = ex["product"].fillna("")
    off = ex.source.isin(STORE_SCOPE) & (prod.str.contains(OFF_SCOPE) | (prod.str.contains("combo", case=False) & ~prod.str.contains(JOINTISH)))
    mark(off, "D7_off_scope_product")
    # D15 delivery/service comment, only when short, no product words, store tabs
    mark(ex.source.isin(STORE_SCOPE) & (t.str.len() <= 120) & low.str.contains(DELIVERY) & ~low.str.contains(PRODUCT_WORDS), "D15_delivery_service_not_product")
    # D3 exact repeats (first row kept). Social repeats ignore the comment id (same author, same post, same text).
    key = repeat_key(ex)
    live = code.isna()
    first = ex[live].assign(_k=key[live]).drop_duplicates("_k", keep="first")
    dup = live & ~ex.index.isin(first.index)
    ex["dup_of_export_row"] = None
    kr = dict(zip(first["_k"], first.export_row))
    ex.loc[dup, "dup_of_export_row"] = [kr[k] for k in key[dup]]
    mark(dup, "D3_exact_repeat")
    mark(ex.source_url.isna(), "X_no_source_url")  # honesty rule 2: every row needs a source_url
    ex["exclusion_code"] = code
    # tags (kept, not deleted)
    tags = [[] for _ in range(len(ex))]
    pos = {ix: n for n, ix in enumerate(ex.index)}

    def tag(mask, name):
        for ix in ex.index[mask.fillna(False).astype(bool)]:
            tags[pos[ix]].append(name)
    ig = ex.source == "instagram_comments"
    na, npb = ex.author.fillna("").map(norm_name), ex.post_by.fillna("").map(norm_name)
    tag(ig & (((na == npb) & (na != "")) | ex.export_note.fillna("").str.contains("author's own", case=False)), "self_comment")
    tag(ig & low.map(lambda s: norm_text(s) in LEAD_GEN), "lead_gen")
    tag(ex.comment_type.isin(["reply"]), "reply")
    yt = ex.source == "youtube_comments"
    bn = ex.brand.fillna(ex.brand_label_in_export.fillna(""))
    ex["uploader_comment"] = [True if (y and bd.is_uploader(a if isinstance(a, str) else "", ch if isinstance(ch, str) else "", b if isinstance(b, str) else "")) else None for y, a, ch, b in zip(yt, ex.author, ex.channel, bn)]
    tag(yt & ex.uploader_comment.eq(True), "brand_channel")
    cut = (ex.truncated == "yes") | t.str.contains(r"(?:\.\.\.|\u2026)$") & (t.str.len() > 3) | ex.export_note.fillna("").str.contains(r"(?<!not )(?<!not\s)truncat|cut off", case=False)
    tag(cut, "cut_off")
    tag(ex["rank"].isna(), "brand_unassigned")
    tag(ex.text_flag.notna(), "mojibake")
    ex["row_tags"] = ["; ".join(x) or None for x in tags]
    ex["is_reply"] = [True if c == "reply" else None for c in ex.comment_type]
    ex.loc[ex.uploader_comment.isna() & ex.row_tags.fillna("").str.contains("self_comment"), "uploader_comment"] = True
    ex["video_relevance"] = [None if not y else ("joint_video" if re.search(bd.JOINT_VIDEO, ti if isinstance(ti, str) else "", re.I) else "other") for y, ti in zip(yt, ex.title)]
    return ex


# ---------------------------------------------------------------- dedupe vs ours
def ours_keys(ours):
    long_, short_, ids = set(), set(), set()
    for r in ours.itertuples():
        n = norm_text(r.text)
        rk = None if pd.isna(r.rank) else int(r.rank)
        if len(n) >= 20:
            long_.add((rk, r.source, n))
        else:
            _, _, dp = parse_date(r.date if pd.notna(r.date) else None)
            short_.add((rk, r.source, n, norm_name(r.author), dp or str(r.date)))
        if pd.notna(r.review_id):
            ids.add((r.source, str(r.review_id)))
    return long_, short_, ids


def dedupe_vs_ours(ex, ours):
    long_, short_, ids = ours_keys(ours)
    why = pd.Series(None, index=ex.index, dtype=object)
    for r in ex.itertuples():
        rk = None if pd.isna(r.rank) else int(r.rank)
        n = norm_text(r.text_repaired if isinstance(r.text_repaired, str) else r.text)
        if r.review_id and (r.source, str(r.review_id)) in ids:
            why[r.Index] = "key1: same source + review_id as our row"
        elif len(n) >= 20 and (rk, r.source, n) in long_:
            why[r.Index] = "key3: same rank + source + normalised text (20+ chars) as our row"
        elif len(n) < 20 and (rk, r.source, n, norm_name(r.author), r.date_parsed or str(r.date)) in short_:
            why[r.Index] = "key3: short text with same author and date as our row"
    # key 1 inside the export: the same comment id under two posts or brands (Instagram replies); the first row is kept
    rest = ex[why.isna() & ex.review_id.notna()]
    sd = rest.duplicated(["source", "review_id"], keep="first")
    why[sd[sd].index] = "key1: same source + review_id as an earlier export row (same comment listed under two posts or brands; first kept)"
    # key 4: brand-site text copied from the same brand's Amazon / 1mg / HealthKart rows (lower-trust copy dropped)
    trusted = {(None if pd.isna(r.rank) else int(r.rank), norm_text(r.text)) for r in ours[ours.source.isin(["amazon_in", "tata_1mg"])].itertuples() if len(norm_text(r.text)) >= 40}
    kept = ex[why.isna() & ex.source.isin(["healthkart", "tata_1mg"])]
    trusted |= {(None if pd.isna(r.rank) else int(r.rank), norm_text(r.text_repaired if isinstance(r.text_repaired, str) else r.text)) for r in kept.itertuples() if len(norm_text(r.text)) >= 40}
    for r in ex[why.isna() & (ex.source == "brand_website")].itertuples():
        n = norm_text(r.text_repaired if isinstance(r.text_repaired, str) else r.text)
        if len(n) >= 40 and (None if pd.isna(r.rank) else int(r.rank), n) in trusted:
            why[r.Index] = "key4: brand-site copy of the same brand's Amazon/1mg/HealthKart text (lower-trust copy dropped)"
    return why


# ---------------------------------------------------------------- merged frame, coverage, docs
def label_cols(df):
    low = (df.title.fillna("") + " " + df.text.fillna("")).str.lower()
    df["themes_rule_based"] = low.apply(lambda s: "; ".join(t for t, p in bd.THEMES.items() if re.search(p, s)))

    def sent(r, s):
        if pd.notna(r):
            return "positive" if r >= 4 else "neutral" if r >= 3 else "negative"
        neg, pos = bool(re.search(bd.NEG, s)), bool(re.search(bd.POS, s))
        return "negative" if neg and not pos else "positive" if pos and not neg else "unclear"
    df["sentiment_rule_based"] = [sent(r, s) for r, s in zip(df.rating, low)]
    df["sentiment_basis"] = ["star rating" if pd.notna(r) else "keywords (no rating)" for r in df.rating]
    return df


def build_coverage(cov0, merged, stats, brands):
    """Existing cells keep their site totals; got = merged rows. New sources get one row per brand."""
    cov0 = cov0.copy()
    names = {r: b["name"] for r, b in brands.items()}
    extra = [{"rank": r, "brand": names[r], "source": s, "site_total": None, "ratings_count": None, "got": 0, "status": None,
              "reason": "collected by the owner into export.xlsx (3 Dec 2026 snapshot); the site's own total was not recorded in the export"}
             for s in NEW_SOURCES for r in brands]
    cov = pd.concat([cov0, pd.DataFrame(extra)], ignore_index=True)
    gk = merged.dropna(subset=["rank"]).groupby([merged["rank"].astype("Int64"), "source"]).size().to_dict()
    cov["got"] = [gk.get((r, s), 0) for r, s in zip(cov["rank"], cov["source"])]
    for col, key in (("export_rows_read", "read"), ("export_excluded", "excluded"), ("export_removed_duplicates", "deduped"), ("export_added", "added")):
        cov[col] = [stats.get((r, s), {}).get(key, 0) for r, s in zip(cov["rank"], cov["source"])]
    cov["collected_before_cleaning"] = cov["collected_before_cleaning"].fillna(0).astype(int) + cov["export_rows_read"]
    for i, r in cov.iterrows():
        if r.source in NEW_SOURCES:
            cov.at[i, "status"] = "collected" if r.got else "none in export"
        elif r.source in ("flipkart", "tata_1mg", "brand_website") and pd.notna(r.site_total) and r.site_total > 0 and r.status in ("complete", "partial"):
            cov.at[i, "status"] = "complete" if r.got >= 0.95 * r.site_total else "partial"
            if r.export_added:
                cov.at[i, "reason"] = f"{r.reason} | after export merge: got {int(r.got)} of {int(r.site_total)} ({r.got / r.site_total:.0%}), {int(r.export_added)} rows added from export.xlsx"
        elif r.export_added and isinstance(r.reason, str):
            cov.at[i, "reason"] = f"{r.reason} | plus {int(r.export_added)} rows added from export.xlsx"
    for c in ("rank",):
        cov[c] = cov[c].astype(int)
    return cov.sort_values(["rank", "source"], key=lambda s: s if s.name == "rank" else s.map({k: i for i, k in enumerate(ALL_SOURCES)}), kind="stable").reset_index(drop=True)


def export_findings_section(rep):
    e = rep["export"]
    L = ["", "## Export merge (owner's non-Amazon workbook, snapshot 2026-12-03)", "",
         "Source: `export.xlsx` (not edited). Rules: `data/02_raw/final_audit_report.md` sections 9 and 10. Script: `src/07_merge_export.py`. "
         "Export rows have no scraped_at: `scraped_at` is empty, `snapshot_date` is 2026-12-03 and `origin` is export.xlsx. Review text is unchanged; "
         "repaired text is in `text_repaired`. Dates stay as written; `date_kind` and `date_parsed` hold the ISO date (relative and month-year dates stay empty).", "",
         f"- Export rows read: {e['rows_read']}. Kept: {e['kept']}. Excluded: {e['excluded_total']} (`data/02_raw/export_excluded_rows.csv`). "
         f"Dropped as repeats of our own rows or copies: {e['deduped_total']} (`data/02_raw/export_removed_duplicates.csv`).", "",
         "| Reason | Rows |", "|---|---|"]
    L += [f"| {k} | {v} |" for k, v in sorted(e["excluded_by_reason"].items())]
    L += ["", "| Source | Read | Excluded | Dropped as repeats | Added to final |", "|---|---|---|---|---|"]
    for s, v in rep["per_source"].items():
        L.append(f"| {s} | {v['read']} | {v['excluded']} | {v['deduped']} | {v['added']} |")
    L += ["", f"- Tagged, not deleted (column `row_tags`): {', '.join(f'{k} {v}' for k, v in e['tag_counts'].items())}. "
          "Instagram self-comments, lead-gen texts ('Link', 'Check DM', 'Mv') and replies, YouTube replies and brand-channel authors, cut-off texts and unassigned brands are marked so analysis can skip them.",
          f"- `brand_unassigned`: {e['brand_unassigned_rows']} rows whose export label names several brands (MULTI / Several). They keep rank empty and are not in coverage.csv.",
          f"- Mojibake: {e['mojibake_repaired']} rows repaired into `text_repaired`; {e['mojibake_unrepairable']} rows hold the Unicode replacement character and cannot be repaired without guessing, so they are only flagged (`text_flag`).",
          f"- Personal data: reviewer names and handles are public display names, kept as in our other files. The export's Location column (Flipkart city or district) is not included. "
          f"{e['pii_rows']} merged rows contain a phone number or email inside the review text and are flagged in `pii_in_text` (phone {e['pii_phone']}, email {e['pii_email']}). "
          "Most look like brand or distributor contacts in replies; they were not checked one by one and are not removed. Decide before sending to the client whether to drop those rows.",
          "- Off-scope rule (D7) was applied to store tabs only (Flipkart, brand sites, 1mg, Apollo 24|7, HealthKart, Nykaa, PharmEasy), by product name: omega-3, fish oil, flaxseed, Hadjod, oils and other topicals, and combos without a joint word. "
          "The owner had already moved off-topic YouTube and Instagram rows to their own tabs, so those tabs were not re-filtered.",
          "- Plain calcium, vitamin D3 and similar bone products are NOT removed, because the audit's D7 list does not name them. The `product` column lets the owner filter them out if wanted.",
          "- The same Instagram comment id appeared under two posts or brands in the export; the first row was kept and the rest are in export_removed_duplicates.csv (rule key1).",
          "- HealthKart, Nykaa, PharmEasy, Apollo 24|7 and Reddit are new sources. Their site totals were not recorded in the export, so coverage.csv shows no site_total for them.",
          "- Amazon is unchanged: the export's Amazon tab is empty. 'Amazon says N, we got M' stays as in coverage.csv.", ""]
    return "\n".join(L)


def handover_md(rev, cov, rep, brands):
    L = ["# Handover", "", "Files in this folder (CSV = UTF-8 with BOM, opens in Google Sheets). Rebuilt after merging the owner's export.xlsx (`src/07_merge_export.py`).", "",
         f"- competitor_products.csv: {rep['final']['products_rows']} rows (brand x platform product facts)",
         f"- customer_reviews.csv: {len(rev)} review rows, original text kept, rule-based tags in separate columns. Export rows have `origin` = export.xlsx, no scraped_at, `snapshot_date` 2026-12-03",
         "- coverage.csv: per brand x source, platform total vs collected, status and reason (export columns: export_rows_read, export_excluded, export_removed_duplicates, export_added)",
         "- findings.md: one-page summary (slide 6 map is a hypothesis)",
         "- excluded_rows.csv, removed_duplicates.csv: our earlier cleaning (placeholders, repeats)",
         "- export_excluded_rows.csv: export rows left out, with reason (D1 placeholder/empty/too short, D2 product name as text, D3 exact repeat, D7 off-scope product, D15 delivery/service)",
         "- export_removed_duplicates.csv: export rows dropped because we already hold them (or a trusted copy)", "",
         "## Reviews per source", "", "| source | rows |", "|---|---|"]
    L += [f"| {s} | {n} |" for s, n in rev.groupby("source").size().reindex([s for s in ALL_SOURCES if s in set(rev.source)]).items()]
    L += ["", "## Reviews per brand", "", "| rank | brand | rows |", "|---|---|---|"]
    bc = rev.dropna(subset=["rank"]).groupby("rank").size()
    for r, b in brands.items():
        L.append(f"| {r} | {b['name']} | {int(bc.get(r, 0))} |")
    L.append(f"| - | brand_unassigned (several brands named) | {int(rev['rank'].isna().sum())} |")
    zero = [f"{r} ({brands[r]['name']})" for r in brands if int(bc.get(r, 0)) == 0]
    L += ["", ("Ranks with 0 rows: " + ", ".join(zero) + ".") if zero else "Every brand has at least one row.", "",
          "## Amazon says N, we got M (per brand)", "",
          "amazon_says = written reviews Amazon lists for the flagship. we_got = rows we hold, including other listings of the same brand. Blank = no ASIN found. The export has no Amazon rows.", "",
          "| rank | brand | amazon_says | we_got | status |", "|---|---|---|---|---|"]
    for r in cov[cov.source == "amazon_in"].itertuples():
        st = "" if pd.isna(r.site_total) else int(r.site_total)
        L.append(f"| {r.rank} | {r.brand} | {st} | {int(r.got)} | {r.status} |")
    L += ["", "## Platform total vs got, all brands", "", "| source | site_total | got |", "|---|---|---|"]
    for s in ALL_SOURCES:
        c = cov[cov.source == s]
        L.append(f"| {s} | {'' if c.site_total.isna().all() else int(c.site_total.sum())} | {int(c.got.sum())} |")
    L += ["", "Instagram, HealthKart, Nykaa, PharmEasy, Apollo 24|7 and Reddit have no platform total.", "", "## Skipped or not done", "",
          "- Ranks 15, 18, 22 have no Amazon ASIN found; ranks 9, 10, 19, 20, 21 list nothing on Amazon (see coverage.csv).",
          "- Export rows were not re-checked live (no scraping this run). Row-by-row tracing to the Excel row is in merge_report.json (10 random rows).",
          "- Personal data: names are public display names; Location is not included; rows with a phone number or email in the text are flagged in `pii_in_text`, not removed.",
          f"- {rep['export']['mojibake_unrepairable']} export rows with the replacement character are flagged, not repaired.",
          "- Near duplicates (same text with small changes) in the export brand-site tabs were kept; only exact repeats and copies of our rows were removed.",
          "- Flagship product picks not confirmed by the client. Flipkart review links in the export are per listing, not per review.", ""]
    return "\n".join(L)


def main():
    BAK.mkdir(parents=True, exist_ok=True)
    for f in FINALS:  # step 1: backup once; reruns read the backup so the merge never stacks on itself
        b = BAK / f"before_export_merge_{f}"
        if not b.exists():
            shutil.copy2(FINAL / f, b)
    brands = {b["rank"]: b for b in json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))["brands"]}
    rd = lambda n: pd.read_csv(BAK / f"before_export_merge_{n}", encoding="utf-8-sig", dtype={"review_id": str, "asin": str}, keep_default_na=False, na_values=[""])
    ours, cov0, prod = rd("customer_reviews.csv"), rd("coverage.csv"), rd("competitor_products.csv")
    n_ours = len(ours)

    ex, blank_skipped, per_sheet = read_export({}, brands)
    loc_rows = int(ex.location_dropped.notna().sum())
    ex = ex.drop(columns=["location_dropped"])
    ex = classify(ex, brands)
    ex["snapshot_date"], ex["origin"], ex["collector"], ex["scraped_at"] = SNAPSHOT, "export.xlsx", "non_amazon_export", None
    ex["text_quality"] = "ok"
    ex["pii_in_text"] = [("; ".join(n for n, p in (("phone", PHONE), ("email", EMAIL)) if p.search(t)) or None) for t in ex.text]

    # ---- split: excluded / kept
    bad = ex.exclusion_code.notna()
    reasons = {"D1_empty": "empty text (listing-status or no-comment row)", "D1_placeholder": "placeholder text", "D1_too_short": "fewer than 2 letters or digits (for example emoji only)",
               "D2_product_name_as_text": "product name used as review text", "D3_exact_repeat": "exact repeat of an earlier export row (first row kept; see dup_of_export_row)",
               "D7_off_scope_product": "off-scope product (fish oil, omega-3, flaxseed, Hadjod, oil/topical, or combo without a joint word)",
               "X_no_source_url": "no comment, review, post or product link in the export row (every row must carry a source_url)",
               "D15_delivery_service_not_product": "short delivery or service comment with no product words"}
    excluded = ex[bad].assign(exclusion_reason=ex[bad].exclusion_code.map(reasons))
    keep = ex[~bad].copy()
    why = dedupe_vs_ours(keep, ours)
    removed = keep[why.notna()].assign(dup_reason=why[why.notna()])
    keep = keep[why.isna()].copy()
    keep["text_quality"] = "ok"

    # ---- assemble final reviews
    new_cols = ["product", "product_link", "export_note", "repeat_flag", "post_by", "comment_type", "brand_label_in_export", "text_repaired", "text_flag",
                "date_kind", "date_parsed", "snapshot_date", "origin", "export_sheet", "export_row", "row_tags", "pii_in_text"]
    for c in new_cols:
        if c not in ours:
            ours[c] = None
    pd_ = [parse_date(v if pd.notna(v) else None) for v in ours.date]
    ours["date_kind"], ours["date_parsed"], ours["origin"] = [x[1] for x in pd_], [x[2] for x in pd_], "our_collection"
    ours["pii_in_text"] = [("; ".join(n for n, p in (("phone", PHONE), ("email", EMAIL)) if p.search(t)) or None) for t in ours.text.fillna("")]
    keep = label_cols(keep)
    cols = list(ours.columns)
    merged = pd.concat([ours, keep.reindex(columns=cols)], ignore_index=True)
    merged["rank"] = merged["rank"].astype("Int64")
    merged["text"] = merged["text"].fillna("")
    merged["dup_group_size"] = merged.groupby([merged["brand"].fillna("?"), "source", merged.text.str.strip()])["text"].transform("size")
    merged["export_row"] = merged["export_row"].astype("Int64")

    # ---- per brand x source stats for coverage
    stats = {}
    def bump(df, key):
        for (r, s), n in df.dropna(subset=["rank"]).groupby([df["rank"].astype("Int64"), "source"]).size().items():
            stats.setdefault((r, s), {})[key] = int(n)
    bump(ex, "read"); bump(excluded, "excluded"); bump(removed, "deduped"); bump(keep, "added")
    cov = build_coverage(cov0, merged, stats, brands)

    # ---- write the finals (one rebuild)
    cat = lambda d: d.reindex(columns=cols)
    merged_out = cat(merged)
    merged_out.to_csv(FINAL / "customer_reviews.csv", index=False, encoding="utf-8-sig")
    cov.to_csv(FINAL / "coverage.csv", index=False, encoding="utf-8-sig")
    ex_cols = [c for c in cols if c in excluded.columns] + ["export_sheet", "export_row", "exclusion_code", "exclusion_reason", "dup_of_export_row"]
    excluded[list(dict.fromkeys(ex_cols))].to_csv(RAW / "export_excluded_rows.csv", index=False, encoding="utf-8-sig")
    rm_cols = [c for c in cols if c in removed.columns] + ["dup_reason"]
    removed[list(dict.fromkeys(rm_cols))].to_csv(RAW / "export_removed_duplicates.csv", index=False, encoding="utf-8-sig")

    # ---- report numbers
    src_read, src_ex, src_rm, src_add = (d.groupby("source").size().to_dict() for d in (ex, excluded, removed, keep))
    per_source = {s: {"read": int(src_read.get(s, 0)), "excluded": int(src_ex.get(s, 0)), "deduped": int(src_rm.get(s, 0)), "added": int(src_add.get(s, 0))} for s in src_read}
    tag_counts = Counter(t for x in keep.row_tags.dropna() for t in x.split("; "))
    rep = {"generated_at": datetime.now(timezone.utc).isoformat(), "script": "src/07_merge_export.py", "input": str(XLSX.relative_to(ROOT)), "snapshot_date": SNAPSHOT,
           "per_sheet_rows_read_nonblank": per_sheet, "blank_rows_skipped": blank_skipped, "per_source": per_source,
           "export": {"rows_read": len(ex), "kept": len(keep), "excluded_total": len(excluded), "deduped_total": len(removed),
                      "excluded_by_reason": excluded.exclusion_code.value_counts().to_dict(),
                      "excluded_by_reason_per_source": {f"{s}|{c}": int(n) for (s, c), n in excluded.groupby(["source", "exclusion_code"]).size().items()},
                      "deduped_by_rule": removed.dup_reason.str.split(":").str[0].value_counts().to_dict(),
                      "tag_counts": dict(tag_counts), "brand_unassigned_rows": int(keep["rank"].isna().sum()),
                      "unmapped_labels_not_multi": sorted({l for l, r in zip(ex.brand_label_in_export, ex["rank"]) if pd.isna(r) and l and not re.search(r"multi|several| / ", l, re.I)}),
                      "mojibake_repaired": int((keep.text_flag == "mojibake_repaired").sum()), "mojibake_unrepairable": int((keep.text_flag == "mojibake_unrepairable").sum()),
                      "mojibake_rows_in_export_before_filters": int(ex.text_flag.notna().sum()),
                      "pii_rows": int(merged_out.pii_in_text.notna().sum()), "pii_phone": int(merged_out.pii_in_text.fillna("").str.contains("phone").sum()),
                      "pii_email": int(merged_out.pii_in_text.fillna("").str.contains("email").sum()),
                      "location_values_read_and_dropped": loc_rows, "date_kind_counts_kept": keep.date_kind.value_counts().to_dict()},
           "final": {"rows": len(merged_out), "ours_rows_before": n_ours, "products_rows": len(prod),
                     "per_source_before": ours.groupby("source").size().to_dict(), "per_source_after": merged_out.groupby("source").size().to_dict(),
                     "per_brand_after": {f"{int(r):02d} {brands[int(r)]['name']}": int(n) for r, n in merged_out.dropna(subset=["rank"]).groupby("rank").size().items()},
                     "brand_unassigned": int(merged_out["rank"].isna().sum()),
                     "per_brand_x_source_after": {f"{int(r):02d}|{s}": int(n) for (r, s), n in merged_out.dropna(subset=["rank"]).groupby(["rank", "source"]).size().items()}}}

    # ---- findings, via the existing builder plus the export section
    prod_f = prod.copy()
    rev_f = merged_out.copy()
    for c in ("themes_rule_based", "title", "text"):
        rev_f[c] = rev_f[c].fillna("")
    old_ex = pd.read_csv(RAW / "excluded_rows.csv", encoding="utf-8-sig", keep_default_na=False, na_values=[""], dtype=str)
    old_rm = pd.read_csv(RAW / "removed_duplicates.csv", encoding="utf-8-sig", keep_default_na=False, na_values=[""], dtype=str)
    ctx = {"excluded": pd.concat([old_ex[["text_quality"]], excluded[["exclusion_code"]].rename(columns={"exclusion_code": "text_quality"})], ignore_index=True),
           "removed": pd.concat([old_rm[["source"]], removed[["source"]]], ignore_index=True), "n_collected": n_ours + len(old_ex) + len(old_rm) + len(ex)}
    bd.SOURCES = ALL_SOURCES
    fm = bd.findings(prod_f, rev_f, cov, brands, ctx) + export_findings_section(rep)
    (FINAL / "findings.md").write_text(fm, encoding="utf-8-sig")

    # ---- handover
    HAND.mkdir(parents=True, exist_ok=True)
    for f in ("customer_reviews.csv", "coverage.csv", "competitor_products.csv", "findings.md"):
        shutil.copy2(FINAL / f, HAND / f)
    for f in ("export_excluded_rows.csv", "export_removed_duplicates.csv", "excluded_rows.csv", "removed_duplicates.csv"):
        shutil.copy2(RAW / f, HAND / f)
    (HAND / "HANDOVER.md").write_text(handover_md(merged_out, cov, rep, brands), encoding="utf-8")

    rep["self_check"] = self_check(ex, keep, merged_out, ours.iloc[:n_ours], rep)
    rep["files"] = {"created": ["src/07_merge_export.py", "data/02_raw/export_excluded_rows.csv", "data/02_raw/export_removed_duplicates.csv", "data/02_raw/merge_report.json",
                                "archive/backups/before_export_merge_customer_reviews.csv", "archive/backups/before_export_merge_coverage.csv",
                                "archive/backups/before_export_merge_competitor_products.csv", "data/04_handover/export_excluded_rows.csv", "data/04_handover/export_removed_duplicates.csv"],
                    "changed": ["data/03_final/customer_reviews.csv", "data/03_final/coverage.csv", "data/03_final/findings.md", "data/04_handover/ (4 finals + HANDOVER.md)",
                                "README.md", "PROGRESS.md"], "unchanged": ["data/03_final/competitor_products.csv", "export.xlsx"]}
    rep["skipped"] = ["No scraping, no live checks of export rows.", "Near-duplicate text (same text, different reviewer) kept: only exact repeats (D3) and copies of our rows were removed.",
                      "Instagram/YouTube/Reddit rows were not re-filtered for off-scope products (owner moved off-topic rows to separate tabs).",
                      "Mojibake rows with the replacement character are flagged, not repaired.", "Export tabs Netmeds, Truemeds, Amazon India hold no review text.",
                      "Phone/email rows flagged in pii_in_text, not removed or checked one by one.", "Export summary tabs (Brand summary, Coverage by brand, Audit) were not merged."]
    (RAW / "merge_report.json").write_text(json.dumps(rep, indent=1, default=str), encoding="utf-8")
    print("ours", n_ours, "export read", len(ex), "kept", len(keep), "excluded", len(excluded), "deduped", len(removed), "final", len(merged_out), "cov", len(cov))
    print(excluded.exclusion_code.value_counts().to_dict())
    print(merged_out.groupby("source").size().to_dict())


if __name__ == "__main__":
    main()
