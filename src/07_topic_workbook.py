"""Copy the submission workbook and add sheets Topics, Brand x Theme, Praise vs Complaint. Original stays untouched."""
from pathlib import Path
import pandas as pd
from openpyxl import load_workbook
from openpyxl.utils.dataframe import dataframe_to_rows

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/06_final_submission"
TOP = OUT / "topics"
THEMES = ["pain_relief", "mobility_walking", "side_effects_stomach", "taste_size_swallowing", "price_value",
          "delivery_packaging", "fake_quality_doubts", "doctor_science_trust", "ayurvedic_natural", "results_time"]

M = pd.read_csv(TOP / "brand_theme_matrix.csv")
S = pd.read_csv(TOP / "topics_summary.csv")


def wide(df, sent):
    x = df[(df.sentiment == sent) & (df.data_group == "buyer")]
    rows = []
    for (rk, br), g in x.groupby(["rank", "brand"]):
        r = {"rank": rk, "brand": br, "n": int(g.n.iloc[0]), "note": "thin (n<30)" if g.n.iloc[0] < 30 else ""}
        for t in THEMES:
            v = g[g.feature == f"theme:{t}"]
            r[t + " %"] = None if v.empty or not v.n.iloc[0] else round(100 * v.share.iloc[0], 1)
        rows.append(r)
    return pd.DataFrame(rows)


bt = wide(M, "all")
pc = wide(M, "praise").rename(columns={"n": "n_praise"}).merge(
    wide(M, "complaint").rename(columns={"n": "n_complaint"}), on=["rank", "brand"], how="outer", suffixes=(" praise", " complaint"))
pc["note"] = pc.apply(lambda r: "; ".join(x for x in [
    "praise thin (n<30)" if (r["n_praise"] != r["n_praise"] or r["n_praise"] < 30) else "",
    "complaint thin (n<30)" if (r["n_complaint"] != r["n_complaint"] or r["n_complaint"] < 30) else ""] if x), axis=1)
pc = pc[[c for c in pc.columns if not c.startswith("note")] + ["note"]]
pc.to_csv(TOP / "praise_vs_complaint_wide.csv", index=False, encoding="utf-8-sig")
bt.to_csv(TOP / "brand_theme_wide_buyer.csv", index=False, encoding="utf-8-sig")

wb = load_workbook(ROOT / "data/05_submission/Hapilage_Competitor_Research.xlsx")
for name, df in [("Topics", S), ("Brand x Theme", bt), ("Praise vs Complaint", pc)]:
    if name in wb.sheetnames:
        del wb[name]
    ws = wb.create_sheet(name)
    for r in dataframe_to_rows(df, index=False, header=True):
        ws.append(r)
    ws.freeze_panes = "A2"
wb.save(OUT / "Hapilage_Competitor_Research_with_topics.xlsx")
print(wb.sheetnames, len(bt), len(pc), len(S))
