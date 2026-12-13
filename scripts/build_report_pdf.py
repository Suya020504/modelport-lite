#!/usr/bin/env python3
"""Convert docs/REPORT.md into a publication-grade docs/REPORT.pdf using local Chrome/Edge headless.

Uses only Python standard library + local Chromium headless (--print-to-pdf) so zero
extra pip packages (weasyprint/pandoc/texlive) are required on Windows or Linux.
"""

from __future__ import annotations

import argparse
import html
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def _find_browser() -> str:
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        shutil.which("google-chrome") or "",
        shutil.which("chromium") or "",
        shutil.which("chromium-browser") or "",
        shutil.which("msedge") or "",
    ]
    for path in candidates:
        if path and Path(path).exists():
            return path
    raise RuntimeError("Chrome or Edge executable not found for headless PDF rendering.")


def _inline_md(text: str, base_dir: Path) -> str:
    # Preserve inline code first
    code_tokens: list[str] = []

    def stash_code(m: re.Match[str]) -> str:
        idx = len(code_tokens)
        code_tokens.append(f"<code>{html.escape(m.group(1))}</code>")
        return f"\x00CODE{idx}\x00"

    text = re.sub(r"`([^`]+)`", stash_code, text)

    # Images ![alt](src)
    def repl_img(m: re.Match[str]) -> str:
        alt = html.escape(m.group(1))
        src = m.group(2).strip()
        if not re.match(r"^(https?:|data:|file:)", src):
            resolved = (base_dir / src).resolve()
            src_uri = resolved.as_uri()
        else:
            src_uri = src
        return (
            f'<figure class="fig"><img src="{html.escape(src_uri)}" alt="{alt}" />'
            f'<figcaption>{alt}</figcaption></figure>'
        )

    text = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", repl_img, text)

    # Escape remaining HTML safely (excluding already generated figure/img tags by tokenizing them)
    fig_tokens: list[str] = []

    def stash_fig(m: re.Match[str]) -> str:
        idx = len(fig_tokens)
        fig_tokens.append(m.group(0))
        return f"\x00FIG{idx}\x00"

    text = re.sub(r"<figure class=\"fig\">.*?</figure>", stash_fig, text, flags=re.S)

    # Links [label](url)
    link_tokens: list[str] = []

    def stash_link(m: re.Match[str]) -> str:
        idx = len(link_tokens)
        label = html.escape(m.group(1))
        url = html.escape(m.group(2).strip())
        link_tokens.append(f'<a href="{url}">{label}</a>')
        return f"\x00LNK{idx}\x00"

    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", stash_link, text)

    text = html.escape(text)
    # Bold & Italic
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", text)

    for idx, tok in enumerate(link_tokens):
        text = text.replace(f"\x00LNK{idx}\x00", tok)
    for idx, tok in enumerate(fig_tokens):
        text = text.replace(f"\x00FIG{idx}\x00", tok)
    for idx, tok in enumerate(code_tokens):
        text = text.replace(f"\x00CODE{idx}\x00", tok)
    return text


def _is_table_sep(line: str) -> bool:
    s = line.strip()
    return bool(s.startswith("|") and re.fullmatch(r"[\|\-\:\s]+", s) and "-" in s)


def _split_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.replace(r"\|", "|").strip() for c in re.split(r"(?<!\\)\|", s)]


def markdown_to_html(md_text: str, base_dir: Path) -> str:
    lines = md_text.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    i = 0
    n = len(lines)
    in_ul = False
    in_ol = False

    def close_lists() -> None:
        nonlocal in_ul, in_ol
        if in_ul:
            out.append("</ul>")
            in_ul = False
        if in_ol:
            out.append("</ol>")
            in_ol = False

    while i < n:
        line = lines[i]
        stripped = line.strip()

        # Fenced code block
        if stripped.startswith("```"):
            close_lists()
            lang = html.escape(stripped[3:].strip())
            buf: list[str] = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                buf.append(lines[i])
                i += 1
            code_html = html.escape("\n".join(buf))
            out.append(f'<pre class="code-block" data-lang="{lang}"><code>{code_html}</code></pre>')
            i += 1
            continue

        # Blank line
        if not stripped:
            close_lists()
            i += 1
            continue

        # Horizontal rule
        if re.fullmatch(r"[-*_]{3,}", stripped):
            close_lists()
            out.append("<hr />")
            i += 1
            continue

        # Headings
        hm = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if hm:
            close_lists()
            lvl = len(hm.group(1))
            cls = ' class="chapter-break"' if (lvl == 2 and re.match(r"^[1257]\.|^부록", hm.group(2))) else ""
            out.append(f"<h{lvl}{cls}>{_inline_md(hm.group(2), base_dir)}</h{lvl}>")
            i += 1
            continue

        # Blockquote
        if stripped.startswith(">"):
            close_lists()
            q_lines: list[str] = []
            while i < n and lines[i].strip().startswith(">"):
                q_lines.append(lines[i].strip().lstrip(">").strip())
                i += 1
            q_html = "<br />".join(_inline_md(q, base_dir) for q in q_lines)
            out.append(f"<blockquote>{q_html}</blockquote>")
            continue

        # GFM Table
        if stripped.startswith("|") and i + 1 < n and _is_table_sep(lines[i + 1]):
            close_lists()
            headers = _split_row(lines[i])
            seps = _split_row(lines[i + 1])
            aligns = []
            for s in seps:
                if s.startswith(":") and s.endswith(":"):
                    aligns.append("center")
                elif s.endswith(":"):
                    aligns.append("right")
                else:
                    aligns.append("left")
            i += 2
            rows: list[list[str]] = []
            while i < n and lines[i].strip().startswith("|"):
                rows.append(_split_row(lines[i]))
                i += 1
            thead = "".join(
                f'<th style="text-align:{aligns[idx] if idx < len(aligns) else "left"}">{_inline_md(h, base_dir)}</th>'
                for idx, h in enumerate(headers)
            )
            tbody_rows = []
            for r in rows:
                tds = "".join(
                    f'<td style="text-align:{aligns[idx] if idx < len(aligns) else "left"}">{_inline_md(c, base_dir)}</td>'
                    for idx, c in enumerate(r)
                )
                tbody_rows.append(f"<tr>{tds}</tr>")
            out.append(f'<div class="tbl-wrap"><table><thead><tr>{thead}</tr></thead><tbody>{"".join(tbody_rows)}</tbody></table></div>')
            continue

        # Unordered list
        ulm = re.match(r"^[-*]\s+(.*)$", stripped)
        if ulm:
            if in_ol:
                out.append("</ol>")
                in_ol = False
            if not in_ul:
                out.append("<ul>")
                in_ul = True
            out.append(f"<li>{_inline_md(ulm.group(1), base_dir)}</li>")
            i += 1
            continue

        # Ordered list
        olm = re.match(r"^\d+\.\s+(.*)$", stripped)
        if olm:
            if in_ul:
                out.append("</ul>")
                in_ul = False
            if not in_ol:
                out.append("<ol>")
                in_ol = True
            out.append(f"<li>{_inline_md(olm.group(1), base_dir)}</li>")
            i += 1
            continue

        # Standalone image paragraph or text paragraph
        close_lists()
        p_lines = [stripped]
        i += 1
        while (
            i < n
            and lines[i].strip()
            and not lines[i].strip().startswith(("#", ">", "```", "|", "- ", "* "))
            and not re.match(r"^\d+\.\s+", lines[i].strip())
            and not re.fullmatch(r"[-*_]{3,}", lines[i].strip())
        ):
            p_lines.append(lines[i].strip())
            i += 1
        joined = " ".join(p_lines)
        rendered = _inline_md(joined, base_dir)
        if rendered.startswith('<figure class="fig">') and rendered.endswith("</figure>"):
            out.append(rendered)
        else:
            out.append(f"<p>{rendered}</p>")

    close_lists()
    return "\n".join(out)


HTML_TEMPLATE = """<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8" />
<title>Suya AI Desk · 사내 AI 요청의 보안과 비용 관리</title>
<style>
  @page {
    size: A4 portrait;
    margin: 15mm 15mm 17mm 15mm;
    @bottom-center {
      content: "Suya AI Desk · 단국대학교 인프라 설계 및 구축 최종 보고서 · " counter(page) " / " counter(pages);
      font-family: "Pretendard", "Noto Sans KR", "Malgun Gothic", sans-serif;
      font-size: 8.5pt;
      color: #64748b;
    }
  }
  @page :first {
    @bottom-center { content: none; }
  }
  * { box-sizing: border-box; }
  body {
    font-family: "Pretendard Variable", "Pretendard", "Noto Sans KR", "Malgun Gothic", "Apple SD Gothic Neo", sans-serif;
    font-size: 9.6pt;
    line-height: 1.52;
    color: #0f172a;
    margin: 0;
    padding: 0;
  }
  h1 {
    font-size: 20pt;
    font-weight: 700;
    letter-spacing: -0.02em;
    color: #0f172a;
    border-bottom: 2.5px solid #1d4ed8;
    padding-bottom: 8px;
    margin: 0 0 12px 0;
  }
  h2 {
    font-size: 13.5pt;
    font-weight: 700;
    color: #1e3a8a;
    border-left: 4px solid #2563eb;
    padding: 3px 0 3px 10px;
    margin: 22px 0 10px 0;
    page-break-after: avoid;
    break-after: avoid;
  }
  h2.chapter-break {
    page-break-before: always;
    break-before: page;
    margin-top: 0;
  }
  h3 {
    font-size: 11pt;
    font-weight: 700;
    color: #1e293b;
    margin: 14px 0 6px 0;
    page-break-after: avoid;
    break-after: avoid;
  }
  h4 {
    font-size: 10pt;
    font-weight: 700;
    color: #334155;
    margin: 10px 0 4px 0;
  }
  p { margin: 0 0 8px 0; text-align: left; }
  ul, ol { margin: 4px 0 10px 0; padding-left: 20px; }
  li { margin: 2.5px 0; }
  hr { border: 0; border-top: 1px solid #cbd5e1; margin: 14px 0; }
  blockquote {
    margin: 8px 0 12px 0;
    padding: 8px 12px;
    border-left: 3.5px solid #2563eb;
    background: #f8fafc;
    color: #334155;
    font-size: 9.2pt;
    border-radius: 0 4px 4px 0;
    break-inside: avoid;
  }
  a { color: #1d4ed8; text-decoration: none; word-break: break-all; }
  code {
    font-family: "JetBrains Mono", "Cascadia Mono", Consolas, monospace;
    font-size: 8.5pt;
    background: #f1f5f9;
    color: #0f172a;
    padding: 1px 4px;
    border-radius: 3px;
  }
  pre.code-block {
    background: #0f172a;
    color: #e2e8f0;
    padding: 9px 11px;
    border-radius: 6px;
    overflow-x: hidden;
    white-space: pre-wrap;
    word-break: break-word;
    font-size: 8pt;
    line-height: 1.42;
    margin: 8px 0 12px 0;
    break-inside: avoid;
  }
  pre.code-block code {
    background: transparent;
    color: inherit;
    padding: 0;
    font-size: inherit;
  }
  .tbl-wrap {
    margin: 8px 0 12px 0;
  }
  table {
    width: 100%;
    border-collapse: collapse;
    font-size: 8.6pt;
    line-height: 1.42;
  }
  tr { break-inside: avoid; }
  th, td { overflow-wrap: anywhere; }
  th {
    background: #f1f5f9;
    color: #0f172a;
    font-weight: 700;
    border: 1px solid #cbd5e1;
    padding: 5px 6px;
  }
  td {
    border: 1px solid #cbd5e1;
    padding: 4px 6px;
    vertical-align: top;
  }
  tbody tr:nth-child(even) { background: #fafafa; }
  figure.fig {
    margin: 10px 0 14px 0;
    padding: 8px;
    border: 1px solid #e2e8f0;
    border-radius: 6px;
    background: #ffffff;
    text-align: center;
    break-inside: avoid;
  }
  figure.fig img {
    max-width: 100%;
    max-height: 190mm;
    height: auto;
    display: block;
    margin: 0 auto;
  }
  figure.fig img[src*="console_paper"], figure.fig img[src*="console_graphite"] { max-height: 99mm; }
  h4 { break-after: avoid; }
  p, li { orphans: 2; widows: 2; }
  figure.fig figcaption {
    margin-top: 6px;
    font-size: 8.4pt;
    color: #475569;
    font-weight: 500;
  }

  @page {
    margin: 17mm 17mm 17mm 17mm;
    @bottom-left { content: "인프라 설계 및 구축    /    기말 개인 과제"; color: #61738a; font-size: 8.6pt; font-family: "Noto Sans KR", "Malgun Gothic", sans-serif; }
    @bottom-right { content: counter(page) "   /   " counter(pages); font-size: 9pt; font-family: Arial, sans-serif; color: #365576; }
    @bottom-center { content: none; }
  }
  body { font-family: "Noto Sans KR", "Malgun Gothic", sans-serif; font-size: 10.4pt; line-height: 1.67; letter-spacing: -.015em; color: #1a2c40; word-break: keep-all; overflow-wrap: anywhere; }
  h1 { color: #102f53; font-size: 21pt; line-height: 1.32; border-bottom: 2px solid #1b64bb; margin-bottom: 13px; }
  h2 { break-before: page; page-break-before: always; font-size: 17pt; line-height: 1.32; color: #123a63; padding: 0 0 10px; margin: 0 0 14px; border-left: none; border-bottom:2px solid #1b64bb; letter-spacing: -.035em; }
  h3 { font-size:12pt; line-height:1.45; margin:16px 0 7px; color:#115796; }
  p { margin: 0 0 9px; }
  p > strong { color: #153e6c; }
  td, th { font-size: 9.5pt; line-height: 1.44; padding: 7px; word-break: keep-all; overflow-wrap:anywhere; }
  th { color: #fff; background: #173d64; print-color-adjust: exact; }
  tr:nth-child(even) { background: #f3f7fc; }
  code { font-family: Consolas, 'Noto Sans KR', monospace; font-size: 9.2pt; color: #174677; background: none; padding: 0; }
  pre code { color:#fff; }
  blockquote { font-size:9.5pt; line-height:1.6; color:#193959; border-left:3px solid #1b64bb; background:#edf5fc; padding:10px 14px; }
  figure.fig { border:1px solid #dae3ee; padding:6px 9px; margin:12px 0; border-radius:4px; }
  figure.fig figcaption { font-size:8.6pt; margin-top:6px; color:#354f6e; }
  figure.fig img[src*="console_paper"] { max-height:86mm; }
  figure.fig img[src*="grafana_"] { max-height:80mm; }
  figure.fig img[src*="terraform_static"] { max-height:56mm; }
  figure.fig img[src*="trivy_log"] { max-height:38mm; }
  table:has(td) td { font-variant-numeric: tabular-nums; }
  tr > td[style*="right"] { white-space: nowrap; }
  th:last-child, td:last-child { overflow-wrap: anywhere; }
  table:has(td code) td code { font-size:8.5pt; }
  table:has(td code) th:last-child { width: 30%; }
  figure.fig img[src*="layout"] { max-height:81mm; }
  figure.fig img[src*="request-path"] { max-height:73mm; }
  figure.fig img[src*="scenario-response"] { max-height:49mm; }

</style>
</head>
<body>
__BODY__
</body>
</html>
"""


def build_pdf(md_path: Path, pdf_path: Path) -> None:
    md_text = md_path.read_text(encoding="utf-8")
    body_html = markdown_to_html(md_text, md_path.parent)
    full_html = HTML_TEMPLATE.replace("__BODY__", body_html)

    browser = _find_browser()
    pdf_path.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="modelport-pdf-") as tmp:
        html_file = Path(tmp) / "report.html"
        html_file.write_text(full_html, encoding="utf-8")

        cmd = [
            browser,
            "--headless=new",
            "--disable-gpu",
            f"--user-data-dir={tmp}/browser",
            "--allow-file-access-from-files",
            "--no-pdf-header-footer",
            f"--print-to-pdf={pdf_path.resolve()}",
            html_file.resolve().as_uri(),
        ]
        res = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", check=False)
        if res.returncode != 0 or not pdf_path.exists():
            raise RuntimeError(f"Headless PDF generation failed (rc={res.returncode}): {res.stderr}")

    size_kb = pdf_path.stat().st_size / 1024.0
    print(f"OK: Generated {pdf_path} ({size_kb:.1f} KiB) using {Path(browser).name}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Render docs/REPORT.md to docs/REPORT.pdf")
    parser.add_argument("--input", type=Path, default=Path("docs/REPORT.md"))
    parser.add_argument("--output", type=Path, default=Path("docs/REPORT.pdf"))
    args = parser.parse_args()
    build_pdf(args.input, args.output)


if __name__ == "__main__":
    main()
