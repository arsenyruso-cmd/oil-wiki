#!/usr/bin/env python3
"""
Fast local CLI search over oil-wiki (639+ primary-source specs, articles, and brand catalogs).
Reads data/wiki_data.js (~0.05s) so AI agents and humans can query exact oils, approvals, and TDS without scanning hundreds of files.

Examples:
  python scripts/query.py --brand ZIC --q 0W-20 "API SP"
  python scripts/query.py --brand MANNOL --q "VW 504"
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


def load_docs():
    if BUNDLE.exists():
        raw = BUNDLE.read_text(encoding="utf-8", errors="ignore").strip()
        prefix = "window.OIL_WIKI_DATA ="
        if raw.startswith(prefix):
            raw = raw[len(prefix):].strip()
        if raw.endswith(";"):
            raw = raw[:-1]
        data = json.loads(raw)
        return data.get("documents", [])

    # Fallback: scan markdown files directly
    docs = []
    for sd in ["official", "specifications", "articles", "brands", "vehicles"]:
        base = ROOT / sd
        if not base.exists():
            continue
        for p in sorted(base.rglob("*.md")):
            txt = p.read_text(encoding="utf-8", errors="ignore")
            docs.append({
                "title": p.stem,
                "category": sd,
                "brand": p.parent.name.upper() if sd == "brands" else "",
                "path": p.relative_to(ROOT).as_posix(),
                "source_url": "",
                "body_md": txt,
            })
    return docs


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
    # Always try to surface specs/approvals/SKU lines first
    key_patterns = ("- API", "- ACEA", "- ILSAC", "- SAE", "- JASO", "Specifications:", "Approvals:", "Viscosity:", "Артикул")
    for ln in lines:
        if any(p.lower() in ln.lower() for p in key_patterns) or any(t.lower() in ln.lower() for t in terms):
            if ln not in picked:
                picked.append(ln[:200])
            if len(picked) >= max_lines:
                break
    return picked


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Search local oil-wiki database.")
    ap.add_argument("--brand", help="Filter by brand: ZIC, MANNOL, RAVENOL")
    ap.add_argument("--category", help="Filter by category: official, specifications, articles, brands, brand-zic, brand-mannol, brand-ravenol")
    ap.add_argument("--q", nargs="+", default=[], help="Required search terms (all must match)")
    ap.add_argument("--limit", type=int, default=8, help="Max results to return (default: 8)")
    ap.add_argument("--full", action="store_true", help="Print full Markdown body of matched documents")
    ap.add_argument("--show", help="Print a specific document by relative path (e.g. brands/zic/zic-zero-20-0w-20.md)")
    args = ap.parse_args()

    docs = load_docs()

    if args.show:
        target = args.show.replace("\\", "/").lstrip("./")
        for d in docs:
            if d["path"] == target:
                print(f"=== {d['title']} ===")
                print(f"Path: {d['path']}")
                print(f"Source: {d.get('source_url', '')}\n")
                print(d.get("body_md", ""))
                return 0
        # Also allow reading directly from disk (e.g. vehicles/)
        fp = ROOT / target
        if fp.exists():
            print(fp.read_text(encoding="utf-8", errors="ignore"))
            return 0
        print(f"Not found: {target}", file=sys.stderr)
        return 1

    # Also include vehicles/ cache if present
    veh_dir = ROOT / "vehicles"
    if veh_dir.exists():
        for vp in sorted(veh_dir.rglob("*.md")):
            docs.append({
                "title": vp.stem,
                "category": "vehicles",
                "brand": "",
                "path": vp.relative_to(ROOT).as_posix(),
                "source_url": "local-cache",
                "body_md": vp.read_text(encoding="utf-8", errors="ignore"),
            })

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
        sc = score_doc(d, args.q)
        if sc > 0:
            matched.append((sc, d))

    matched.sort(key=lambda x: (-x[0], x[1].get("title", "")))
    print(f"Matches: {len(matched)} (showing top {min(len(matched), args.limit)})\n")

    for sc, d in matched[: args.limit]:
        print(f"[{d.get('category')}] {d.get('title')}")
        print(f"  Path:   {d.get('path')}")
        if d.get("source_url"):
            print(f"  Source: {d.get('source_url')}")
        if args.full:
            print("-" * 60)
            print(d.get("body_md", ""))
            print("=" * 60)
        else:
            for hl in extract_highlights(d, args.q):
                print(f"  | {hl}")
        print()

    return 0


if __name__ == "__main__":
    sys.exit(main())
