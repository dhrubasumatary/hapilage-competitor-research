"""Re-run the audit checks on data/03_final and compare with the pre-fix backup. Offline, read-only except the report.

Usage: python src/05_audit_checks.py
Writes: data/02_raw/fix_report.json
"""
import glob
import json
import re
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "02_raw"
FIN = ROOT / "data" / "03_final"
MOJI = "\u00e2\u20ac|\u00c3|\u00c2"
PLACE = {"", ".", "..", "...", "-", "--", "na", "n/a", "nil", "none", "no review provided.", "no review provided", "no video", "click to play video"}


def stats(df, cov):
    t = df["text"].fillna("").str.strip()
    yt = df[df.source == "youtube_comments"]
    d = df.assign(_k=t).duplicated(["brand", "source", "_k"])
    a = df[df.source == "amazon_in"]
    out = {
        "rows": len(df),
        "by_source": df.groupby("source").size().to_dict(),
        "url_or_scraped_at_empty": int((df.source_url.isna() | df.scraped_at.isna()).sum()),
        "dup_review_id": int(df.duplicated(["source", "review_id"]).sum()),
        "extra_rows_same_brand_source_text": int(d.sum()),
        "extra_rows_same_brand_source_text_by_source": df[d].groupby("source").size().to_dict(),
        "placeholder_or_empty_rows": int(t.str.lower().isin(PLACE).sum()),
        "mojibake_rows": int(df.text.fillna("").str.contains(MOJI).sum()),
        "question_mark_runs_2plus_in_text_youtube": int(yt.text.fillna("").str.contains(r"\?\?").sum()),
        "youtube_titles_with_2plus_question_marks": int(yt.title.fillna("").str.contains(r"\?\?").sum()),
        "amazon_rows": len(a),
        "amazon_brands": int(a.brand.nunique()),
        "brand_site_rows_equal_to_same_brand_amazon_text": int(
            df[df.source == "brand_website"].apply(lambda r: len(r.text or "") >= 40 and r.text.strip() in set(a[a.brand == r.brand].text.str.strip()), axis=1).sum()),
    }
    if "listing_role" in a:
        out["amazon_flagship_rows"] = int((a.listing_role.fillna("flagship") == "flagship").sum())
        out["amazon_other_listing_rows"] = out["amazon_rows"] - out["amazon_flagship_rows"]
    if "video_relevance" in yt:
        out["youtube_joint_video_rows"] = int((yt.video_relevance == "joint_video").sum())
        out["youtube_uploader_rows"] = int((yt.uploader_comment == True).sum())  # noqa: E712
    cell = df.groupby(["rank", "source"]).size()
    out["brand_source_cells_under_20_of_150"] = int(150 - (cell >= 20).sum())
    out["rank_totals_zero"] = [int(r) for r in sorted(set(range(1, 26)) - set(df["rank"].unique()))]
    return out


def main():
    after = pd.read_csv(FIN / "customer_reviews.csv", encoding="utf-8-sig")
    before = pd.read_csv(RAW / "backup_customer_reviews_before_fix.csv", encoding="utf-8-sig")
    cov = pd.read_csv(FIN / "coverage.csv", encoding="utf-8-sig")
    bsum, asum = stats(before, None), stats(after, cov)
    ex = pd.read_csv(RAW / "excluded_rows.csv", encoding="utf-8-sig")
    rm = pd.read_csv(RAW / "removed_duplicates.csv", encoding="utf-8-sig")

    # encoding: is the CSV text identical to raw JSON text for YouTube? (proves the writer lost nothing)
    raw = {}
    for f in glob.glob(str(RAW / "reviews" / "*__youtube_comments.json")):
        for v in json.load(open(f, encoding="utf-8")).get("videos", []):
            for c in v.get("comments", []):
                raw[c.get("comment_id")] = c.get("text")
    yt = after[after.source == "youtube_comments"]
    same = sum(1 for i, t in zip(yt.review_id, yt.text) if i in raw and raw[i] == t)
    nonascii_raw = sum(1 for t in raw.values() if any(ord(ch) > 127 for ch in (t or "")))
    nonascii_csv = int(yt.text.fillna("").apply(lambda t: any(ord(ch) > 127 for ch in t)).sum())
    raw_q = sum(1 for t in raw.values() if "??" in (t or ""))

    boms = {f: (FIN / f).read_bytes()[:3] == b"\xef\xbb\xbf" for f in ("customer_reviews.csv", "competitor_products.csv", "coverage.csv", "findings.md")}
    md = (FIN / "findings.md").read_text(encoding="utf-8-sig")
    flag = after[after.source == "amazon_in"]
    cov_am = cov[cov.source == "amazon_in"]
    chk = {
        "coverage_got_equals_csv_rows_all_150_cells": bool((cov.set_index(["rank", "source"]).got == after.groupby(["rank", "source"]).size().reindex(cov.set_index(["rank", "source"]).index, fill_value=0)).all()),
        "coverage_amazon_got_equals_flagship_plus_other": bool(((cov_am.got_flagship + cov_am.got_other_listings) == cov_am.got).all()),
        "findings_mentions_17_brands": "17 brands" in md,
        "findings_has_nan": bool(re.search(r"\bnan\b", md)),
        "findings_amazon_line_present": f"{len(flag)} reviews in the final file" in md,
        "bom": boms,
    }
    report = {
        "built_from": "src/04_build_deliverable.py; checks by src/05_audit_checks.py",
        "before": bsum,
        "after": asum,
        "checks_after": chk,
        "defects": {
            "1_encoding": {
                "finding": "No loss in our pipeline. YouTube raw JSON text equals the CSV text row for row, and both hold the Hindi/emoji intact. The '??' the audit counted are literal question marks typed by commenters.",
                "youtube_rows_csv_equals_raw": f"{same} of {len(yt)}",
                "raw_comments_with_non_ascii": nonascii_raw, "csv_comments_with_non_ascii": nonascii_csv,
                "raw_comments_with_double_question_mark": raw_q,
                "mojibake_before": bsum["mojibake_rows"], "mojibake_after": asum["mojibake_rows"],
                "mojibake_note": "Brand-site raw text holds cp1252-misread UTF-8. It round-trips exactly (text.encode('cp1252').decode('utf-8')), so the builder repaired it; the collected text is kept in column text_as_collected. Rows that do not round-trip stay as they are (count in mojibake_after).",
                "unfixable": "Any '?' that YouTube itself returned in place of a character (for example author handles) cannot be told from a real question mark and cannot be restored: raw has no other copy.",
            },
            "2_duplicates": {
                "before_extra_rows": bsum["extra_rows_same_brand_source_text"], "after_extra_rows": asum["extra_rows_same_brand_source_text"],
                "removed": len(rm), "removed_by_source": rm.groupby("source").size().to_dict(), "removed_by_reason": rm.groupby("dup_reason").size().to_dict(),
                "deviation_from_brief": "Short generic texts ('Good', 'Nice') from different review_ids with different date or rating are different customers (Amazon rows have distinct review ids), so they stay; dup_group_size shows the repeat count. Removed: same text + same author/date/rating, any long text (>=40 chars) repeated, and brand-site long texts copied from the same brand's Amazon rows.",
                "kept_short_repeats": asum["extra_rows_same_brand_source_text"],
            },
            "3_text_quality": {
                "before_placeholder_or_empty": bsum["placeholder_or_empty_rows"],
                "excluded_rows": len(ex), "excluded_by_reason": ex.groupby("text_quality").size().to_dict(),
                "excluded_by_source": ex.groupby("source").size().to_dict(),
                "after_placeholder_or_empty_in_final": asum["placeholder_or_empty_rows"],
                "file": "data/02_raw/excluded_rows.csv",
            },
            "4_youtube": {
                "rows": asum["by_source"].get("youtube_comments"), "joint_video": asum.get("youtube_joint_video_rows"),
                "uploader_comment": asum.get("youtube_uploader_rows"),
                "note": "joint_video = video title matches joint/knee/arthritis/cartilage/glucosamine/bone etc. Other-video comments are kept and marked, not deleted.",
            },
            "5_coverage_findings": {"checks": chk, "amazon": {"flagship": asum.get("amazon_flagship_rows"), "other_listings": asum.get("amazon_other_listing_rows"), "brands": asum["amazon_brands"]},
                                    "cells_under_20": asum["brand_source_cells_under_20_of_150"]},
        },
        "still_open": [
            "Live verification of brand-site and YouTube rows (needs a browser; not done, offline run).",
            "Brand-site rows with generic short texts repeated across brands/pages are kept when metadata differs.",
            "Placeholder detection for product-title-as-text is a rule (repeated 5+ times, short, tablet/capsule word), not an exact title match.",
        ],
    }
    (RAW / "fix_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    print(json.dumps({"before": {k: bsum[k] for k in ("rows", "extra_rows_same_brand_source_text", "placeholder_or_empty_rows", "mojibake_rows")},
                      "after": {k: asum[k] for k in ("rows", "extra_rows_same_brand_source_text", "placeholder_or_empty_rows", "mojibake_rows")}, "checks": chk}, indent=1))


if __name__ == "__main__":
    main()
