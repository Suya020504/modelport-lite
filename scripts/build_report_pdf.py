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
    """The title and each level-two heading start a printed page."""
    parts = [part for part in re.split(r"(?m)(?=^## )", md_text.strip()) if part.strip()]
    pages = []
    maps = re.findall(r"(?m)^## (설계도 \d+\. .+)$", md_text)
    def anchor(name: str) -> str:
        return re.sub(r"[^\w -]", "", name).lower().replace(" ", "-")

    tabs = "".join(f'<a href="#{anchor(name)}" aria-label="{html.escape(name)}"></a>' for name in maps)
    for number, section in enumerate(parts, 1):
        # One self-contained vector plate per landscape page. Keep the same
        # source file and navigation order in Markdown, print and GitHub.
        plate = re.fullmatch(
            r"## 설계도 \d+\. ([^\n]+)\n\n!\[[^\]]+\]\((diagrams/[a-z0-9-]+\.svg)\)",
            section.strip(),
        )
        if plate:
            image = (base_dir / plate[2]).resolve()
            if not image.is_file() or not image.is_relative_to(base_dir.resolve()):
                raise ValueError("Missing or unsafe architecture plate")
            pages.append(
                f'<section class="page atlas" data-page="{number}" id="{anchor(section.splitlines()[0][3:])}">'
                f'<nav aria-label="설계도 이동">{tabs}</nav>'
                f'<img src="{html.escape(image.as_uri())}" alt="{html.escape(plate[1])}"></section>'
            )
            continue
        density = " compact" if number in {4, 5, 7, 8, 10, 11, 12, 13, 14, 18, 19, 20, 21, 27, 28, 29, 30} else ""
        contents = _render_page(section, base_dir, number)
        title = section.splitlines()[0].lstrip("# ")
        pages.append(
            f'<section class="page{density}" data-page="{number}" id="{anchor(title)}">{contents}</section>'
        )
    return "\n".join(pages)


def _render_page(md_text: str, base_dir: Path, number: int) -> str:
    lines = md_text.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    i = 0
    n = len(lines)
    in_ul = False
    in_ol = False
    table_no = ""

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
            label = _inline_md(hm.group(2), base_dir)
            if lvl == 1 and " · " in label:
                product, subtitle = label.split(" · ", 1)
                label = f'<span class="product">{product}</span>{subtitle}'
            elif lvl == 2:
                label = re.sub(r"^(\d+\.|부록\.) ", r'<span class="chapter-no">\1</span> ', label)
            out.append(f"<h{lvl}>{label}</h{lvl}>")
            i += 1
            continue

        # The caption and source also appear as text in the Markdown view.
        pic = re.fullmatch(r"!\[([^\]]+)\]\(([^)]+)\)", stripped)
        if pic and i + 4 < n and lines[i+2].startswith("그림 ") and lines[i+4].startswith("출처 · "):
            close_lists()
            image_path = (base_dir / pic.group(2)).resolve()
            if not image_path.is_file() or not image_path.is_relative_to(base_dir.resolve().parent):
                raise ValueError("Missing or unsafe local image")
            label, description = lines[i+2].strip().split(". ", 1)
            caption = _inline_md(description, base_dir)
            source = _inline_md(lines[i+4].strip(), base_dir)
            out.append(
                f'<figure class="fig"><img src="{html.escape(image_path.as_uri())}" alt="{html.escape(pic.group(1))}"/>'
                f'<figcaption><span class="label">{html.escape(label)}.</span> {caption}'
                f'<span class="source">{source}</span></figcaption></figure>'
            )
            i += 5
            continue

        table_title = re.match(r"^표 (\d+)\. (.+)$", stripped)
        if table_title:
            close_lists()
            table_no = table_title.group(1)
            label = _inline_md(table_title.group(2), base_dir)
            out.append(f'<p class="table-label"><span class="label">표 {table_no}.</span> {label}</p>')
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
            out.append(f'<div class="tbl-wrap" data-table="{table_no}"><table><thead><tr>{thead}</tr></thead><tbody>{"".join(tbody_rows)}</tbody></table></div>')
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
            item = _inline_md(ulm.group(1), base_dir)
            if number == 1 and item.startswith("<strong>"):
                # Keep the finding and its label together on one aligned row.
                label, content = item.split("</strong>", 1)
                item = f"{label}</strong><span>{content.strip()}</span>"
            out.append(f"<li>{item}</li>")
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
            if number == 1 and joined.startswith("단국대학교"):
                kind = "meta"
            elif number == 1 and joined.startswith("[시연 영상]"):
                kind = "front-links"
            elif joined.startswith(("확인 자료 · ", "※ ", "기준 자료는 ")):
                kind = "note"
            else:
                kind = ""
            out.append(f'<p class="{kind}">{rendered}</p>')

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
  margin: 18mm 17mm 18mm 17mm;

  @top-left {
    content: "Suya AI Desk";
    font-family: "Malgun Gothic", sans-serif;
    font-size: 8pt;
    font-weight: 700;
    color: #1b2c4f;
    vertical-align: bottom;
    padding-bottom: 4mm;
  }

  @top-right {
    content: "단국대학교  ·  인프라 설계 및 구축";
    white-space: pre;
    font-family: "Malgun Gothic", sans-serif;
    font-size: 8pt;
    color: #4a5263;
    vertical-align: bottom;
    padding-bottom: 4mm;
  }

  @bottom-center {
    content: counter(page) " / " counter(pages);
    font-family: "Malgun Gothic", sans-serif;
    font-size: 8pt;
    color: #4a5263;
    vertical-align: top;
    padding-top: 4.5mm;
  }
}

@page :first {
  @top-left { content: none; }
  @top-right { content: none; }
}

/* ---------- 기본 ---------- */

html,
body {
  margin: 0;
  padding: 0;
  background: #ffffff;
}

html {
  -webkit-print-color-adjust: exact;
  print-color-adjust: exact;
}

body {
  font-family: "Malgun Gothic", sans-serif;
  font-size: 10.5pt;
  line-height: 1.62;
  color: #000000;
  word-break: keep-all;
  line-break: strict;
  overflow-wrap: break-word;
  text-rendering: optimizeLegibility;
  font-kerning: normal;
}

*,
*::before,
*::after {
  box-sizing: border-box;
  box-shadow: none;
  border-radius: 0;
  text-shadow: none;
}

section.page {
  display: block;
  width: 100%;
  max-width: 100%;
  margin: 0;
  padding: 0;
  overflow: visible;
  break-before: page;
  page-break-before: always;
  break-after: auto;
}

section.page:first-of-type {
  break-before: auto;
  page-break-before: auto;
}

section.page > :first-child {
  margin-top: 0;
}

section.page > :last-child {
  margin-bottom: 0;
}

/* ---------- 제목 ---------- */

h1,
h2,
h3,
h4 {
  font-family: "Malgun Gothic", sans-serif;
  font-weight: 700;
  word-break: keep-all;
  break-after: avoid;
  page-break-after: avoid;
  break-inside: avoid;
}

h1 {
  margin: 0 0 2.5mm 0;
  padding: 5mm 0 0 0;
  border-top: 3pt solid #1b2c4f;
  font-size: 22pt;
  line-height: 1.3;
  letter-spacing: -0.02em;
  color: #1b2c4f;
}

h2 {
  margin: 0 0 4mm 0;
  padding: 0 0 2mm 0;
  border-bottom: 1pt solid #1b2c4f;
  font-size: 15pt;
  line-height: 1.38;
  letter-spacing: -0.015em;
  color: #1b2c4f;
}

h2 .chapter-no {
  color: #1f4fbf;
  margin-right: 0.3em;
  font-weight: 700;
}

h3 {
  margin: 4.5mm 0 1.6mm 0;
  font-size: 11.5pt;
  line-height: 1.45;
  color: #1b2c4f;
}

h3::before {
  content: "";
  display: inline-block;
  width: 0.42em;
  height: 0.42em;
  margin: 0 0.45em 0.12em 0;
  vertical-align: middle;
  background: #1f4fbf;
}

h2 + h3 {
  margin-top: 0;
}

h4 {
  margin: 3mm 0 1mm 0;
  font-size: 10.5pt;
  line-height: 1.5;
  color: #000000;
}

/* ---------- 본문 ---------- */

p {
  margin: 0 0 2.2mm 0;
  orphans: 2;
  widows: 2;
  text-align: left;
}

strong,
b {
  font-weight: 700;
  color: #000000;
}

a {
  color: #000000;
  text-decoration: none;
  overflow-wrap: anywhere;
  word-break: normal;
}

ul,
ol {
  margin: 0 0 2.4mm 0;
  padding-left: 5mm;
}

li {
  margin: 0 0 0.8mm 0;
  padding-left: 0.5mm;
}

li > ul,
li > ol {
  margin: 0.8mm 0 0 0;
}

ul > li::marker {
  color: #1b2c4f;
}

ol > li::marker {
  color: #1b2c4f;
  font-weight: 700;
}

code {
  font-family: "Malgun Gothic", sans-serif;
  font-size: inherit;
  color: #000000;
  background: none;
  padding: 0;
  word-break: normal;
  overflow-wrap: anywhere;
}

/* ---------- 첫 장: 한쪽 요약 ---------- */

section.page[data-page="1"] p.meta,
p.meta {
  margin: 0 0 5mm 0;
  padding: 0 0 2.5mm 0;
  border-bottom: 0.75pt solid #1b2c4f;
  font-size: 9pt;
  line-height: 1.5;
  color: #333a47;
  letter-spacing: 0.01em;
}

section.page[data-page="1"] blockquote {
  margin: 0 0 5mm 0;
  padding: 1mm 0 1mm 4.5mm;
  border-left: 3pt solid #1f4fbf;
  font-size: 11.5pt;
  line-height: 1.55;
  font-weight: 700;
  color: #1b2c4f;
}

section.page[data-page="1"] h3 {
  margin-top: 4mm;
}

/* ---------- 요약 · 한계 인용 ---------- */

blockquote {
  margin: 2.5mm 0 3mm 0;
  padding: 0.6mm 0 0.6mm 4mm;
  border-left: 2pt solid #1b2c4f;
  background: none;
  font-size: 10.5pt;
  line-height: 1.58;
  color: #000000;
  break-inside: avoid;
  page-break-inside: avoid;
}

blockquote p {
  margin: 0 0 1.2mm 0;
}

blockquote p:last-child {
  margin-bottom: 0;
}

blockquote strong {
  color: #1b2c4f;
}

p.note {
  margin: 1.2mm 0 2.6mm 0;
  padding: 1.2mm 0 0 0;
  border-top: 0.5pt solid #a7afbd;
  font-size: 8.5pt;
  line-height: 1.5;
  color: #333a47;
}

/* ---------- 표 ---------- */

p.table-label {
  margin: 3.5mm 0 1.4mm 0;
  font-size: 9.5pt;
  line-height: 1.4;
  font-weight: 700;
  color: #1b2c4f;
  break-after: avoid;
  page-break-after: avoid;
}

div.tbl-wrap {
  width: 100%;
  max-width: 100%;
  margin: 0 0 3mm 0;
  overflow: visible;
  break-inside: avoid;
  page-break-inside: avoid;
}

div.tbl-wrap table {
  width: 100%;
  border-collapse: collapse;
  border-spacing: 0;
  table-layout: auto;
  font-size: 9pt;
  line-height: 1.42;
  background: none;
  border-top: 1.2pt solid #1b2c4f;
  border-bottom: 1pt solid #1b2c4f;
}

div.tbl-wrap thead th {
  padding: 1.5mm 2mm 1.4mm 2mm;
  border-bottom: 0.9pt solid #1b2c4f;
  background: none;
  font-weight: 700;
  color: #1b2c4f;
  text-align: left;
  vertical-align: bottom;
  word-break: keep-all;
}

div.tbl-wrap tbody td {
  padding: 1.15mm 2mm;
  border-bottom: 0.5pt solid #b9c0cc;
  background: none;
  color: #000000;
  vertical-align: top;
  word-break: keep-all;
  overflow-wrap: break-word;
}

div.tbl-wrap tbody tr:last-child td {
  border-bottom: none;
}

div.tbl-wrap th:first-child,
div.tbl-wrap td:first-child {
  padding-left: 0.8mm;
}

div.tbl-wrap th:last-child,
div.tbl-wrap td:last-child {
  padding-right: 0.8mm;
}

div.tbl-wrap th[style*="right"],
div.tbl-wrap td[style*="right"] {
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}

div.tbl-wrap td code,
div.tbl-wrap th code {
  overflow-wrap: anywhere;
}

/* ---------- 코드 블록 ---------- */

pre.code-block {
  margin: 1.5mm 0 3mm 0;
  padding: 2mm 3mm;
  width: 100%;
  max-width: 100%;
  background: #f5f6f8;
  border-top: 0.75pt solid #6e7787;
  border-bottom: 0.75pt solid #6e7787;
  border-left: none;
  border-right: none;
  overflow: visible;
  white-space: pre-wrap;
  word-break: break-all;
  overflow-wrap: anywhere;
  break-inside: avoid;
  page-break-inside: avoid;
}

pre.code-block > code {
  display: block;
  font-family: "Malgun Gothic", sans-serif;
  font-size: 8.5pt;
  line-height: 1.5;
  color: #000000;
  background: none;
  white-space: pre-wrap;
  word-break: break-all;
  overflow-wrap: anywhere;
}

/* ---------- 그림 ---------- */

figure.fig {
  margin: 3mm 0 3.5mm 0;
  padding: 0;
  width: 100%;
  max-width: 100%;
  break-inside: avoid;
  page-break-inside: avoid;
}

figure.fig img {
  display: block;
  width: 100%;
  max-width: 100%;
  height: auto;
  max-height: 90mm;
  object-fit: contain;
  object-position: center center;
  margin: 0 auto;
  border: none;
}

figure.fig img[src*="console_repeat_result"] { max-height: 84mm; }
figure.fig img[src*="service-layout"] { max-height: 80mm; }
figure.fig img[src*="request-path"] { max-height: 68mm; }
figure.fig img[src*="deploy-steps"] { max-height: 49mm; }
figure.fig img[src*="terraform_static_ci"] { max-height: 50mm; }
figure.fig img[src*="trivy_log_excerpt"] { max-height: 38mm; }
figure.fig img[src*="response-comparison"] { max-height: 22mm; }
figure.fig img[src*="grafana_"] { max-height: 78mm; }
figure.fig img[src*="scenario-response"] { max-height: 47mm; }

figure.fig figcaption {
  margin: 1.6mm 0 0 0;
  padding: 0;
  font-size: 9pt;
  line-height: 1.45;
  color: #000000;
  text-align: left;
  break-before: avoid;
  page-break-before: avoid;
}

figure.fig figcaption .label {
  font-weight: 700;
  color: #1b2c4f;
  margin-right: 0.45em;
}

figure.fig figcaption .source {
  display: block;
  margin-top: 0.5mm;
  font-size: 8pt;
  line-height: 1.4;
  color: #4a5263;
  overflow-wrap: anywhere;
}

/* ---------- 밀도 높은 쪽 ---------- */

section.page.compact {
  line-height: 1.5;
}

section.page.compact h2 {
  margin-bottom: 3mm;
  padding-bottom: 1.6mm;
}

section.page.compact h3 {
  margin-top: 3.2mm;
  margin-bottom: 1.2mm;
}

section.page.compact h2 + h3 {
  margin-top: 0;
}

section.page.compact p {
  margin-bottom: 1.6mm;
}

section.page.compact ul, section.page.compact ol {
  margin-bottom: 1.6mm;
}

section.page.compact li {
  margin-bottom: 0.4mm;
}

section.page.compact div.tbl-wrap table {
  font-size: 8.5pt;
  line-height: 1.38;
}

section.page.compact div.tbl-wrap tbody td {
  padding-top: 0.9mm;
  padding-bottom: 0.9mm;
}

section.page.compact p.table-label {
  margin-top: 2.6mm;
  margin-bottom: 1.1mm;
}

section.page.compact div.tbl-wrap {
  margin-bottom: 2.2mm;
}

section.page.compact figure.fig {
  margin-top: 2.2mm;
  margin-bottom: 2.6mm;
}

section.page.compact blockquote {
  margin-top: 1.8mm;
  margin-bottom: 2.2mm;
  line-height: 1.5;
}

section.page.compact pre.code-block {
  margin-top: 1.2mm;
  margin-bottom: 2.2mm;
  padding-top: 1.5mm;
  padding-bottom: 1.5mm;
}

section.page.compact p.note {
  margin-top: 1mm;
  margin-bottom: 1.8mm;
  padding-top: 1mm;
}

/* ---------- 인쇄 안전 ---------- */

img,
svg,
table,
pre {
  max-width: 100%;
}

h2 + p,
h3 + p,
h3 + ul,
h3 + ol,
p.table-label + div.tbl-wrap {
  break-before: avoid;
  page-break-before: avoid;
}

@media print {
  body {
    background: #ffffff;
  }
}

/* Reading hierarchy, sources and lead findings */
section.page { letter-spacing: -.018em; }
a { text-decoration: underline; text-underline-offset: 2pt; text-decoration-color: #7492b9; }
h1 .product { display:block; font-size:14pt; line-height:1.4; letter-spacing:-.015em; color:#1558b0; margin-bottom:1.5mm; }
h1 { font-size: 23pt; font-weight:700; line-height:1.25; padding-top:3.2mm; margin-bottom:3mm; }
section.page[data-page="1"] p.meta { margin-bottom:3.6mm; }
section.page[data-page="1"] h3 { margin-top: 3.5mm; }
section.page[data-page="1"] figure.fig img { max-height:64mm; }
section.page[data-page="1"] ul { list-style:none; padding:0; border-top:1pt solid #1b2c4f; border-bottom:.9pt solid #1b2c4f; }
section.page[data-page="1"] ul li {
  display:grid; grid-template-columns: 27mm minmax(0,1fr); column-gap: 3mm;
  margin:0; padding: 1.8mm 1.1mm; font-size:10pt; line-height:1.52;
}
section.page[data-page="1"] ul li + li { border-top: .5pt solid #c3cad5; }
section.page[data-page="1"] ul li strong:first-child { color:#173963; }
section.page[data-page="1"] .front-links, p.note { font-size:9pt; line-height:1.48; margin:2.4mm 0 0; color:#34435a; }
p.note { border-top:.6pt solid #c2cad7; padding-top:1.6mm; }
figure.fig img { width:auto; height:auto; max-width:100%; }
figure.fig figcaption .label, p.table-label .label { font-weight:700; color:#1954a3; margin-right:1mm; }
figure.fig figcaption { font-size:9pt; font-weight:600; margin-top:1.4mm; }
figure.fig figcaption .source { font-size:8.5pt; font-weight:400; margin-top:.4mm; }
figure.fig img[src*="request-path"] { max-height:68mm; }
div.tbl-wrap td, div.tbl-wrap th { overflow-wrap:anywhere; }
div.tbl-wrap td:not([style*="right"]):first-child { min-width:18mm; }
div.tbl-wrap td[style*="right"], div.tbl-wrap th[style*="right"] { white-space:nowrap; }
div.tbl-wrap[data-table="5"] td:last-child { width:30%; }
div.tbl-wrap[data-table="5"] td code { font-size:8.5pt; word-break:break-all; }
div.tbl-wrap[data-table="13"] td:first-child { min-width:25mm; }
p.table-label { color:#182d50; }
section.page.compact div.tbl-wrap { margin-top:0; }
section.page.compact h3 { margin-bottom:1.3mm; }
section.page.compact h3 + p.table-label { margin-top:1.3mm; }
pre.code-block > code { font-size:9pt; }
p, li { text-wrap: pretty; }


/* Preserve aligned units and enough room for Korean row headers on paper. */
section.page[data-page="1"] figure.fig img { max-height: 72mm; }
section.page[data-page="1"] ul li { padding: 2mm 1.1mm; }
section.page[data-page="1"] ul li strong { white-space: nowrap; }
section.page[data-page="1"] ul li strong:first-child { color:#142f55; }
section.page[data-page="1"] ul { margin-bottom: 3.2mm; }
section.page[data-page="1"] .front-links { margin-top: 2mm; color: #202d45; }
section.page h2 .chapter-no { display:inline-block; min-width: 1.4em; margin-right: .24em; }
h2 { font-size: 16pt; }
h3 { font-size: 12pt; }
p.table-label { font-size:10pt; }
div.tbl-wrap table, section.page.compact div.tbl-wrap table { font-size:9.5pt; line-height:1.44; }
div.tbl-wrap th, div.tbl-wrap td { font-variant-numeric:tabular-nums; }
section.page.compact div.tbl-wrap tbody td { padding-top:1.1mm; padding-bottom:1.1mm; }
div.tbl-wrap thead th { border-bottom: .9pt solid #536888; }
div.tbl-wrap[data-table="1"] th:first-child { width: 20%; }
div.tbl-wrap[data-table="1"] th:nth-child(2) { width: 43%; }
div.tbl-wrap[data-table="2"] th:first-child { width: 23%; }
div.tbl-wrap[data-table="3"] th:first-child { width: 21%; }
div.tbl-wrap[data-table="3"] th:nth-child(2) { width: 25%; }
div.tbl-wrap[data-table="3"] tbody td:nth-child(2) { white-space: nowrap; }
div.tbl-wrap[data-table="6"] th:first-child { width: 19%; }
div.tbl-wrap[data-table="6"] th:nth-child(2) { width: 38%; }
div.tbl-wrap[data-table="10"] th:first-child { width: 33%; }
div.tbl-wrap[data-table="12"] th:first-child { width: 18%; }
div.tbl-wrap[data-table="14"] th:first-child { width: 22%; }
div.tbl-wrap[data-table="15"] th:first-child { width: 25%; }
div.tbl-wrap[data-table="16"] th:first-child { width: 25%; }
div.tbl-wrap[data-table="19"] th:first-child { width: 21%; }
div.tbl-wrap[data-table="19"] th:nth-child(2) { width: 30%; }
div.tbl-wrap[data-table="20"] th:first-child { width: 20%; }
div.tbl-wrap[data-table="20"] th:nth-child(2) { width: 23%; }
div.tbl-wrap[data-table="22"] th:first-child { width: 21%; }
div.tbl-wrap[data-table="22"] th:last-child { width: 30%; }
div.tbl-wrap[data-table="23"] th:first-child { width: 51%; }
figure.fig img[src*="meter_fx_live"] { max-height: 85mm; }
figure.fig img[src*="console_month"] { width:100%; max-height:75mm; object-fit:contain; }
div.tbl-wrap[data-table="5"] tr td:last-child code { white-space: nowrap; }
figure.fig img[src*="terraform_static_ci"] { max-height: 55mm; }
figure.fig img[src*="trivy_log_excerpt"] { max-height: 40mm; }
figure.fig img[src*="grafana_"] { max-height: 86mm; }
figure.fig img[src*="response-comparison"] { max-height: 25mm; }
figure.fig img[src*="scenario-response"] { max-height: 53mm; }
section.page.compact figure.fig { margin: 3mm 0; }
section.page.compact h3 { margin-top: 3.5mm; }
section.page.compact h2 + h3 { margin-top: 0; }
p.note + p.note { border-top:0; padding-top:0; }
section.page.compact p.note { font-size:9pt; }
div.tbl-wrap[data-table="24"] th:first-child { width: 22%; }
div.tbl-wrap[data-table="24"] th:nth-child(2) { width: 32%; }
div.tbl-wrap[data-table="26"] th:first-child { width: 23%; }
div.tbl-wrap[data-table="26"] th:nth-child(2) { width: 18%; }
section.page[data-page="27"] td, section.page[data-page="28"] td { word-break: keep-all; }
div.tbl-wrap[data-table="27"] th:first-child { width: 19%; }
div.tbl-wrap[data-table="27"] th:nth-child(2) { width: 28%; }
div.tbl-wrap[data-table="27"] th:nth-child(3) { width: 24%; }
figure.fig img[src*="five-minute-window"] { max-height: 50mm; }
div.tbl-wrap[data-table="28"] th:first-child { width:24%; }
div.tbl-wrap[data-table="28"] th:nth-child(2) { width:42%; }
figure.fig img[src*="solid-rebuild"] { max-height: 39mm; }
a { text-underline-offset: .2em; }
@page atlas {
  size: A4 landscape;
  margin: 8mm 10mm 12mm;
  @top-left { content: none; }
  @top-right { content: none; }
  @bottom-center { padding-top: 1.5mm; }
}
section.page.atlas { page: atlas; break-inside: avoid; position:relative; padding: 2.5mm 0 0; }
section.page.atlas > img { display: block; width: 100%; height: auto; max-height: 184mm; }
section.page.atlas nav { position:absolute; left:55%; width:43.125%; top:4.2mm; height:7.5mm; display:flex; }
section.page.atlas nav a { display:block; flex:1; height:100%; }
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
