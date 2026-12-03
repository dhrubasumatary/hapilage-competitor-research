"""Amazon bulk tool: find EVERY listing per brand, read all written reviews per listing, report "Amazon says N, we got M".

One listing can never give more than Amazon's own written count for it, so the lever is more listings.
Reuses the local signed-in Chrome code (.browser_profile): 03_amazon_reviews.py (parser, page state, show-more click),
03g_amazon_written_counts.py (count parser), run_amazon_local.py (flagship ASINs). One Chrome, one tab, images blocked, 4-8 s between pages.

Usage:
  python src/03_amazon_bulk.py listings [rank ...]   # amazon.in search per brand -> config/flagships.json key "amazon_listings"
  python src/03_amazon_bulk.py curate                # one brand per ASIN, joint products only; drops logged in config key amazon_listings_dropped
  python src/03_amazon_bulk.py reviews  [rank ...]   # all filters per listing, resumable (data/02_raw/reviews/bulk/{asin}.status.json)
  python src/03_amazon_bulk.py report                # data/02_raw/reviews/amazon_bulk_report.json
Rules: role "flagship" = the ASIN already used as the brand flagship; "other_seller_or_pack" = same product title family;
"other_joint_sku" = another joint SKU of the brand. They are labelled, never mixed silently. Review rows get the listing's asin.
Filters per ASIN (formatType=all_formats always): star x sort (10), verified-only reviewerType x star x sort (10),
media_reviews_only x sort (2), keyword x recent (18). A filter stops after 2 pages in a row with 0 new ids, the ASIN stops when
we hold Amazon's written count. Rows are appended page by page to {rank:02d}_{slug}__amazon_in.jsonl (dedupe by review id across
all listings of the brand, collector local_chrome, original text). Every page is logged in data/logs/amazon_bulk_pages.jsonl.
"Top reviews from other countries" appear on the same page as [data-hook=review]; they are parsed and counted in the report.
Captcha / sign-in wall: stops with exit code 2. A failed page is logged as failed, never as 0.
"""
import importlib.util
import json
import random
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
REV = ROOT / "data" / "02_raw" / "reviews"
BULK = REV / "bulk"
CFG = ROOT / "config" / "flagships.json"
JOINT = re.compile(r"joint|knee|glucosamine|cartilage|collagen|arthr|flex|shallaki|cartigen|jointace|cartilox|clagen|afpin|durajoint|"
                   r"cartioflex|uc-ii|chondroitin|msm|boswellia|artho|bone|mobility|nutrilite", re.I)
MAX_LISTINGS = 6
KEYWORDS = ["pain", "knee", "relief", "price", "costly", "smell", "size", "tablet", "side effect", "stomach", "fake", "result",
            "doctor", "month", "weeks", "taste", "packaging", "expiry"]
STARS = ["one_star", "two_star", "three_star", "four_star", "five_star"]


def load(name):
    s = importlib.util.spec_from_file_location(name, ROOT / "src" / f"{name}.py")
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


rv, g03, runner = load("03_amazon_reviews"), load("03g_amazon_written_counts"), load("run_amazon_local")


def now():
    return datetime.now(timezone.utc).isoformat()


def brands():
    return {b["rank"]: b for b in json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))["brands"]}


def brand_words():
    yt, b2 = load("03_youtube_comments"), load("03e_other_batch2")
    w = {**yt.BRAND_WORDS, **b2.BRAND_WORDS}
    w[6] = ["tata 1mg", "tata1mg"]
    w[17] = ["himalaya"]
    return w


def filters():
    base = "reviewerType={rt}&formatType=all_formats"
    out = []
    for rt in ("all_reviews", "avp_only_reviews"):
        for sort in ("recent", "helpful"):
            out += [base.format(rt=rt) + f"&filterByStar={st}&sortBy={sort}" for st in STARS]
    out += [base.format(rt="all_reviews") + f"&mediaType=media_reviews_only&sortBy={s}" for s in ("recent", "helpful")]
    out += [base.format(rt="all_reviews") + f"&filterByKeyword={k.replace(' ', '+')}&sortBy=recent" for k in KEYWORDS]
    return out


HEARTBEAT = ROOT / "data" / "logs" / "amazon_bulk_heartbeat.json"
CAPTCHA_WAIT_S, CAPTCHA_TRIES = 300, 4  # wait 5 min, retry up to 4 times (20 min), then skip to the next listing


def heartbeat(state, rank=None, asin=None, rows_by_rank=None, note=None):
    """Written after every page so a stalled or dead run is visible. state: ok | captcha | signin_wall | failed | crashed | finished."""
    total = sum(len(v[0]) for v in (rows_by_rank or {}).values())
    finished = sum(1 for f in BULK.glob("*.status.json") if json.loads(f.read_text()).get("finished"))
    status = f"{state}: {finished} of {sum(len(v) for v in json.loads(CFG.read_text(encoding='utf-8'))['amazon_listings'].values())} listings finished" + (
        f", now rank {rank} {asin}" if asin else "") + (f" ({note})" if note and state in ("captcha", "crashed") else "")
    HEARTBEAT.write_text(json.dumps({"time": now(), "status": status, "rank": rank, "asin": asin, "reviews_total_loaded_this_run": total,
                                     "listings_finished": finished, "state": state, "note": note}), encoding="utf-8")


def log_page(e):
    with (ROOT / "data" / "logs" / "amazon_bulk_pages.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": now(), **e}, ensure_ascii=False) + "\n")


class Chrome:
    def __enter__(self):
        self.p = sync_playwright().start()
        self.ctx = self.p.chromium.launch_persistent_context(str(rv.PROFILE), channel="chrome", headless=not __import__("os").environ.get("AMAZON_HEADED"),
                                                             viewport={"width": 1000, "height": 700})
        self.ctx.route("**/*", lambda r: r.abort() if r.request.resource_type in ("image", "media", "font") else r.continue_())
        self.pg = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        return self

    def __exit__(self, *a):
        self.ctx.close()
        self.p.stop()


def written_count(pg, asin):
    """(written, ratings, state, title) read from the product-reviews page; written None if unreadable."""
    pg.goto(f"https://www.amazon.in/product-reviews/{asin}/?reviewerType=all_reviews&formatType=all_formats", wait_until="domcontentloaded", timeout=60000)
    pg.wait_for_timeout(1800)
    state = rv.page_state(pg)
    if state != "ok":
        return None, None, state, None
    d = pg.evaluate(g03.JS)
    ratings, written = g03.parse(d["info"] or d["total"])
    return written, ratings, state, d["title"]


def do_listings(ranks):
    B, W = brands(), brand_words()
    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    cfg.setdefault("amazon_listings", {})
    flag = runner.asins()
    with Chrome() as c:
        pg = c.pg
        for rank in ranks:
            name, words = B[rank]["name"], W[rank]
            cand = {}
            for q in (f"{name} joint", f"{name}"):
                for page_no in (1,):
                    pg.goto("https://www.amazon.in/s?k=" + q.replace(" ", "+").replace("&", "%26") + f"&page={page_no}", wait_until="domcontentloaded", timeout=60000)
                    pg.wait_for_timeout(2000)
                    st = rv.page_state(pg)
                    if st in ("captcha", "signin_wall"):
                        print("STOP", st)
                        sys.exit(2)
                    for h in pg.evaluate("""() => Array.from(document.querySelectorAll('[data-asin]')).filter(e => e.dataset.asin && e.querySelector('h2'))
                                         .map(e => ({asin: e.dataset.asin, title: e.querySelector('h2').innerText}))"""):
                        t = h["title"].lower()
                        if any(w in t for w in words) and JOINT.search(h["title"]):
                            cand.setdefault(h["asin"], {"title": h["title"], "found_by": q})
                    time.sleep(random.uniform(4, 8))
            if rank in flag:
                cand.setdefault(flag[rank], {"title": None, "found_by": "existing flagship config"})
            ftitle = set(re.findall(r"[a-z]{4,}", (cfg["amazon_in"].get(str(rank)) or {}).get("title", "").lower()))
            out = []
            for asin, info in list(cand.items())[:MAX_LISTINGS]:
                try:
                    w, r, st, title = written_count(pg, asin)
                except Exception as e:
                    w, r, st, title = None, None, f"failed: {type(e).__name__}", None
                if st in ("captcha", "signin_wall"):
                    print("STOP", st)
                    sys.exit(2)
                t = title or info["title"] or ""
                if asin == flag.get(rank):
                    role = "flagship"
                elif ftitle and len(ftitle & set(re.findall(r"[a-z]{4,}", t.lower()))) >= 3:
                    role = "other_seller_or_pack"
                else:
                    role = "other_joint_sku"
                out.append({"asin": asin, "title": t, "amazon_written_count": w, "amazon_ratings_count": r, "role": role,
                            "found_by": info["found_by"], "read_state": st, "read_at": now()})
                time.sleep(random.uniform(4, 8))
            out.sort(key=lambda x: (x["role"] != "flagship", -(x["amazon_written_count"] or 0)))
            cfg["amazon_listings"][str(rank)] = out[:MAX_LISTINGS]
            CFG.write_text(json.dumps(cfg, indent=1, ensure_ascii=False), encoding="utf-8")
            print(rank, name, [(x["asin"], x["role"], x["amazon_written_count"]) for x in out[:MAX_LISTINGS]], flush=True)


OFF_TOPIC = re.compile(r"skin|hair|nail|radiance|beauty|glow|multivitamin|calcium,? magnesium|omega|biotin|whey|protein|sleep|"
                       r"ashwagandha|probiotic|creatine|face|serum|weight|energy|immunity|diabet|liver|heart|eye", re.I)
JOINT_CORE = re.compile(r"joint|knee|glucosamine|cartilage|arthr|shallaki|chondroitin|uc-ii|boswellia|cartigen|jointace|cartilox|clagen|"
                        r"afpin|durajoint|cartioflex|artho|flexib|rumalaya|rheuma", re.I)


def do_curate(_):
    """Keep one brand per ASIN and only joint products; log every drop with its reason (config key amazon_listings_dropped)."""
    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    L, dropped = cfg["amazon_listings"], cfg.setdefault("amazon_listings_dropped", [])
    dropped.clear()
    W = brand_words()
    owner = {}
    for rank, ls in L.items():
        for x in ls:
            tl = (x["title"] or "").lower()
            score = max([len(w) for w in W[int(rank)] if w in tl] or [0])
            if "himalayan organics" in tl:  # belongs to rank 16, never to Himalaya Wellness (17)
                score, rk = 99, "16"
            else:
                rk = rank
            if x["asin"] not in owner or score > owner[x["asin"]][0]:
                owner[x["asin"]] = (score, rk)
    for rank in list(L):
        keep = []
        for x in L[rank]:
            title = x["title"] or ""
            why = None
            if owner[x["asin"]][1] != rank:
                why = f"same ASIN kept under rank {owner[x['asin']][1]} (title names that brand)"
            elif x["role"] != "flagship" and (not JOINT_CORE.search(title) or OFF_TOPIC.search(title)):
                why = "title is not a joint product (skin/hair/bone/other-use, or no joint word)"
            elif x["amazon_written_count"] is None:
                why = "Amazon's written count unreadable"
            if why:
                dropped.append({"rank": int(rank), "asin": x["asin"], "title": title[:140],
                                "amazon_written_count": x["amazon_written_count"], "reason": why})
            else:
                keep.append(x)
        L[rank] = keep
    CFG.write_text(json.dumps(cfg, indent=1, ensure_ascii=False), encoding="utf-8")
    print("kept", sum(len(v) for v in L.values()), "dropped", len(dropped))
    for d in dropped:
        print(" drop", d["rank"], d["asin"], d["amazon_written_count"], d["reason"][:45], "|", d["title"][:60])


def do_reviews(ranks):
    B = brands()
    cfg = json.loads(CFG.read_text(encoding="utf-8"))["amazon_listings"]
    BULK.mkdir(parents=True, exist_ok=True)
    state_rows = {}
    tasks = [(int(r), x) for r in cfg for x in cfg[r] if int(r) in ranks and x["amazon_written_count"]]
    tasks.sort(key=lambda t: (t[1]["role"] == "flagship", -t[1]["amazon_written_count"]))  # extras biggest first, then flagship gaps
    with Chrome() as c:
        pg = c.pg
        for rank, L in tasks:
            b = B[rank]
            out = REV / f'{rank:02d}_{b["slug"]}__amazon_in.jsonl'
            if rank not in state_rows:
                rws = [json.loads(l) for l in out.read_text(encoding="utf-8").splitlines()] if out.exists() else []
                state_rows[rank] = (rws, {r["review_id"] for r in rws})
            rows, seen = state_rows[rank]
            asin, w = L["asin"], L["amazon_written_count"]
            sf = BULK / f"{asin}.status.json"
            st = json.loads(sf.read_text()) if sf.exists() else {"done": [], "failed": [], "pages": 0}
            if st.get("captcha_skipped"):
                st.pop("captcha_skipped"), st.pop("skipped", None)
            got = lambda: sum(1 for r in rows if r.get("asin") == asin)
            sibs = cfg[str(rank)]
            same_pool = any(o["asin"] != asin and o["amazon_written_count"] == w and sibs.index(o) < sibs.index(L) for o in sibs) \
                or (L["role"] != "flagship" and any(o["role"] == "flagship" and o["amazon_written_count"] == w for o in sibs))
            for k, combo in enumerate(filters()):
                if combo in st["done"] or got() >= w or st.get("skipped"):
                    continue
                if len(st["done"]) >= 12 and st.get("new_by_filter") and sum(st["new_by_filter"][-8:]) == 0:
                    st["exhausted"] = "last 8 filters added 0 new ids: remaining gap is not reachable by these filters"
                    break
                zero_run, failed = 0, False
                for n in range(1, 11):
                    try:
                        if n == 1:
                            pg.goto(f"https://www.amazon.in/product-reviews/{asin}/?{combo}&pageNumber=1", wait_until="domcontentloaded", timeout=60000)
                            pg.wait_for_timeout(1500)
                        elif not pg.evaluate(rv.JS_NEXT):
                            break
                        else:
                            pg.wait_for_timeout(3000)
                        state = rv.page_state(pg)
                        revs = rv.parse_reviews(pg) if state == "ok" else []
                    except Exception as e:
                        state, revs = f"failed: {type(e).__name__}: {str(e)[:80]}", []
                    at = now()
                    fresh = 0
                    with out.open("a", encoding="utf-8") as fo:
                        for r in revs:
                            if r["review_id"] and r["review_id"] not in seen and r["text"]:
                                seen.add(r["review_id"])
                                r.update(rank=rank, brand=b["name"], source="amazon_in", asin=asin, star_filter=combo, source_url=pg.url,
                                         scraped_at=at, collector="local_chrome", listing_role=L["role"])
                                fo.write(json.dumps(r, ensure_ascii=False) + "\n")
                                rows.append(r)
                                fresh += 1
                    st["pages"] += 1
                    log_page({"rank": rank, "asin": asin, "combo": combo, "page": n, "state": state, "on_page": len(revs), "new": fresh})
                    heartbeat(state if state in ("ok", "captcha", "signin_wall") else "failed", rank, asin, state_rows, combo)
                    if state == "signin_wall":
                        sf.write_text(json.dumps(st, indent=1))
                        print("STOP signin_wall", asin, flush=True)
                        sys.exit(2)
                    if state == "captcha":  # wait and retry, never stop silently
                        for attempt in range(1, CAPTCHA_TRIES + 1):
                            print(f"captcha on {asin}; waiting {CAPTCHA_WAIT_S}s (try {attempt}/{CAPTCHA_TRIES})", flush=True)
                            heartbeat("captcha", rank, asin, state_rows, f"waiting, try {attempt}/{CAPTCHA_TRIES}")
                            time.sleep(CAPTCHA_WAIT_S)
                            try:
                                pg.goto(f"https://www.amazon.in/product-reviews/{asin}/?{combo}&pageNumber=1", wait_until="domcontentloaded", timeout=60000)
                                pg.wait_for_timeout(1500)
                                state = rv.page_state(pg)
                            except Exception as e:
                                state = f"failed: {type(e).__name__}"
                            log_page({"rank": rank, "asin": asin, "combo": combo, "page": n, "state": f"captcha_retry_{attempt}:{state}"})
                            if state == "ok":
                                break
                        if state != "ok":
                            st["captcha_skipped"] = now()
                            st["skipped"] = f"captcha did not clear after {CAPTCHA_TRIES * CAPTCHA_WAIT_S // 60} min; listing skipped, retry on next run"
                            heartbeat("captcha", rank, asin, state_rows, "skipped listing after waiting")
                            break
                        break  # recovered: leave this filter undone, it is retried by the next run
                    if state != "ok":
                        failed = True
                        break
                    if not revs:
                        break
                    if k == 0 and n == 1 and same_pool and fresh == 0:
                        st["skipped"] = "shared review pool: first page had only ids already known (same written count as a sibling listing)"
                        break
                    zero_run = zero_run + 1 if fresh == 0 else 0
                    if zero_run >= 2:
                        break
                    time.sleep(random.uniform(4, 8))
                if st.get("skipped"):
                    break
                (st["failed"] if failed else st["done"]).append(combo)
                st.setdefault("new_by_filter", []).append(len([1 for r in rows if r.get("asin") == asin and r.get("star_filter") == combo]))
                sf.write_text(json.dumps(st, indent=1))
            if not st.get("captcha_skipped"):
                st["finished"] = now()
            sf.write_text(json.dumps(st, indent=1))
            print(rank, asin, L["role"], f"says {w} got {got()}", f"filters done {len(st['done'])} failed {len(st['failed'])}", st.get("skipped", "") or st.get("exhausted", ""), flush=True)


GAP_ASINS = {2: ["B0CN1GSQLD", "B0GTQ1P9JF"], 12: ["B07X2SSCCZ"], 17: ["B006FE0LO0", "B00DJTGMEW"], 5: ["B09KLQM9WF"], 1: ["B0FLQFNQDS"],
             25: ["B07MDND775"], 24: ["B081RWV8XS"], 7: ["B091NDBGVK"], 8: ["B07DRFMQQP"], 16: ["B08Z7N3JDK"], 23: ["B09Z99PSB3"]}
GAP_WORDS = ("knee pain joint relief effect result taste size smell price fake original delivery expiry side doctor mother father age month week "
             "recommend waste money good bad best worst quality tablet capsule ayurvedic results working not no yes ok nice very").split()
GAP_REPORT = REV / "amazon_gap_push_report.json"
GAP_STOP_AFTER = 15  # combos in a row with 0 new ids


def gap_combos():
    base = "reviewerType={rt}&formatType=all_formats"
    out = []
    for k in GAP_WORDS:  # media_reviews_only last per keyword: usually empty, so it must not use up the 15-combo stop early
        for media in ("", "&mediaType=media_reviews_only"):
            for rt in ("all_reviews", "avp_only_reviews"):
                for s in ("recent", "helpful"):
                    out.append(base.format(rt=rt) + media + f"&filterByKeyword={k}&sortBy={s}")
    return out


def wait_owner(pg, rank, asin, rows_by_rank, url):
    """Captcha: window to front, heartbeat captcha_needs_owner, poll 15 s up to 10 min. Returns the page state afterwards."""
    pg.bring_to_front()
    t0 = time.time()
    while time.time() - t0 < 600:
        heartbeat("captcha_needs_owner", rank, asin, rows_by_rank, "captcha: owner please solve in the Chrome window")
        time.sleep(15)
        try:
            if rv.page_state(pg) == "ok":
                return "ok"
            if time.time() - t0 > 590:
                pg.goto(url, wait_until="domcontentloaded", timeout=60000)
        except Exception:
            pass
    return "captcha"


def do_gap(_):
    B = brands()
    seen_combo = {}
    for l in (ROOT / "data" / "logs" / "amazon_bulk_pages.jsonl").read_text(encoding="utf-8").splitlines():
        e = json.loads(l)
        seen_combo.setdefault(e["asin"], set()).add(e["combo"])
    rep = json.loads(GAP_REPORT.read_text(encoding="utf-8")) if GAP_REPORT.exists() else {}
    says = {a["asin"]: a["amazon_says_written"] for a in json.loads((REV / "amazon_bulk_report_final.json").read_text(encoding="utf-8"))["asins"]}
    rows_by_rank = {}
    with Chrome() as c:
        pg = c.pg
        for rank, asins in GAP_ASINS.items():
            b = B[rank]
            out = REV / f'{rank:02d}_{b["slug"]}__amazon_in.jsonl'
            rws = [json.loads(l) for l in out.read_text(encoding="utf-8").splitlines()]
            rows_by_rank[rank] = (rws, {r["review_id"] for r in rws})
            rows, seen = rows_by_rank[rank]
            for asin in asins:
                if asin in rep and rep[asin].get("finished"):
                    continue
                mine = lambda: sum(1 for r in rows if r.get("asin") == asin)
                role = next((r.get("listing_role") for r in rows if r.get("asin") == asin), None)
                R = rep.setdefault(asin, {"rank": rank, "brand": b["name"], "amazon_says": says.get(asin), "before": mine(), "combos_run": 0,
                                          "combos_with_new": 0, "new_reviews": 0})
                todo = [x for x in gap_combos() if x not in seen_combo.get(asin, set())]
                zero_combos = 0
                for combo in todo:
                    if zero_combos >= GAP_STOP_AFTER or mine() >= (says.get(asin) or 0):
                        break
                    combo_new, zero_pages = 0, 0
                    for n in range(1, 11):
                        url = f"https://www.amazon.in/product-reviews/{asin}/?{combo}&pageNumber=1"
                        try:
                            if n == 1:
                                pg.goto(url, wait_until="domcontentloaded", timeout=60000)
                                pg.wait_for_timeout(1500)
                            elif not pg.evaluate(rv.JS_NEXT):
                                break
                            else:
                                pg.wait_for_timeout(3000)
                            state = rv.page_state(pg)
                            if state == "captcha":
                                log_page({"rank": rank, "asin": asin, "combo": combo, "page": n, "state": "captcha"})
                                state = wait_owner(pg, rank, asin, rows_by_rank, url)
                                if state == "ok" and n == 1:
                                    pass
                                elif state == "ok":
                                    break  # page position lost; move on, combo counted as run
                            revs = rv.parse_reviews(pg) if state == "ok" else []
                        except Exception as e:
                            state, revs = f"failed: {type(e).__name__}: {str(e)[:80]}", []
                        at, fresh = now(), 0
                        with out.open("a", encoding="utf-8") as fo:
                            for r in revs:
                                if r["review_id"] and r["review_id"] not in seen and r["text"]:
                                    seen.add(r["review_id"])
                                    r.update(rank=rank, brand=b["name"], source="amazon_in", asin=asin, star_filter=combo, source_url=pg.url,
                                             scraped_at=at, collector="local_chrome", listing_role=role)
                                    fo.write(json.dumps(r, ensure_ascii=False) + "\n")
                                    rows.append(r)
                                    fresh += 1
                        log_page({"rank": rank, "asin": asin, "combo": combo, "page": n, "state": state, "on_page": len(revs), "new": fresh})
                        heartbeat(state if state in ("ok", "captcha", "signin_wall") else "failed", rank, asin, rows_by_rank, combo)
                        combo_new += fresh
                        if state == "signin_wall":
                            print("STOP signin_wall", asin, flush=True)
                            GAP_REPORT.write_text(json.dumps(rep, indent=1), encoding="utf-8")
                            sys.exit(2)
                        if state != "ok" or not revs:
                            break
                        zero_pages = zero_pages + 1 if fresh == 0 else 0
                        if zero_pages >= 2:
                            break
                        time.sleep(random.uniform(4, 8))
                    R["combos_run"] += 1
                    R["combos_with_new"] += combo_new > 0
                    zero_combos = 0 if combo_new else zero_combos + 1
                    R["after"], R["new_reviews"] = mine(), mine() - R["before"]
                    GAP_REPORT.write_text(json.dumps(rep, indent=1), encoding="utf-8")
                    time.sleep(random.uniform(3, 6))
                R["after"], R["new_reviews"] = mine(), mine() - R["before"]
                R["finished"] = now()
                R["stop_reason"] = "reached Amazon written count" if mine() >= (says.get(asin) or 0) else (
                    f"{GAP_STOP_AFTER} combos in a row added 0" if zero_combos >= GAP_STOP_AFTER else "all new combos run")
                GAP_REPORT.write_text(json.dumps(rep, indent=1), encoding="utf-8")
                print(rank, asin, R, flush=True)


def do_report():
    B = brands()
    cfg = json.loads(CFG.read_text(encoding="utf-8"))["amazon_listings"]
    nf, out = len(filters()), []
    for rank, ls in cfg.items():
        b = B[int(rank)]
        f = REV / f'{int(rank):02d}_{b["slug"]}__amazon_in.jsonl'
        rows = [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines()] if f.exists() else []
        for L in ls:
            mine = [r for r in rows if r.get("asin") == L["asin"]]
            sf = BULK / f'{L["asin"]}.status.json'
            st = json.loads(sf.read_text()) if sf.exists() else {"done": [], "failed": []}
            w = L["amazon_written_count"]
            out.append({"rank": int(rank), "brand": b["name"], "asin": L["asin"], "role": L["role"], "title": L["title"],
                        "amazon_says_written": w, "we_got": len(mine), "got_vs_says": None if not w else f"{len(mine) / w:.0%}",
                        "other_country_rows": sum(1 for r in mine if r.get("date_text") and "India" not in r["date_text"]),
                        "filters_run": len(st["done"]), "filters_failed": len(st["failed"]), "filters_total": nf,
                        "state": ("none_on_amazon" if w == 0 else "unknown" if w is None else
                                  "done" if len(mine) >= 0.95 * w else
                                  "captcha" if st.get("skipped", "").startswith("captcha") else
                                  "shared_pool" if st.get("skipped") else
                                  "exhausted" if st.get("exhausted") else "partial"),
                        "read_state": L["read_state"],
                        "same_count_as_earlier_listing": next((o["asin"] for o in out if o["rank"] == int(rank) and w and o["amazon_says_written"] == w), None),
                        "note": "listing has 0 written reviews" if w == 0 else (
                            "written count unreadable" if w is None else None)})
    for o in out:  # equal written counts on sibling listings = Amazon merges variants into one review pool, so they add 0 new ids
        if o["same_count_as_earlier_listing"]:
            o["note"] = (o["note"] or "") + "same written count as an earlier listing of this brand: probably one shared review pool (variants), new ids unlikely"
    tot_says = sum(x["amazon_says_written"] or 0 for x in out)
    res = {"generated_at": now(), "summary": {"listings": len(out), "amazon_says_total": tot_says, "we_got_total": sum(x["we_got"] for x in out),
                                              "brands_with_listings": len(cfg)}, "asins": out}
    (REV / "amazon_bulk_report.json").write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(res["summary"]))


if __name__ == "__main__":
    cmd = sys.argv[1]
    rk = [int(x) for x in sys.argv[2:]] or sorted(brands())
    try:
        {"listings": do_listings, "curate": do_curate, "reviews": do_reviews, "report": lambda _: do_report(), "gap": do_gap}[cmd](rk)
        if cmd == "reviews":
            do_report()
            import shutil
            import subprocess
            shutil.copyfile(REV / "amazon_bulk_report.json", REV / "amazon_bulk_report_final.json")
            subprocess.run([sys.executable, str(ROOT / "src" / "04_build_deliverable.py")], cwd=ROOT, check=False)  # one rebuild when the last listing ends
            heartbeat("finished", note="report_final written and data/03_final rebuilt")
    except SystemExit:
        raise
    except BaseException as e:  # never die silently
        heartbeat("crashed", note=f"{type(e).__name__}: {str(e)[:200]}")
        raise
