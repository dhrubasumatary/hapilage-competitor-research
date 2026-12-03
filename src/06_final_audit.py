"""Read-only audit of the user's non-Amazon export.xlsx against data/03_final.
Writes data/02_raw/final_audit_stats.json. Touches no existing file."""
import glob, json, re, random, collections
import pandas as pd

import os\nROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
X = glob.glob(ROOT + r"\non  amazon*\export.xlsx")[0]
OUT = ROOT + r"\data\02_raw\final_audit_stats.json"
TODAY = pd.Timestamp("2026-12-03")

cfg = json.load(open(ROOT + r"\config\brands.json", encoding="utf-8"))["brands"]
RANK = {b["name"]: b["rank"] for b in cfg}
NAME = {b["rank"]: b["name"] for b in cfg}
ALIAS = {  # export label -> rank (labels seen in Overview / tabs)
    "Zanskar Health": 1, "Zanskar": 1, "Carbamide Forte": 2, "Nature & Thought": 3, "TrueBasics": 4,
    "Nveda": 5, "Tata 1mg": 6, "HK Vitals": 7, "Kapiva": 8, "Cartigen (Pharmed)": 9, "Cartigen": 9,
    "Meyer Jointace": 10, "Neuherbs": 11, "HealthyHey": 12, "GNC": 13, "Swisse": 14, "Apollo Life": 15,
    "Himalayan Organics": 16, "Himalaya": 17, "Abbott Durajoint": 18, "Dr Reddy's Cartilox": 19,
    "Sundyota Clagen": 20, "Zuventus Afpin CL": 21, "MRL Cartioflex": 22, "Pure Nutrition": 23,
    "Organic India": 24, "Amway Nutrilite": 25}

# tab -> (text col, our source name or None, kind)
TABS = {
    "Amazon India": ("Review text", "amazon_in", "store"), "Flipkart": ("Review text", "flipkart", "store"),
    "Brand sites": ("Review text", "brand_website", "store"), "1mg": ("Review text", "tata_1mg", "store"),
    "Apollo 247": ("Review text", None, "store"), "HealthKart": ("Review text", None, "store"),
    "Nykaa": ("Review text", None, "store"), "Netmeds": ("Review text", None, "store"),
    "PharmEasy": ("Review text", None, "store"), "Truemeds": ("Review text", None, "store"),
    "YouTube": ("Comment text (exact, as posted)", "youtube_comments", "yt"),
    "Instagram": ("Comment text (exact)", "instagram_comments", "ig"),
    "Reddit": ("Text (verbatim, full)", None, "reddit"),
}
OFF = ["Off-topic (not kneejoint)", "Off-topic (Netmeds, PharmEasy, ", "Off-topic (Flipkart)",
       "YouTube off-topic (not kneejoin", "Instagram off-topic (not kneejo"]

PLACE = re.compile(r"^\s*(\.+|-+|n/?a|none|null|nil|click to play video|no video|\?+|ok|\s*)\s*$", re.I)
MOJI = re.compile("Ã.|â€|Â.|ï¿½|\ufffd|Ã|ðŸ")
QRUN = re.compile(r"\?{3,}")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PHONE = re.compile(r"(?<!\d)(?:\+?91[- ]?)?[6-9]\d{9}(?!\d)")
AIPH = re.compile(r"as an ai|language model|i cannot assist|certainly!|here is a review|here's a review|in conclusion,", re.I)


def norm(s):
    return re.sub(r"[^0-9a-z\u0900-\u097f]+", "", str(s).casefold())


def parse_date(v):
    if pd.isna(v):
        return None, "null"
    s = str(v).strip()
    if re.search(r"ago$", s, re.I):
        return None, "relative"
    for fmt, tag in (("%d/%m/%Y", "dd/mm/yyyy"), ("%B, %Y", "Month, yyyy"), ("%b %d, %Y", "Mon dd, yyyy"),
                     ("%B %d, %Y", "Month dd, yyyy")):
        try:
            return pd.to_datetime(s, format=fmt), tag
        except Exception:
            pass
    try:
        t = pd.to_datetime(s, utc=True)
        return t.tz_localize(None), "iso/other"
    except Exception:
        return None, "unparsed"


raw = pd.read_excel(X, sheet_name=None, header=0, dtype=object)
res = {"sheets": {k: list(v.shape) for k, v in raw.items()}, "tabs": {}, "off": {}}
ours = pd.read_csv(ROOT + r"\data\03_final\customer_reviews.csv", encoding="utf-8-sig")
ours["k"] = ours["rank"].astype(str) + "|" + ours["source"] + "|" + ours["text"].map(norm)
ours_keys = set(ours["k"])
ours_nz = collections.Counter(ours["source"])
all_tabs_text = {}
random.seed(7)
samples = []
unmatched_all = {}

for tab, (tc, osrc, kind) in TABS.items():
    d = raw[tab].copy()
    d = d.dropna(how="all")
    r = {"rows": len(d), "cols": [str(c) for c in d.columns]}
    r["null_rate"] = {str(c): round(float(d[c].isna().mean()), 4) for c in d.columns}
    r["nonnull_types"] = {str(c): dict(collections.Counter(type(x).__name__ for x in d[c].dropna())) for c in d.columns}
    bcol = "Brand"
    d["_rank"] = d[bcol].map(lambda b: ALIAS.get(str(b).strip()) if pd.notna(b) else None)
    r["brand_null"] = int(d[bcol].isna().sum())
    um = d[d["_rank"].isna()][bcol].fillna("<NULL>").value_counts()
    r["brand_unmatched"] = {str(k): int(v) for k, v in um.items()}
    unmatched_all[tab] = r["brand_unmatched"]
    t = d[tc]
    has = t.notna() & (t.astype(str).str.strip() != "")
    r["text_nonempty"] = int(has.sum())
    r["text_empty_or_status_rows"] = int((~has).sum())
    ts = t[has].astype(str)
    ph = ts[ts.map(lambda s: bool(PLACE.match(s)))]
    r["placeholder_text"] = {"count": int(len(ph)), "values": {str(k): int(v) for k, v in ph.value_counts().head(8).items()}}
    r["short_text_le3"] = int((ts.str.len() <= 3).sum())
    r["mojibake"] = int(ts.map(lambda s: bool(MOJI.search(s))).astype(bool).sum())
    r["mojibake_examples"] = [s[:100] for s in ts[ts.map(lambda s: bool(MOJI.search(s)))].head(3)]
    r["qmark_runs"] = int(ts.map(lambda s: bool(QRUN.search(s))).astype(bool).sum())
    r["mostly_qmark"] = int(ts.map(lambda s: len(s) > 4 and s.count("?") / len(s) > 0.3).astype(bool).sum())
    r["email_in_text"] = int(ts.map(lambda s: bool(EMAIL.search(s))).astype(bool).sum())
    r["phone_in_text"] = int(ts.map(lambda s: bool(PHONE.search(s))).astype(bool).sum())
    r["phone_examples"] = [PHONE.search(s).group(0) for s in ts[ts.map(lambda s: bool(PHONE.search(s)))].head(3)]
    r["ai_phrase_hits"] = int(ts.map(lambda s: bool(AIPH.search(s))).astype(bool).sum())
    r["ellipsis_cutoff"] = int(ts.map(lambda s: s.rstrip().endswith(("...", "…"))).astype(bool).sum())
    r["len_median"] = float(ts.str.len().median()) if len(ts) else None
    # rating
    rc = [c for c in d.columns if str(c).startswith("Rating")]
    if rc:
        rt = pd.to_numeric(d.loc[has, rc[0]], errors="coerce")
        raw_nn = d.loc[has, rc[0]].notna()
        r["rating_null_among_text_rows"] = int(d.loc[has, rc[0]].isna().sum())
        r["rating_non_numeric"] = int((raw_nn & rt.isna()).astype(bool).sum())
        r["rating_out_of_1_5"] = int(((rt < 1) | (rt > 5)).astype(bool).sum())
        r["rating_dist"] = {str(k): int(v) for k, v in rt.value_counts().sort_index().items()}
    # dates
    dc = [c for c in d.columns if str(c) in ("Date", "Posted")]
    if dc:
        tags = collections.Counter(); fut = []; dts = []
        for v in d.loc[has, dc[0]]:
            dt, tg = parse_date(v); tags[tg] += 1
            if dt is not None:
                dts.append(dt)
                if dt > TODAY:
                    fut.append(str(v))
        r["date_formats"] = dict(tags)
        r["date_future"] = {"count": len(fut), "examples": fut[:5]}
        if dts:
            r["date_range"] = [str(min(dts))[:10], str(max(dts))[:10]]
        r["date_null_among_text_rows"] = int(d.loc[has, dc[0]].isna().sum())
    # links
    lc = [c for c in d.columns if "link" in str(c).lower()]
    lk = {}
    for c in lc:
        v = d.loc[has, c]
        s = v.dropna().astype(str)
        dom = collections.Counter(re.sub(r"^https?://(www\.)?", "", x).split("/")[0] for x in s)
        lk[str(c)] = {"null_among_text_rows": int(v.isna().sum()), "not_http": int((~s.str.startswith("http")).astype(bool).sum()),
                      "search_like": int(s.str.contains(r"/search|[?&](q|query|keyword)=|/results\?", regex=True).sum()),
                      "domains": dict(dom.most_common(6)),
                      "dup_among_nonnull": int(s.duplicated().sum()), "unique": int(s.nunique())}
    r["links"] = lk
    # reviewer pii
    for pc in ("Reviewer", "Comment author", "Commenter", "Author"):
        if pc in d.columns:
            r["person_name_col"] = {"col": pc, "nonnull_text_rows": int(d.loc[has, pc].notna().sum())}
    if "Location" in d.columns:
        r["location_nonnull"] = int(d.loc[has, "Location"].notna().sum())
    # duplicates
    sub = d[has].copy()
    sub["_n"] = sub[tc].map(norm)
    r["dup_exact_brand_text"] = int(sub.duplicated(subset=["Brand", tc]).sum())
    keycols = [c for c in d.columns if str(c) in ("Brand", "Product", "Rating", "Title", "Reviewer", "Date", "Comment author", "Commenter", "Post link", "Video link", "Comment type (comment/reply)")] + [tc]
    r["dup_strict_row"] = int(sub.duplicated(subset=keycols).sum())
    r["dup_near_norm_brand_text_len20"] = int(sub[sub["_n"].str.len() >= 20].duplicated(subset=["Brand", "_n"]).sum())
    r["dup_short_text_lt20_extra"] = int(sub[sub["_n"].str.len() < 20].duplicated(subset=["Brand", "_n"]).sum())
    r["top_repeated_texts"] = {k[:60]: int(v) for k, v in sub[tc].astype(str).value_counts().head(5).items() if v > 2}
    cl = [c for c in d.columns if str(c) in ("Comment link",)]
    if cl:
        s = sub[cl[0]].dropna().astype(str)
        r["comment_link_dups"] = int(s.duplicated().sum())
        if kind == "yt":
            r["yt_link_bad"] = int((~s.str.contains(r"watch\?v=[\w-]{11}&lc=")).astype(bool).sum())
        if kind == "ig":
            r["ig_link_bad"] = int((~s.str.contains(r"instagram\.com/(p|reel)/[\w-]+/c/\d+")).astype(bool).sum())
    # per brand counts
    r["per_brand_text_rows"] = {NAME.get(int(k), str(k)): int(v) for k, v in sub["_rank"].value_counts().sort_index().items()}
    r["rows_text_unmatched_brand"] = int(sub["_rank"].isna().sum())
    # overlap with ours
    if osrc:
        sub["_k"] = sub["_rank"].map(lambda x: "" if pd.isna(x) else str(int(x))) + "|" + osrc + "|" + sub["_n"]
        m = sub["_k"].isin(ours_keys)
        r["overlap_with_ours_rows"] = int(m.sum())
        r["overlap_unique_texts"] = int(sub.loc[m, "_k"].nunique())
        r["ours_rows_for_source"] = int(ours_nz[osrc])
        r["ours_keys_for_source"] = int(len(set(ours.loc[ours.source == osrc, "k"])))
        r["export_unique_keys"] = int(sub["_k"].nunique())
        r["export_keys_not_in_ours"] = int(len(set(sub["_k"]) - ours_keys))
        r["ours_keys_not_in_export"] = int(len(set(ours.loc[ours.source == osrc, "k"]) - set(sub["_k"])))
    # cross-source copies inside export
    all_tabs_text[tab] = set((sub["_rank"].fillna(0).astype(int).astype(str) + "|" + sub["_n"])[sub["_n"].str.len() >= 20])
    for i in sub.sample(min(len(sub), 3), random_state=7).index:
        samples.append({"tab": tab, "row": int(i) + 2, "brand": str(sub.at[i, "Brand"]),
                        "text": str(sub.at[i, tc])[:90],
                        "url": str(sub.at[i, [c for c in d.columns if "link" in str(c).lower()][0]]),
                        "all_links": {str(c): str(sub.at[i, c]) for c in lc}})
    res["tabs"][tab] = r

# cross-tab overlaps in export
names = list(all_tabs_text)
cross = {}
for i, a in enumerate(names):
    for b in names[i + 1:]:
        n = len(all_tabs_text[a] & all_tabs_text[b])
        if n:
            cross[f"{a} x {b}"] = n
res["cross_tab_shared_texts_ge20ch"] = cross

# off-topic tabs: row counts and overlap with in-scope tabs
for t in OFF:
    d = raw[t].dropna(how="all")
    tcol = [c for c in d.columns if "text" in str(c).lower()][0]
    s = d[tcol].dropna().astype(str)
    keys = set((d.loc[s.index, "Brand"].map(lambda b: ALIAS.get(str(b).strip(), 0)).astype(str)) + "|" + s.map(norm))
    ov = {k: len({x for x in keys if x in all_tabs_text[k]}) for k in all_tabs_text}
    res["off"][t] = {"rows": len(d), "text_rows": int(len(s)), "overlap_with_inscope_tabs": {k: v for k, v in ov.items() if v}}

# Flipkart status + coverage + audit: row counts
for t in ("Flipkart status", "Coverage by brand", "Brand summary", "Overview", "Audit"):
    res["sheets_nonempty_rows"] = res.get("sheets_nonempty_rows", {})
    res["sheets_nonempty_rows"][t] = int(raw[t].dropna(how="all").shape[0])

# extra unnamed columns in Flipkart
fk = raw["Flipkart"]
res["flipkart_extra_cols"] = {str(c): [str(x)[:80] for x in fk[c].dropna().head(5)] for c in fk.columns if str(c).startswith("Unnamed")}
bs = raw["Brand sites"]
res["brand_sites_repeat_flag"] = {str(k): int(v) for k, v in bs["Repeat flag"].value_counts(dropna=False).head(8).items()}

# our own file overview
res["ours"] = {"rows": len(ours), "by_source": {k: int(v) for k, v in ours_nz.items()},
               "amazon_rows": int(ours_nz["amazon_in"])}
res["samples"] = random.sample(samples, min(15, len(samples)))
json.dump(res, open(OUT, "w", encoding="utf-8"), indent=1, ensure_ascii=False, default=str)
print("ok", OUT)


