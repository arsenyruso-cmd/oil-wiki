#!/usr/bin/env python3
"""
Imports Ozon Seller product report (.xlsx) into an external local inventory JSON.
Filters strictly to 'Автомобильные масла', parses stock, prices, volumes, and Ozon product URLs
(ozon.ru/product/<SKU>), and links each SKU to its matching oil-wiki/brands/<brand>/*.md card.

Usage:
  python scripts/import_ozon_inventory.py <path_to_ozon_report.xlsx> --output <external_inventory.json>
"""

import argparse
import datetime
import json
import re
import sys
from collections import Counter
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parent.parent
BUNDLE = ROOT / "data" / "wiki_data.js"

CYR_TO_LAT = str.maketrans("АВЕКМНОРСТХавекмнорстх", "ABEKMHOPCTXabekmhopctx")

STOP_WORDS = {
    "МАСЛО", "МОТОРНОЕ", "ТРАНСМИССИОННОЕ", "СИНТЕТИЧЕСКОЕ", "ПОЛУСИНТЕТИЧЕСКОЕ",
    "МИНЕРАЛЬНОЕ", "ЖИДКОСТЬ", "ДЛЯ", "АКПП", "МКПП", "ГУР", "ГИДРОУСИЛИТЕЛЯ",
    "ВАРИАТОРОВ", "РОБОТОВ", "ДВИГАТЕЛЕЙ", "ГИДРАВЛИЧЕСКОЕ", "КОМПРЕССОРНОЕ",
    "ВИЛОЧНОЕ", "МОТОЦИКЛА", "МОТО", "АВТОМОБИЛЬНОЕ", "SAE", "API", "ACEA",
    "ILSAC", "JASO", "ШТ", "КАНИСТРА", "ЖЕСТЬ", "МЕТАЛЛ", "ПЛАСТИК", "БАНКА",
    "ЛИТР", "ЛИТРА", "ЛИТРОВ", "Л", "МЛ", "ML", "L",
}


def to_int(v):
    if v is None:
        return 0
    try:
        return int(float(str(v).replace(" ", "").replace(",", ".").strip()))
    except Exception:
        return 0


def to_price(v):
    if v is None:
        return None
    try:
        return round(float(str(v).replace(" ", "").replace(",", ".").strip()))
    except Exception:
        return None


def norm_latin(s):
    return (s or "").translate(CYR_TO_LAT).upper()


def extract_sae(text):
    t = norm_latin(text)
    m = re.search(r"\b(\d{1,2}W-\d{2})\b", t)
    if m:
        return m.group(1)
    m = re.search(r"\b(\d{1,2}W\d{2})\b", t)
    if m:
        raw = m.group(1)
        idx = raw.index("W")
        return raw[: idx + 1] + "-" + raw[idx + 1 :]
    m = re.search(r"\bSAE\s*(\d{2})\b", t)
    if m:
        return f"SAE {m.group(1)}"
    return ""


def extract_volume(title):
    # Normalize "0,5 л", "1л", "4 л", "200 мл", "0.946л", "60 л"
    t = (title or "").replace(",", ".")
    # Check ml first
    m = re.search(r"(?<!\d)(\d+(?:\.\d+)?)\s*(?:мл|ml)\b", t, re.I)
    if m:
        val = float(m.group(1))
        label = f"{int(val)}мл" if val.is_integer() else f"{val:g}мл"
        return label, round(val / 1000.0, 3)
    # Check liters (avoid matching "1.5л" engine displacement if followed by words? Usually Ozon titles put pack volume with л)
    matches = re.findall(r"(?<!\d)(\d+(?:\.\d+)?)\s*(?:л|l)(?![a-zA-Zа-яА-Я])", t, re.I)
    if matches:
        # Take the last match in title (pack size is normally at the end, e.g. "ZIC X7 5W-30 ..., 4 л")
        val = float(matches[-1])
        label = f"{int(val)}л" if val.is_integer() else f"{val:g}л"
        return label, val
    return "", None


def extract_mannol_code(title):
    t = norm_latin(title)
    m = re.search(r"\bMN(\d{4})\b", t)
    if m:
        return m.group(1)
    m = re.search(r"\bMN(\d{4})-[A-Z0-9.]+\b", t)
    if m:
        return m.group(1)
    # Trailing 4-digit Mannol code (7xxx / 8xxx / 9xxx / 6xxx / 1xxx / 2xxx)
    m = re.search(r"(?:,\s*|\s)(\d{4})(?:\s*$|\s*\()", t)
    if m:
        return m.group(1)
    return ""


def extract_name_tokens(title, brand=""):
    s = title or ""
    # If brand appears later in the title (e.g. "Масло моторное ZIC X9 FE 0W-20 Синтетическое SP 1л"),
    # slice starting from brand, then cut off after descriptive/spec words
    if brand:
        m_b = re.search(re.escape(brand), s, re.I)
        if m_b:
            s = s[m_b.start():]
    s = re.split(r"\b(?:Масло|Жидкость|Синтетическое|Полусинтетическое|Минеральное)\b|,", s, maxsplit=1, flags=re.I)[0]
    s = norm_latin(s)
    # Remove trailing pack volumes like "1Л", "4Л", "6Л", "20Л"
    s = re.sub(r"\b\d+(?:[.,]\d+)?\s*(?:Л|L|МЛ|ML)\b", " ", s, flags=re.I)
    # Remove API/ACEA tokens that Ozon titles append (SP, SN, SL, CF, CI-4, etc.)
    s = re.sub(r"\b(?:SP|SN|SM|SL|SJ|CF|CG|CH|CI|CK|SQ)(?:-\d)?\b", " ", s)
    s = re.sub(r"\b(\d{1,2}W)(\d{2})\b", r"\1-\2", s)
    s = re.sub(r"[^A-Z0-9]+", " ", s).strip()
    tokens = [w for w in s.split() if w and w not in STOP_WORDS]
    return tokens


def load_wiki_brand_docs():
    if not BUNDLE.exists():
        return []
    raw = BUNDLE.read_text(encoding="utf-8", errors="ignore").strip()
    if raw.startswith("window.OIL_WIKI_DATA ="):
        raw = raw[len("window.OIL_WIKI_DATA ="):].strip()
    if raw.endswith(";"):
        raw = raw[:-1]
    docs = json.loads(raw).get("documents", [])
    return [d for d in docs if (d.get("category") or "").startswith("brand-")]


def build_brand_matchers(brand_docs):
    mannol_by_code = {}
    by_brand = {}

    for d in brand_docs:
        b = (d.get("brand") or "").upper()
        by_brand.setdefault(b, []).append(d)
        if b == "MANNOL":
            body = norm_latin((d.get("title") or "") + "\n" + (d.get("body_md") or ""))
            for code in set(re.findall(r"\bMN(\d{4})\b", body)):
                mannol_by_code.setdefault(code, d)

    return by_brand, mannol_by_code


def match_doc(brand, title, by_brand, mannol_by_code):
    b_up = brand.upper()
    if b_up not in by_brand:
        return None, ""

    # 1. Exact MANNOL 4-digit code match
    if b_up == "MANNOL":
        code = extract_mannol_code(title)
        if code and code in mannol_by_code:
            return mannol_by_code[code]["path"], f"mn_code:{code}"

    # 2. Token + SAE similarity match (ZIC, MANNOL fallback, etc.)
    sae = extract_sae(title)
    q_tokens = extract_name_tokens(title, brand)
    q_set = set(q_tokens)

    best_doc = None
    best_score = -1.0

    for d in by_brand[b_up]:
        d_title = d.get("title") or ""
        d_sae = extract_sae(d_title)
        # If both specify SAE viscosity, they MUST match
        if sae and d_sae and sae != d_sae:
            continue
        if sae and not d_sae:
            # Check body for SAE only if title had none
            body_sae = extract_sae(d.get("body_md") or "")
            if body_sae and body_sae != sae:
                continue

        d_tokens = extract_name_tokens(d_title, brand)
        d_set = set(d_tokens)
        if not d_set or not q_set:
            continue

        # Exact token set match
        if d_set == q_set:
            return d["path"], "exact_title"

        # Jaccard + subset bonus (handle e.g. "ZIC ZERO 20 0W-20" vs "ZIC ZERO 0W-20", or "ZIC TOP 5W-30" vs "ZIC TOP LS 5W-30")
        inter = d_set & q_set
        union = d_set | q_set
        # Must share at least brand + 1 product token beyond brand
        meaningful = inter - {b_up}
        if not meaningful:
            continue

        jacc = len(inter) / len(union)
        # Penalize extra critical sub-line tokens present in doc but missing in query (e.g. LS, FS, ES, FE, DIESEL, MULTI, LF, HT)
        critical = {"LS", "FS", "ES", "FE", "SE", "DIESEL", "MULTI", "LF", "HT", "HP", "TOP", "ZERO", "RACING", "UTTO", "ATF", "CVT", "DCTF", "G", "GFT", "FF"}
        diff_crit = (d_set ^ q_set) & critical
        score = jacc - 0.35 * len(diff_crit)

        if score > best_score:
            best_score = score
            best_doc = d

    if best_doc and best_score >= 0.55:
        return best_doc["path"], f"tokens:{best_score:.2f}"

    return None, ""


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Import Ozon Seller Excel report into external local inventory JSON.")
    ap.add_argument("xlsx", help="Path to Ozon Excel report (e.g. Товары_21.12.2026.xlsx)")
    ap.add_argument("--output", type=Path, required=True, help="Output JSON outside this public repository")
    args = ap.parse_args()
    out_json = args.output.resolve()
    if out_json.is_relative_to(ROOT.resolve()):
        ap.error("Inventory output must be outside the public Git repository")

    xlsx_path = Path(args.xlsx)
    if not xlsx_path.exists():
        print(f"File not found: {xlsx_path}", file=sys.stderr)
        return 1

    wb = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)
    ws = wb["Товары"] if "Товары" in wb.sheetnames else wb.active
    ws.reset_dimensions()
    rows = list(ws.iter_rows(values_only=True))
    wb.close()

    # Locate header row containing "SKU" and "Категория"
    header_idx = None
    for i, r in enumerate(rows[:10]):
        vals = [str(c).strip() if c is not None else "" for c in r]
        if "SKU" in vals and "Категория" in vals:
            header_idx = i
            headers = vals
            break

    if header_idx is None:
        print("Could not locate Ozon header row (missing 'SKU' / 'Категория').", file=sys.stderr)
        return 1

    col = {h: idx for idx, h in enumerate(headers)}
    brand_docs = load_wiki_brand_docs()
    by_brand, mannol_by_code = build_brand_matchers(brand_docs)

    items = []
    unmatched_known = []
    brand_stats = Counter()
    matched_stats = Counter()

    for r in rows[header_idx + 1 :]:
        if not r or len(r) <= col["Категория"]:
            continue
        cat = str(r[col["Категория"]] or "").strip()
        if cat != "Автомобильные масла":
            continue

        sku = str(r[col["SKU"]] or "").strip()
        if not sku:
            continue

        brand = str(r[col["Бренд"]] or "").strip()
        title = str(r[col["Название товара"]] or "").strip()
        oil_type = str(r[col["Тип"]] or "").strip()
        status = str(r[col["Статус товара"]] or "").strip()
        offer_id = str(r[col["Артикул"]] or "").strip()
        ean = str(r[col.get("Штрихкод (Серийный номер / EAN)", -1)] or "").strip() if "Штрихкод (Серийный номер / EAN)" in col else ""

        fbo = to_int(r[col["Доступно к продаже по схеме FBO, шт."]]) if "Доступно к продаже по схеме FBO, шт." in col else 0
        fbs = to_int(r[col["Доступно к продаже по схеме FBS, шт."]]) if "Доступно к продаже по схеме FBS, шт." in col else 0
        rfbs = to_int(r[col["Доступно к продаже по схеме realFBS, шт."]]) if "Доступно к продаже по схеме realFBS, шт." in col else 0
        stock_total = fbo + fbs + rfbs
        in_stock = (stock_total > 0) and (status == "Продаётся")
        price_rub = to_price(r[col["Цена на сайте, ₽"]]) if "Цена на сайте, ₽" in col else None

        vol_label, vol_num = extract_volume(title)
        sae = extract_sae(title)
        matched_path, match_how = match_doc(brand, title, by_brand, mannol_by_code)

        brand_stats[brand] += 1
        if matched_path:
            matched_stats[brand] += 1
        elif brand.upper() in by_brand and in_stock:
            unmatched_known.append((brand, sku, title))

        items.append({
            "ozon_sku": sku,
            "url": f"https://ozon.ru/product/{sku}",
            "short_url": f"ozon.ru/product/{sku}",
            "offer_id": offer_id,
            "ean": ean,
            "brand": brand,
            "type": oil_type,
            "title": title,
            "sae": sae,
            "volume": vol_label,
            "volume_l": vol_num,
            "price_rub": price_rub,
            "stock_fbo": fbo,
            "stock_fbs": fbs,
            "stock_rfbs": rfbs,
            "stock_total": stock_total,
            "status": status,
            "in_stock": in_stock,
            "doc_path": matched_path,
            "match_how": match_how,
        })

    out_json.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "imported_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source_file": xlsx_path.name,
        "total_oils": len(items),
        "in_stock_oils": sum(1 for x in items if x["in_stock"]),
        "matched_to_wiki": sum(1 for x in items if x["doc_path"]),
        "items": items,
    }
    out_json.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Imported {len(items)} oils ({payload['in_stock_oils']} in stock, {payload['matched_to_wiki']} matched to oil-wiki) -> {out_json}")
    print("\nBy brand (matched / total):")
    for b, cnt in brand_stats.most_common():
        print(f"  {b:20s}: matched={matched_stats[b]:3d} / total={cnt:3d}")

    if unmatched_known:
        print(f"\nUnmatched in-stock items for known wiki brands ({len(unmatched_known)}):")
        for b, sku, t in unmatched_known[:40]:
            print(f"  [{b}] {sku} | {t}")
        if len(unmatched_known) > 40:
            print(f"  ... and {len(unmatched_known) - 40} more")

    return 0


if __name__ == "__main__":
    sys.exit(main())
