"""Bina docs/manual/Manual-PC-Monitor-Master.pdf daripada manual.html.

Keperluan: Python (pypdf) + Node.js dengan Playwright (Chromium).
    python docs/manual/build_pdf.py
"""
from __future__ import annotations

import html
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from pypdf import PdfReader, PdfWriter

HERE = Path(__file__).resolve().parent
SRC = HERE / "manual.html"
OUT = HERE / "Manual-PC-Monitor-Master.pdf"

RENDER_JS = r"""
const { chromium } = require('playwright');
(async () => {
  const [src, out, footer] = process.argv.slice(2);
  const b = await chromium.launch();
  const p = await b.newPage();
  await p.goto('file://' + src, { waitUntil: 'networkidle' });
  await p.pdf({
    path: out, format: 'A4', printBackground: true, preferCSSPageSize: true,
    displayHeaderFooter: footer === '1',
    headerTemplate: '<span></span>',
    footerTemplate: `<div style="width:100%;font:8px Inter,sans-serif;color:#5d6b78;padding:0 17mm;display:flex;justify-content:space-between">
      <span>PC Monitor Master · Buku Manual</span><span class="pageNumber"></span></div>`,
  });
  await b.close();
})();
"""


def render(html_text: str, out: Path, footer: bool, js: Path) -> None:
    page = HERE / f"_render_{out.stem}.html"  # mesti dalam folder ini supaya laluan img/ betul
    page.write_text(html_text, encoding="utf-8")
    try:
        subprocess.run(["node", str(js), str(page), str(out), "1" if footer else "0"], check=True)
    finally:
        page.unlink(missing_ok=True)


def main() -> None:
    src = SRC.read_text(encoding="utf-8")
    cover_end = src.index('<section class="chapter" id="toc">')
    body_start = src.index("<body>") + len("<body>")
    head, cover = src[:body_start], src[body_start:cover_end]
    body = src[cover_end:]

    # Penanda tersembunyi pada setiap tajuk untuk mencari nombor halaman
    entries: list[tuple[str, bool]] = []

    def mark(m: re.Match) -> str:
        tag, attrs = m.group(1), m.group(2)
        title = html.unescape(re.search(r'data-toc="([^"]+)"', attrs).group(1))
        entries.append((title, "data-sub" in attrs))
        marker = f'<span style="font-size:1px;color:#fff">ZQX{len(entries):02d}QZ</span>'
        return f"<{tag}{attrs}>{marker}"

    body = re.sub(r"<(h[12])([^>]*data-toc=[^>]*)>", mark, body)

    def toc_html(pages: dict[int, int]) -> str:
        rows = []
        for i, (title, sub) in enumerate(entries, start=1):
            cls = "sub" if sub else "main"
            rows.append(f'<li class="{cls}"><span class="t">{html.escape(title)}</span>'
                        f'<span class="pg">{pages.get(i, "")}</span></li>')
        return "\n".join(rows)

    with tempfile.TemporaryDirectory() as tmp:
        tmpd = Path(tmp)
        js = tmpd / "render.js"
        js.write_text(RENDER_JS, encoding="utf-8")
        body_pdf = tmpd / "body.pdf"

        # Laluan 1: cari halaman setiap tajuk
        doc = head + body.replace("<!--TOC-->", toc_html({i: "00" for i in range(1, len(entries) + 1)}))
        render(doc, body_pdf, True, js)
        pages: dict[int, int] = {}
        for pno, pg in enumerate(PdfReader(body_pdf).pages, start=1):
            for m in re.finditer(r"ZQX(\d\d)QZ", pg.extract_text() or ""):
                pages.setdefault(int(m.group(1)), pno)
        missing = [entries[i - 1][0] for i in range(1, len(entries) + 1) if i not in pages]
        if missing:
            print("AMARAN: tajuk tidak dijumpai:", missing)

        # Laluan 2: dengan nombor halaman sebenar
        final_body = re.sub(r'<span style="font-size:1px;color:#fff">ZQX\d\dQZ</span>', "", body)
        render(head + final_body.replace("<!--TOC-->", toc_html(pages)), body_pdf, True, js)
        cover_pdf = tmpd / "cover.pdf"
        render(head + cover + "</body></html>", cover_pdf, False, js)

        writer = PdfWriter()
        for f in (cover_pdf, body_pdf):
            for pg in PdfReader(f).pages:
                writer.add_page(pg)
        writer.add_metadata({"/Title": "Buku Manual PC Monitor Master",
                             "/Subject": "Panduan pengguna untuk cikgu makmal komputer"})
        # Penanda buku (bookmark) PDF
        for i, (title, sub) in enumerate(entries, start=1):
            if i in pages and not sub:
                writer.add_outline_item(title, pages[i])  # +1 kulit, -1 indeks bermula 0
        with OUT.open("wb") as f:
            writer.write(f)
    print(f"Siap: {OUT} ({len(PdfReader(OUT).pages)} halaman)")


if __name__ == "__main__":
    sys.exit(main())
