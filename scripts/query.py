#!/usr/bin/env python3
"""
Fast local CLI search over oil-wiki (primary-source specs, articles, brand catalogs, and vehicles cache).
Reads data/wiki_data.js (~0.05s) so AI agents and humans can query exact oils, approvals, and TDS without scanning hundreds of files.

Examples:
  python scripts/query.py --brand ZIC --sae 0W-20 --compare
  python scripts/query.py --brand ZIC --sae 0W-20 --spec "API SP" "ACEA C5" --compare
  python scripts/query.py --brand MANNOL --q 5W-30 "504"
  python scripts/query.py --category specifications --q "ACEA C3"
  python scripts/query.py --show brands/zic/zic-top-es-0w-20.md
"""

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUNDLE = ROOT / "data" / "wiki_data.js"
OZON_INVENTORY = ROOT / "inventory" / "ozon_oils.json"
INVENTORY_JSON = ROOT / "inventory" / "our_skus.json"
INVENTORY_TXT = ROOT / "inventory" / "our_skus.txt"


# Backward-compatible specification patterns (newer official standards supersede older ones)
SPEC_PATTERNS = {
    "API SN": r"\bAPI\s+(?:[A-Z0-9/\-\s]*?)?(?:SN(?:\s*PLUS)?|SP|SQ)\b",
    "API SN PLUS": r"\bAPI\s+(?:[A-Z0-9/\-\s]*?)?(?:SN\s*PLUS|SP|SQ)\b",
    "API SP": r"\bAPI\s+(?:[A-Z0-9/\-\s]*?)?(?:SP|SQ)\b",
    "API SQ": r"\bAPI\s+(?:[A-Z0-9/\-\s]*?)?SQ\b",
    "ILSAC GF-5": r"\b(?:ILSAC\s+)?GF-(?:5|6A?|7A?)\b",
    "ILSAC GF-6": r"\b(?:ILSAC\s+)?GF-(?:6A?|7A?)\b",
    "ILSAC GF-6A": r"\b(?:ILSAC\s+)?GF-(?:6A?|7A?)\b",
    "ILSAC GF-7": r"\b(?:ILSAC\s+)?GF-7A?\b",
    "ILSAC GF-7A": r"\b(?:ILSAC\s+)?GF-7A?\b",
    "ACEA C5": r"\bACEA\s+[^\n]*\bC[56]\b",
    "ACEA C6": r"\bACEA\s+[^\n]*\bC6\b",
    "ACEA C3": r"\bACEA\s+[^\n]*\bC3\b",
    "ACEA C2": r"\bACEA\s+[^\n]*\bC2\b",
    "ACEA A3/B4": r"\bACEA\s+[^\n]*\bA3\s*/\s*(?:B3\s*/\s*)?B4\b",
    "ACEA A5/B5": r"\bACEA\s+[^\n]*\b(?:A5\s*/\s*B5|A7\s*/\s*B7)\b",
    "DEXOS1 GEN 2": r"\bdexos\s*1(?:\s*™)?\s*Gen\s*[23]\b",
    "DEXOS1 GEN 3": r"\bdexos\s*1(?:\s*™)?\s*Gen\s*3\b",
    "GM DEXOS1 GEN 2": r"\bdexos\s*1(?:\s*™)?\s*Gen\s*[23]\b",
    "GM DEXOS1 GEN 3": r"\bdexos\s*1(?:\s*™)?\s*Gen\s*3\b",
}


def load_docs():
    docs = []
    seen_paths = set()

    if BUNDLE.exists():
        raw = BUNDLE.read_text(encoding="utf-8", errors="ignore").strip()
        prefix = "window.OIL_WIKI_DATA ="
        if raw.startswith(prefix):
            raw = raw[len(prefix):].strip()
        if raw.endswith(";"):
            raw = raw[:-1]
        data = json.loads(raw)
        for d in data.get("documents", []):
            docs.append(d)
            seen_paths.add(d.get("path", ""))
    else:
        for sd in ["official", "specifications", "articles", "brands", "vehicles"]:
            base = ROOT / sd
            if not base.exists():
                continue
            for p in sorted(base.rglob("*.md")):
                rel = p.relative_to(ROOT).as_posix()
                txt = p.read_text(encoding="utf-8", errors="ignore")
                docs.append({
                    "title": p.stem,
                    "category": sd,
                    "brand": p.parent.name.upper() if sd == "brands" else "",
                    "path": rel,
                    "source_url": "",
                    "body_md": txt,
                })
                seen_paths.add(rel)

    # Include any new vehicles/*.md not yet rebuilt into wiki_data.js
    veh_dir = ROOT / "vehicles"
    if veh_dir.exists():
        for vp in sorted(veh_dir.rglob("*.md")):
            rel = vp.relative_to(ROOT).as_posix()
            if rel in seen_paths:
                continue
            raw = vp.read_text(encoding="utf-8", errors="ignore")
            title = vp.stem
            body = raw
            if raw.startswith("---"):
                parts = raw.split("---", 2)
                if len(parts) == 3:
                    for ln in parts[1].splitlines():
                        if ln.lower().startswith("title:"):
                            title = ln.split(":", 1)[1].strip().strip('"').strip("'")
                    body = parts[2].strip()
            docs.append({
                "title": title,
                "category": "vehicles",
                "brand": "",
                "path": rel,
                "source_url": "local-cache",
                "body_md": body,
            })
            seen_paths.add(rel)

    return docs


def load_ozon_inventory():
    """Returns (by_doc_path_in_stock, all_in_stock_items) from inventory/ozon_oils.json."""
    by_doc = {}
    all_in_stock = []
    if not OZON_INVENTORY.exists():
        return by_doc, all_in_stock
    try:
        data = json.loads(OZON_INVENTORY.read_text(encoding="utf-8"))
        for it in data.get("items", []):
            if not it.get("in_stock"):
                continue
            all_in_stock.append(it)
            dp = it.get("doc_path")
            if dp:
                by_doc.setdefault(dp, []).append(it)
        for dp in by_doc:
            by_doc[dp].sort(key=lambda x: (x.get("volume_l") is None, x.get("volume_l") or 9999, x.get("price_rub") or 0))
    except Exception:
        pass
    return by_doc, all_in_stock


def format_ozon_offers(offers, max_items=4):
    if not offers:
        return "—"
    # Prefer retail packs (<= 10L) first if many packs exist, else show all
    retail = [o for o in offers if (o.get("volume_l") or 0) <= 10]
    chosen = (retail or offers)[:max_items]
    parts = []
    for o in chosen:
        vol = o.get("volume") or "?"
        price = f"{o['price_rub']}₽" if o.get("price_rub") else ""
        url = o.get("url") or f"https://ozon.ru/product/{o.get('ozon_sku', '')}"
        parts.append(f"{vol} {price} {url}".strip())
    if len(offers) > len(chosen):
        parts.append(f"+{len(offers) - len(chosen)} фас.")
    return "; ".join(parts)


def load_inventory_skus():
    skus = set()
    if INVENTORY_JSON.exists():
        try:
            data = json.loads(INVENTORY_JSON.read_text(encoding="utf-8"))
            if isinstance(data, list):
                skus.update(str(x).strip().upper() for x in data if str(x).strip())
            elif isinstance(data, dict):
                for v in data.values():
                    if isinstance(v, list):
                        skus.update(str(x).strip().upper() for x in v if str(x).strip())
        except Exception:
            pass
    if INVENTORY_TXT.exists():
        for ln in INVENTORY_TXT.read_text(encoding="utf-8", errors="ignore").splitlines():
            s = ln.split("#", 1)[0].strip().upper()
            if s:
                skus.add(s)
    return skus


def matches_sae(doc, sae_grade):
    if not sae_grade:
        return True
    pat = r"(?<![0-9A-Za-z])" + re.escape(sae_grade.strip()) + r"(?![0-9A-Za-z])"
    text = (doc.get("title") or "") + "\n" + (doc.get("body_md") or "")
    return bool(re.search(pat, text, re.I))


def matches_spec(doc, spec_str):
    norm = re.sub(r"\s+", " ", spec_str.strip()).upper()
    text = (doc.get("title") or "") + "\n" + (doc.get("body_md") or "")
    if norm in SPEC_PATTERNS:
        return bool(re.search(SPEC_PATTERNS[norm], text, re.I))
    # Flexible whitespace / slash matching for OEM approvals (e.g. "VW 508", "MB 229.71")
    escaped = re.escape(norm).replace(r"\ ", r"[\s/._-]+")
    return bool(re.search(escaped, text, re.I))


def score_doc(doc, terms):
    if not terms:
        return 1
    title_l = (doc.get("title") or "").lower()
    path_l = (doc.get("path") or "").lower()
    body_l = (doc.get("body_md") or "").lower()
    score = 0
    for term in terms:
        t = term.lower()
        in_title = t in title_l
        in_path = t in path_l
        in_body = t in body_l
        if not (in_title or in_path or in_body):
            return 0
        if in_title:
            score += 12
        if in_path:
            score += 6
        if in_body:
            score += 2
    return score


def extract_highlights(doc, terms, max_lines=6):
    body = doc.get("body_md") or ""
    lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
    picked = []
    key_patterns = ("- API", "- ACEA", "- ILSAC", "- SAE", "- JASO", "Specifications:", "Approvals:", "Viscosity:", "Артикул", "| 1 л", "| 4 л")
    for ln in lines:
        if any(p.lower() in ln.lower() for p in key_patterns) or any(t.lower() in ln.lower() for t in terms):
            if ln not in picked:
                picked.append(ln[:200])
            if len(picked) >= max_lines:
                break
    return picked


def _extract_metric(body, patterns):
    for pat in patterns:
        m = re.search(pat, body, re.I | re.M)
        if m:
            return m.group(1).strip().replace(",", ".")
    return "—"


def parse_product_summary(doc):
    body = doc.get("body_md") or ""
    title = doc.get("title") or doc.get("path")

    # Base oil summary
    base_parts = []
    if re.search(r"\b(?:ПАО|PAO|полиальфаолефин)", body, re.I):
        base_parts.append("PAO")
    if re.search(r"\bYUBASE\s*PLUS\b", body, re.I):
        base_parts.append("YUBASE+")
    elif re.search(r"\bYUBASE\b", body, re.I):
        base_parts.append("YUBASE")
    if re.search(r"\b(?:ester|эстер)", body, re.I):
        base_parts.append("Ester")
    if re.search(r"ионн(?:ой|ых)\s+жидкост", body, re.I):
        base_parts.append("Ionic")
    if re.search(r"Low\s*SAPS|низкозольн", body, re.I):
        base_parts.append("Low SAPS")
    base_str = " + ".join(base_parts) if base_parts else "—"

    # Key specs (API, ILSAC, ACEA, dexos)
    specs = []
    for ln in body.splitlines():
        s = ln.strip()
        if s.startswith("- "):
            val = s[2:].strip()
            if re.match(r"^(?:API|ACEA|ILSAC|GM\s+dexos|JASO|VW|Volkswagen|MB|Mercedes|Volvo|BMW|Porsche)", val, re.I):
                if val not in specs:
                    specs.append(val)
        elif re.match(r"^-?\s*(?:Specifications|Approvals)\s*:", s, re.I):
            specs.append(s.split(":", 1)[1].strip()[:80])
    specs_str = "; ".join(specs[:4]) if specs else "—"

    kv100 = _extract_metric(body, [
        r"\|\s*Кинематическая вязкость при 100[^|]*\|\s*([0-9.,]+)",
        r"Кинематическая вязкость при 100[^\n]*\n\s*([0-9.,]+)",
        r"\|\s*Viscosity at 100\s*°?C[^|]*\|[^|]*\|\s*([0-9.,]+)",
    ])
    flash = _extract_metric(body, [
        r"\|\s*Температура вспышки[^|]*\|\s*([0-9.,]+)",
        r"Температура вспышки[^\n]*\n\s*([0-9.,]+)",
        r"\|\s*Flashpoint[^|]*\|[^|]*\|\s*([0-9.,]+)",
    ])
    pour = _extract_metric(body, [
        r"\|\s*Температура потери текучести[^|]*\|\s*([\-−]?[0-9.,]+)",
        r"Температура потери текучести[^\n]*\n\s*([\-−]?[0-9.,]+)",
        r"\|\s*Pourpoint[^|]*\|[^|]*\|\s*([\-−]?[0-9.,]+)",
    ])
    tbn = _extract_metric(body, [
        r"\|\s*Щелочное число[^|]*\|\s*([0-9.,]+)",
        r"Щелочное число[^\n]*\n\s*([0-9.,]+)",
        r"\|\s*TBN[^|]*\|[^|]*\|\s*([0-9.,]+)",
    ])

    # SKUs (prefer 1L / 4L / 5L retail packs; fallback to any pack size like 20L/60L/200L)
    skus = []
    all_table_packs = re.findall(
        r"\|\s*([^|\n]*\b\d+\s*(?:л|литр[а-я]*|мл)[^|\n]*)\|\s*`?([0-9A-Za-z-]+)`?\s*\|",
        body,
        re.I,
    )
    retail_packs = [(v, a) for v, a in all_table_packs if re.search(r"\b(?:1|4|5)\s*(?:л|литр)", v, re.I)]
    chosen_packs = retail_packs or all_table_packs[:2]
    for vol, art in chosen_packs:
        v_short = re.sub(r"\s*литр[а-я]*", "л", vol.strip(), flags=re.I)
        v_short = re.sub(r"\s+", "", v_short)
        skus.append(f"{v_short}: {art.strip()}")
    if not skus:
        for vol, art in re.findall(r"((?:1|4|5)\s*литр[а-я]*)\s*\n\s*(\d{5,7})", body, re.I):
            v_short = re.sub(r"\s*литр[а-я]*", "л", vol.strip(), flags=re.I)
            v_short = re.sub(r"\s+", "", v_short)
            skus.append(f"{v_short}: {art.strip()}")
    if not skus:
        mn_codes = sorted(set(re.findall(r"\bMN\d{4}(?:-[145])?\b", body)))
        if mn_codes:
            skus = mn_codes[:3]
    sku_str = ", ".join(skus) if skus else "—"

    return {
        "title": title,
        "base": base_str,
        "specs": specs_str,
        "kv100": kv100,
        "flash": flash,
        "pour": pour,
        "tbn": tbn,
        "skus": sku_str,
        "path": doc.get("path", ""),
    }


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Search local oil-wiki database.")
    ap.add_argument("--brand", help="Filter by brand: ZIC, MANNOL, RAVENOL")
    ap.add_argument("--category", help="Filter by category: official, specifications, articles, brands, brand-zic, brand-mannol, brand-ravenol, vehicles")
    ap.add_argument("--sae", help="Exact SAE viscosity grade filter (e.g. 0W-20, 5W-30, 75W-90)")
    ap.add_argument("--spec", nargs="+", default=[], help="Required spec(s) with backward-compatible matching (e.g. 'API SP' 'ACEA C5')")
    ap.add_argument("--q", nargs="+", default=[], help="Required free-text search terms (all must match)")
    ap.add_argument("--in-stock", action="store_true", help="Filter to products whose SKU appears in inventory/our_skus.json or .txt")
    ap.add_argument("--compare", action="store_true", help="Print a compact TDS + approvals + SKU comparison table")
    ap.add_argument("--limit", type=int, default=12, help="Max results to return (default: 12)")
    ap.add_argument("--full", action="store_true", help="Print full Markdown body of matched documents")
    ap.add_argument("--show", help="Print a specific document by relative path (e.g. brands/zic/zic-zero-20-0w-20.md)")
    args = ap.parse_args()

    docs = load_docs()
    ozon_by_doc, ozon_all_in_stock = load_ozon_inventory()

    if args.show:
        target = args.show.replace("\\", "/").lstrip("./")
        for d in docs:
            if d["path"] == target:
                print(f"=== {d['title']} ===")
                print(f"Path: {d['path']}")
                print(f"Source: {d.get('source_url', '')}\n")
                print(d.get("body_md", ""))
                offers = ozon_by_doc.get(d["path"], [])
                if offers:
                    print("\n## Наличие на Ozon\n")
                    print("| Фасовка | Остаток | Цена | Ссылка Ozon | Название на Ozon |")
                    print("| --- | --- | --- | --- | --- |")
                    for o in offers:
                        pr = f"{o['price_rub']} ₽" if o.get("price_rub") else "—"
                        print(f"| {o.get('volume') or '—'} | {o.get('stock_total', 0)} шт. | {pr} | {o.get('url')} | {o.get('title')} |")
                return 0
        fp = ROOT / target
        if fp.exists():
            print(fp.read_text(encoding="utf-8", errors="ignore"))
            return 0
        print(f"Not found: {target}", file=sys.stderr)
        return 1

    inv_skus = load_inventory_skus() if (args.in_stock and not ozon_by_doc) else set()
    if args.in_stock and not ozon_by_doc and not inv_skus:
        print("[WARN] --in-stock requested, but inventory/ozon_oils.json (or our_skus.*) is missing or empty.", file=sys.stderr)

    brand_f = (args.brand or "").strip().upper()
    cat_f = (args.category or "").strip().lower()

    matched = []
    for d in docs:
        if brand_f and (d.get("brand") or "").upper() != brand_f:
            continue
        if cat_f:
            dc = (d.get("category") or "").lower()
            if cat_f == "brands":
                if not dc.startswith("brand-"):
                    continue
            elif dc != cat_f:
                continue
        if not matches_sae(d, args.sae):
            continue
        if args.spec and not all(matches_spec(d, sp) for sp in args.spec):
            continue
        if args.in_stock:
            if ozon_by_doc:
                if d.get("path") not in ozon_by_doc:
                    continue
            elif inv_skus:
                body_up = (d.get("body_md") or "").upper()
                if not any(sku in body_up for sku in inv_skus):
                    continue
        sc = score_doc(d, args.q)
        if sc > 0:
            matched.append((sc, d))

    matched.sort(key=lambda x: (-x[0], x[1].get("title", "")))
    print(f"Matches: {len(matched)} (showing top {min(len(matched), args.limit)})\n")

    shown = [d for _, d in matched[: args.limit]]

    if args.compare:
        print("| Продукт | База | Допуски | KV100 | Вспышка °C | Застыв. °C | TBN | Ozon (в наличии) | Path |")
        print("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
        for d in shown:
            row = parse_product_summary(d)
            ozon_str = format_ozon_offers(ozon_by_doc.get(d.get("path", ""), []))
            print(
                f"| {row['title']} | {row['base']} | {row['specs']} | {row['kv100']} | "
                f"{row['flash']} | {row['pour']} | {row['tbn']} | {ozon_str} | `{row['path']}` |"
            )
        return 0

    for d in shown:
        print(f"[{d.get('category')}] {d.get('title')}")
        print(f"  Path:   {d.get('path')}")
        if d.get("source_url"):
            print(f"  Source: {d.get('source_url')}")
        offers = ozon_by_doc.get(d.get("path", ""), [])
        if offers:
            print(f"  Ozon:   {format_ozon_offers(offers)}")
        if args.full:
            print("-" * 60)
            print(d.get("body_md", ""))
            print("=" * 60)
        else:
            for hl in extract_highlights(d, args.q):
                print(f"  | {hl}")
        print()

    # Fallback: if no wiki docs matched a brand that exists in Ozon inventory (e.g. Rosneft, Wolf, FANFARO), surface direct Ozon rows
    if not matched and ozon_all_in_stock and (brand_f or args.sae or args.q):
        direct = []
        for it in ozon_all_in_stock:
            if brand_f and (it.get("brand") or "").upper() != brand_f:
                continue
            if args.sae and (it.get("sae") or "").upper() != args.sae.strip().upper():
                continue
            title_l = (it.get("title") or "").lower()
            if args.q and not all(t.lower() in title_l for t in args.q):
                continue
            direct.append(it)
        if direct:
            print(f"Direct Ozon inventory matches (brand not yet in oil-wiki/brands/): {len(direct)}\n")
            for it in direct[: args.limit]:
                pr = f"{it['price_rub']}₽" if it.get("price_rub") else ""
                print(f"  [{it['brand']}] {it['title']} | {it['stock_total']} шт. | {pr} | {it['url']}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
