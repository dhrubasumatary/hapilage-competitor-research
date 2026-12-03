"""Amazon round 6 (last run): more filter combos on gap listings, child-ASIN variants, pharma/thin-brand searches, report.
Reuses src/03_amazon_bulk.py (Chrome, heartbeat, page log, parser) and src/05_amazon_round5.py. One headed Chrome, one page at a time, no Apify.
  gap        listings with got < Amazon says: star/keyword/language/format/media/reviewerType/sort combos, stop after 20 combos in a row with 0 new ids
  variants   open each listing's detail page, read twister ASINs, pull the new ones (skip when first-page ids are already known = shared pool)
  pharma     more name spellings + composition searches for the pharma/thin brands, new listings are pulled
  report     data/02_raw/reviews/amazon_round6_report.json
State (resumable): data/02_raw/reviews/amazon_round6_state.json. Captcha: wait 3 x 90 s, then skip the combo and log it.
"""
import importlib.util
import json
import os
import random
import re
import sys
import time
from pathlib import Path

os.environ.setdefault("AMAZON_HEADED", "1")
ROOT = Path(__file__).resolve().parent.parent
sp = importlib.util.spec_from_file_location("r5", ROOT / "src" / "05_amazon_round5.py")
r5 = importlib.util.module_from_spec(sp)
sp.loader.exec_module(r5)
bulk, rv, REV, CFG, rows_of = r5.bulk, r5.rv, r5.REV, r5.CFG, r5.rows_of
STATE = REV / "amazon_round6_state.json"
REPORT = REV / "amazon_round6_report.json"
STOP_AFTER = 20
LISTING_CAP_S = 420  # shortcut: 7 min per listing so the whole run fits the 75 min budget; raise if time allows
WORDS = ("pain knee joint relief price quality tablet taste side-effect fake original delivery packaging doctor month week results working no-effect "
         "worth money smell size swallow stomach gas sugar cholesterol bp bones calcium vitamin back walking stairs age mother father wife husband "
         "arthritis swelling stiffness morning capsule powder genuine seal expiry").replace("-", "+").split()
PHARMA = {3: ["N&T joint", "nature and thought joint", "nature & thought glucosamine"], 9: ["pharmed cartigen", "cartigen glucosamine"],
          10: ["meyer jointace", "jointace collagen", "jointace c2"], 11: ["neuherbs joint", "neuherbs glucosamine", "neuherbs collagen joint"],
          15: ["apollo life glucosamine chondroitin", "apollo life joint", "apollo pharmacy joint supplement", "glucosamine chondroitin MSM apollo"],
          18: ["abbott durajoint", "durajoint gm", "durajoint tablet", "abbott glucosamine joint"],
          19: ["cartilox", "dr reddys cartilox", "cartilox go"], 20: ["clagen", "sundyota clagen", "clagen capsule"],
          21: ["afpin cl", "afpin", "zuventus afpin"], 22: ["cartioflex", "mrl cartioflex", "cartio flex tablet", "glucosamine chondroitin MSM"]}


def S():
    return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {"gap": {}, "variants": {}, "pharma": {}, "failures": []}


def save(st):
    STATE.write_text(json.dumps(st, indent=1, ensure_ascii=False), encoding="utf-8")


def combos(asin_seen):
    base = "reviewerType={rt}&formatType={fmt}"
    stars = bulk.STARS
    out = []
    for lang in ("en_IN", "hi_IN", "all"):
        for rt in ("all_reviews", "avp_only_reviews"):
            for fmt in ("all_formats", "current_format"):
                for sort in ("recent", "helpful"):
                    out.append(base.format(rt=rt, fmt=fmt) + f"&filterByLanguage={lang}&sortBy={sort}")
    for fmt in ("current_format",):
        for rt in ("all_reviews", "avp_only_reviews"):
            for sort in ("recent", "helpful"):
                out += [base.format(rt=rt, fmt=fmt) + f"&filterByStar={s}&sortBy={sort}" for s in stars]
    for k in WORDS:
        for rt, sort in (("all_reviews", "recent"), ("all_reviews", "helpful"), ("avp_only_reviews", "recent"), ("avp_only_reviews", "helpful")):
            out.append(base.format(rt=rt, fmt="all_formats") + f"&filterByKeyword={k}&sortBy={sort}")
    for k in WORDS[:12]:
        out.append(base.format(rt="all_reviews", fmt="current_format") + f"&filterByKeyword={k}&sortBy=recent")
        out.append(base.format(rt="all_reviews", fmt="all_formats") + f"&mediaType=media_reviews_only&filterByKeyword={k}&sortBy=recent")
    random.Random(66).shuffle(out)  # mix groups so the 20-in-a-row stop does not end the run before keyword combos are tried
    return [c for c in out if c not in asin_seen]


def load_seen():
    seen = {}
    p = ROOT / "data" / "logs" / "amazon_bulk_pages.jsonl"
    for l in p.read_text(encoding="utf-8").splitlines():
        try:
            e = json.loads(l)
        except Exception:
            continue
        if str(e.get("state", "")).startswith("ok") or e.get("state") == "ok":
            seen.setdefault(e["asin"], set()).add(e["combo"])
    return seen


def wait_captcha(pg, rank, asin, rows_by_rank, url):
    pg.bring_to_front()
    for i in range(3):
        bulk.heartbeat("captcha", rank, asin, rows_by_rank, f"waiting 90s, try {i + 1}/3 (owner may solve in window)")
        time.sleep(90)
        try:
            if rv.page_state(pg) == "ok":
                return "ok"
            pg.goto(url, wait_until="domcontentloaded", timeout=60000)
            pg.wait_for_timeout(1500)
            if rv.page_state(pg) == "ok":
                return "ok"
        except Exception:
            pass
    return "captcha"


def pull(pg, rank, asin, role, says, combo_list, rec, rows_by_rank, st, shared_check=True):
    """Run combos for one listing. rec is the state record (combos_run, combos_with_new, new, stop_reason, failed)."""
    B = bulk.brands()[rank]
    out = REV / f'{rank:02d}_{B["slug"]}__amazon_in.jsonl'
    rows, seen = rows_by_rank[rank]
    mine = lambda: sum(1 for r in rows if r.get("asin") == asin)
    t0, zero_run = time.time(), 0
    for combo in combo_list:
        if mine() >= says:
            rec["stop_reason"] = "reached Amazon written count"
            return
        if zero_run >= STOP_AFTER:
            rec["stop_reason"] = f"{STOP_AFTER} combos in a row added 0 new ids"
            return
        if time.time() - t0 > LISTING_CAP_S:
            rec["stop_reason"] = f"time cap {LISTING_CAP_S}s per listing reached"
            return
        combo_new, zp, failed = 0, 0, False
        for n in range(1, 11):
            url = f"https://www.amazon.in/product-reviews/{asin}/?{combo}&pageNumber=1"
            try:
                if n == 1:
                    pg.goto(url, wait_until="domcontentloaded", timeout=60000)
                    pg.wait_for_timeout(1200)
                elif not pg.evaluate(rv.JS_NEXT):
                    break
                else:
                    pg.wait_for_timeout(2500)
                state = rv.page_state(pg)
                if state == "captcha":
                    bulk.log_page({"rank": rank, "asin": asin, "combo": combo, "page": n, "state": "captcha"})
                    state = wait_captcha(pg, rank, asin, rows_by_rank, url)
                    if state != "ok":
                        rec["captcha_skipped"] = rec.get("captcha_skipped", 0) + 1
                        st["failures"].append({"asin": asin, "combo": combo, "reason": "captcha did not clear in 4.5 min"})
                        failed = True
                        break
                    if n > 1:
                        break
                revs = rv.parse_reviews(pg) if state == "ok" else []
            except Exception as e:
                state, revs = f"failed: {type(e).__name__}: {str(e)[:80]}", []
            at, fresh = bulk.now(), 0
            with out.open("a", encoding="utf-8") as fo:
                for r in revs:
                    if r["review_id"] and r["review_id"] not in seen and r["text"]:
                        seen.add(r["review_id"])
                        r.update(rank=rank, brand=B["name"], source="amazon_in", asin=asin, star_filter=combo, source_url=pg.url,
                                 scraped_at=at, collector="local_chrome", listing_role=role, found_round=6)
                        fo.write(json.dumps(r, ensure_ascii=False) + "\n")
                        rows.append(r)
                        fresh += 1
            bulk.log_page({"rank": rank, "asin": asin, "combo": combo, "page": n, "state": state, "on_page": len(revs), "new": fresh, "round": 6})
            bulk.heartbeat(state if state in ("ok", "captcha", "signin_wall") else "failed", rank, asin, rows_by_rank, combo)
            combo_new += fresh
            if state == "signin_wall":
                save(st)
                print("STOP signin_wall", asin, flush=True)
                sys.exit(2)
            if state != "ok":
                if not str(state).startswith("captcha"):
                    st["failures"].append({"asin": asin, "combo": combo, "reason": state})
                failed = True
                break
            if not revs:
                break
            zp = zp + 1 if fresh == 0 else 0
            if zp >= 2:
                break
            time.sleep(random.uniform(2.5, 4.5))
        if failed:
            rec["combos_failed"] = rec.get("combos_failed", 0) + 1
            continue
        rec["combos_run"] += 1
        rec["combos_with_new"] += combo_new > 0
        zero_run = 0 if combo_new else zero_run + 1
        rec["after"] = mine()
        rec["new"] = rec["after"] - rec["before"]
        save(st)
        time.sleep(random.uniform(1.5, 3))
    rec["stop_reason"] = rec.get("stop_reason") or "all combos run"


def listings():
    cfg = json.loads(CFG.read_text(encoding="utf-8"))["amazon_listings"]
    return cfg


def gap(_):
    st = S()
    cfg = listings()
    B = bulk.brands()
    seen_c = load_seen()
    rbr = {}
    todo = []
    for r, ls in cfg.items():
        rows = rows_of(int(r))[1]
        for x in ls:
            w = x["amazon_written_count"] or 0
            g = sum(1 for z in rows if z.get("asin") == x["asin"])
            if w and 0 < g < w:
                todo.append((w - g, int(r), x, g))
    todo.sort(key=lambda t: -t[0])
    print("gap listings", [(t[2]["asin"], t[0]) for t in todo], flush=True)
    with bulk.Chrome() as c:
        for _gap, r, x, g in todo:
            a = x["asin"]
            if a in st["gap"] and st["gap"][a].get("stop_reason"):
                continue
            if r not in rbr:
                rws = rows_of(r)[1]
                rbr[r] = (rws, {z["review_id"] for z in rws})
            rec = st["gap"].setdefault(a, {"rank": r, "brand": B[r]["name"], "amazon_says": x["amazon_written_count"], "before": g,
                                           "combos_run": 0, "combos_with_new": 0, "new": 0, "after": g})
            pull(c.pg, r, a, x["role"], x["amazon_written_count"], combos(seen_c.get(a, set())), rec, rbr, st)
            save(st)
            print(r, a, rec, flush=True)
    bulk.heartbeat("finished", note="round 6 gap done")


JS_TWISTER = """() => Array.from(new Set(Array.from(document.querySelectorAll('#twister a[href*="/dp/"], #twister_feature_div a[href*="/dp/"], #variation_size_name a, #variation_pattern_name a, #variation_flavor_name a, [data-dp-url], li[data-defaultasin], li[data-asin]'))
  .map(a => ((a.href || a.dataset.dpUrl || '').match(/\\/dp\\/([A-Z0-9]{10})/) || [a.dataset.defaultasin || a.dataset.asin || ''])[1]).filter(x => /^[A-Z0-9]{10}$/.test(x))))"""


def add_listing(pg, rank, asin, found_by, st, rbr, key):
    """Read count, check shared pool, add to config, pull with the 10 base star x sort filters + reviewerType."""
    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    L = cfg["amazon_listings"].setdefault(str(rank), [])
    known = {x["asin"] for v in cfg["amazon_listings"].values() for x in v}
    if asin in known:
        return
    w, rt, state, title = bulk.written_count(pg, asin)
    rec = {"rank": rank, "asin": asin, "title": (title or "")[:160], "amazon_written_count": w, "found_by": found_by, "state": state}
    if state != "ok":
        rec["decision"] = f"page unreadable: {state}"
        st[key].setdefault("candidates", []).append(rec)
        return
    if not w:
        rec["decision"] = "0 written reviews"
        st[key].setdefault("candidates", []).append(rec)
        return
    revs = rv.parse_reviews(pg)
    ids = {z["review_id"] for z in revs}
    if rank not in rbr:
        rws = rows_of(rank)[1]
        rbr[rank] = (rws, {z["review_id"] for z in rws})
    if ids and ids <= rbr[rank][1]:
        rec["decision"] = "shared review pool: first-page ids already in our rows"
        st[key].setdefault("candidates", []).append(rec)
        return
    L.append({"asin": asin, "title": title or "", "amazon_written_count": w, "amazon_ratings_count": rt, "role": "other_joint_sku",
              "found_by": found_by, "read_state": state, "read_at": bulk.now(), "found_round": 6})
    CFG.write_text(json.dumps(cfg, indent=1, ensure_ascii=False), encoding="utf-8")
    seen_c = load_seen()
    rr = {"rank": rank, "brand": bulk.brands()[rank]["name"], "amazon_says": w, "before": 0, "combos_run": 0, "combos_with_new": 0, "new": 0, "after": 0, "new_listing": True}
    st["gap"][asin] = rr
    pull(pg, rank, asin, "other_joint_sku", w, base_combos() + combos(set())[:20], rr, rbr, st)
    rec["decision"] = f"added and pulled: {rr['after']} of {w}"
    st[key].setdefault("candidates", []).append(rec)
    save(st)


def base_combos():
    out = []
    for rt in ("all_reviews", "avp_only_reviews"):
        for sort in ("recent", "helpful"):
            out += [f"reviewerType={rt}&formatType=all_formats&filterByStar={s}&sortBy={sort}" for s in bulk.STARS]
    return out


def variants(_):
    st = S()
    cfg = listings()
    rbr = {}
    with bulk.Chrome() as c:
        pg = c.pg
        for r, ls in cfg.items():
            r = int(r)
            for x in list(ls):
                a = x["asin"]
                if not x["amazon_written_count"] or a in st["variants"] or x.get("found_round") == 6:
                    continue
                try:
                    pg.goto(f"https://www.amazon.in/dp/{a}", wait_until="domcontentloaded", timeout=60000)
                    pg.wait_for_timeout(2000)
                    state = rv.page_state(pg)
                    if state != "ok":
                        st["variants"][a] = {"rank": r, "state": state, "variants": []}
                        st["failures"].append({"asin": a, "phase": "variants", "reason": state})
                        save(st)
                        continue
                    vs = pg.evaluate(JS_TWISTER)
                except Exception as e:
                    st["variants"][a] = {"rank": r, "state": f"failed: {type(e).__name__}", "variants": []}
                    st["failures"].append({"asin": a, "phase": "variants", "reason": type(e).__name__})
                    save(st)
                    continue
                st["variants"][a] = {"rank": r, "state": "ok", "variants": vs}
                save(st)
                known = {y["asin"] for v in json.loads(CFG.read_text(encoding="utf-8"))["amazon_listings"].values() for y in v}
                for v in vs:
                    if v not in known and v != a:
                        add_listing(pg, r, v, f"twister variant of {a}", st, rbr, "variants")
                time.sleep(random.uniform(2, 4))
                print("variants", r, a, vs, flush=True)
    bulk.heartbeat("finished", note="round 6 variants done")


def pharma(_):
    st = S()
    W = bulk.brand_words()
    B = bulk.brands()
    rbr = {}
    with bulk.Chrome() as c:
        pg = c.pg
        for rank, qs in PHARMA.items():
            if str(rank) in st["pharma"]:
                continue
            words = [w.lower() for w in W[rank] + r5.EXTRA_WORDS.get(rank, [])]
            cand, ok = {}, 0
            for q in qs:
                try:
                    pg.goto("https://www.amazon.in/s?k=" + q.replace(" ", "+").replace("&", "%26"), wait_until="domcontentloaded", timeout=60000)
                    pg.wait_for_timeout(1800)
                    s_ = rv.page_state(pg)
                    if s_ != "ok":
                        st["failures"].append({"phase": "pharma", "query": q, "reason": s_})
                        continue
                    for h in pg.evaluate("""() => Array.from(document.querySelectorAll('[data-asin]')).filter(e => e.dataset.asin && e.querySelector('h2')).map(e => ({asin: e.dataset.asin, title: e.querySelector('h2').innerText}))"""):
                        t = h["title"]
                        if any(w in t.lower() for w in words) and bulk.JOINT_CORE.search(t) and not r5.TOPICAL.search(t) and not bulk.OFF_TOPIC.search(t):
                            cand.setdefault(h["asin"], (t, q))
                    ok += 1
                except Exception as e:
                    st["failures"].append({"phase": "pharma", "query": q, "reason": type(e).__name__})
                time.sleep(random.uniform(2, 4))
            st["pharma"][str(rank)] = {"brand": B[rank]["name"], "queries": qs, "queries_ok": ok, "candidates": {a: v[0][:120] for a, v in cand.items()}}
            save(st)
            known = {y["asin"] for v in json.loads(CFG.read_text(encoding="utf-8"))["amazon_listings"].values() for y in v}
            for a, (t, q) in cand.items():
                if a not in known:
                    add_listing(pg, rank, a, f"round6 search: {q}", st, rbr, "pharma")
            print("pharma", rank, B[rank]["name"], len(cand), flush=True)
    bulk.heartbeat("finished", note="round 6 pharma done")


def report(_):
    st = S()
    cfg = listings()
    B = bulk.brands()
    before5 = json.loads((REV / "amazon_round5_before.json").read_text(encoding="utf-8"))
    out = []
    for r, ls in cfg.items():
        rows = rows_of(int(r))[1]
        for x in ls:
            a = x["asin"]
            g = st["gap"].get(a)
            after = sum(1 for z in rows if z.get("asin") == a)
            new6 = sum(1 for z in rows if z.get("asin") == a and z.get("found_round") == 6)
            out.append({"rank": int(r), "brand": B[int(r)]["name"], "asin": a, "amazon_says": x["amazon_written_count"], "before_round6": after - new6,
                        "after_round6": after, "new": new6, "combos_run": g["combos_run"] if g else 0, "combos_with_new": g["combos_with_new"] if g else 0,
                        "stop_reason": (g or {}).get("stop_reason") or ("reached Amazon written count" if x["amazon_written_count"] and after >= x["amazon_written_count"]
                                                                       else "not a gap listing (0 on Amazon, shared pool or none missing)")})
    new_l = [c for k in ("variants", "pharma") for c in st[k].get("candidates", [])]
    spot = ROOT / "data" / "logs" / "amazon_round6_spot_check.json"
    res = {"generated_at": bulk.now(),
           "totals": {"listings": len(out), "new_reviews_round6": sum(o["new"] for o in out), "amazon_rows_after": sum(o["after_round6"] for o in out),
                      "new_listings_added": sum(1 for c in new_l if str(c.get("decision", "")).startswith("added")), "failures_logged": len(st["failures"])},
           "per_listing": out, "variant_pages": st["variants"], "variant_and_pharma_candidates": new_l,
           "pharma_searches": st["pharma"], "failures": st["failures"],
           "spot_check": json.loads(spot.read_text(encoding="utf-8")) if spot.exists() else None,
           "note": "Amazon caps each filter at 100 reviews and hides some reviews from every scraper; 100% may not be reachable."}
    REPORT.write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(res["totals"]))


def spot(_):
    pool = [(r, z) for r in bulk.brands() for z in rows_of(r)[1] if z.get("found_round") == 6 and z.get("text")]
    pick = random.Random(6).sample(pool, min(10, len(pool)))
    out = []
    with bulk.Chrome() as c:
        pg = c.pg
        for r, row in pick:
            pg.goto(f"https://www.amazon.in/gp/customer-reviews/{row['review_id']}", wait_until="domcontentloaded", timeout=60000)
            pg.wait_for_timeout(2000)
            d = pg.evaluate(r5.JS_BODY, row["review_id"])
            live = (d.get("body") or "").strip() if d.get("found") else None
            norm = lambda s: re.sub(r"\s+", " ", (s or "")).replace("Read more", "").strip()
            out.append({"review_id": row["review_id"], "asin": row["asin"], "found_live": d.get("found"), "text_match": norm(live) == norm(row["text"]),
                        "stored": row["text"][:120], "live": (live or "")[:120]})
            time.sleep(random.uniform(2, 4))
    res = {"checked": len(out), "found_live": sum(o["found_live"] for o in out), "text_matches": sum(o["text_match"] for o in out), "rows": out}
    (ROOT / "data" / "logs" / "amazon_round6_spot_check.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    print({k: res[k] for k in ("checked", "found_live", "text_matches")})


if __name__ == "__main__":
    {"gap": gap, "variants": variants, "pharma": pharma, "report": report, "spot": spot}[sys.argv[1]](None)
