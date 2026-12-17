#!/usr/bin/env python3
"""write-brief 원고를 단독 HTML 로 만들고, 눈으로 볼 화면 이미지를 저장한다.

    python3 build_brief.py <원고.html> <결과.html> [--embed] [--shots <디렉토리>] [--width 1200] [--open]

원고는 <title>, <h1>, id 를 단 <h2> 와 본문으로 된 HTML 조각이다. 스크립트가 붙이는 것:
목차, 절 번호, 표를 감싸는 상자, 그림(mermaid 를 미리 그린 SVG), 스타일.
결과 파일에는 스크립트가 없어서 스크립트를 막는 미리보기에서도 그림이 보인다.

--embed   문서 골격(doctype, head, body)을 스스로 감싸는 게시 플랫폼에 올릴 조각으로 낸다
--shots   결과를 위에서부터 나눠 찍은 PNG 를 저장한다
--open    화면 이미지를 찍을 때 접는 상자를 모두 펼친다

종료 코드: 0 성공 / 1 원고 오류 / 2 Chrome 이 없음
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
FONTS = (
    '<link rel="preconnect" href="https://fonts.googleapis.com">\n'
    '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>\n'
    '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500'
    '&amp;family=IBM+Plex+Sans+KR:wght@400;500;600;700&amp;display=swap">\n'
)
HEAD = (
    '<!doctype html>\n<html lang="ko">\n<head>\n<meta charset="utf-8">\n'
    '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
)
MERMAID = "https://cdn.jsdelivr.net/npm/mermaid@11.16.1/dist/mermaid.min.js"
THEME = {
    "background": "#fafafc", "fontFamily": "IBM Plex Sans KR, Apple SD Gothic Neo, sans-serif", "fontSize": "14px",
    "primaryColor": "#f1effa", "primaryBorderColor": "#403391", "primaryTextColor": "#1b1b29",
    "mainBkg": "#f1effa", "nodeBorder": "#403391", "secondaryColor": "#e7f6f0", "secondaryBorderColor": "#57c29e",
    "tertiaryColor": "#ffffff", "lineColor": "#5d5d70", "textColor": "#1b1b29", "noteBkgColor": "#e7f6f0",
    "noteBorderColor": "#57c29e", "actorBkg": "#f1effa", "actorBorder": "#403391", "signalColor": "#403391",
    "edgeLabelBackground": "#fafafc", "clusterBkg": "#f7f7fa", "clusterBorder": "#d2d1de",
    "rowOdd": "#ffffff", "rowEven": "#f7f7fa",
}
DRAW = """
<script src="%(mermaid)s"></script>
<script>
var natural = {useMaxWidth: false};
mermaid.initialize({startOnLoad: false, securityLevel: 'strict', theme: 'base', themeVariables: %(theme)s,
  flowchart: natural, sequence: natural, er: natural, state: natural, class: natural});
async function draw(sources) {
  for (var i = 0; i < sources.length; i++) {
    var box = document.createElement('div');
    box.setAttribute('data-drawn', i);
    try { box.innerHTML = (await mermaid.render('diagram-' + i, sources[i])).svg; }
    catch (error) { box.setAttribute('data-error', String(error)); }
    document.body.appendChild(box);
  }
}
// 글꼴이 오기 전에 그리면 글자 폭을 잘못 재서 상자 안 글자가 잘린다.
Promise.all(['14px', '600 14px'].map(function (f) { return document.fonts.load(f + ' "IBM Plex Sans KR"', '가A'); }))
  .then(function () { return document.fonts.ready; })
  .then(function () { return draw(%(sources)s); });
</script>
"""
DIAGRAM = re.compile(r'<pre class="mermaid">\s*(.*?)\s*</pre>', re.S)
SECTION = re.compile(r"<h2\b([^>]*)>(.*?)</h2>", re.S)
PAGE_HEIGHT = 2000


class BriefError(Exception):
    """원고를 고쳐야 하는 오류."""


class NoChromeError(Exception):
    """Chrome 을 찾지 못했다."""


def find_chrome() -> str:
    names = (
        os.environ.get("CHROME", ""), "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
    )
    for name in filter(None, names):
        found = shutil.which(name)
        if found:
            return found
    raise NoChromeError("Chrome 을 찾지 못했습니다. CHROME 환경 변수로 경로를 지정하세요.")


def run_chrome(page: Path, *options: str) -> str:
    command = [find_chrome(), "--headless=new", "--disable-gpu", "--hide-scrollbars", *options, page.as_uri()]
    return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", check=True).stdout


def plain(markup: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", markup))).strip()


def draw_diagrams(sources: list[str]) -> list[str]:
    """mermaid 원문을 차례로 그린 SVG."""
    if not sources:
        return []
    data = json.dumps(sources, ensure_ascii=False).replace("<", "\\u003c")
    script = DRAW % {"mermaid": MERMAID, "theme": json.dumps(THEME), "sources": data}
    with tempfile.TemporaryDirectory() as folder:
        page = Path(folder) / "draw.html"
        page.write_text(HEAD + FONTS + "</head><body>" + script + "</body></html>", encoding="utf-8")
        dom = run_chrome(page, "--virtual-time-budget=30000", "--dump-dom")
    drawn = []
    for index in range(len(sources)):
        error = re.search(rf'data-drawn="{index}" data-error="([^"]*)"', dom)
        if error:
            raise BriefError(f"{index + 1}번째 그림의 문법 오류: {html.unescape(error.group(1))}")
        svg = re.search(rf'<div data-drawn="{index}">(<svg.*?</svg>)</div>', dom, re.S)
        if not svg:
            raise BriefError(f"{index + 1}번째 그림을 그리지 못했습니다. 네트워크 연결을 확인하세요.")
        drawn.append(svg.group(1))
    return drawn


def number_sections(body: str) -> tuple[str, str]:
    """절 번호를 붙인 본문과 목차. 요약과 부록에는 번호를 붙이지 않는다."""
    links: list[str] = []
    seen: set[str] = set()
    count = 0

    def replace(match: re.Match[str]) -> str:
        nonlocal count
        attributes, title = match.groups()
        anchor = re.search(r'\bid="([^"]+)"', attributes)
        if not anchor:
            raise BriefError(f"절 '{plain(title)}' 에 id 가 없습니다.")
        if anchor.group(1) in seen:
            raise BriefError(f"id '{anchor.group(1)}' 가 두 번 나옵니다.")
        seen.add(anchor.group(1))
        label, number = html.escape(plain(title)), ""
        if label != "요약" and not label.startswith("부록"):
            count += 1
            label, number = f"{count}. {label}", f'<span class="num">{count}</span>'
        links.append(f'  <a href="#{anchor.group(1)}">{label}</a>')
        return f"<h2{attributes}>{number}{title}</h2>"

    body = SECTION.sub(replace, body)
    return body, '<nav class="toc" aria-label="목차">\n  <p>목차</p>\n' + "\n".join(links) + "\n</nav>"


def build(source: str, embed: bool) -> tuple[str, str]:
    """완성한 HTML 과 한 줄 요약."""
    source = re.sub(r"<!--.*?-->", "", source, flags=re.S)
    title = re.search(r"<title>(.*?)</title>", source, re.S)
    if not title or "<h1" not in source:
        raise BriefError("원고에 <title> 과 <h1> 이 있어야 합니다.")
    body = source.replace(title.group(0), "", 1).strip()
    if re.search(r"<(script|style)\b", body):
        raise BriefError("원고에 <script> 나 <style> 을 넣지 않습니다.")

    sources = [html.unescape(match) for match in DIAGRAM.findall(body)]
    length = len(plain(DIAGRAM.sub("", re.sub(r"<details\b.*?</details>", "", body, flags=re.S))))
    body, toc = number_sections(body)
    body = re.sub(r"<table\b.*?</table>", lambda m: f'<div class="tbl">{m.group(0)}</div>', body, flags=re.S)
    svgs = iter(draw_diagrams(sources))
    body = DIAGRAM.sub(lambda _: f'<div class="diagram">{next(svgs)}</div>', body)

    style = (HERE / "brief.css").read_text(encoding="utf-8")
    top = f"{title.group(0)}\n{FONTS}<style>\n{style}</style>\n"
    shell = f'<div class="shell">\n{toc}\n<main>\n{body}\n</main>\n</div>\n'
    page = top + shell if embed else HEAD + top + "</head>\n<body>\n" + shell + "</body>\n</html>\n"
    return page, f"접은 상자를 뺀 본문 {length:,}자, 절 {len(SECTION.findall(body))}개, 그림 {len(sources)}개"


def take_shots(result: str, folder: Path, width: int, expand: bool) -> list[Path]:
    """결과를 PAGE_HEIGHT 높이로 나눠 찍는다."""
    if expand:
        result = re.sub(r"<details(?![^>]*\bopen\b)", "<details open", result)
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob(f"w{width}-*.png"):
        old.unlink()
    shots = []
    with tempfile.TemporaryDirectory() as temp:
        page = Path(temp) / "page.html"
        escaped = html.escape(result)

        def framed(height: int, offset: int) -> str:
            # Chrome 은 창을 500px 보다 좁게 열지 못한다. 좁은 폭은 iframe 폭으로 만든다.
            return (
                '<!doctype html><meta charset="utf-8">'
                "<style>body{margin:0;background:#ddd}iframe{display:block;border:0}</style>"
                f'<iframe style="width:{width}px;height:{height}px;margin-top:-{offset}px" srcdoc="{escaped}"></iframe>'
            )

        measure = """<script>
var frame = document.querySelector('iframe');
frame.onload = function () {
  frame.contentDocument.fonts.ready.then(function () {
    document.body.setAttribute('data-height', frame.contentDocument.documentElement.scrollHeight);
  });
};
</script>"""
        window = f"--window-size={max(width, 500)},{PAGE_HEIGHT}"
        wait = "--virtual-time-budget=10000"
        page.write_text(framed(PAGE_HEIGHT, 0) + measure, encoding="utf-8")
        height = int(re.search(r'data-height="(\d+)"', run_chrome(page, window, wait, "--dump-dom")).group(1))
        for index, offset in enumerate(range(0, height, PAGE_HEIGHT)):
            page.write_text(framed(height, offset), encoding="utf-8")
            shot = folder / f"w{width}-{index + 1:02d}.png"
            run_chrome(page, window, wait, f"--screenshot={shot.resolve()}")
            shots.append(shot)
    return shots


def main() -> int:
    parser = argparse.ArgumentParser(description="write-brief 원고를 단독 HTML 로 만듭니다.")
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--embed", action="store_true")
    parser.add_argument("--shots", type=Path)
    parser.add_argument("--width", type=int, default=1200)
    parser.add_argument("--open", action="store_true", dest="expand")
    options = parser.parse_args()
    if options.source.resolve() == options.output.resolve():
        print("원고와 결과의 경로가 같습니다. 결과를 다른 파일로 지정하세요.", file=sys.stderr)
        return 1
    try:
        result, report = build(options.source.read_text(encoding="utf-8"), options.embed)
        options.output.parent.mkdir(parents=True, exist_ok=True)
        options.output.write_text(result, encoding="utf-8")
        print(f"{options.output}: {report}")
        if options.shots:
            for shot in take_shots(result, options.shots, options.width, options.expand):
                print(shot)
    except BriefError as error:
        print(error, file=sys.stderr)
        return 1
    except NoChromeError as error:
        print(error, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
