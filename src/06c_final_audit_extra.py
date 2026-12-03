"""Extra read-only checks for the final audit."""
import glob, json, re, sys
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")
import os\nROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
X = glob.glob(ROOT + r"\non  amazon*\export.xlsx")[0]
raw = pd.read_excel(X, sheet_name=None, header=0, dtype=object)
PLACE = {".", "..", "no review provided.", "?", "??", "???", "????", "-", "n/a", "na"}


def txt(tab, col):
    d = raw[tab]
    return d[d[col].notna() & (d[col].astype(str).str.strip() != "")]


bs = txt("Brand sites", "Review text")
t = bs["Review text"].astype(str).str.strip()
ph = t.str.lower().isin(PLACE)
pn = bs.apply(lambda r: str(r["Review text"]).strip().lower() == str(r["Product"]).strip().lower() or
              (r["Brand"] == "Nveda" and bool(re.match(r"nveda .*(tablets|pack of|complex)", str(r["Review text"]).strip(), re.I))), axis=1)
kc = ["Brand", "Product", "Rating", "Title", "Review text", "Reviewer", "Date"]
sd = bs.duplicated(subset=kc)
print("BS placeholder", int(ph.sum()), "product-name-as-text", int(pn.sum()), "strict dup", int(sd.sum()))
usable = bs[~ph & ~pn & ~sd]
print("BS usable (not placeholder/product-name/strict-dup):", len(usable), "by brand", usable["Brand"].value_counts().to_dict())
print("BS Nveda total", int((bs.Brand == "Nveda").sum()), "Nveda usable", int((usable.Brand == "Nveda").sum()))
dt = bs["Date"].astype(str)
print("BS dates: excel serial", int(dt.str.fullmatch(r"\d{5}").sum()), "datetime-like", int(dt.str.match(r"\d{4}-\d\d-\d\d").sum()), "other", int((~dt.str.fullmatch(r"\d{5}") & ~dt.str.match(r"\d{4}-\d\d-\d\d")).sum()))
print("BS serial by brand", bs[dt.str.fullmatch(r"\d{5}")]["Brand"].value_counts().to_dict())
print("BS Nveda dates before 2019:", int((bs[bs.Brand == "Nveda"]["Date"].astype(str).str[:4].isin(["2017", "2018"])).sum()))
fk = txt("Flipkart", "Review text")
perm = fk["Note"].astype(str).str.extract(r"(https://www\.flipkart\.com/reviews/\w+)")[0]
print("Flipkart rows with review permalink in Note:", int(perm.notna().sum()), "dup permalinks:", int(perm.dropna().duplicated().sum()))
print("Flipkart rating strings:", int(fk["Rating"].map(lambda x: isinstance(x, str)).sum()))
mg = txt("1mg", "Review text")
print("1mg rating as str:", int(mg["Rating"].map(lambda x: isinstance(x, str)).sum()))
hk = txt("HealthKart", "Review text")
print("HealthKart moji", int(hk["Review text"].astype(str).str.contains("Ã|â€|\ufffd").sum()))
yt = raw["YouTube"]
nb = yt[yt.Brand.isna()]
print("YT null-brand rows:", len(nb), "with text", int(nb["Comment text (exact, as posted)"].notna().sum()), nb.iloc[:2].to_dict("records") if len(nb) else "")
print("YT placeholder (blank text) rows by note:", yt[yt["Comment text (exact, as posted)"].isna()]["Note (truncated / no videos)"].astype(str).str[:40].value_counts().head(4).to_dict())
off = raw["Off-topic (not kneejoint)"]
print("Off-topic main sample sources:", off["Source"].value_counts().to_dict() if "Source" in off else "")
# future/ date sanity: Nykaa & 1mg, brand site max
for tab, col in (("Nykaa", "Date"), ("1mg", "Date"), ("Brand sites", "Date")):
    pass
bsd = pd.to_datetime(bs["Date"].astype(str).where(~dt.str.fullmatch(r"\d{5}"), None), errors="coerce", utc=True)
ser = pd.to_numeric(bs["Date"].astype(str).where(dt.str.fullmatch(r"\d{5}"), None), errors="coerce")
sd2 = pd.to_datetime(ser, unit="D", origin="1899-12-30")
print("BS dates max iso", bsd.max(), "serial max", sd2.max(), "serial min", sd2.min(), "future(>2026-12-03):", int((bsd.dt.tz_localize(None) > pd.Timestamp('2026-12-03')).sum() + (sd2 > pd.Timestamp('2026-12-03')).sum()))
# Overlap of brand-site keys with our brand_website incl. placeholder share
res = json.load(open(ROOT + r"\data\02_raw\final_audit_stats.json", encoding="utf-8"))
for s in res["samples"]:
    print("SAMPLE", s["tab"], "row", s["row"], s["brand"], "|", s["text"][:50].replace("\n", " "), "|", s["all_links"])
