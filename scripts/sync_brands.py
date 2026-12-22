#!/usr/bin/env python3
"""
Oil Wiki Brand Catalog Syncer (v2 — brand-specific extractors)
Scrapes real, official product data directly from:
  1. MANNOL  (https://www.mannol.de/ru/produkty — specs, approvals, recommendations, description, volumes)
  2. ZIC     (https://zicoil.ru/sitemap_iblock_5.xml — advantages, SKUs, specs, physico-chemical table)
  3. RAVENOL (https://www.ravenol.de/sitemap.xml — approvals, recommendations, viscosity, Technical Product Data table)

Zero invented facts. Pure Python stdlib.
"""

import argparse
import concurrent.futures
import datetime
import html
import json
import re
import shutil
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
}

MANNOL_OIL_CATEGORIES = [
    "https://www.mannol.de/ru/produkty/motornye-masla-dlya-legkovykh-avtomobilei",
    "https://www.mannol.de/ru/produkty/motornye-masla-dlya-gruzovogo-i-avtobusnogo-parka",
    "https://www.mannol.de/ru/produkty/bsesezonnye-motornye-masla",
    "https://www.mannol.de/ru/produkty/masla-dlya-akpp",
    "https://www.mannol.de/ru/produkty/masla-dlya-mkpp",
    "https://www.mannol.de/ru/produkty/atf-premium-quality-line",
    "https://www.mannol.de/ru/produkty/masla-dlya-mototekhniki-i-navesnykh-motorov",
    "https://www.mannol.de/ru/produkty/masla-dlya-selskokhozyaistvennoi-i-stroitelnoi-tekhniki",
]


def fetch_url(url, timeout=20):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def strip_tags(s):
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"</(?:p|div|li|tr|h\d)>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in s.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def clean_slug(url):
    slug = url.rstrip("/").split("/")[-1]
    slug = re.sub(r"\.html?$", "", slug, flags=re.I)
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", slug).strip("-").lower()
    return slug or "product"


# =============================================================================
# 1. MANNOL EXTRACTOR (mannol.de/ru)
# =============================================================================
def parse_mannol(url):
    h = fetch_url(url)
    tm = re.search(r"<title>(.*?)</title>", h, re.S | re.I)
    title = html.unescape(re.sub(r"\s+", " ", tm.group(1))).strip() if tm else clean_slug(url)
    title = re.sub(r"\s*[\|\-–—]\s*MANNOL.*$", "", title, flags=re.I).strip()
    if not title.upper().startswith("MANNOL"):
        title = f"MANNOL {title}"

    # Extract SKU code like 7202 / MN7202
    sku_m = re.search(r"\b(MN\d{4}[A-Z0-9-]*)\b", h)
    sku = sku_m.group(1) if sku_m else ""

    def extract_li_block(cls_name):
        m = re.search(rf'class="{cls_name}"[^>]*>(.*?)</div>', h, re.S)
        if not m:
            return []
        items = [html.unescape(re.sub(r"<[^>]+>", "", x)).strip() for x in re.findall(r"<li[^>]*>(.*?)</li>", m.group(1), re.S)]
        # dedupe preserving order
        seen, out = set(), []
        for it in items:
            if it and it not in seen:
                seen.add(it)
                out.append(it)
        return out

    specs = extract_li_block("specifications_category")
    approvals = extract_li_block("approval_category")
    recs = extract_li_block("recommendation_category")

    # Volumes / packaging codes (MNxxxx-1, MNxxxx-4, etc.)
    vols = sorted(set(re.findall(r"\bMN\d{4}-[A-Za-z0-9.]+\b", h)))

    # Product description text (located after product-description or containing 'Свойства продукта')
    desc_text = ""
    dm = re.search(r'<div[^>]+class="[^"]*(?:product-description|description-text|tab-description)[^"]*"[^>]*>(.*?)</div>', h, re.S)
    if dm and len(dm.group(1)) > 100:
        desc_text = strip_tags(dm.group(1))
    else:
        # Locate paragraph containing 'Свойства продукта' or main Russian text block
        idx = h.find("Свойства продукта")
        if idx != -1:
            start = h.rfind("<div", 0, idx)
            end = h.find("</div>", idx)
            if start != -1 and end != -1:
                desc_text = strip_tags(h[start:end])
        if not desc_text:
            # Fallback: find largest Russian <p> / <div> block inside body
            blocks = re.findall(r"<(?:p|div)[^>]*>([^<]*(?:<br\s*/?>[^<]*){2,})</(?:p|div)>", h, re.S)
            ru_blocks = [strip_tags(b) for b in blocks if re.search(r"[А-Яа-я]{5,}", b)]
            if ru_blocks:
                desc_text = max(ru_blocks, key=len)

    if not specs and not recs and not desc_text:
        return None

    md = [f"# {title}\n"]
    if sku:
        md.append(f"**Артикул / код:** `{sku}`\n")
    if specs:
        md.append("## Спецификации (Specifications)\n")
        md.extend(f"- {s}" for s in specs)
        md.append("")
    if approvals:
        md.append("## Официальные одобрения (Approval)\n")
        md.extend(f"- {a}" for a in approvals)
        md.append("")
    if recs:
        md.append("## Соответствия и рекомендации (Recommendation)\n")
        md.extend(f"- {r}" for r in recs)
        md.append("")
    if desc_text:
        md.append("## Описание и свойства\n")
        md.append(desc_text)
        md.append("")
    if vols:
        md.append("## Фасовки\n")
        md.append(", ".join(f"`{v}`" for v in vols))
        md.append("")

    return title, "\n".join(md).strip()


# =============================================================================
# 2. ZIC EXTRACTOR (zicoil.ru)
# =============================================================================
def parse_zic(url):
    h = fetch_url(url)
    tm = re.search(r"<title>(.*?)</title>", h, re.S | re.I)
    title = html.unescape(re.sub(r"\s+", " ", tm.group(1))).strip() if tm else clean_slug(url)
    title = re.sub(r"\s*[\|\-–—]\s*(?:SK\s*)?ZIC.*$", "", title, flags=re.I).strip()
    if not title.upper().startswith("ZIC"):
        title = f"ZIC {title}"

    # Split into scd-row sections
    row_splits = re.split(r'<div class="scd-row[^>]*>', h)
    if len(row_splits) < 2:
        return None

    md = [f"# {title}\n"]
    # Short intro/subtitle if present before first scd-row
    intro_m = re.search(r'<div class="[^"]*scd-head[^"]*"[^>]*>(.*?)</div>\s*</div>', row_splits[0], re.S)
    if intro_m:
        intro_txt = strip_tags(intro_m.group(1))
        if intro_txt and len(intro_txt) > 15:
            md.append(intro_txt + "\n")

    for raw_row in row_splits[1:]:
        # Trim at footer/next section
        for stop in ["<footer", "Похожие товары", "К списку продуктов"]:
            si = raw_row.find(stop)
            if si != -1:
                raw_row = raw_row[:si]

        st_m = re.search(r'<span class="scd-rl-status"[^>]*>(.*?)</span>', raw_row, re.S)
        sec_name = strip_tags(st_m.group(1)).strip() if st_m else ""
        sec_low = sec_name.lower()

        if "спецификац" in sec_low:
            items = [strip_tags(x).strip() for x in re.findall(r'<span class="scd-c-descr"[^>]*>(.*?)</span>', raw_row, re.S)]
            items = [x for x in items if x]
            if items:
                md.append("## Спецификации и допуски\n")
                md.extend(f"- {it}" for it in items)
                md.append("")
        elif "фасовк" in sec_low:
            sku_rows = []
            si_chunks = re.split(r'<div class="scd-si-row"[^>]*>', raw_row)
            for srow in si_chunks[1:]:
                vals = [strip_tags(v).strip() for v in re.findall(r'<span class="scd-si-descr"[^>]*>(.*?)</span>', srow, re.S)]
                vals = [v for v in vals if v]
                if len(vals) >= 2:
                    sku_rows.append((vals[0], vals[1]))
            if sku_rows:
                md.append("## Фасовка и артикулы\n")
                md.append("| Фасовка | Артикул |")
                md.append("| --- | --- |")
                for vol, art in sku_rows:
                    md.append(f"| {vol.replace('|', '/')} | `{art.replace('|', '/')}` |")
                md.append("")
            else:
                txt = strip_tags(re.sub(r'<div class="scd-r-left".*?</div>', "", raw_row, flags=re.S))
                if txt:
                    md.append("## Фасовка и артикулы\n")
                    md.append(txt + "\n")
        elif "характеристик" in sec_low:
            # Extract TDS key/value rows from <div class="scd-chars-table"><li><span>k</span><span>v</span></li>
            pairs = []
            ct_m = re.search(r'<div class="scd-chars-table"[^>]*>(.*?)</div>', raw_row, re.S)
            if ct_m:
                for li in re.findall(r"<li[^>]*>(.*?)</li>", ct_m.group(1), re.S):
                    spans = [strip_tags(s).strip() for s in re.findall(r"<span[^>]*>(.*?)</span>", li, re.S)]
                    spans = [s for s in spans if s]
                    if len(spans) >= 2:
                        pairs.append((spans[0], spans[1]))
            if not pairs:
                pairs = re.findall(
                    r'<div class="[^"]*scd-ch-row[^"]*"[^>]*>.*?<div[^>]*>(.*?)</div>.*?<div[^>]*>(.*?)</div>',
                    raw_row,
                    re.S,
                )
            md.append("## Физико-химические характеристики (TDS)\n")
            if pairs:
                md.append("| Показатель | Значение |")
                md.append("| --- | --- |")
                for k, v in pairs:
                    md.append(f"| {strip_tags(k).replace('|', '/')} | {strip_tags(v).replace('|', '/')} |")
                md.append("")
            else:
                body = strip_tags(re.sub(r'<div class="scd-r-left".*?</div>', "", raw_row, flags=re.S))
                if body:
                    md.append(body + "\n")
        elif "преимуществ" in sec_low or "описан" in sec_low:
            body = strip_tags(re.sub(r'<div class="scd-r-left".*?</div>', "", raw_row, flags=re.S))
            if body:
                md.append(f"## {sec_name.capitalize()}\n")
                md.append(body + "\n")
        elif "документац" in sec_low:
            pdfs = re.findall(r'href=["\']([^"\']+\.pdf)["\']', raw_row, re.I)
            if pdfs:
                md.append("## Официальная документация (PDF)\n")
                for p in sorted(set(pdfs)):
                    full_p = p if p.startswith("http") else "https://zicoil.ru" + p
                    md.append(f"- {full_p}")
                md.append("")

    final_md = "\n".join(md).strip()
    if len(final_md) < 100:
        return None
    return title, final_md


# =============================================================================
# 3. RAVENOL EXTRACTOR (ravenol.de/en)
# =============================================================================
def parse_ravenol(url):
    h = fetch_url(url)
    h1_m = re.search(r"<h1[^>]*>(.*?)</h1>", h, re.S)
    title = strip_tags(h1_m.group(1)).strip() if h1_m else clean_slug(url)
    # Skip category pages (their title doesn't start with RAVENOL)
    if "ravenol" not in title.lower():
        return None

    md = [f"# {title}\n"]

    # Key structured fields (<div class="product__text">)
    ptexts = re.findall(r'<div class="product__text">(.*?)</div>', h, re.S)
    if ptexts:
        md.append("## Specifications & Approvals\n")
        for p in ptexts:
            line = re.sub(r"\s+", " ", strip_tags(p)).strip()
            line = re.sub(r"\s+:", ":", line)
            if line:
                md.append(f"- {line}")
        md.append("")

    # Description / Application Notes / Characteristics
    # Find main product description blocks
    desc_m = re.search(r'<div class="product__description[^"]*"[^>]*>(.*?)</div>', h, re.S)
    if desc_m:
        dt = strip_tags(desc_m.group(1))
        if dt:
            md.append("## Description\n")
            md.append(dt + "\n")

    for sec_title in ["Application Note", "Characteristics", "Classification"]:
        sm = re.search(rf"<h[234][^>]*>\s*{sec_title}s?\s*</h[234]>(.*?)(?=<h[234]|</section|<div class=\"product__|$)", h, re.S | re.I)
        if sm:
            st = strip_tags(sm.group(1))
            if st and len(st) > 15:
                md.append(f"## {sec_title}\n")
                md.append(st + "\n")

    # Technical Product Data table (Ravenol uses div-rows or table rows after 'Technical Product Data')
    tidx = h.find("Technical Product Data")
    if tidx != -1:
        tchunk = h[tidx : tidx + 15000]
        # Stop before footer / similar products
        for stop in ["</section>", "Similar products", "Related products", "Download", "<footer"]:
            si = tchunk.find(stop)
            if si != -1 and si > 200:
                tchunk = tchunk[:si]
        # Try <tr> rows first, else div rows
        trs = re.findall(r"<tr[^>]*>(.*?)</tr>", tchunk, re.S)
        rows = []
        for tr in trs:
            cells = [re.sub(r"\s+", " ", strip_tags(c)).strip().replace("|", "/") for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, re.S)]
            if len(cells) >= 2 and any(cells):
                rows.append(cells)
        if not rows:
            # Ravenol div-grid rows: look for 4-column groups (Property, Unit, Data, Audit)
            drows = re.findall(r'<div class="[^"]*table__row[^"]*"[^>]*>(.*?)</div>\s*</div>', tchunk, re.S)
            for dr in drows:
                cells = [re.sub(r"\s+", " ", strip_tags(c)).strip().replace("|", "/") for c in re.findall(r"<div[^>]*>(.*?)</div>", dr, re.S)]
                cells = [c for c in cells if c]
                if len(cells) >= 2:
                    rows.append(cells)
        if rows:
            max_c = max(len(r) for r in rows)
            norm = [r + [""] * (max_c - len(r)) for r in rows]
            md.append("## Technical Product Data (TDS)\n")
            md.append("| " + " | ".join(norm[0]) + " |")
            md.append("| " + " | ".join(["---"] * max_c) + " |")
            for r in norm[1:]:
                md.append("| " + " | ".join(r) + " |")
            md.append("")
        else:
            raw_tds = strip_tags(tchunk)
            if len(raw_tds) > 40:
                md.append("## Technical Product Data (TDS)\n")
                md.append(raw_tds + "\n")

    final_md = "\n".join(md).strip()
    if len(final_md) < 120:
        return None
    return title, final_md


def process_task(task):
    brand, url, target_dir = task
    slug = clean_slug(url)
    rel_path = f"brands/{brand}/{slug}.md"
    fetched_at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    try:
        if brand == "mannol":
            res = parse_mannol(url)
        elif brand == "zic":
            res = parse_zic(url)
        elif brand == "ravenol":
            res = parse_ravenol(url)
        else:
            return {"ok": False, "brand": brand, "source_url": url, "error": "unknown brand"}

        if not res:
            return {"ok": False, "brand": brand, "source_url": url, "error": "empty or non-product page"}

        title, body_md = res
        out_path = target_dir / f"{slug}.md"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        frontmatter = (
            "---\n"
            f'title: "{title.replace(chr(34), chr(39))}"\n'
            f"category: brand-{brand}\n"
            f"brand: {brand.upper()}\n"
            f"source_url: {url}\n"
            f"fetched_at: {fetched_at}\n"
            "---\n\n"
        )
        out_path.write_text(frontmatter + body_md + "\n", encoding="utf-8")
        return {"ok": True, "brand": brand, "path": rel_path, "title": title}
    except Exception as e:
        return {"ok": False, "brand": brand, "source_url": url, "error": str(e)}


def discover_zic():
    by_slug = {}

    def register(u, prefer=False):
        u = u.strip()
        if not u.endswith(".html") or "/products/" not in u:
            return
        slug = clean_slug(u)
        if slug not in by_slug or (prefer and len(u) <= len(by_slug[slug])):
            by_slug[slug] = u
        elif len(u) < len(by_slug[slug]):
            by_slug[slug] = u

    # 1. Primary sitemap
    try:
        xml = fetch_url("https://zicoil.ru/sitemap_iblock_5.xml")
        for u in re.findall(r"<loc>(.*?)</loc>", xml):
            register(u, prefer=True)
    except Exception as e:
        print(f"  [WARN] ZIC sitemap fetch failed: {e}", file=sys.stderr)

    # 2. HTML catalog crawl (captures products missing from sitemap, e.g. X7 FE 0W-20, X8 SE, ATF/CVT Multi)
    queue = ["https://zicoil.ru/products/"]
    visited = set()
    while queue and len(visited) < 80:
        cat_url = queue.pop(0)
        if cat_url in visited:
            continue
        visited.add(cat_url)
        try:
            h = fetch_url(cat_url)
        except Exception:
            continue
        for lnk in re.findall(r'href=["\']((?:https://zicoil\.ru)?/products/[^"\'#?]+)["\']', h):
            full = ("https://zicoil.ru" + lnk) if lnk.startswith("/") else lnk
            if full.endswith(".html"):
                register(full)
            elif full.endswith("/") and full not in visited:
                queue.append(full)

    return [("zic", u) for u in sorted(by_slug.values())]


def discover_mannol():
    found = set()
    cat_queue = list(MANNOL_OIL_CATEGORIES)
    visited = set()
    while cat_queue:
        cat_url = cat_queue.pop(0)
        if cat_url in visited:
            continue
        visited.add(cat_url)
        try:
            h = fetch_url(cat_url)
        except Exception:
            continue
        links = re.findall(r'href=["\']((?:https://www\.mannol\.de)?/ru/produkty/[^"\'#?]+)["\']', h)
        for lnk in links:
            if lnk.startswith("/"):
                lnk = "https://www.mannol.de" + lnk
            lnk = lnk.rstrip("/")
            parts = lnk.split("/ru/produkty/", 1)[1].split("/")
            if len(parts) == 2 and any(lnk.startswith(c) for c in MANNOL_OIL_CATEGORIES):
                if "mannol-" in parts[-1]:
                    found.add(lnk)
                else:
                    cat_queue.append(lnk)
            elif len(parts) >= 3 and "mannol-" in parts[-1]:
                found.add(lnk)
    return [("mannol", u) for u in sorted(found)]


def discover_ravenol():
    xml = fetch_url("https://www.ravenol.de/sitemap.xml")
    locs = re.findall(r"<loc>(.*?)</loc>", xml)
    urls = []
    for u in locs:
        u = u.strip().rstrip("/")
        if ("/en/product/motorenoel/" in u or "/en/product/getriebeoel/" in u) and "/ravenol-" in u:
            urls.append(u)
    return [("ravenol", u) for u in sorted(set(urls))]


def rebuild_index_and_bundle():
    docs = []
    for sd in ["official", "specifications", "articles", "brands", "vehicles"]:
        base = ROOT / sd
        if not base.exists():
            continue
        for md_file in sorted(base.rglob("*.md")):
            # Skip temporary staging directories
            if any(part.startswith(".tmp_") for part in md_file.parts):
                continue
            raw = md_file.read_text(encoding="utf-8", errors="ignore")
            meta = {}
            body = raw
            if raw.startswith("---"):
                parts = raw.split("---", 2)
                if len(parts) == 3:
                    for line in parts[1].splitlines():
                        if ":" in line:
                            k, v = line.split(":", 1)
                            meta[k.strip()] = v.strip().strip('"').strip("'")
                    body = parts[2].strip()
            rel = md_file.relative_to(ROOT).as_posix()
            docs.append({
                "title": meta.get("title") or md_file.stem,
                "category": meta.get("category") or sd,
                "brand": meta.get("brand", ""),
                "path": rel,
                "source_url": meta.get("source_url", ""),
                "fetched_at": meta.get("fetched_at", ""),
                "bytes": len(raw.encode("utf-8")),
                "body_md": body,
            })

    now_iso = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    meta_only = [{k: v for k, v in d.items() if k != "body_md"} for d in docs]

    (ROOT / "manifest.json").write_text(
        json.dumps({"generated_at": now_iso, "total_documents": len(docs), "documents": meta_only}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    data_dir = ROOT / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "wiki_data.js").write_text(
        "window.OIL_WIKI_DATA = " + json.dumps({"generated_at": now_iso, "total_documents": len(docs), "documents": docs}, ensure_ascii=False) + ";\n",
        encoding="utf-8",
    )

    sections = [
        ("official", "## 1. Официальные стандарты (API.org)"),
        ("specifications", "## 2. Справочник спецификаций (oilspecifications.org)"),
        ("articles", "## 3. Технические статьи и разборы (oilspecifications.org)"),
        ("brand-mannol", "## 4. Каталог MANNOL (mannol.de/ru)"),
        ("brand-zic", "## 5. Каталог ZIC (zicoil.ru)"),
        ("brand-ravenol", "## 6. Каталог RAVENOL (ravenol.de)"),
        ("vehicles", "## 7. Автомобили и двигатели (локальный кэш)"),
    ]
    idx = [
        "# Oil Wiki — Полный индекс первоисточников и каталогов брендов\n",
        f"Всего документов: **{len(docs)}** (обновлено: `{now_iso}`).\n",
    ]
    for cat, heading in sections:
        items = [d for d in docs if d["category"] == cat]
        if not items:
            continue
        idx.append(f"\n{heading} ({len(items)})\n")
        idx.append("| Документ | Первоисточник | Размер |")
        idx.append("|---|---|---|")
        for it in items:
            idx.append(f"| [{it['title']}](./{it['path']}) | [source]({it['source_url']}) | {it['bytes']/1024:.1f} KB |")
    (ROOT / "INDEX.md").write_text("\n".join(idx) + "\n", encoding="utf-8")
    print(f"Rebuilt index & bundle: {len(docs)} total docs, wiki_data.js = {(data_dir / 'wiki_data.js').stat().st_size / 1024:.1f} KB")


def main():
    ap = argparse.ArgumentParser(description="Sync official oil brand catalogs into oil-wiki.")
    ap.add_argument(
        "--brand",
        choices=["all", "zic", "mannol", "ravenol"],
        default="all",
        help="Sync a single brand or all brands (default: all)",
    )
    ap.add_argument(
        "--force",
        action="store_true",
        help="Replace existing brand folder even if fetched count drops significantly",
    )
    ap.add_argument(
        "--index-only",
        action="store_true",
        help="Only rebuild manifest.json, INDEX.md and data/wiki_data.js without fetching",
    )
    args = ap.parse_args()

    if args.index_only:
        rebuild_index_and_bundle()
        return 0

    selected = ["zic", "mannol", "ravenol"] if args.brand == "all" else [args.brand]
    discoverers = {
        "zic": discover_zic,
        "mannol": discover_mannol,
        "ravenol": discover_ravenol,
    }

    brands_dir = ROOT / "brands"
    brands_dir.mkdir(parents=True, exist_ok=True)

    for b in selected:
        print(f"Discovering product URLs for {b.upper()}...")
        try:
            raw_tasks = discoverers[b]()
        except Exception as e:
            print(f"  [ERROR] Discovery failed for {b.upper()}: {e} (keeping existing local catalog)", file=sys.stderr)
            continue

        print(f"  Found {len(raw_tasks)} URLs for {b.upper()}")
        if not raw_tasks:
            print(f"  [WARN] 0 URLs discovered for {b.upper()} — keeping existing local catalog", file=sys.stderr)
            continue

        tmp_dir = brands_dir / f".tmp_{b}"
        if tmp_dir.exists():
            shutil.rmtree(tmp_dir)
        tmp_dir.mkdir(parents=True, exist_ok=True)

        tasks = [(brand, url, tmp_dir) for brand, url in raw_tasks]
        ok_count = 0
        failed = []

        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex:
            for res in ex.map(process_task, tasks):
                if res["ok"]:
                    ok_count += 1
                else:
                    failed.append(res)

        final_dir = brands_dir / b
        old_count = len(list(final_dir.glob("*.md"))) if final_dir.exists() else 0

        print(f"  {b.upper():8s}: OK={ok_count}, Failed/Skipped={len(failed)} (previous={old_count})")
        for fail in failed[:15]:
            print(f"    - SKIP: {fail.get('source_url')} ({fail.get('error', 'unknown')})")
        if len(failed) > 15:
            print(f"    ... and {len(failed) - 15} more skipped/failed")

        if ok_count == 0 or (old_count >= 10 and ok_count < old_count * 0.5 and not args.force):
            print(
                f"  [ABORT] Refusing to replace {final_dir} (fetched {ok_count} vs previous {old_count}). "
                f"Use --force to override.",
                file=sys.stderr,
            )
            shutil.rmtree(tmp_dir, ignore_errors=True)
            continue

        if final_dir.exists():
            shutil.rmtree(final_dir)
        tmp_dir.rename(final_dir)

    rebuild_index_and_bundle()
    return 0


if __name__ == "__main__":
    sys.exit(main())
