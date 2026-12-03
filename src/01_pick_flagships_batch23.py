"""Step 1c: write config/flagships_batch23.json for the 14 non-digital-first brands.

The picks below are mine (agent), made from Exa titles on 2026-12-01. Each pick is a substring
that must match exactly one URL that Exa returned (data/01_urls/*.json), so no URL is invented.
Platform = None means no matching product was found; the reason is stored.
Run: python src/01_pick_flagships_batch23.py
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLATS = ("amazon_in", "flipkart", "tata_1mg", "brand_website")
DOMAIN = {"amazon_in": "amazon.in", "flipkart": "flipkart.com", "tata_1mg": "1mg.com"}

# rank: (flagship name, why, {platform: (url substring, note)})
PICKS = {
    6: ("Tata 1mg Joint Support Advanced Tablet (glucosamine, MSM, chondroitin)",
        "Joint-support SKU that Amazon, 1mg and BigBasket all list as the main formula.",
        {"amazon_in": ("B0CV3LTPVP", ""),
         "flipkart": ("tata-1mg-glucosamine-hcl-1500-mg-tablets/p/itmdebd", "different SKU (Glucosamine HCL 1500); Joint Support Advanced not found on Flipkart"),
         "tata_1mg": ("joint-support-advanced-tablet-with-glucosamine-msm-chondroitin-by-tata-1m", ""),
         "brand_website": (None, "the brand's own site is 1mg.com (see tata_1mg)")}),
    9: ("Cartigen 1500 Tablet",
        "Pharmed's glucosamine 1500 mg tablet; the only Cartigen variant listed on Amazon, Flipkart, 1mg and the brand site.",
        {"amazon_in": ("B087PMJN2V", ""), "flipkart": ("cartigen-1500mg-tablet-30-tab", ""),
         "tata_1mg": ("drugs/cartigen-1500-tablet-346621", ""),
         "brand_website": ("pharmedlimited.com/joint-and-bone-health/cartigen-1500-tablets.php", "")}),
    10: ("Jointace Trio Capsules",
         "Only Jointace variant listed on Amazon, Flipkart and 1mg together.",
         {"amazon_in": ("B0HPG1WJK7", ""),
          "flipkart": ("jointace-trio-capsules-tri-active-formula-support-flexible-joints/p/itm7", ""),
          "tata_1mg": ("jointace-trio-capsule", ""),
          "brand_website": ("meyer.co.in/site3/jointace/", "brand page for Jointace in general, not Trio only")}),
    13: ("GNC Triflex Fast Acting",
         "GNC India's joint product; on Amazon, Flipkart and 1mg.",
         {"amazon_in": ("B07P73GH8C", ""), "flipkart": ("gnc-triflex-fast-acting", ""),
          "tata_1mg": ("gnc-triflex-fast-acting", ""),
          "brand_website": (None, "no India brand site page found by Exa (gnc.com is the US site)")}),
    14: ("Swisse Ultiboost Joint Repair",
         "Swisse's joint product with its own page on swisse.co.in and Amazon.",
         {"amazon_in": ("B08435NGYD", ""),
          "flipkart": (None, "Exa found only Swisse fish oil, calcium and vitamin D3 on Flipkart"),
          "tata_1mg": ("swisse-ultiboost-glucosamine-sulfate-tablet-otc894112", "different SKU (Glucosamine Sulfate+)"),
          "brand_website": ("swisse.co.in/products/swisse-joint-repair", "")}),
    15: ("Apollo Life Joint Health (New Formula) Tablets",
         "Apollo's own joint product; Exa found it only on apollopharmacy.in.",
         {"amazon_in": (None, "Exa found only Apollo Life turmeric, fish oil, multivitamin and gel"),
          "flipkart": (None, "Exa found no Apollo Life joint tablet"),
          "tata_1mg": (None, "Exa found no Apollo Life joint tablet"),
          "brand_website": ("apollopharmacy.in/otc/apollo-life-joint-health-new-formula-tablets-30-s", "Apollo Pharmacy page (Apollo Life is its private label)")}),
    17: ("Himalaya Shallaki Bone & Joint Wellness Tablet",
         "Himalaya's joint SKU listed on Amazon, Flipkart, 1mg and himalayawellness.in.",
         {"amazon_in": ("B006FE0LO0", ""), "flipkart": ("himalaya/p/itmf6bzrzashfggk", ""),
          "tata_1mg": ("himalaya-wellness-pure-herbs-shallaki-bone-joint", ""),
          "brand_website": ("himalayawellness.in/products/shallaki", "")}),
    18: ("Durajoint Plus Capsule",
         "OTC joint capsule on 1mg; the other Durajoint listings are prescription tablets.",
         {"amazon_in": (None, "Exa found no Durajoint on Amazon"), "flipkart": (None, "Exa found no Durajoint on Flipkart"),
          "tata_1mg": ("durajoint-plus-capsule", ""),
          "brand_website": (None, "abbott.in has no Durajoint page in Exa results")}),
    19: ("Cartilox Sachet",
         "Dr. Reddy's main Cartilox listing on 1mg.",
         {"amazon_in": (None, "Exa found no Cartilox on Amazon"), "flipkart": (None, "Exa found no Cartilox on Flipkart"),
          "tata_1mg": ("cartilox-sachet-for-joint-health-otc341816", ""),
          "brand_website": (None, "drreddys.com has no Cartilox page in Exa results")}),
    20: ("Clagen Capsule",
         "Only Clagen product found; on Amazon and 1mg.",
         {"amazon_in": ("B09ZDLDBT7", ""), "flipkart": (None, "Exa found no Clagen on Flipkart"),
          "tata_1mg": ("clagen-capsule-gluten-free-otc911501", ""),
          "brand_website": (None, "no Sundyota Clagen page found")}),
    21: ("Afpin-CL Capsule",
         "Zuventus's Afpin CL; on Amazon, 1mg and zuventus.com.",
         {"amazon_in": ("B09ZDFYSS9", ""), "flipkart": (None, "Exa found no Afpin CL on Flipkart"),
          "tata_1mg": ("afpin-cl-capsule-otc389012", ""),
          "brand_website": ("zuventus.com/products/afpin-cl", "")}),
    22: ("Cartioflex Tablet",
         "Base Cartioflex product on 1mg (Cartioflex Forte is the stronger variant).",
         {"amazon_in": (None, "Exa found no Cartioflex on Amazon"), "flipkart": (None, "Exa found no Cartioflex on Flipkart"),
          "tata_1mg": ("cartioflex-tablet-otc709670", ""),
          "brand_website": (None, "no MRL Pharma Cartioflex page found; only pharmacy retailers")}),
    24: ("Organic India Flexibility Capsules",
         "Organic India's joint product; on Amazon, Flipkart, 1mg and its site.",
         {"amazon_in": ("B074N7X91F", ""),
          "flipkart": ("organic-india-flexibility-60-capsules-bottle/product-reviews", "review page URL from Exa"),
          "tata_1mg": ("organic-india-flexibility-veg-capsule-relieves-joint-pain-otc558886", ""),
          "brand_website": ("organicindia.com/products/flexibility-180-cap", "180-capsule pack; Amazon pick is 60")}),
    25: ("Amway Nutrilite Glucosamine HCl with Boswellia",
         "Nutrilite's joint product on Amazon, Flipkart and amway.in.",
         {"amazon_in": ("B00PA4G7SU", ""),
          "flipkart": ("amway-nutrilite-glucosamine-hcl-boswellia-120n-tablets/product-reviews", "review page URL from Exa"),
          "tata_1mg": (None, "Exa found no Nutrilite on 1mg"),
          "brand_website": ("amway.in/nutrilite-glucosamine-hcl-with-boswellia/p/329865ID", "")}),
}


def all_urls(brand):
    f = next((ROOT / "data" / "01_urls").glob(f'{brand["rank"]:02d}_*.json'))
    d = json.loads(f.read_text(encoding="utf-8-sig"))
    urls = [r for v in d["sources"].values() for r in v]
    urls += [r for t in d.get("targeted", []) for r in t["results"]]
    return {r["url"]: r["title"] for r in urls}


def main():
    brands = {b["rank"]: b for b in json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))["brands"]}
    out = {"_note": "Flagship picks by the agent from Exa results (2026-12-01). NOT confirmed by the client. "
                    "Titles are from Exa search; the page title is in data/02_raw/products/. url null = not found; see 'note'."}
    for rank, (name, why, plats) in PICKS.items():
        cur = {"brand": brands[rank]["name"], "flagship": name, "why": why, "platforms": {}}
        urls = all_urls(brands[rank])
        for p in PLATS:
            sub, note = plats[p]
            if sub is None:
                cur["platforms"][p] = {"url": None, "title_from_exa": None, "note": note}
                continue
            dom = DOMAIN.get(p)
            hits = [u for u in urls if sub in u and (dom is None or dom in u.split("/")[2])]
            if not hits:
                raise SystemExit(f"rank {rank} {p}: no URL contains {sub!r}")
            u = sorted(hits, key=len)[0]
            cur["platforms"][p] = {"url": u, "title_from_exa": urls[u], "note": note}
        out[str(rank)] = cur
    dest = ROOT / "config" / "flagships_batch23.json"
    dest.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    n = sum(1 for r in out.values() if isinstance(r, dict) for v in r["platforms"].values() if v["url"])
    print("saved", dest, "urls:", n)


if __name__ == "__main__":
    main()
