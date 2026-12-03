"""Step 2b: read product facts from pages saved by 02_fetch_pages.py. No AI, no guessing.

Usage: python src/02_parse_products.py --rank 1
Reads data/02_raw/pages/{rank:02d}_{slug}/*.html and the fetch log (for source_url),
writes data/02_raw/products/{rank:02d}_{slug}.json (one record per page).
A field not found on the page is null. Each record keeps 'found_by' so we can audit it.
"""
import argparse
import html as htmllib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def num(s):
    if s is None:
        return None
    m = re.search(r"[\d,]+(?:\.\d+)?", str(s))
    return float(m.group().replace(",", "")) if m else None


def first(pattern, h):
    m = re.search(pattern, h, re.S)
    return htmllib.unescape(re.sub(r"\s+", " ", m.group(1))).strip() if m else None


def ld_items(h):
    items = []
    for block in re.findall(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', h, re.S):
        try:
            d = json.loads(block)
        except ValueError:
            continue
        stack = d if isinstance(d, list) else [d]
        while stack:
            x = stack.pop()
            if isinstance(x, dict):
                items.append(x)
                stack.extend(v for v in x.values() if isinstance(v, (dict, list)))
            elif isinstance(x, list):
                stack.extend(x)
    return items


def from_ld(h):
    rec = {}
    for x in ld_items(h):
        if x.get("@type") == "Product":
            rec.setdefault("product_name", x.get("name"))
            offers = x.get("offers")
            offers = offers[0] if isinstance(offers, list) and offers else offers
            if isinstance(offers, dict):
                rec.setdefault("selling_price_inr", num(offers.get("price") or offers.get("lowPrice")))
            ar = x.get("aggregateRating")
            if isinstance(ar, dict):
                rec.setdefault("rating_avg", num(ar.get("ratingValue")))
                rec.setdefault("ratings_count", num(ar.get("ratingCount")))
                rec.setdefault("reviews_count", num(ar.get("reviewCount")))
    if rec:
        rec["found_by"] = "json-ld"
    return rec


def from_amazon(h):
    rec = {
        "product_name": first(r'id="productTitle"[^>]*>(.*?)<', h),
        "selling_price_inr": num(first(r'class="a-price-whole">([\d,]+)', h)),
        "mrp_inr": num(first(r'M\.R\.P\.:.*?class="a-offscreen">(.*?)<', h)),
        "rating_avg": num(first(r'id="acrPopover"[^>]*title="([\d.]+) out of 5', h)),
        "ratings_count": num(first(r'id="acrCustomerReviewText"[^>]*>(.*?)<', h)),
        "found_by": "amazon-html",
    }
    return rec


# ---- extra facts (batch 2/3): pack size, ingredients, 1mg MRP, Flipkart counts, block detection ----
# Everything below is copied from the saved page text. Not found = None. Nothing is estimated.

def page_text(h):
    t = re.sub(r"<script.*?</script>|<style.*?</style>", "", h, flags=re.S)
    t = htmllib.unescape(re.sub(r"<[^>]+>", "|", t))
    return re.sub(r"(\|?\s*\|)+", "|", re.sub(r"\s+", " ", t))


def pack_count(pack):
    """Leading number of a pack text like '60 tablets' or '120 Count'. Used only for price/unit math."""
    m = re.match(r"\s*([\d,]+(?:\.\d+)?)\s*(tablets?|capsules?|caps?|count|sachets?|softgels?|caplets?|pieces?)\b",
                 pack or "", re.I)
    return float(m.group(1).replace(",", "")) if m else None


def blocked(h, text):
    if "all of India is here" in text:
        return "flipkart high-traffic block page"
    if len(h) < 600:
        return "page too short: " + re.sub(r"<[^>]+>", "", h).strip()[:80]
    return None


def extra_amazon(h, text):
    i = h.find('id="corePrice_feature_div"')
    core = h[i:i + 6000] if i >= 0 else ""
    sell = first(r'class="a-price[^"]*"[^>]*><span class="a-offscreen">(.*?)<', core)
    ctext = page_text(core)
    per = re.search(r"₹\s*([\d,.]+)\s*(?:per|/)\s*(\w+)", ctext)
    ing = re.search(r"Ingredients:\|(.*?)(?:\|(?:Directions|Safety Information|Legal Disclaimer|Indications)|$)", text, re.S)
    pack = re.search(r"\|(?:Net Quantity|Unit Count)\|\s*([^|]+)\|", text)
    return {
        "selling_price_inr": num(sell),
        "mrp_inr": num(first(r'M\.R\.P\.:.*?class="a-offscreen">(.*?)<', core)),
        "pack_size": pack.group(1).strip() if pack else None,
        "price_per_unit_shown": f"₹{per.group(1)} per {per.group(2)}" if per else None,
        "ingredients": ing.group(1).strip()[:1500] if ing else None,
        "key_ingredients": (lambda m: m.group(1).strip() if m else None)(re.search(r"\|Special Ingredients\|\s*([^|]+)\|", text)),
    }


def extra_amazon_mobile(h, text):
    """Amazon sometimes returns the light layout (no productTitle id): '...Brand:|X|₹sell|₹mrp|(|₹per|/count|)'."""
    t = first(r"<title>(.*?)</title>", h)
    name = re.split(r"\s:\sAmazon\.in", t or "")[0] or None
    m = re.search(r"\|Brand:\|[^|]*\|₹\s*([\d,.]+)\|(?:₹\s*([\d,.]+)\|)?(?:\(\|₹\s*([\d,.]+)\|/(\w+)\|\)\|)?", text)
    r = re.search(r"\|([\d.]+)\|\(\|([\d,]+[KkMm]?)\|\)\|", text)
    pack = re.search(r"((?:Strip|Bottle|Pack|Box|Sachet|Jar|Tube)s? of [\d.]+\s*\w+)", name or "")
    comp = re.search(r"\|Composition:\s*(.*?)\|", text)
    return {
        "product_name": name,
        "availability_note": "Currently unavailable" if "|Currently unavailable|" in text else None,
        "selling_price_inr": num(m.group(1)) if m else None,
        "mrp_inr": num(m.group(2)) if m and m.group(2) else None,
        "price_per_unit_shown": f"₹{m.group(3)} per {m.group(4)}" if m and m.group(3) else None,
        "rating_avg": num(r.group(1)) if r else None,
        "ratings_count": num(r.group(2)) if r else None,
        "pack_size": pack.group(1) if pack else None,
        "ingredients": comp.group(1).strip() if comp else None,
    }


def extra_1mg(h, text, ld):
    m = re.search(r"₹\s*([\d,.]+)\s*\|\s*MRP\s*\|\s*₹\s*([\d,.]+)", text)  # '₹sell|MRP|₹mrp'
    m2 = None if m else re.search(r"\|MRP\s*\|\s*₹\s*([\d,.]+)\s*\|\(", text)  # 'MRP|₹mrp|(' (no discount shown)
    pack = re.search(r"\|([^|]*\d[^|]*)\|ADD\|", text)
    title = first(r"<title>(.*?)</title>", h) or ""
    tpack = re.search(r"(?:bottle|strip|box|pack|sachet|jar|tube)s? of ([\d.]+ \w+)", title, re.I)
    sizes = re.search(r"\|Size:\|((?:Sold out\|)?[\d.]+ \w+\|₹[\d,.]+\|.*?)\|(?:MRP)\|", text)
    comp = re.search(r"\|Composition\|:\|(.*?)\|Marketer", text)
    desc = re.sub(r"<[^>]+>", "", re.sub(r"<br\s*/?>", "\n", ld.get("_desc", "")))
    keying = re.search(r"Key Ingredients:\s*\n?(.*?)(?:\n|$)", htmllib.unescape(desc))
    r = re.search(r"\|([\d.]+)\|([\d,]+) ratings?\|", text)
    return {
        "product_name": first(r"<h1[^>]*>(.*?)</h1>", h),
        "selling_price_inr": num(m.group(1)) if m else None,
        "mrp_inr": num(m.group(2)) if m else (num(m2.group(1)) if m2 else None),
        "pack_size": pack.group(1).strip() if pack else (tpack.group(1) if tpack and not sizes else None),
        "pack_options": sizes.group(1) if sizes else None,  # several sizes listed: the chosen one is not marked, so pack_size stays null
        "ingredients": keying.group(1).strip() if keying and keying.group(1).strip() else (comp.group(1).strip() if comp else None),
        "rating_avg": num(r.group(1)) if r else None,
        "ratings_count": num(r.group(2)) if r else None,
    }


def extra_site(h, text):
    """Brand / pharmacy sites: title, '₹sell|₹mrp|N% OFF' price pair, composition text. Anything else stays null."""
    sell = mrp = None
    m = re.search(r"₹\s*([\d,.]+)\|\s*₹\s*([\d,.]+)\|\s*(?:\d+%\s*OFF|Save)", text, re.I)  # '₹sell|₹mrp|15% OFF'
    if m:
        sell, mrp = num(m.group(1)), num(m.group(2))
    else:
        m = re.search(r"₹\s*([\d,.]+)\|MRP ₹\|\s*([\d,.]+)\|", text)  # Apollo: '₹399.6|MRP ₹|444|'
        if m:
            sell, mrp = num(m.group(1)), num(m.group(2))
    only_mrp = None if m else re.search(r"\|MRP\|\s*₹\s*([\d,.]+)\|", text)  # Amway: 'MRP|₹ 3,285.00|'
    comp = re.search(r"\|(?:Composition|COMPOSITION):?\|\s*([^|]{5,600})\|", text)
    title = first(r"<title>(.*?)</title>", h)
    pack = (re.search(r"[,\-]\s*(\d+\s*(?:Tablets?|Capsules?|Sachets?))\b", title or "", re.I)
            or re.search(r"Select Pack Size\|\s*(\d+ \w+)", text) or re.search(r"Net Quantity\|[ -]*\|(\d+ [^|]+)\|", text))
    return {
        "_fill_only": True, "_pair": bool(m),
        "product_name": re.split(r"\s[|\u2013-]\s", title)[0].strip() if title else None,
        "selling_price_inr": sell,
        "mrp_inr": mrp if m else (num(only_mrp.group(1)) if only_mrp else None),
        "pack_size": pack.group(1).strip() if pack else None,
        "ingredients": comp.group(1).strip() if comp else None,
    }


def extra_flipkart_reviews(h, text):
    m = re.search(r"\|([\d,]+) ratings? and ([\d,]+) reviews?\|", text)
    dist = re.findall(r"\|(\d)\|★\|([\d,]+)(?=\|)", text)[:5]
    t = re.search(r"<title>(.*?) Reviews:", h, re.S)
    return {
        "product_name": htmllib.unescape(t.group(1)).strip() if t else None,
        "ratings_count": num(m.group(1)) if m else None,
        "reviews_count": num(m.group(2)) if m else None,
        "rating_distribution": {s: num(c) for s, c in dist} or None,
    }


def ld_description(h):
    for x in ld_items(h):
        if x.get("@type") == "Product" and x.get("description"):
            return x["description"]
    return ""


def extra_facts(fname, h, source_url):
    """Return the extra fields for one saved page. 'status' is ok / blocked / redirect."""
    text = page_text(h)
    out = {"status": "ok", "block_reason": None}
    b = blocked(h, text)
    if b:
        out.update(status="blocked" if "flipkart" in b else "redirect_or_empty", block_reason=b)
        return out
    host = (source_url or fname).lower()
    if "amazon." in host:
        out.update(extra_amazon(h, text) if 'id="productTitle"' in h else extra_amazon_mobile(h, text))
    elif "1mg.com" in host or "1mg.com" in fname:
        out.update(extra_1mg(h, text, {"_desc": ld_description(h)}))
    elif "flipkart" in host and "/product-reviews/" in host:
        out.update(extra_flipkart_reviews(h, text))
    elif "flipkart" not in host:
        out.update(extra_site(h, text))
    return out


def with_unit_price(rec):
    n = pack_count(rec.get("pack_size"))
    if n and rec.get("selling_price_inr"):
        rec["price_per_unit_calc"] = round(rec["selling_price_inr"] / n, 2)  # selling price / pack count, both copied
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rank", type=int, required=True)
    ap.add_argument("--extra", action="store_true",
                    help="also fill pack size, ingredients, 1mg MRP, Flipkart counts, status (batch 2/3 ranks)")
    args = ap.parse_args()
    brands = json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))["brands"]
    brand = next(b for b in brands if b["rank"] == args.rank)
    tag = f'{brand["rank"]:02d}_{brand["slug"]}'

    log = ROOT / "data" / "logs" / "fetch_log.jsonl"
    file_to_meta = {}
    if log.exists():
        for line in log.read_text(encoding="utf-8").splitlines():
            e = json.loads(line)
            if e.get("ok") and e.get("rank") == brand["rank"]:
                file_to_meta[e["file"]] = e  # latest wins

    records = []
    for f in sorted((ROOT / "data" / "02_raw" / "pages" / tag).glob("*.html")):
        h = f.read_text(encoding="utf-8")
        meta = file_to_meta.get(f.name, {})
        rec = from_amazon(h) if "amazon." in f.name else from_ld(h)
        base = {k: None for k in ("product_name", "mrp_inr", "selling_price_inr", "rating_avg",
                                  "ratings_count", "reviews_count")}
        base.update({k: v for k, v in rec.items() if v is not None})
        if args.extra:
            base.update({k: None for k in ("pack_size", "price_per_unit_shown", "price_per_unit_calc",
                                           "ingredients", "key_ingredients", "rating_distribution", "pack_options")})
            ex = extra_facts(f.name, h, meta.get("url"))
            fill_only = ex.pop("_fill_only", False)  # brand sites: structured data wins, text only fills gaps
            pair = ex.pop("_pair", None)
            base.update({k: v for k, v in ex.items() if (v is not None or k in ("status", "block_reason"))
                         and not (fill_only and base.get(k) is not None)})
            if fill_only and pair is False and base.get("mrp_inr") and base.get("selling_price_inr") not in (None, base["mrp_inr"]):
                # page shows only an MRP; the JSON-LD price is not visible on the page, so it is not used
                base["selling_price_note"] = f'JSON-LD price {base["selling_price_inr"]} not shown on page; page shows MRP only'
                base["selling_price_inr"] = None
            with_unit_price(base)
            if ex["status"] != "ok":
                rec = {"found_by": ex["status"]}
                base["found_by"] = ex["status"]
            elif not rec:
                rec = {"found_by": "page-text"}
                base["found_by"] = "page-text"
        base.update(rank=brand["rank"], brand=brand["name"], page_file=f.name,
                    source_url=meta.get("url"), scraped_at=meta.get("at"))
        if not rec:
            base["found_by"] = "nothing found"
        records.append(base)
        print(json.dumps(base, ensure_ascii=False))

    dest = ROOT / "data" / "02_raw" / "products" / f"{tag}.json"
    dest.write_text(json.dumps(records, indent=2, ensure_ascii=False), encoding="utf-8")
    print("saved", dest)


if __name__ == "__main__":
    main()
