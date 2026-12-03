"""Detail pass for the final audit (read-only). Prints facts used in final_audit_report.md."""
import glob, json, re, sys
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")
import os\nROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
X = glob.glob(ROOT + r"\non  amazon*\export.xlsx")[0]
raw = pd.read_excel(X, sheet_name=None, header=0, dtype=object)
ours = pd.read_csv(ROOT + r"\data\03_final\customer_reviews.csv", encoding="utf-8-sig")
cov = raw["Coverage by brand"]
cov.columns = list(pd.read_excel(X, sheet_name="Coverage by brand", header=2, nrows=0).columns)
cov = pd.read_excel(X, sheet_name="Coverage by brand", header=2)
cov = cov[cov["Brand"].notna()]
print("COVERAGE cols", list(cov.columns)[:15])


def txt(tab, col):
    d = raw[tab].copy()
    d = d[d[col].notna() & (d[col].astype(str).str.strip() != "")]
    return d


tabs = {"Flipkart": ("Flipkart", "Review text"), "Brand sites": ("Brand sites", "Review text"), "1mg": ("1mg", "Review text"),
        "Apollo 24|7": ("Apollo 247", "Review text"), "HealthKart": ("HealthKart", "Review text"), "Nykaa": ("Nykaa", "Review text"),
        "Netmeds": ("Netmeds", "Review text"), "PharmEasy": ("PharmEasy", "Review text"), "Truemeds": ("Truemeds", "Review text"),
        "YouTube": ("YouTube", "Comment text (exact, as posted)"), "Instagram": ("Instagram", "Comment text (exact)"),
        "Reddit": ("Reddit", "Text (verbatim, full)")}
# 1. coverage sheet vs recount by exact label
mism = []
for cname, (tab, col) in tabs.items():
    d = txt(tab, col)
    vc = d["Brand"].value_counts()
    for _, row in cov.iterrows():
        b = row["Brand"]
        if b == "Total":
            continue
        want = row[cname]
        got = int(vc.get(b, 0))
        if pd.notna(want) and int(want) != got:
            mism.append((cname, b, int(want), got))
    tot = cov[cov["Brand"] == "Total"][cname].iloc[0]
    print("TOTAL", cname, "sheet", tot, "recount_text_rows", len(d), "recount_exact_label", int(sum(vc.get(b, 0) for b in cov["Brand"] if b != "Total")))
print("COVERAGE MISMATCH (tab,brand,sheet,recount):", mism)
print("PharmEasy labels:", txt("PharmEasy", "Review text")["Brand"].value_counts().to_dict())
print("all-tab labels not in Overview list:")
ov = set(raw["Overview"].iloc[2:, 1].dropna().astype(str))
for cname, (tab, col) in tabs.items():
    d = txt(tab, col)
    bad = {k: int(v) for k, v in d["Brand"].value_counts().items() if k not in ov}
    if bad:
        print("  ", cname, bad)

# 2. products & brands per tab
for cname, (tab, col) in tabs.items():
    d = txt(tab, col)
    pcol = "Product"
    print("PROD", cname, "products", d[pcol].nunique(), "brands", d["Brand"].nunique(), "product_links", d["Product link"].nunique() if "Product link" in d else None)

# 3. examples
bs = txt("Brand sites", "Review text")
mo = re.compile("Ã.|â€|Â.|ï¿½|\ufffd")
m = bs[bs["Review text"].astype(str).map(lambda s: bool(mo.search(s)))]
print("MOJI brand sites by brand", m["Brand"].value_counts().to_dict())
for i in m.head(3).index:
    print("  row", i + 2, repr(str(bs.at[i, "Review text"])[:110]))
print("Brand sites placeholders by brand:", bs[bs["Review text"].astype(str).isin([".", "No review provided."])].groupby(["Brand", "Review text"]).size().to_dict())
pr = bs[bs["Review text"].astype(str).str.fullmatch(r".*Pack of.*|Nveda .*Tablets.*", na=False) & (bs["Brand"] == "Nveda")]
print("Nveda product-name-as-text rows:", len(pr), [str(x)[:90] for x in pr["Review text"].head(2)])
print("brand sites date samples unparsed:", [str(x) for x in bs["Date"].dropna().astype(str).sample(8, random_state=1)])
print("brand sites Nveda year dist:", bs[bs.Brand == "Nveda"]["Date"].astype(str).str[:4].value_counts().head(6).to_dict())
hk = bs[bs.Brand == "HK Vitals"]
print("HK Vitals brand-site rows", len(hk), "rating null", int(hk["Rating"].isna().sum()), "rating dist", hk["Rating"].value_counts().to_dict())
print("brand sites Review link nonnull by brand:", bs[bs["Review link"].notna()].groupby("Brand").size().to_dict())
print("brand-site strict repeat flagged:", int(bs["Repeat flag"].notna().sum()))
# strict dup
kc = ["Brand", "Product", "Rating", "Title", "Review text", "Reviewer", "Date"]
dd = bs[bs.duplicated(subset=kc, keep=False)]
print("brand-site strict dup rows (all copies)", len(dd), "extras", int(bs.duplicated(subset=kc).sum()), "by brand", bs[bs.duplicated(subset=kc)]["Brand"].value_counts().to_dict())
print("  example:", dd.head(2)[["Brand", "Reviewer", "Date"]].to_dict("records"), repr(str(dd.iloc[0]["Review text"])[:60]))
# HealthKart x Brand sites copies
hkt = txt("HealthKart", "Review text")
sh = set(bs["Review text"].astype(str).str.casefold().str.strip()) & set(hkt["Review text"].astype(str).str.casefold().str.strip())
print("HealthKart texts also in Brand sites (distinct):", len(sh), "HealthKart brands of shared:", hkt[hkt["Review text"].astype(str).str.casefold().str.strip().isin(sh)]["Brand"].value_counts().to_dict())
# templated text
ny = txt("Nykaa", "Review text")
print("Nykaa repeated:", ny[ny.duplicated("Review text", keep=False)][["Brand", "Reviewer", "Date", "Review text"]].head(3).to_dict("records"))
print("AI hit brand site:", [str(s)[:200] for s in bs["Review text"].astype(str) if re.search(r"as an ai|language model|certainly!|in conclusion,", s, re.I)][:2])
# cut-off notes
fk = txt("Flipkart", "Review text")
print("Flipkart cut-off notes:", int(fk["Note"].astype(str).str.contains("cut off", case=False).sum()), "rows ending ... :", int(fk["Review text"].astype(str).str.rstrip().str.endswith(("...", "…")).sum()))
print("Flipkart cut-off note rows:", [i + 2 for i in fk[fk["Note"].astype(str).str.contains("cut off", case=False)].index][:10])
print("Flipkart Carbamide rows", int((fk.Brand == "Carbamide Forte").sum()), "HealthyHey", int((fk.Brand == "HealthyHey").sum()))
print("Flipkart rating dist", fk["Rating"].value_counts().to_dict())
print("Flipkart review-link unique", fk["Review link (product reviews page)"].nunique(), "(page-level, not review-level)")
print("Flipkart row-level id? Note samples:", [str(x)[:90] for x in fk["Note"].dropna().sample(3, random_state=2)])
# 1mg
mg = txt("1mg", "Review text")
print("1mg placeholders (blank text) rows:", len(raw["1mg"]) - len(mg), "rating dist", mg["Rating"].value_counts().to_dict())
print("1mg note has review id:", int(mg["Note"].astype(str).str.contains("review id", case=False).sum()))
ids = mg["Note"].astype(str).str.extract(r"review id (\d+)")[0].dropna()
print("1mg ids", len(ids), "dup ids", int(ids.duplicated().sum()))
print("1mg dup strict:", mg[mg.duplicated(subset=["Brand", "Product", "Rating", "Title", "Review text", "Reviewer", "Date"], keep=False)][["Brand", "Reviewer", "Date", "Note"]].to_dict("records"))
# YouTube
yt = txt("YouTube", "Comment text (exact, as posted)")
print("YT planet ayurveda:", int(yt["Comment text (exact, as posted)"].astype(str).str.contains("planet ayurveda", case=False).sum()))
print("YT type:", yt["Comment type (comment/reply)"].value_counts().to_dict())
print("YT first rows brand null?", int(raw["YouTube"]["Brand"].isna().sum()), "rows w/ blank text", len(raw["YouTube"]) - len(yt))
print("YT dates sample:", [str(x) for x in yt["Posted"].astype(str).sample(6, random_state=3)], "unparsed examples:", [str(x) for x in yt["Posted"].astype(str)[~yt["Posted"].astype(str).str.contains("ago")].head(4)])
print("YT videos", yt["Video link"].nunique(), "brands", yt["Brand"].nunique(), "Note truncated:", int(yt["Note (truncated / no videos)"].astype(str).str.contains("trunc", case=False).sum()))
em = yt[yt["Comment text (exact, as posted)"].astype(str).str.contains(r"[\w.+-]+@[\w-]+\.[\w.]+", regex=True)]
print("YT email rows (masked):", [re.sub(r"[\w.+-]+@", "***@", str(s))[:100] for s in em["Comment text (exact, as posted)"].head(3)])
ph = yt[yt["Comment text (exact, as posted)"].astype(str).str.contains(r"(?<!\d)[6-9]\d{9}(?!\d)", regex=True)]
print("YT phone rows by brand:", ph["Brand"].value_counts().head(4).to_dict(), "distinct numbers", ph["Comment text (exact, as posted)"].astype(str).str.extract(r"((?<!\d)[6-9]\d{9}(?!\d))")[0].nunique())
print("YT channel/brand-own replies:", int(yt["Comment author"].astype(str).str.contains("official|health|brand", case=False).sum()))
# Instagram
ig = txt("Instagram", "Comment text (exact)")
print("IG brand dist top:", ig["Brand"].value_counts().head(5).to_dict())
print("IG brand's-own reply label in Note:", int(ig["Note"].astype(str).str.contains("brand's own reply", case=False).sum()))
print("IG truncated col:", ig["Truncated?"].value_counts().to_dict())
print("IG Commenter equals Post by (self-comments):", int((ig["Commenter"] == ig["Post by"]).sum()))
print("IG top commenters:", ig["Commenter"].value_counts().head(3).to_dict())
print("IG post count", ig["Post link"].nunique(), "brands w/ rows", ig["Brand"].nunique())
print("IG 'Link'/'Check DM' type promo rows:", int(ig["Comment text (exact)"].astype(str).str.fullmatch(r"(?i)(link|check dm\.? ?.?|mv|price|interested|details)").sum()))
# Reddit search-like
rd = txt("Reddit", "Text (verbatim, full)")
s = rd[rd["Thread link"].astype(str).str.contains("/search")]
print("Reddit search-like thread links:", [str(x)[:100] for x in s["Thread link"].head(2)])
print("Reddit comment-link samples:", [str(x)[:100] for x in rd["Comment link"].head(2)])
# Flipkart status
fs = raw["Flipkart status"]
print("Flipkart status cols", list(fs.columns)[:13]); print("status counts", fs["Status"].value_counts().to_dict() if "Status" in fs else "")
# Ours per brand x source vs export, by rank
RM = {"Zanskar Health": 1, "Carbamide Forte": 2, "Nature & Thought": 3, "TrueBasics": 4, "Nveda": 5, "Tata 1mg": 6, "HK Vitals": 7, "Kapiva": 8, "Cartigen (Pharmed)": 9, "Meyer Jointace": 10, "Neuherbs": 11, "HealthyHey": 12, "GNC": 13, "Swisse": 14, "Apollo Life": 15, "Himalayan Organics": 16, "Himalaya": 17, "Abbott Durajoint": 18, "Dr Reddy's Cartilox": 19, "Sundyota Clagen": 20, "Zuventus Afpin CL": 21, "MRL Cartioflex": 22, "Pure Nutrition": 23, "Organic India": 24, "Amway Nutrilite": 25}
srcmap = {"Flipkart": "flipkart", "Brand sites": "brand_website", "1mg": "tata_1mg", "YouTube": "youtube_comments", "Instagram": "instagram_comments"}
rows = []
for r in range(1, 26):
    line = {"rank": r}
    for cname, osrc in srcmap.items():
        tab, col = tabs[cname]
        d = txt(tab, col)
        line[cname] = f"{int((d.Brand.map(RM) == r).sum())}/{int(((ours['rank'] == r) & (ours.source == osrc)).sum())}"
    line["Amazon(ours)"] = int(((ours["rank"] == r) & (ours.source == "amazon_in")).sum())
    rows.append(line)
print(pd.DataFrame(rows).to_string(index=False))
print("zero-brand cells export:", {c: [r for r in range(1, 26) if int((txt(*tabs[c]).Brand.map(RM) == r).sum()) == 0] for c in srcmap})
print("ours text_quality:", ours["text_quality"].value_counts().to_dict())
