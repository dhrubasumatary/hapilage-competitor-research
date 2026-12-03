"""Amazon round 5: new listings, zero re-check, video-artifact fix, report. Reuses src/03_amazon_bulk.py (Chrome, filters, do_reviews).
One headed Chrome, one page at a time, no Apify.
  discover [rank ...]  search amazon.in per brand (6 query groups x name spellings) + brand store page; keep joint listings of that brand not yet known;
                       drop (and log) listings whose first-page review ids are all already in our rows (shared pool); re-check the 0-written listings.
                       Resumable: data/01_urls/amazon_round5_discovery.json. New listings go to config/flagships.json amazon_listings (found_round 5).
  reviews              pull all written reviews of the new listings with all filters (bulk do_reviews, heartbeat after every page, resumable)
  fix                  find rows whose text is only a video-player label, re-read the body live, set text null when no text remains
  report               data/02_raw/reviews/amazon_round5_report.json
"""
import json
import os
import random
import re
import sys
import time
from pathlib import Path

os.environ.setdefault("AMAZON_HEADED", "1")
import importlib.util

ROOT = Path(__file__).resolve().parent.parent
s = importlib.util.spec_from_file_location("bulk", ROOT / "src" / "03_amazon_bulk.py")
bulk = importlib.util.module_from_spec(s)
s.loader.exec_module(bulk)
rv, REV, CFG = bulk.rv, bulk.REV, bulk.CFG
DISC = ROOT / "data" / "01_urls" / "amazon_round5_discovery.json"
REPORT = REV / "amazon_round5_report.json"
BEFORE = REV / "amazon_round5_before.json"
TERMS = ["knee pain", "joint", "glucosamine", "chondroitin boswellia", "collagen type 2 uc-ii", "cartilage msm turmeric joint"]
EXTRA_WORDS = {15: ["apollo"], 18: ["durajoint", "dura joint", "abbott"], 22: ["cartioflex", "cartio flex", "mrl"]}
EXTRA_QUERIES = {15: ["apollo life joint", "apollo pharmacy glucosamine", "apollo life knee", "apollo life cartilage"],
                 18: ["abbott durajoint", "durajoint", "dura joint tablet", "abbott glucosamine"],
                 22: ["mrl cartioflex", "cartioflex", "cartio flex", "mrl pharma glucosamine"]}
TOPICAL = re.compile(r"\b(cream|oil|gel|spray|patch|patches|balm|roll[- ]?on|ointment|massager|lotion|combo|belt|brace|support band|wrap)\b", re.I)
ARTIFACT = re.compile(r"^\s*(click to play video|video player is loading\.?|play video|\d+:\d+|this is a modal window\.?)\s*$", re.I | re.M)


def rows_of(rank):
    b = bulk.brands()[rank]
    f = REV / f'{rank:02d}_{b["slug"]}__amazon_in.jsonl'
    return f, ([json.loads(l) for l in f.read_text(encoding="utf-8").splitlines()] if f.exists() else [])


def block(pg, st):
    if st in ("captcha", "signin_wall"):
        bulk.heartbeat("captcha_needs_owner" if st == "captcha" else "signin_wall", note=f"discovery {st}")
        if st == "captcha":
            pg.bring_to_front()
            for _ in range(40):  # 10 min, 15 s polls, then give up on this page
                time.sleep(15)
                if rv.page_state(pg) == "ok":
                    return True
        return False
    return True


def discover(ranks):
    B, W = bulk.brands(), bulk.brand_words()
    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    L = cfg["amazon_listings"]
    dropped_known = {d["asin"] for d in cfg.get("amazon_listings_dropped", [])}
    known = {x["asin"] for v in L.values() for x in v}
    D = json.loads(DISC.read_text(encoding="utf-8")) if DISC.exists() else {"brands_done": [], "new": [], "dropped": [], "zero_recheck": [], "searches": {}}
    if not BEFORE.exists():
        before = {}
        for r in B:
            _, rows = rows_of(r)
            for row in rows:
                before[row.get("asin")] = before.get(row.get("asin"), 0) + 1
        BEFORE.write_text(json.dumps(before), encoding="utf-8")
    with bulk.Chrome() as c:
        pg = c.pg
        if "zero" not in D.get("phase_done", []):
            for rank, ls in L.items():
                for x in ls:
                    if x["amazon_written_count"] != 0 or any(z["asin"] == x["asin"] for z in D["zero_recheck"]):
                        continue
                    w, r, st, title = bulk.written_count(pg, x["asin"])
                    n_on_page = len(rv.parse_reviews(pg)) if st == "ok" else None
                    body = pg.evaluate("() => document.body.innerText.toLowerCase()") if st == "ok" else ""
                    no_text = bool(re.search(r"no customer reviews|no reviews|0 global ratings|no global ratings", body))
                    rec = {"rank": int(rank), "asin": x["asin"], "before_written": 0, "read_now_written": w, "read_now_ratings": r,
                           "reviews_on_page": n_on_page, "page_says_no_reviews": no_text, "state": st,
                           "confirmed_zero": st == "ok" and (w in (0, None)) and n_on_page == 0}
                    if st == "ok" and n_on_page:
                        x["amazon_written_count"] = max(w or 0, n_on_page)
                        rec["note"] = "reviews found on page: written count corrected, listing will be pulled"
                    D["zero_recheck"].append(rec)
                    DISC.write_text(json.dumps(D, indent=1), encoding="utf-8")
                    time.sleep(random.uniform(2, 4))
            CFG.write_text(json.dumps(cfg, indent=1, ensure_ascii=False), encoding="utf-8")
            D.setdefault("phase_done", []).append("zero")
        for rank in ranks:
            if rank in D["brands_done"]:
                continue
            name = re.sub(r"\s*-\s*", " ", B[rank]["name"])
            words = [w.lower() for w in W[rank] + EXTRA_WORDS.get(rank, [])]
            queries = [f"{name} {t}" for t in TERMS] + EXTRA_QUERIES.get(rank, [])
            if words[0] not in name.lower():
                queries.append(f"{words[0]} joint")
            _, own = rows_of(rank)
            known_ids = {r["review_id"] for r in own}
            cand = {}
            for q in queries:
                pg.goto("https://www.amazon.in/s?k=" + q.replace(" ", "+").replace("&", "%26"), wait_until="domcontentloaded", timeout=60000)
                pg.wait_for_timeout(1800)
                st = rv.page_state(pg)
                if st != "ok" and not block(pg, st):
                    D["searches"][f"{rank}|{q}"] = {"state": st}
                    continue
                hits = pg.evaluate("""() => Array.from(document.querySelectorAll('[data-asin]')).filter(e => e.dataset.asin && e.querySelector('h2'))
                                     .map(e => ({asin: e.dataset.asin, title: e.querySelector('h2').innerText}))""")
                D["searches"][f"{rank}|{q}"] = {"state": "ok", "results": len(hits)}
                for h in hits:
                    t = h["title"].lower()
                    if any(w in t for w in words) and bulk.JOINT.search(h["title"]):
                        cand.setdefault(h["asin"], {"title": h["title"], "found_by": q})
                time.sleep(random.uniform(2, 4))
            # store page + other formats of the flagship
            fl = next((x["asin"] for x in L.get(str(rank), []) if x["role"] == "flagship"), None)
            if fl:
                try:
                    pg.goto(f"https://www.amazon.in/dp/{fl}", wait_until="domcontentloaded", timeout=60000)
                    pg.wait_for_timeout(2000)
                    store = pg.evaluate("() => { const a = document.querySelector('#bylineInfo'); return a ? a.href : null }")
                    variants = pg.evaluate("""() => Array.from(new Set(Array.from(document.querySelectorAll('#twister a[href*="/dp/"], #twister_feature_div a[href*="/dp/"], #variation_size_name a, [data-dp-url]'))
                                              .map(a => ((a.href || a.dataset.dpUrl || '').match(/\\/dp\\/([A-Z0-9]{10})/) || [])[1]).filter(Boolean)))""")
                    for a in variants:
                        cand.setdefault(a, {"title": None, "found_by": f"other formats of {fl}"})
                    if store and "/stores/" in store:
                        pg.goto(store, wait_until="domcontentloaded", timeout=60000)
                        pg.wait_for_timeout(3000)
                        for a in pg.evaluate("() => Array.from(new Set(Array.from(document.querySelectorAll('a[href*=\"/dp/\"]')).map(a => (a.href.match(/\\/dp\\/([A-Z0-9]{10})/) || [])[1]).filter(Boolean)))"):
                            cand.setdefault(a, {"title": None, "found_by": f"brand store {store[:80]}"})
                    D["searches"][f"{rank}|store_and_variants"] = {"store": store, "variants": variants}
                except Exception as e:
                    D["searches"][f"{rank}|store_and_variants"] = {"state": f"failed: {type(e).__name__}"}
            for asin, info in cand.items():
                if asin in known:
                    continue
                pt = info["title"]
                if pt and (TOPICAL.search(pt) or not bulk.JOINT_CORE.search(pt) or bulk.OFF_TOPIC.search(pt) or asin in dropped_known):
                    D["dropped"].append({"rank": rank, "asin": asin, "title": pt[:160], "found_by": info["found_by"],
                                         "reason": "topical (cream/oil/gel/spray/patch/combo), not an ingestible supplement" if TOPICAL.search(pt) else
                                         "already dropped in an earlier round" if asin in dropped_known else "not a joint/knee product by title"})
                    continue
                try:
                    w, r, st, title = bulk.written_count(pg, asin)
                except Exception as e:
                    w, r, st, title = None, None, f"failed: {type(e).__name__}", None
                if st != "ok" and not block(pg, st):
                    D["dropped"].append({"rank": rank, "asin": asin, "title": title or info["title"], "reason": f"page unreadable: {st}"})
                    continue
                t = title or info["title"] or ""
                rec = {"rank": rank, "asin": asin, "title": t[:160], "amazon_written_count": w, "amazon_ratings_count": r, "found_by": info["found_by"]}
                low = t.lower()
                if not any(wd in low for wd in words):
                    D["dropped"].append({**rec, "reason": "title does not name the brand"})
                elif TOPICAL.search(t):
                    D["dropped"].append({**rec, "reason": "topical (cream/oil/gel/spray/patch/balm/roll-on/combo), not an ingestible supplement"})
                elif not bulk.JOINT_CORE.search(t) or bulk.OFF_TOPIC.search(t):
                    D["dropped"].append({**rec, "reason": "not a joint/knee product by title"})
                elif asin in dropped_known:
                    D["dropped"].append({**rec, "reason": "already dropped in an earlier round"})
                else:
                    revs = rv.parse_reviews(pg) if st == "ok" else []
                    ids = {x["review_id"] for x in revs}
                    if not w:
                        D["dropped"].append({**rec, "reason": "0 written reviews (read from page)"})
                    elif ids and ids <= known_ids:
                        D["dropped"].append({**rec, "reason": "shared review pool: all first-page review ids already in our rows"})
                    else:
                        role = "other_joint_sku"
                        L.setdefault(str(rank), []).append({"asin": asin, "title": t, "amazon_written_count": w, "amazon_ratings_count": r,
                                                           "role": role, "found_by": info["found_by"], "read_state": st, "read_at": bulk.now(), "found_round": 5})
                        known.add(asin)
                        known_ids |= ids
                        D["new"].append({**rec, "role": role, "first_page_ids": len(ids), "first_page_new_ids": len(ids - {r["review_id"] for r in own})})
                time.sleep(random.uniform(2, 4))
            D["brands_done"].append(rank)
            CFG.write_text(json.dumps(cfg, indent=1, ensure_ascii=False), encoding="utf-8")
            DISC.write_text(json.dumps(D, indent=1), encoding="utf-8")
            bulk.heartbeat("ok", rank, None, {}, f"discovery brand {rank} done")
            print(rank, B[rank]["name"], "new so far", len(D["new"]), "dropped", len(D["dropped"]), flush=True)


def reviews(_):
    cfg = json.loads(CFG.read_text(encoding="utf-8"))["amazon_listings"]
    ranks = sorted({int(r) for r, ls in cfg.items() for x in ls if x.get("found_round") == 5 and x["amazon_written_count"]})
    print("pulling ranks", ranks, flush=True)
    bulk.do_reviews(ranks)
    bulk.heartbeat("finished", note="round 5 reviews done")


JS_BODY = """(id) => { const e = document.getElementById(id); if (!e) return {found: false};
  const b = e.querySelector('[data-hook="reviewRichContentContainer"]') || e.querySelector('[data-hook="review-body"]') || e.querySelector('[data-hook="review-collapsed"]');
  return {found: true, body: b ? b.innerText : null, has_video: !!e.querySelector('[data-hook="reviewVideo"]'), all: e.innerText.slice(0, 600)} }"""


def fix(_):
    B = bulk.brands()
    out = []
    targets = []
    for r in B:
        f, rows = rows_of(r)
        for row in rows:
            t = row.get("text")
            if row.get("text_original_artifact") or t is None or not t.strip() or ARTIFACT.fullmatch(t.strip()):
                targets.append((r, f, row))
    with bulk.Chrome() as c:
        pg = c.pg
        for r, f, row in targets:
            rid = row["review_id"]
            pg.goto(f"https://www.amazon.in/gp/customer-reviews/{rid}", wait_until="domcontentloaded", timeout=60000)
            pg.wait_for_timeout(2000)
            d = pg.evaluate(JS_BODY, rid)
            body = (d.get("body") or "") if d.get("found") else None
            cleaned = "\n".join(l for l in body.splitlines() if not ARTIFACT.fullmatch(l.strip())).strip() if body is not None else None
            out.append({"rank": r, "review_id": rid, "asin": row.get("asin"), "stored_text": row.get("text_original_artifact") or row.get("text"), "live_found": d.get("found"),
                        "live_has_video": d.get("has_video"),
                        "live_body": body, "new_text": cleaned or None, "checked_at": bulk.now()})
            time.sleep(random.uniform(3, 5))
    changed = {o["review_id"]: o for o in out if o["live_found"]}
    for r in {t[0] for t in targets}:
        f, rows = rows_of(r)
        for row in rows:
            if row["review_id"] in changed:
                row["text_original_artifact"] = row.get("text_original_artifact") or row.get("text")
                row["text"] = changed[row["review_id"]]["new_text"]
        f.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in rows) + "\n", encoding="utf-8")
    (ROOT / "data" / "logs" / "amazon_artifact_fix.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print("artifact rows", len(out), "set null", sum(1 for o in out if o["live_found"] and not o["new_text"]), flush=True)


def listing_table():
    B, cfg = bulk.brands(), json.loads(CFG.read_text(encoding="utf-8"))["amazon_listings"]
    before = json.loads(BEFORE.read_text(encoding="utf-8"))
    after = {}
    for r in B:
        for row in rows_of(r)[1]:
            after[row.get("asin")] = after.get(row.get("asin"), 0) + 1
    out = []
    for r, ls in cfg.items():
        for x in ls:
            sf = bulk.BULK / f'{x["asin"]}.status.json'
            st = json.loads(sf.read_text()) if sf.exists() else {}
            a, b = after.get(x["asin"], 0), before.get(x["asin"], 0)
            w = x["amazon_written_count"]
            reason = (st.get("skipped") or st.get("exhausted") or ("reached Amazon written count" if w and a >= w else None)
                      or ("Amazon says 0 written (re-read live)" if w == 0 else ("all filters run" if st.get("finished") else "not run")))
            out.append({"rank": int(r), "brand": B[int(r)]["name"], "asin": x["asin"], "role": x["role"], "found_round": x.get("found_round"),
                        "amazon_says_written": w, "before": b, "after": a, "new": a - b, "stop_reason": reason})
    return out


def report(_):
    D = json.loads(DISC.read_text(encoding="utf-8"))
    T = listing_table()
    fix_ = json.loads((ROOT / "data" / "logs" / "amazon_artifact_fix.json").read_text(encoding="utf-8"))
    spot = ROOT / "data" / "logs" / "amazon_round5_spot_check.json"
    pages = [json.loads(l) for l in (ROOT / "data" / "logs" / "amazon_bulk_pages.jsonl").read_text(encoding="utf-8").splitlines()]
    r5 = [p for p in pages if p["at"] >= D.get("started", "2026-12-02T19:00")] if False else pages
    bad = [p for p in pages if p.get("state") not in ("ok",) and not str(p.get("state", "")).startswith("captcha_retry")]
    searches = D["searches"]
    res = {"generated_at": bulk.now(),
           "show_more_check": {"asin": "B0CN1GSQLD", "owner_claim": "scraper never clicks 'Show 10 more reviews'", "owner_was_right": False,
                               "finding": "JS_NEXT matches the live button (a[data-hook=show-more-button], text 'Show 10 more reviews'). Each click added 10 reviews on the page (10 to 100), then the button is gone: Amazon caps one filter at 100. No selector change was needed, so the gap ASINs were not re-run.",
                               "evidence": "data/logs/showmore_probe_full.json"},
           "totals": {"listings_total": len(T), "new_listings_pulled": sum(1 for t in T if t["found_round"] == 5),
                      "new_reviews_this_round": sum(t["new"] for t in T), "amazon_rows_after": sum(t["after"] for t in T)},
           "per_listing": T,
           "new_listings_found": D["new"], "new_listings_dropped": D["dropped"],
           "zero_listings_rechecked": D["zero_recheck"],
           "zero_recheck_summary": {"asked": len(D["zero_recheck"]), "confirmed_zero": sum(1 for z in D["zero_recheck"] if z["confirmed_zero"]),
                                    "not_confirmed": [z["asin"] for z in D["zero_recheck"] if not z["confirmed_zero"]]},
           "artifact_fixes": {"rows_found": len(fix_), "set_to_null": sum(1 for f in fix_ if f["live_found"] and not f["new_text"]),
                              "rows": [{k: f[k] for k in ("rank", "review_id", "asin", "stored_text", "live_body", "new_text")} for f in fix_],
                              "note": "original artifact kept in column text_original_artifact in the raw jsonl; live body was empty (video-only review)"},
           "discovery_searches": {"asked": len(searches), "got_ok": sum(1 for v in searches.values() if v.get("state", "ok") == "ok"),
                                  "failed": [k for k, v in searches.items() if v.get("state", "ok") != "ok"]},
           "review_page_failures": {"asked_pages_logged": len(pages), "failed_or_blocked_pages": len(bad),
                                    "by_state": {s: sum(1 for p in bad if p.get("state") == s) for s in {p.get("state") for p in bad}}},
           "spot_check": json.loads(spot.read_text(encoding="utf-8")) if spot.exists() else None,
           "not_done": ["gap ASINs not re-run: show-more selector was already correct", "topical products (creams, oils, sprays, patches) and devices excluded as not supplements",
                        "Apollo Life, Abbott Durajoint, MRL Cartioflex: searched with several spellings, see new_listings_dropped / discovery_searches"]}
    REPORT.write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(res["totals"]), json.dumps(res["zero_recheck_summary"]))


def spot(_):
    import random as rnd
    before = json.loads(BEFORE.read_text(encoding="utf-8"))
    cfg = json.loads(CFG.read_text(encoding="utf-8"))["amazon_listings"]
    new_asins = {x["asin"] for ls in cfg.values() for x in ls if x.get("found_round") == 5}
    pool = [row for r in bulk.brands() for row in rows_of(r)[1] if row.get("asin") in new_asins and row.get("text")]
    pick = rnd.Random(5).sample(pool, min(10, len(pool)))
    out = []
    with bulk.Chrome() as c:
        pg = c.pg
        for row in pick:
            pg.goto(f"https://www.amazon.in/gp/customer-reviews/{row['review_id']}", wait_until="domcontentloaded", timeout=60000)
            pg.wait_for_timeout(2000)
            d = pg.evaluate(JS_BODY, row["review_id"])
            live = (d.get("body") or "").strip() if d.get("found") else None
            norm = lambda s: re.sub(r"\s+", " ", (s or "")).replace("Read more", "").strip()
            out.append({"review_id": row["review_id"], "asin": row["asin"], "found_live": d.get("found"), "text_match": norm(live) == norm(row["text"]),
                        "stored": row["text"][:120], "live": (live or "")[:120]})
            time.sleep(random.uniform(2, 4))
    res = {"checked": len(out), "found_live": sum(o["found_live"] for o in out), "text_matches": sum(o["text_match"] for o in out), "rows": out}
    (ROOT / "data" / "logs" / "amazon_round5_spot_check.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    print({k: res[k] for k in ("checked", "found_live", "text_matches")})


if __name__ == "__main__":
    cmd = sys.argv[1]
    rk = [int(x) for x in sys.argv[2:]] or sorted(bulk.brands())
    {"discover": discover, "reviews": reviews, "fix": fix, "report": report, "spot": spot}[cmd](rk)


