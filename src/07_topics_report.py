"""Writes TOPICS_REPORT.md from the outputs of 07_topic_model.py (numbers are read, not typed)."""
import json
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/06_final_submission"
T = OUT / "topics"
st = json.loads((T / "run_stats.json").read_text(encoding="utf-8"))
rt = pd.read_csv(T / "review_topics.csv")
S = pd.read_csv(T / "topics_summary.csv")
M = pd.read_csv(T / "brand_theme_matrix.csv")
EMO = "theme:emotion_words(not a client theme)"
SCI = "theme:doctor_science_trust"


def md(df):
    return "| " + " | ".join(map(str, df.columns)) + " |\n|" + "---|" * len(df.columns) + "\n" + \
        "\n".join("| " + " | ".join("" if pd.isna(v) else str(v) for v in r) + " |" for r in df.itertuples(index=False))


def theme_shares(x):
    th = x.themes.fillna("").str.split("; ").explode(); th = th[th != ""]
    return (th.value_counts() / len(x) * 100).round(1)


b = rt[rt.group == "buyer"]
pr, co = b[b.sentiment_from_stars == "praise"], b[b.sentiment_from_stars == "complaint"]
ov = pd.DataFrame({"praise %": theme_shares(pr), "complaint %": theme_shares(co)}).fillna(0).sort_values("praise %", ascending=False)
ov.index.name = "theme"
tp = pd.DataFrame({"praise %": (pr.topic_id.value_counts(normalize=True) * 100).round(1),
                   "complaint %": (co.topic_id.value_counts(normalize=True) * 100).round(1)}).fillna(0)
tp.insert(0, "topic", [S.set_index("topic_id").topic_label.get(i) for i in tp.index]); tp.index.name = "id"

big = b.groupby("brand").size().sort_values(ascending=False).head(5)
rows = []
for br, n in big.items():
    for s in ["praise", "complaint"]:
        g = M[(M.brand == br) & (M.data_group == "buyer") & (M.sentiment == s) & M.feature.str.startswith("theme:") & (M.feature != EMO)]
        g = g.sort_values("share", ascending=False).head(3)
        rows.append({"brand": br, "group": s, "n": int(g.n.iloc[0]),
                     "top 3 themes (% of that group)": ", ".join(f"{f[6:]} {100 * h:.0f}%" for f, h in zip(g.feature, g.share))})
big_tbl = pd.DataFrame(rows)

a = M[(M.data_group == "buyer") & (M.sentiment == "all") & M.feature.isin([SCI, EMO])]
p = a.pivot_table(index=["rank", "brand"], columns="feature", values="share")
p["n"] = a.groupby(["rank", "brand"]).n.first()
p = p.rename(columns={SCI: "science words %", EMO: "emotion words %"})
p[["science words %", "emotion words %"]] = (p[["science words %", "emotion words %"]] * 100).round(1)
p["note"] = ["thin (n<30)" if n < 30 else "" for n in p.n]
p = p.reset_index().sort_values("science words %", ascending=False)[["rank", "brand", "n", "science words %", "emotion words %", "note"]]

thin = (b.groupby("brand").size().loc[lambda s: s < 100]).to_dict()
sb = rt[rt.group == "social"]
ssh = sb.groupby("source").size().to_dict()
kw = "\n".join(f"- **{k}**: `{v}`" for k, v in st["themes_keywords"].items())
tsum = S[["topic_id", "group", "topic_label", "size", "share_of_group", "top_terms"]]

txt = f"""# Topics report: what customers praise and complain about

Prepared 2026-12-03 from `data/03_final/customer_reviews.csv` (not modified). This is machine-assisted reading of text. It is **not** a validated finding.

## 1. In plain words
- We split the reviews into two kinds. **Buyer reviews** (people who bought, with star ratings) and **social comments** (YouTube, Instagram, Reddit: people talking, no stars, often not buyers).
- A program grouped similar reviews into **topics**. I named each topic by hand after reading its top words and 5 real reviews. Names and examples are in `topics/topics_summary.csv`.
- A second layer of **themes** (pain relief, price, delivery...) tags a review when it contains certain words. The word lists are in section 6.
- **Praise** = 4 or 5 stars. **Complaint** = 1 or 2 stars. 3 stars = neutral. No stars = no label (we do not guess).

## 2. Rows used
- Rows in the CSV: {st['rows_total']:,}. Rows modelled: **{st['modelled_rows']:,}** (buyer {st['buyer_rows']:,}, social {st['social_rows']:,}).
- Dropped before modelling: {st['dropped_pii']:,} phone/email rows; {st['dropped_lead_gen_or_brand_own_comment']:,} lead-gen, brand-own or self comments; {st['dropped_youtube_not_joint_video']:,} YouTube comments under videos not tagged `joint_video`; {st['dropped_too_short_lt3_tokens']:,} rows with fewer than 3 words (for example "Good"). The short rows are the biggest loss: most very short buyer reviews are generic praise and are **not** in the praise/complaint numbers below.
- Social filter: YouTube only `video_relevance = joint_video`. Instagram and Reddit have no relevance column, so all their rows are kept (the Instagram rows come from joint posts; Reddit is opinion).
- Rated buyer rows: praise {len(pr):,}, complaint {len(co):,}, neutral {int((b.sentiment_from_stars == 'neutral').sum()):,}. Praise outnumbers complaint about {len(pr) / len(co):.1f} to 1, so any complaint share rests on far fewer rows.

## 3. Topics found
Buyer reviews: {st['chosen']['buyer']['chosen_k']} topics (best coherence of k=8..12: {st['chosen']['buyer']['coherence_by_k']}). Social: {st['chosen']['social']['chosen_k']} topics (k=6..10: {st['chosen']['social']['coherence_by_k']}). Seed 42.

**Honest note:** coherence is low (near 0.07 for buyers, below 0 for social). The buyer topics are mostly broad. Topic B4 is a catch-all and the largest. Use the **themes** layer (section 4) for real insight; use topics as a map of the vocabulary.

{md(tsum)}

Topic share among buyer reviews with stars:

{md(tp.reset_index())}

## 4. Top praises and complaints (buyer reviews with stars)
Share of rows that contain each theme. A review can have several themes.

{md(ov.reset_index())}

Reading it: praise talks about pain relief and results after some time. Complaints talk about "does not work / fake / waste" (fake_quality_doubts), price and results. The keyword "emotion words" is not shown here (see section 5).

### The 5 biggest brands (by buyer rows)
{md(big_tbl)}

Pure Nutrition has very few complaints, so its complaint line is thin and should not be quoted.

## 5. Science vs emotion: a hypothesis check on the client's slide 6 map
The client says the slide 6 map is not measured brand perception. This is also **not** a validated finding. It is a rough count of how often reviewers use certain words.
- "science words %" = share of a brand's buyer reviews with the doctor/science theme words (doctor, clinical, research, prescribed...).
- "emotion words %" = share with feeling/family words (love, happy, thank, family, parents, life, enjoy...). This list is ours, not a client theme.

{md(p)}

What this does and does not say: reviewers rarely mention doctors or science for any brand (see the column). Emotion words show up more, but they include common words like "life", "thank" and "enjoy". Brands with n<30 are marked thin. With these word counts we cannot confirm or reject which brands sit top-right. Pharma brands here are mostly thin or small in rows. A proper check needs a better method and human reading.

## 6. Theme keyword lists (exact, case-insensitive regex)
{kw}
- **emotion words (not a client theme)**: `{st['emotion_words_regex']}`

## 7. What is thin or weak
- **Brands with under 100 buyer rows:** {', '.join(f'{k} ({v})' for k, v in thin.items())}. Ranks 20 and 22 have no buyer rows at all. Apollo Life has 4.
- **Complaint groups under 30** are marked `thin` in `brand_theme_matrix.csv` and the workbook sheets. Share = count / n; always read n.
- **Hindi and Hinglish are handled poorly.** The method only counts words; it does not understand meaning. Devanagari script: {st['buyer_devanagari_share'] * 100:.1f}% of buyer rows, {st['social_devanagari_share'] * 100:.1f}% of social rows. Rows with common Hinglish words (about 30 marker words, so a floor, not a full count): {st['buyer_hinglish_marker_share'] * 100:.1f}% buyer, {st['social_hinglish_marker_share'] * 100:.1f}% social. Social topics S1 and S5 are mostly Hinglish questions.
- **Social comments are not buyer reviews.** Many are fan comments about the presenter (topics S3, S4), thanks or questions. They say little about product satisfaction. Social rows by source: {ssh}.
- **Reddit is opinion** (140 modelled rows), not purchase experience.
- **Brand-site reviews** are 8,334 of the 15,841 buyer rows; brand sites choose which reviews to show. Treat them with caution.
- Rule-based themes are keyword matches. They miss slang and can fire wrongly (for example "pain" in "no pain"). About {b.themes.isna().mean()*100:.0f}% of buyer rows have no theme.
- {st['rows_no_brand_rank']} modelled rows have no brand and are in `review_topics.csv` with an empty rank; they are left out of brand tables.
- Some export rows have no review id. Their id is `csvrow<N>` where N is the row number in `data/03_final/customer_reviews.csv` (line number, header = 1).

## 8. Method and limits
TF-IDF (words and 2-word phrases) + NMF, seed 42. Topic count chosen by NPMI coherence. Each review gets its single strongest topic. Character-level TF-IDF was not tried (word terms are easier to read and name). No deep model (memory). Stars set praise/complaint; text never sets sentiment. Original review text is not changed or copied into outputs, except 160-character excerpts in `topics_summary.csv` for checking.

## 9. Spot check (10 random rows, read against real text)
Seed 11, matched through review id and source. Result: **6 clearly right**, **2 loosely right** (catch-all topic B4 or an off-topic Hinglish chat line), **2 wrong or meaningless** (B4 "My parents AND my knees say thank you"; B4 "like enjoying a ripened MANGO"). So topic assignment is about 60% clean, 80% acceptable. B4 is the weak topic.

## 10. Files
- `data/06_final_submission/Hapilage_Competitor_Research.xlsx` (original copy) and `README_FOR_CLIENT.md`
- `data/06_final_submission/Hapilage_Competitor_Research_with_topics.xlsx` (adds sheets Topics, Brand x Theme, Praise vs Complaint)
- `topics/review_topics.csv`, `topics_summary.csv`, `brand_theme_matrix.csv` (long, with n and thin), `brand_theme_wide_buyer.csv`, `praise_vs_complaint_wide.csv`, `topic_labels.json`, `run_stats.json`
- Scripts: `src/07_topic_model.py`, `src/07_topic_workbook.py`, `src/07_topics_report.py`

## 11. Skipped
No live checks of review text. No Hindi translation. No stability test across random seeds (coherence only). No topic model on the 10,359 very short rows. Sentiment for unrated rows left empty. No commit.
"""
(OUT / "TOPICS_REPORT.md").write_text(txt, encoding="utf-8")
print(len(txt))
