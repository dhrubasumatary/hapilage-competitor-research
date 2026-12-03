"""Question 2: topics, themes, praise vs complaint per brand.

Reads data/03_final/customer_reviews.csv (never modifies it). Writes to data/06_final_submission/.
Method: word TF-IDF + NMF (random_state=42), k picked by NPMI coherence over k=8..12.
Topic names are written by hand after reading top terms + examples: data/06_final_submission/topics/topic_labels.json
(first run writes topics_summary without names; fill labels, rerun).
Rerunnable. Light on memory (no deep models).
shortcut: Hindi/Hinglish is not understood, only tokenised as words; upgrade = multilingual model.
"""
import json, re, sys
from pathlib import Path
import numpy as np, pandas as pd
from sklearn.decomposition import NMF
from sklearn.feature_extraction.text import TfidfVectorizer, CountVectorizer, ENGLISH_STOP_WORDS

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "data/03_final/customer_reviews.csv"
OUT = ROOT / "data/06_final_submission"
TOP = OUT / "topics"
SEED = 42
BUYER = ["amazon_in", "flipkart", "tata_1mg", "brand_website", "healthkart", "pharmeasy", "nykaa", "apollo_247"]
SOCIAL = ["youtube_comments", "instagram_comments", "reddit"]
THIN_N = 30

# ---- client themes: keyword regexes (printed into the report) ----
THEMES = {
    "pain_relief": r"\bpain\w*|\bache\w*|\bdard\b|\brelief\b|\brelieve\w*|\bsore\w*|\binflam\w*|\bswelling\b|\bstiff\w*|\bcramp\w*|\bhurt\w*",
    "mobility_walking": r"\bwalk\w*|\bmobil\w*|\bclimb\w*|\bstairs?\b|\bmovement\b|\bflexib\w*|\bbend\w*|\bsquat\w*|\bjog\w*|\brunn?ing\b|\bchalna\b|\bchal\s?pa\w*|\bsitting\b|\bstanding\b",
    "side_effects_stomach": r"\bside\s?effects?\b|\bstomach\w*|\bgas\b|\bacidity\b|\bnausea\w*|\bvomit\w*|\bloose\s?motion\w*|\bdiarrh\w*|\bconstipat\w*|\brash\w*|\ballerg\w*|\bheadache\w*|\bburning\b|\bbloat\w*|\bindigestion\b|\bpet\s?(me|mein)\b",
    "taste_size_swallowing": r"\btaste\w*|\bsmell\w*|\bflavou?r\w*|\bbitter\b|\bswallow\w*|\bbig\s(tablet|pill|capsule|size)s?\b|\btablet\s?size\b|\bhuge\b|\bhard to\b|\bpowder\b|\bsachet\b|\bcapsules?\s(are|is)\s(big|large)",
    "price_value": r"\bprice\w*|\bcost\w*|\bexpensive\b|\bcheap\w*|\bvalue\b|\bworth\b|\bmoney\b|\baffordab\w*|\bdiscount\w*|\boffer\b|\bpaisa\b|\bmehng\w*|\bsasta\b|\bsasti\b",
    "delivery_packaging": r"\bdeliver\w*|\bpack(ag|ing|et)\w*|\bshipp\w*|\bcourier\b|\bdamaged\b|\bleak\w*|\bseal\w*|\bbox\b|\bbottle\b|\barrived\b|\bdispatch\w*|\bpacked\b",
    "fake_quality_doubts": r"\bfake\b|\bduplicate\b|\bcounterfeit\b|\bfraud\b|\bscam\b|\bcheat\w*|\bexpired?\b|\bexpiry\b|\bspurious\b|\bnot genuine\b|\bnot original\b|\bwaste\b|\bno (effect|result|use|benefit)s?\b|\bnot (working|effective|worth)\b|\bdoesn'?t work\b|\bdidn'?t work\b|\b(poor|bad|low|worst|cheap|inferior) quality\b|\bquality\s(is\s)?(not|bad|poor|worst)\b|\bbogus\b|\bno improvement\b|\bphayda\b|\bfayda\b",
    "doctor_science_trust": r"\bdoctors?\b|\bdr\.?\b|\bortho\w*|\bclinical\w*|\bstud(y|ies)\b|\bresearch\w*|\bscien\w*|\bprescri\w*|\bphysician\w*|\bphysio\w*|\bcertified\b|\blab[- ]tested\b|\bfda\b|\bgmp\b|\bevidence\b|\bproven\b|\bdawai\b|\bdawa\b",
    "ayurvedic_natural": r"\bayurved\w*|\bherbal\b|\bnatural\w*|\bchemical\s?free\b|\borganic\b|\bplant\b|\bpure\b|\bashwagandha\b|\bshallaki\b|\bboswellia\b|\bguggul\w*|\bhaldi\b|\bturmeric\b|\bcurcumin\b|\bsupplements?\s(is|are)\s(natural)\b|\bdesi\b|\bhimalaya\b|\bpatanjali\b",
    "results_time": r"\b(\d+|one|two|three|four|five|six|a few|few|couple of)\s*\+?\s*(days?|weeks?|months?|din|hafte?|mahine?)\b|\bafter\s+(using|taking|a|few)\b|\bwithin\s+(a\s)?(week|month|days)\b",
}
THEME_RX = {k: re.compile(v, re.I) for k, v in THEMES.items()}
# Not a client theme: used only for the science-vs-emotion hypothesis check.
EMOTION_WORDS = (r"\blove\w*|\bhappy\b|\bhappiness\b|\bthank\w*|\bblessed?\b|\bgod\b|\bfamily\b|\bmom\b|\bmother\b|\bdad\b|\bfather\b|\bparents?\b|"
                 r"\bgrand(ma|pa|mother|father)\b|\bamma\b|\bpapa\b|\bmummy\b|\bgift\w*|\bconfiden\w*|\benjoy\w*|\bgrateful\b|\bamazing\b|\bwonderful\b|\bmiracle\b|\bhope\w*|\blife\b|\bindependen\w*|\bjoy\w*")
EMOTION_RX = re.compile(EMOTION_WORDS, re.I)
HINGLISH = set("hai hain nahi nahin bahut bohot accha achha acha dard ghutne ghutna kaam mujhe mera meri aur ke ko kya liya liye lekin par mein me se tha thi hum aap ji bhi toh to karta karte kar kaafi bilkul dawai dawa fayda phayda use karo lo".split())
HINGLISH_MARK = HINGLISH - {"me", "to", "use", "par", "se", "ke", "ko", "lo", "ji", "hum", "aap", "aur", "tha"}  # drop words that are also English
DEVA = re.compile(r"[\u0900-\u097F]")
TOKEN = re.compile(r"[a-z\u0900-\u097F][a-z\u0900-\u097F']+")

STOP = set(ENGLISH_STOP_WORDS) | set("hai hain ho hu hoon ka ki ke ko se me mein ye yeh wo woh bhi aur par pe nahi nahin tha thi the product products really very good great nice just use used using also get got one will would can could".split())


def load():
    cols = ["rank", "brand", "source", "review_id", "rating", "text", "video_relevance", "row_tags", "pii_in_text", "text_quality"]
    d = pd.read_csv(SRC, usecols=cols, dtype=str, keep_default_na=False, na_values=[""])
    # some export rows have no review_id: use the CSV row number so every row stays traceable
    d["review_id"] = d["review_id"].where(d["review_id"].notna(), "csvrow" + (d.index + 2).astype(str))
    d["rating_num"] = pd.to_numeric(d["rating"], errors="coerce")
    return d


def norm_tokens(t):
    return TOKEN.findall(t.lower())


def lang_flags(t):
    letters = [c for c in t if c.isalpha()]
    deva = len(DEVA.findall(t))
    toks = norm_tokens(t)
    hing = sum(1 for w in toks if w in HINGLISH_MARK)
    return (deva > 0.3 * max(1, len(letters)), hing >= 2 or (len(toks) > 0 and hing / len(toks) >= 0.2))


def select(d, stats):
    stats["rows_total"] = len(d)
    d = d[d["source"].isin(BUYER + SOCIAL)].copy()
    d = d[d["text"].notna()]
    stats["rows_with_text"] = len(d)
    pii = d["pii_in_text"].notna()
    stats["dropped_pii"] = int(pii.sum()); d = d[~pii]
    tags = d["row_tags"].fillna("")
    brandch = tags.str.contains("lead_gen|self_comment|brand_channel")
    stats["dropped_lead_gen_or_brand_own_comment"] = int(brandch.sum()); d = d[~brandch]
    d["group"] = np.where(d["source"].isin(BUYER), "buyer", "social")
    yt_other = (d["source"] == "youtube_comments") & (d["video_relevance"] != "joint_video")
    stats["dropped_youtube_not_joint_video"] = int(yt_other.sum()); d = d[~yt_other]
    d["ntok"] = d["text"].map(lambda t: len(norm_tokens(t)))
    short = d["ntok"] < 3
    stats["dropped_too_short_lt3_tokens"] = int(short.sum())
    d = d[~short].copy()
    d["is_deva"], d["is_hinglish"] = zip(*d["text"].map(lang_flags))
    return d.reset_index(drop=True)


def npmi_coherence(top_idx, B):
    """B: binary doc-term csc matrix. Mean NPMI over term pairs of each topic's top terms."""
    n = B.shape[0]; df = np.asarray(B.sum(0)).ravel()
    out = []
    for idx in top_idx:
        sub = B[:, idx]; co = (sub.T @ sub).toarray(); s = []
        for i in range(len(idx)):
            for j in range(i + 1, len(idx)):
                p_ij = co[i, j] / n; p_i = df[idx[i]] / n; p_j = df[idx[j]] / n
                if p_ij == 0: s.append(-1.0); continue
                s.append(np.log(p_ij / (p_i * p_j)) / -np.log(p_ij))
        out.append(float(np.mean(s)))
    return out


def fit_topics(texts, ks):
    vec = TfidfVectorizer(token_pattern=TOKEN.pattern, lowercase=True, stop_words=sorted(STOP), ngram_range=(1, 2),
                          min_df=8, max_df=0.5, max_features=20000, sublinear_tf=True)
    X = vec.fit_transform(texts); terms = np.array(vec.get_feature_names_out())
    B = (X > 0).astype(np.float32).tocsc()
    res = {}
    for k in ks:
        m = NMF(n_components=k, init="nndsvda", random_state=SEED, max_iter=300, tol=1e-3)
        W = m.fit_transform(X); H = m.components_
        top = [np.argsort(-h)[:10] for h in H]
        coh = npmi_coherence(top, B)
        res[k] = dict(model=m, W=W, H=H, top=top, coh=coh, mean=float(np.mean(coh)))
        print(f"  k={k} mean NPMI={res[k]['mean']:.4f}", flush=True)
    return vec, X, terms, res


def model_group(d, name, ks, labels):
    sub = d[d["group"] == name].reset_index(drop=True)
    print(f"[{name}] rows={len(sub)}", flush=True)
    vec, X, terms, res = fit_topics(sub["text"].tolist(), ks)
    best = max(res, key=lambda k: res[k]["mean"])
    r = res[best]; W = r["W"]
    print(f"  chosen k={best}", flush=True)
    has = W.sum(1) > 0
    tid = np.where(has, W.argmax(1), -1)
    sub["topic_local"] = tid
    sub["topic_id"] = [f"{name[0].upper()}{t + 1}" if t >= 0 else f"{name[0].upper()}0" for t in tid]
    rows = []
    for t in range(best):
        mask = tid == t
        order = np.argsort(-(W[:, t] * mask))[:5]
        ex = sub.iloc[order]
        tid_s = f"{name[0].upper()}{t + 1}"
        rows.append(dict(topic_id=tid_s, group=name, topic_label=labels.get(tid_s, "(unlabelled)"),
                         top_terms="; ".join(terms[r["top"][t]]), size=int(mask.sum()),
                         share_of_group=round(mask.sum() / len(sub), 4), npmi_coherence=round(r["coh"][t], 4),
                         example_review_ids=" | ".join(ex["review_id"]),
                         example_sources=" | ".join(ex["source"]),
                         example_excerpts=" || ".join(s[:160].replace("\n", " ") for s in ex["text"])))
    rows.append(dict(topic_id=f"{name[0].upper()}0", group=name, topic_label="no topic (no model vocabulary in text)",
                     top_terms="", size=int((tid < 0).sum()), share_of_group=round((tid < 0).mean(), 4)))
    cmp = {int(k): round(v["mean"], 4) for k, v in res.items()}
    sub["topic_label"] = sub["topic_id"].map({x["topic_id"]: x["topic_label"] for x in rows})
    return sub, pd.DataFrame(rows), dict(chosen_k=best, coherence_by_k=cmp)


def themes_of(t):
    return [k for k, rx in THEME_RX.items() if rx.search(t)]


def main():
    TOP.mkdir(parents=True, exist_ok=True)
    stats = {}
    d = select(load(), stats)
    stats["modelled_rows"] = len(d)
    lab_path = TOP / "topic_labels.json"
    labels = json.loads(lab_path.read_text(encoding="utf-8-sig")) if lab_path.exists() else {}

    a, sa, ca = model_group(d, "buyer", range(8, 13), labels)
    b, sb, cb = model_group(d, "social", range(6, 11), labels)
    m = pd.concat([a, b], ignore_index=True)
    m["theme_list"] = m["text"].map(themes_of)
    m["themes"] = m["theme_list"].map("; ".join)
    m["emotion_word"] = m["text"].map(lambda t: bool(EMOTION_RX.search(t)))
    m["sentiment_from_stars"] = np.select([m.rating_num >= 4, m.rating_num <= 2, m.rating_num == 3],
                                          ["praise", "complaint", "neutral"], default="")
    m.loc[m.rating_num.isna(), "sentiment_from_stars"] = ""
    m["rank"] = pd.to_numeric(m["rank"], errors="coerce").astype("Int64")

    cols = ["review_id", "rank", "brand", "source", "group", "topic_id", "topic_label", "themes", "sentiment_from_stars"]
    m[cols].to_csv(TOP / "review_topics.csv", index=False, encoding="utf-8-sig")
    pd.concat([sa, sb]).to_csv(TOP / "topics_summary.csv", index=False, encoding="utf-8-sig")

    # ---- brand x theme / topic matrix (long) ----
    recs = []
    mm = m[m["rank"].notna()]
    for (rk, br, grp), g in mm.groupby(["rank", "brand", "group"]):
        for sent, gs in [("all", g), ("praise", g[g.sentiment_from_stars == "praise"]),
                         ("complaint", g[g.sentiment_from_stars == "complaint"])]:
            n = len(gs)
            if sent != "all" and grp == "social": continue
            feats = {f"theme:{t}": gs["theme_list"].map(lambda l, t=t: t in l).sum() for t in THEMES}
            feats["theme:emotion_words(not a client theme)"] = int(gs["emotion_word"].sum())
            for tid, c in gs["topic_id"].value_counts().items():
                feats[f"topic:{tid} {gs[gs.topic_id == tid].topic_label.iloc[0]}"] = int(c)
            for f, c in feats.items():
                recs.append(dict(rank=int(rk), brand=br, data_group=grp, sentiment=sent, feature=f, count=int(c), n=n,
                                 share=round(c / n, 4) if n else None, thin="thin" if n < THIN_N else ""))
    pd.DataFrame(recs).to_csv(TOP / "brand_theme_matrix.csv", index=False, encoding="utf-8-sig")

    stats.update(chosen=dict(buyer=ca, social=cb))
    for g in ("buyer", "social"):
        x = m[m.group == g]
        stats[f"{g}_rows"] = len(x)
        stats[f"{g}_devanagari_share"] = round(float(x.is_deva.mean()), 4)
        stats[f"{g}_hinglish_marker_share"] = round(float(x.is_hinglish.mean()), 4)
        stats[f"{g}_rated_rows"] = int(x.rating_num.notna().sum())
        stats[f"{g}_sentiment_counts"] = x.sentiment_from_stars.replace("", "unrated").value_counts().to_dict()
    stats["rows_no_brand_rank"] = int(m["rank"].isna().sum())
    stats["theme_counts_buyer"] = {t: int(m[m.group == "buyer"].theme_list.map(lambda l, t=t: t in l).sum()) for t in THEMES}
    stats["theme_counts_social"] = {t: int(m[m.group == "social"].theme_list.map(lambda l, t=t: t in l).sum()) for t in THEMES}
    stats["themes_keywords"] = THEMES
    stats["emotion_words_regex"] = EMOTION_WORDS
    stats["hinglish_marker_words"] = sorted(HINGLISH_MARK)
    (TOP / "run_stats.json").write_text(json.dumps(stats, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: v for k, v in stats.items() if k not in ("themes_keywords", "emotion_words_regex")}, indent=1)[:3000])


if __name__ == "__main__":
    main()
