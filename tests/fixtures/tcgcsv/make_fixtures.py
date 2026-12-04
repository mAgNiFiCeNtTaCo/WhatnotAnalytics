"""Builds the small TCGCSV fixture files in this folder from real answers saved on 2026-12-03.

Not run by the tests. Kept so the fixtures can be rebuilt:
    python make_fixtures.py <folder with the saved real answers> <folder with one extracted real archive>
The real answers were fetched once, politely (own User-Agent, half a second apart): last-updated.txt, the group
lists of categories 2, 3 and 68, products and prices of one group per category, and the archive of 2026-11-25.
Product lists are cut down to a few products; long card texts are dropped; everything else is as TCGCSV sent it.
"""
import json
import sys
from pathlib import Path

import py7zr

HERE = Path(__file__).resolve().parent
PICKS = {2: 24808, 3: 24831, 68: 24834}        # Magnificent Maestros, ME06 Delta Reign, OP18 release event cards
EXTRA_GROUPS = {2: [24822, 24806], 3: [24938], 68: [24820]}     # also listed (one upcoming); no product files
ARCHIVE_DAY = "2026-11-25"
KEEP_EXT = ("Number", "Rarity", "UPC")


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def dump(name, obj):
    (HERE / name).write_text(json.dumps(obj, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def main(src, extracted):
    src, extracted = Path(src), Path(extracted)
    (HERE / "last-updated.txt").write_text((src / "last-updated.txt").read_text(encoding="utf-8"), encoding="utf-8")
    kept_products = {}
    for cat, gid in PICKS.items():
        groups = load(src / ("groups-%d.json" % cat))
        want = {gid, *EXTRA_GROUPS[cat]}
        old = sorted((g for g in groups["results"] if g["publishedOn"] < "2022-01-01"), key=lambda g: g["groupId"])[:1]
        rows = [g for g in groups["results"] if g["groupId"] in want] + old
        dump("groups-%d.json" % cat, dict(groups, totalItems=len(rows), results=rows))

        products = load(src / ("products-%d-%d.json" % (cat, gid)))
        prices = load(src / ("prices-%d-%d.json" % (cat, gid)))
        market = {}
        for r in prices["results"]:
            market[r["productId"]] = max(market.get(r["productId"], 0), r.get("marketPrice") or 0)
        sealed, singles = [], []
        for p in products["results"]:
            names = {e["name"] for e in p.get("extendedData") or []}
            (singles if "Number" in names else sealed).append(p)
        singles.sort(key=lambda p: market.get(p["productId"], 0), reverse=True)
        chosen = sealed[:12] + singles[:2] + singles[-2:]
        for p in chosen:
            p["extendedData"] = [e for e in p.get("extendedData") or [] if e["name"] in KEEP_EXT]
        ids = {p["productId"] for p in chosen}
        kept_products[(cat, gid)] = ids
        dump("products-%d-%d.json" % (cat, gid), dict(products, totalItems=len(chosen), results=chosen))
        dump("prices-%d-%d.json" % (cat, gid),
             dict(prices, results=[r for r in prices["results"] if r["productId"] in ids]))

    # a tiny archive in the real layout and the real compression (PPMd), cut from the real archive of that day
    stage = HERE / "_stage"
    files = []
    for (cat, gid), ids in kept_products.items():
        real = extracted / ARCHIVE_DAY / str(cat) / str(gid) / "prices"
        if not real.exists():
            continue
        data = load(real)
        data["results"] = [r for r in data["results"] if r["productId"] in ids]
        files.append(("%s/%d/%d/prices" % (ARCHIVE_DAY, cat, gid), data))
    # a category we never read (Magic = 1) must be skipped by the reader
    files.append(("%s/1/1/prices" % ARCHIVE_DAY, {"success": True, "errors": [], "results": [
        {"productId": 1, "lowPrice": 1.0, "midPrice": 1.0, "highPrice": 1.0, "marketPrice": 1.0,
         "directLowPrice": None, "subTypeName": "Normal"}]}))
    out = HERE / ("prices-%s.ppmd.7z" % ARCHIVE_DAY)
    out.unlink(missing_ok=True)
    with py7zr.SevenZipFile(out, "w", filters=[{"id": py7zr.FILTER_PPMD, "order": 6, "mem": 24}]) as z:
        for name, data in files:
            p = stage / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(data), encoding="utf-8")
            z.write(p, name)
    import shutil
    shutil.rmtree(stage, ignore_errors=True)
    print("fixtures written to", HERE)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
