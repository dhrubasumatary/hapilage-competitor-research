"""Build the client submission pack from data/03_final/*.csv only.

Writes data/05_submission/Hapilage_Competitor_Research.xlsx and README_FOR_CLIENT.md.
Does not modify data/03_final. Review text is never edited, except cutting at Excel's
32,767-char cell limit (counted and reported) and removing control characters Excel rejects.
"""
import re
import random
import datetime as dt
from pathlib import Path

import pandas as pd
from openpyxl import Workbook, load_workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Font, PatternFill

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "data" / "03_final"
OUT = ROOT / "data" / "05_submission"
MAX_CELL = 32767
MAX_ROWS = 100_000  # shortcut: split sheets above this; Excel's hard limit is 1,048,576
ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")

SHEETS = [  # (sheet name, sources in it)
    ("Amazon", ["amazon_in"]),
    ("Flipkart", ["flipkart"]),
    ("YouTube", ["youtube_comments"]),
    ("Brand sites", ["brand_website"]),
    ("1mg", ["tata_1mg"]),
    ("Instagram", ["instagram_comments"]),
]
SOURCE_LABEL = {
    "amazon_in": "Amazon India", "flipkart": "Flipkart", "youtube_comments": "YouTube comments",
    "brand_website": "Brand website", "tata_1mg": "Tata 1mg", "instagram_comments": "Instagram comments",
    "healthkart": "HealthKart", "pharmeasy": "PharmEasy", "nykaa": "Nykaa",
    "reddit": "Reddit", "apollo_247": "Apollo 247",
}
REV_COLS = [  # (header, width, wrap)
    ("Brand", 20, False), ("Rank", 6, False), ("Product / context", 30, True), ("Rating (1-5)", 9, False),
    ("Title", 30, True), ("Review text", 80, True), ("Date (as shown)", 18, False),
    ("Reviewer", 18, False), ("Source", 16, False), ("Source URL", 45, False),
]
PROD_HEAD = {
    "rank": "Rank", "brand": "Brand", "platform": "Platform", "product_name": "Product",
    "price_inr": "Price (INR)", "mrp_inr": "MRP (INR)", "pack_size": "Pack size",
    "price_per_unit_inr": "Price per unit (INR)", "price_per_unit_shown": "Price per unit as shown",
    "ingredients": "Ingredients", "rating": "Rating", "ratings_count": "Ratings count",
    "status": "Status", "block_reason": "Why missing / blocked", "source_url": "Source URL",
    "scraped_at": "Scraped at",
}
HEAD_FILL = PatternFill("solid", fgColor="1F4E78")
HEAD_FONT = Font(bold=True, color="FFFFFF")
WRAP = Alignment(wrap_text=True, vertical="top")
TOP = Alignment(vertical="top")


def clean(v, stats=None):
    """NaN -> None, numpy -> python, strip illegal chars, cap length."""
    if v is None or (not isinstance(v, str) and pd.isna(v)):
        return None
    if hasattr(v, "item"):
        v = v.item()
    if isinstance(v, str):
        v = ILLEGAL.sub("", v)
        if len(v) > MAX_CELL:
            if stats is not None:
                stats["cut"] += 1
            v = v[:MAX_CELL]
    return v


def cell(ws, v, wrap=False, head=False):
    c = WriteOnlyCell(ws, value=v)
    if isinstance(v, str):
        c.data_type = "s"  # a text starting with '=' must stay text, not a formula
    if head:
        c.font, c.fill, c.alignment = HEAD_FONT, HEAD_FILL, Alignment(wrap_text=True, vertical="center")
    else:
        c.alignment = WRAP if wrap else TOP
    return c


def new_sheet(wb, name, headers, widths, wraps):
    ws = wb.create_sheet(name)
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[chr(64 + i) if i < 27 else "A" + chr(64 + i - 26)].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{chr(64 + len(headers)) if len(headers) < 27 else 'A' + chr(64 + len(headers) - 26)}1"
    ws.append([cell(ws, h, head=True) for h in headers])
    return ws


def text_sheet(wb, name, lines, width=110):
    ws = wb.create_sheet(name)
    ws.column_dimensions["A"].width = width
    for ln in lines:
        c = WriteOnlyCell(ws, value=ln)
        c.data_type = "s"
        c.alignment = WRAP
        if ln and ln == ln.upper() and len(ln) < 60 and ln[0].isalpha():
            c.font = Font(bold=True, size=12)
        ws.append([c])
    return ws


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    rev = pd.read_csv(SRC / "customer_reviews.csv", encoding="utf-8-sig", low_memory=False)
    prod = pd.read_csv(SRC / "competitor_products.csv", encoding="utf-8-sig")
    cov = pd.read_csv(SRC / "coverage.csv", encoding="utf-8-sig")
    total_csv = len(rev)

    pii = rev["pii_in_text"].notna()
    n_pii = int(pii.sum())
    rev = rev[~pii].copy()
    rev["product_ctx"] = rev["product"].where(rev["product"].notna(), rev["post_by"])
    rev["source_label"] = rev["source"].map(SOURCE_LABEL).fillna(rev["source"])
    named = {s for _, ss in SHEETS for s in ss}
    other = rev[~rev["source"].isin(named)]
    cols = ["brand", "rank", "product_ctx", "rating", "title", "text", "date", "author", "source_label", "source_url"]

    groups = [(n, rev[rev["source"].isin(ss)]) for n, ss in SHEETS] + [("Other", other)]
    stats = {"cut": 0}
    brands = prod[["rank", "brand"]].drop_duplicates().sort_values("rank")

    # ---- summary numbers
    pivot = (rev.assign(src=rev["source_label"]).pivot_table(index=["rank", "brand"], columns="src",
             values="review_id", aggfunc="size", fill_value=0))
    order = [SOURCE_LABEL[s] for s in SOURCE_LABEL if SOURCE_LABEL[s] in pivot.columns]
    pivot = pivot[order].reindex(pd.MultiIndex.from_frame(brands), fill_value=0).fillna(0).astype(int)
    pivot["Total"] = pivot.sum(axis=1)
    amz = cov[cov["source"] == "amazon_in"].sort_values("rank")
    dateline = dt.date.today().isoformat()
    thin = pivot["Total"]
    low = [f"{b} ({t})" for (_, b), t in thin.items() if t < 20]

    readme = [
        "HAPILAGE COMPETITOR RESEARCH - CLIENT PACK",
        f"Built on {dateline}. Prepared by the project owner.",
        "",
        "WHAT THIS IS",
        "Market research for Hapilage, a joint/knee care supplement. It answers two questions: (1) what do 25 competing brands sell (price, pack size, ingredients, rating), and (2) what do real customers praise and complain about in reviews.",
        "",
        "WHAT IS IN THE WORKBOOK",
        "Summary: review counts per brand and source, and for Amazon 'site says N written reviews, we got M'.",
        "Products: one row per brand and platform with price, pack size, ingredients and rating.",
        "Amazon, Flipkart, YouTube, Brand sites, 1mg, Instagram: one sheet of reviews/comments per source.",
        "Other: reviews from HealthKart, PharmEasy, Nykaa, Reddit and Apollo 247 that came in through the owner's own export. These are not part of the 5 source groups in the brief.",
        "",
        "THE 25 BRANDS",
        "; ".join(f"{int(r)}. {b}" for r, b in brands.itertuples(index=False)),
        "",
        "SOURCES",
        "Amazon India, Flipkart, Tata 1mg, brand websites, YouTube comments, Instagram comments, plus the Other sites above.",
        "",
        "REVIEW SHEET COLUMNS",
        "Brand, Rank: brand and its position in the client's list of 25.",
        "Product / context: the product reviewed. For Instagram it is the account that posted. Blank if the source did not give one.",
        "Rating (1-5): the star rating. Blank for YouTube, Instagram and Reddit, which have no stars. Never estimated.",
        "Title: the review headline. For YouTube it is the video title. Blank if none.",
        "Review text: the customer's words exactly as collected.",
        "Date (as shown): the date text as the site showed it. Formats differ by source.",
        "Reviewer: the public display name or handle shown by the site. Blank if not shown.",
        "Source, Source URL: where the row came from.",
        "",
        "HONEST LIMITS",
        "- Product picks are our assumption. We chose one flagship knee/joint product per brand. The client has not confirmed these picks.",
        "- The brand-to-group assignment (digital-first, pharma and so on) is also our assumption.",
        "- The client's slide 6 map (Science vs Emotion) is a hypothesis, not measured brand perception or a validated market gap. This data may support or challenge it.",
        "- Missing price, rating or review is left blank. Nothing is invented or estimated.",
        "- Amazon: the site shows N written reviews and we got M; see the Summary sheet. Amazon limits how many reviews can be read, so some listings are incomplete.",
        "- Thin sources: Flipkart, Tata 1mg and Instagram have few reviews for many brands. Pharma brands have about 0 reviews on most sources.",
        "- Brands with fewer than 20 reviews in total: " + (", ".join(low) if low else "none") + ".",
        "- YouTube comments are about the topic of the video, and many are not about the product. Many come from the uploader or the brand.",
        "- Sentiment and theme tags are rule-based guesses and are not in this workbook.",
        f"- {n_pii} rows were left out of this workbook because the text contains a phone number or email address. They remain in the source CSV.",
        "- Duplicate and bad-text rows were removed earlier in the cleaning step (listed in the project's data folder).",
        "- City/location columns are not included.",
    ]
    cut_note_idx = len(readme)

    wb = Workbook(write_only=True)
    # Read Me is written last (needs the cut count) but must be first: reserve by creating now.
    ws_read = wb.create_sheet("Read Me")

    # ---- Summary
    ws = wb.create_sheet("Summary")
    ws.column_dimensions["A"].width = 6
    ws.column_dimensions["B"].width = 24
    for i in range(3, 3 + len(order) + 1):
        ws.column_dimensions[chr(64 + i)].width = 14
    ws.freeze_panes = "A2"
    ws.append([cell(ws, h, head=True) for h in ["Rank", "Brand"] + order + ["Total"]])
    for (r, b), row in pivot.iterrows():
        ws.append([cell(ws, int(r)), cell(ws, b)] + [cell(ws, int(v)) for v in row.values])
    tot = pivot.sum()
    ws.append([cell(ws, None), cell(ws, "TOTAL")] + [cell(ws, int(v)) for v in tot.values])
    ws.append([])
    ws.append([cell(ws, "Amazon India: what the site says vs what we collected", head=True)])
    ws.append([cell(ws, h, head=True) for h in ["Rank", "Brand", "Site says (written reviews)", "We got", "Status", "Note"]])
    for r in amz.itertuples(index=False):
        ws.append([cell(ws, int(r.rank)), cell(ws, r.brand), cell(ws, clean(r.site_total)),
                   cell(ws, int(r.got)), cell(ws, clean(r.status)), cell(ws, clean(r.reason))])
    ws.append([])
    ws.append([cell(ws, f"Counts exclude {n_pii} phone/email-flagged rows. 'We got' for Amazon is from coverage.csv and includes extra listings of the same brand.")])

    # ---- Products
    pc = [c for c in PROD_HEAD if c in prod.columns]
    pw = {"Rank": 6, "Brand": 20, "Platform": 12, "Product": 40, "Ingredients": 60, "Source URL": 45,
          "Why missing / blocked": 30}
    ws = new_sheet(wb, "Products", [PROD_HEAD[c] for c in pc], [pw.get(PROD_HEAD[c], 14) for c in pc], None)
    for r in prod[pc].itertuples(index=False):
        ws.append([cell(ws, clean(v, stats), wrap=PROD_HEAD[c] in ("Product", "Ingredients", "Why missing / blocked"))
                   for c, v in zip(pc, r)])

    # ---- review sheets
    counts, written = {}, {}
    heads = [h for h, _, _ in REV_COLS]
    widths = [w for _, w, _ in REV_COLS]
    wraps = [w for _, _, w in REV_COLS]
    for name, df in groups:
        df = df[cols]
        parts = [df.iloc[i:i + MAX_ROWS] for i in range(0, max(len(df), 1), MAX_ROWS)]
        for k, part in enumerate(parts, 1):
            sn = name if len(parts) == 1 else f"{name} {k}"
            ws = new_sheet(wb, sn, heads, widths, wraps)
            for r in part.itertuples(index=False):
                vals = [clean(v, stats) for v in r]
                if vals[1] is not None:
                    vals[1] = int(vals[1])
                if vals[3] is not None:
                    vals[3] = float(vals[3])
                ws.append([cell(ws, v, wrap=w) for v, w in zip(vals, wraps)])
            counts[sn] = len(part)
        written[name] = df

    if stats["cut"]:
        readme.append(f"- {stats['cut']} cells were longer than Excel's 32,767-character limit and were cut at that length.")
    else:
        readme.append("- No cell text was cut: every review is complete (none exceeds Excel's 32,767-character limit).")
    for ln in readme:
        c = WriteOnlyCell(ws_read, value=ln)
        c.data_type = "s"
        c.alignment = WRAP
        if ln and ln == ln.upper() and len(ln) < 60 and ln[0].isalpha():
            c.font = Font(bold=True, size=12)
        ws_read.append([c])
    ws_read.column_dimensions["A"].width = 120

    xlsx = OUT / "Hapilage_Competitor_Research.xlsx"
    wb.save(xlsx)
    (OUT / "README_FOR_CLIENT.md").write_text(
        "# Hapilage competitor research - client pack\n\n"
        + "\n".join(("## " + l.title() if l and l == l.upper() and len(l) < 60 and l[0].isalpha() and l != readme[0]
                      else ("# " + l if l == readme[0] else l)) + ("\n" if l else "")
                    for l in readme[1:]).replace("\n\n\n", "\n\n")
        + "\n\nFile: `Hapilage_Competitor_Research.xlsx`\n", encoding="utf-8")

    # ---- verify
    wb2 = load_workbook(xlsx, read_only=True)
    print("sheets:", wb2.sheetnames)
    sheet_total = 0
    for sn, n in counts.items():
        got = sum(1 for _ in wb2[sn].iter_rows(values_only=True)) - 1
        sheet_total += got
        print(f"  {sn}: {got} rows (expected {n})", "OK" if got == n else "MISMATCH")
    print(f"review rows in sheets {sheet_total} = csv {total_csv} - excluded {n_pii} = {total_csv - n_pii}",
          "OK" if sheet_total == total_csv - n_pii else "MISMATCH")
    print("products rows:", sum(1 for _ in wb2["Products"].iter_rows(values_only=True)) - 1, "csv:", len(prod))
    random.seed(7)
    ok = 0
    for _ in range(5):
        name = random.choice([n for n in written if len(written[n])])
        i = random.randrange(len(written[name]))
        src_row = written[name].iloc[i]
        row = next(wb2[name].iter_rows(min_row=i + 2, max_row=i + 2, values_only=True))
        t_sheet, t_csv = row[5], clean(src_row["text"])
        same = t_sheet == t_csv and row[9] == src_row["source_url"]
        raw_same = (t_csv == src_row["text"])
        ok += same
        print(f"  spot {name}[{i}] text+url match={same} identical-to-CSV={raw_same} brand={row[0]}")
    print("cells cut:", stats["cut"], "| excluded phone/email:", n_pii, "| spot ok:", ok, "/5")


if __name__ == "__main__":
    build()
