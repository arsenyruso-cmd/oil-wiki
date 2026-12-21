#!/usr/bin/env python3
"""
Oil Wiki Source Syncer
Fetches real, authoritative motor & transmission oil specification pages directly from:
  1. https://oilspecifications.org (all /specifications/* and /articles/* via sitemap.xml)
  2. https://www.api.org/products-and-services/engine-oil/eolcs-categories-and-classifications/oil-categories

Converts HTML cleanly into Markdown with exact source URLs, fetch timestamps, and manifest.json.
Zero invented facts. Pure Python stdlib (no third-party dependencies).
"""

import concurrent.futures
import datetime
import html
import json
import os
import re
import sys
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
}


class CleanMarkdownExtractor(HTMLParser):
    """Converts clean article HTML into structured Markdown (headings, paragraphs, lists, tables)."""

    SKIP_TAGS = {"script", "style", "svg", "nav", "footer", "aside", "form", "button", "noscript", "iframe"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.blocks = []
        self.buf = []
        self.in_table = False
        self.table_rows = []
        self.current_row = []
        self.current_cell = []
        self.in_cell = False
        self.list_stack = []
        self.heading_level = 0
        self.title = ""

    def _flush_buf(self, prefix=""):
        text = re.sub(r"[ \t\r\n]+", " ", "".join(self.buf)).strip()
        self.buf = []
        if not text:
            return
        if self.heading_level:
            if self.heading_level == 1 and not self.title:
                self.title = text
            self.blocks.append(f"\n{'#' * self.heading_level} {text}\n")
        elif prefix:
            self.blocks.append(f"{prefix}{text}")
        else:
            self.blocks.append(f"\n{text}\n")

    def _flush_table(self):
        if not self.table_rows:
            return
        max_cols = max(len(r) for r in self.table_rows)
        norm = [r + [""] * (max_cols - len(r)) for r in self.table_rows]
        lines = []
        header = norm[0]
        lines.append("| " + " | ".join(header) + " |")
        lines.append("| " + " | ".join(["---"] * max_cols) + " |")
        for row in norm[1:]:
            lines.append("| " + " | ".join(row) + " |")
        self.blocks.append("\n" + "\n".join(lines) + "\n")
        self.table_rows = []

    def handle_starttag(self, tag, attrs):
        attrs_dict = dict(attrs)
        cls = attrs_dict.get("class", "") or ""

        if self.skip_depth > 0:
            self.skip_depth += 1
            return

        # Skip sidebar / sticky TOC / related-cards noise
        if tag in self.SKIP_TAGS or "sticky top-28" in cls or "breadcrumb" in cls.lower():
            self.skip_depth = 1
            return

        if tag in ("h1", "h2", "h3", "h4"):
            self._flush_buf()
            self.heading_level = int(tag[1])
        elif tag == "p":
            self._flush_buf()
        elif tag == "br":
            if self.in_cell:
                self.current_cell.append(" ")
            else:
                self.buf.append("\n")
        elif tag in ("ul", "ol"):
            self._flush_buf()
            self.list_stack.append(tag)
        elif tag == "li":
            self._flush_buf()
        elif tag == "table":
            self._flush_buf()
            self.in_table = True
            self.table_rows = []
        elif tag == "tr" and self.in_table:
            self.current_row = []
        elif tag in ("th", "td") and self.in_table:
            self.in_cell = True
            self.current_cell = []
        elif tag in ("strong", "b") and not self.in_cell and not self.heading_level:
            self.buf.append("**")

    def handle_endtag(self, tag):
        if self.skip_depth > 0:
            self.skip_depth -= 1
            return

        if tag in ("h1", "h2", "h3", "h4"):
            self._flush_buf()
            self.heading_level = 0
        elif tag == "p":
            self._flush_buf()
        elif tag == "li":
            indent = "  " * max(0, len(self.list_stack) - 1)
            self._flush_buf(prefix=f"{indent}- ")
        elif tag in ("ul", "ol"):
            if self.list_stack:
                self.list_stack.pop()
            self.blocks.append("")
        elif tag in ("th", "td") and self.in_table:
            cell_txt = re.sub(r"[ \t\r\n]+", " ", "".join(self.current_cell)).strip()
            cell_txt = cell_txt.replace("|", "\\|")
            self.current_row.append(cell_txt)
            self.current_cell = []
            self.in_cell = False
        elif tag == "tr" and self.in_table:
            if any(c for c in self.current_row):
                self.table_rows.append(self.current_row)
            self.current_row = []
        elif tag == "table" and self.in_table:
            self._flush_table()
            self.in_table = False
        elif tag in ("strong", "b") and not self.in_cell and not self.heading_level:
            self.buf.append("**")

    def handle_data(self, data):
        if self.skip_depth > 0:
            return
        if self.in_cell:
            self.current_cell.append(data)
        else:
            self.buf.append(data)

    def get_markdown(self):
        self._flush_buf()
        raw = "\n".join(self.blocks)
        # Clean empty bold markers & excessive blank lines
        raw = re.sub(r"\*\*\s*\*\*", "", raw)
        raw = re.sub(r"\n{3,}", "\n\n", raw).strip()
        return self.title, raw


def fetch_url(url, timeout=20):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def extract_main_html(page_html, domain):
    if "oilspecifications.org" in domain:
        m = re.search(r"<main[^>]*>(.*?)</main>", page_html, re.S)
        chunk = m.group(1) if m else page_html
        # Trim trailing related/sidebar sections if present
        for stop_marker in [
            "Related specifications",
            "Related articles",
            "Browse all specifications",
            "Explore related",
            "Quick navigation",
        ]:
            idx = chunk.find(stop_marker)
            if idx != -1 and idx > 1500:
                # back up to nearest opening section/div
                cut = chunk.rfind("<section", 0, idx)
                if cut == -1:
                    cut = chunk.rfind("<div", 0, idx)
                if cut > 1200:
                    chunk = chunk[:cut]
        return chunk

    if "api.org" in domain:
        m = re.search(r"<main[^>]*>(.*?)</main>", page_html, re.S)
        return m.group(1) if m else page_html

    return page_html


def process_page(task):
    url, category, rel_path = task
    fetched_at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    try:
        raw_html = fetch_url(url)
        main_html = extract_main_html(raw_html, url)
        parser = CleanMarkdownExtractor()
        parser.feed(main_html)
        title, md_body = parser.get_markdown()
        if not title:
            tm = re.search(r"<title>(.*?)</title>", raw_html, re.S | re.I)
            title = html.unescape(tm.group(1)).strip() if tm else Path(rel_path).stem

        out_path = ROOT / rel_path
        out_path.parent.mkdir(parents=True, exist_ok=True)

        frontmatter = (
            "---\n"
            f'title: "{title.replace(chr(34), chr(39))}"\n'
            f"category: {category}\n"
            f"source_url: {url}\n"
            f"fetched_at: {fetched_at}\n"
            "---\n\n"
        )
        full_md = frontmatter + md_body + "\n"
        out_path.write_text(full_md, encoding="utf-8")
        return {
            "ok": True,
            "title": title,
            "category": category,
            "path": rel_path.replace("\\", "/"),
            "source_url": url,
            "bytes": len(full_md.encode("utf-8")),
            "fetched_at": fetched_at,
            "body_md": md_body,
        }
    except Exception as e:
        return {"ok": False, "source_url": url, "path": rel_path, "error": str(e)}


def main():
    print("Fetching oilspecifications.org sitemap.xml...")
    sitemap_xml = fetch_url("https://www.oilspecifications.org/sitemap.xml")
    urls = re.findall(r"<loc>(.*?)</loc>", sitemap_xml)

    tasks = []
    for u in urls:
        u = u.strip().rstrip("/")
        if "/specifications/" in u:
            slug = u.split("/specifications/", 1)[1].strip("/")
            tasks.append((u, "specifications", f"specifications/{slug}.md"))
        elif "/articles/" in u:
            slug = u.split("/articles/", 1)[1].strip("/")
            tasks.append((u, "articles", f"articles/{slug}.md"))

    # Add official API.org Oil Categories page
    tasks.append((
        "https://www.api.org/products-and-services/engine-oil/eolcs-categories-and-classifications/oil-categories",
        "official",
        "official/api_org_oil_categories.md",
    ))

    print(f"Queued {len(tasks)} primary-source pages. Downloading...")
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        for res in ex.map(process_page, tasks):
            results.append(res)
            if not res["ok"]:
                print(f"  [FAIL] {res['source_url']}: {res['error']}")

    ok_items = [r for r in results if r["ok"]]
    fail_items = [r for r in results if not r["ok"]]
    ok_items.sort(key=lambda x: (x["category"], x["path"]))

    # Save manifest.json (lightweight metadata without full body)
    meta_items = [{k: v for k, v in it.items() if k != "body_md"} for it in ok_items]
    manifest = {
        "generated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total_documents": len(ok_items),
        "failed": len(fail_items),
        "sources": [
            "https://oilspecifications.org/sitemap.xml",
            "https://www.api.org/products-and-services/engine-oil/eolcs-categories-and-classifications/oil-categories",
        ],
        "documents": meta_items,
    }
    (ROOT / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

    # Save data/wiki_data.js for zero-server offline HTML dashboard
    data_dir = ROOT / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    wiki_payload = {
        "generated_at": manifest["generated_at"],
        "total_documents": len(ok_items),
        "documents": ok_items,
    }
    js_str = "window.OIL_WIKI_DATA = " + json.dumps(wiki_payload, ensure_ascii=False) + ";\n"
    (data_dir / "wiki_data.js").write_text(js_str, encoding="utf-8")

    # Build INDEX.md
    idx_lines = [
        "# Oil Wiki — Полный индекс выгруженных первоисточников\n",
        f"Всего документов: **{len(ok_items)}** (обновлено: `{manifest['generated_at']}`).\n",
    ]
    for cat, heading in [
        ("official", "## 1. Официальные стандарты (API.org)"),
        ("specifications", "## 2. Справочник спецификаций (oilspecifications.org/specifications)"),
        ("articles", "## 3. Технические статьи и разборы допусков (oilspecifications.org/articles)"),
    ]:
        cat_items = [x for x in ok_items if x["category"] == cat]
        if not cat_items:
            continue
        idx_lines.append(f"\n{heading} ({len(cat_items)})\n")
        idx_lines.append("| Документ | Первоисточник | Размер |")
        idx_lines.append("|---|---|---|")
        for it in cat_items:
            kb = f"{it['bytes'] / 1024:.1f} KB"
            idx_lines.append(f"| [{it['title']}](./{it['path']}) | [source]({it['source_url']}) | {kb} |")

    (ROOT / "INDEX.md").write_text("\n".join(idx_lines) + "\n", encoding="utf-8")
    print(f"Done! OK: {len(ok_items)}, Failed: {len(fail_items)}")
    return 0 if not fail_items else 1


if __name__ == "__main__":
    sys.exit(main())
