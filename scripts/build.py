#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Global Free Magazine — 정적 사이트 생성기 (Python 3 표준 라이브러리 전용).

posts/*.md 의 frontmatter + 마크다운 본문을 읽어 _site/ 아래에 완성된 정적
사이트를 만듭니다. 외부 패키지가 필요 없어 GitHub Actions 어디서나 그대로
돌아갑니다.

    python3 scripts/build.py

산출물:
    _site/index.html                      최신 글 목록 (페이지네이션)
    _site/page/{n}/index.html             목록 2페이지 이후
    _site/category/{slug}/index.html      카테고리별 목록
    _site/posts/{slug}/index.html         글 상세
    _site/about|privacy|contact/index.html
    _site/assets/…                        CSS, 기본 커버, 글별 SVG 커버
    _site/sitemap.xml, robots.txt, ads.txt, feed.xml, 404.html
"""

from __future__ import annotations

import html
import json
import re
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

BASE_DIR = Path(__file__).resolve().parent.parent
POSTS_DIR = BASE_DIR / "posts"
ASSETS_DIR = BASE_DIR / "assets"
OUT_DIR = BASE_DIR / "_site"

KST = timezone(timedelta(hours=9))
PAGE_SIZE = 10          # 목록 한 페이지당 글 수
TRENDING_SIZE = 5       # 사이드바 인기 글 수
SITE_BUILD_DATE = "2026-12-07"   # 개인정보처리방침 시행일

WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


# --------------------------------------------------------------------------
# 설정
# --------------------------------------------------------------------------

def load_config() -> dict:
    path = BASE_DIR / "config.json"
    if not path.exists():
        sys.exit("config.json 파일을 찾을 수 없습니다.")
    try:
        cfg = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        sys.exit(f"config.json 형식 오류: {exc}")
    for key in ("site_title", "base_url"):
        if not cfg.get(key):
            sys.exit(f"config.json 에 '{key}' 값이 필요합니다.")
    return cfg


CONFIG = load_config()
SITE_TITLE = CONFIG["site_title"]
SITE_TAGLINE = CONFIG.get("site_tagline", "")
SITE_DESC = CONFIG.get("site_description", SITE_TAGLINE)
SITE_URL = CONFIG["base_url"].rstrip("/")          # 예: https://id.github.io/global-free-magazine
BASE_PATH = (CONFIG.get("base_path") or "").rstrip("/")   # GitHub Pages 하위 경로
AUTHOR = CONFIG.get("author", SITE_TITLE)
CONTACT_EMAIL = CONFIG.get("contact_email", "")
ADSENSE = (CONFIG.get("adsense_client") or "").strip()
ADSENSE_SLOT_SIDEBAR = (CONFIG.get("adsense_slot_sidebar") or "").strip()
ADSENSE_SLOT_ARTICLE = (CONFIG.get("adsense_slot_article") or "").strip()
GA4_ID = (CONFIG.get("ga4_measurement_id") or "").strip()
CATEGORIES = CONFIG.get("categories") or []

CAT_BY_NAME = {c["name"]: c for c in CATEGORIES}


def site_path(path: str) -> str:
    """사이트 내부 링크. base_path 를 붙입니다 (커스텀 도메인이면 그대로)."""
    if not path.startswith("/"):
        path = "/" + path
    return BASE_PATH + path if path != "/" else (BASE_PATH + "/" or "/")


def abs_url(path: str = "/") -> str:
    """정규 URL / sitemap / feed 용 절대 주소."""
    if not path.startswith("/"):
        path = "/" + path
    return SITE_URL + path


def esc(value: str) -> str:
    return html.escape(str(value), quote=True)


def now_kst() -> datetime:
    return datetime.now(KST)


def kdate(dt: datetime) -> str:
    return f"{MONTHS[dt.month - 1]} {dt.day}, {dt.year} {dt.strftime('%H:%M')}"


def kdate_short(dt: datetime) -> str:
    return f"{MONTHS[dt.month - 1]} {dt.day} {dt.strftime('%H:%M')}"


# --------------------------------------------------------------------------
# 글 읽기
# --------------------------------------------------------------------------

FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", re.S)


def parse_frontmatter(text: str):
    match = FRONTMATTER_RE.match(text)
    if not match:
        return {}, text
    raw_meta, body = match.group(1), match.group(2)
    meta: dict = {}
    current_key = None
    for line in raw_meta.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if re.match(r"^\s+-\s+", line) and current_key:
            value = re.sub(r"^\s+-\s+", "", line).strip().strip("'\"")
            if not isinstance(meta.get(current_key), list):
                meta[current_key] = []
            meta[current_key].append(value)
            continue
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if value.startswith("[") and value.endswith("]"):
            items = [x.strip().strip("'\"") for x in value[1:-1].split(",")]
            meta[key] = [x for x in items if x]
        elif value == "":
            meta[key] = ""
        else:
            meta[key] = value
        current_key = key
    return meta, body


def parse_date(value: str) -> datetime:
    value = (value or "").strip()
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt).replace(tzinfo=KST)
        except ValueError:
            continue
    return now_kst()


def plain_text(markdown: str) -> str:
    text = re.sub(r"```.*?```", " ", markdown, flags=re.S)
    text = re.sub(r"[#>*_`\-]+", " ", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def make_excerpt(summary: str, body: str, limit: int = 180) -> str:
    text = (summary or plain_text(body)).strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def category_meta(name: str) -> dict:
    if name in CAT_BY_NAME:
        return CAT_BY_NAME[name]
    slug = re.sub(r"[^a-z0-9가-힣]+", "-", name.lower()).strip("-") or "topic"
    return {"name": name, "slug": slug, "color": "#54607a", "description": ""}


def load_posts() -> list[dict]:
    posts = []
    if not POSTS_DIR.exists():
        return posts
    for path in sorted(POSTS_DIR.glob("*.md")):
        meta, body = parse_frontmatter(path.read_text(encoding="utf-8"))
        if not meta.get("title"):
            print(f"  · frontmatter 에 title 이 없어 건너뜀: {path.name}")
            continue
        slug = path.stem
        category_name = str(meta.get("category") or "AI · Tech").strip()
        cat = category_meta(category_name)
        tags = meta.get("tags") or []
        if isinstance(tags, str):
            tags = [t.strip() for t in tags.split(",") if t.strip()]
        date = parse_date(str(meta.get("date") or ""))
        posts.append(
            {
                "slug": slug,
                "file": path.name,
                "title": str(meta["title"]).strip(),
                "date": date,
                "category": cat,
                "summary": make_excerpt(str(meta.get("summary") or ""), body),
                "tags": tags,
                "body": body,
                "image": str(meta.get("image") or "").strip(),
                "featured": str(meta.get("featured", "")).lower() in ("true", "yes", "1"),
                "reading": max(1, round(len(plain_text(body)) / 900)),
                "html": render_markdown(body),
            }
        )
    posts.sort(key=lambda p: p["date"], reverse=True)
    return posts


# --------------------------------------------------------------------------
# 마크다운 → HTML (자주 쓰는 문법만 정확하게)
# --------------------------------------------------------------------------

def link_target(url: str) -> str:
    url = url.strip()
    if re.match(r"^(https?:|mailto:|tel:|#)", url):
        return esc(url)
    if url.startswith("/"):
        return esc(site_path(url))
    return esc(url)


def inline(text: str) -> str:
    text = html.escape(text, quote=False)
    stash: list[str] = []

    def keep(fragment: str) -> str:
        stash.append(fragment)
        return f"\x00{len(stash) - 1}\x00"

    text = re.sub(r"`([^`]+)`", lambda m: keep(f"<code>{m.group(1)}</code>"), text)
    text = re.sub(
        r"!\[([^\]]*)\]\(([^)\s]+)\)",
        lambda m: keep(
            f'<img src="{link_target(m.group(2))}" alt="{m.group(1)}" loading="lazy">'
        ),
        text,
    )
    text = re.sub(
        r"\[([^\]]+)\]\(([^)\s]+)\)",
        lambda m: keep(f'<a href="{link_target(m.group(2))}">{m.group(1)}</a>'),
        text,
    )
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\*)\*(?!\*)(?!\s)(.+?)(?<!\s)\*(?!\*)", r"<em>\1</em>", text)
    text = re.sub(r"~~(.+?)~~", r"<del>\1</del>", text)

    def restore(match):
        return stash[int(match.group(1))]

    return re.sub(r"\x00(\d+)\x00", restore, text)


BLOCK_START = re.compile(
    r"^(#{1,6}\s|>\s?|```|\s*([-*+]|\d+[.)])\s+|(-{3,}|\*{3,}|_{3,})\s*$)"
)


def render_markdown(markdown: str) -> str:
    lines = markdown.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    i, n, sec = 0, len(lines), 0

    def is_table_sep(idx: int) -> bool:
        if idx >= n:
            return False
        return bool(re.match(r"^\s*\|?[\s:\-\|]+\|[\s:\-\|]*$", lines[idx]))

    while i < n:
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        # 코드 블록
        if stripped.startswith("```"):
            lang = stripped[3:].strip()
            i += 1
            buf = []
            while i < n and not lines[i].strip().startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1
            out.append(
                f'<pre class="code"><code data-lang="{esc(lang)}">'
                f"{html.escape(chr(10).join(buf))}</code></pre>"
            )
            continue

        # 제목
        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            level = min(len(heading.group(1)), 4)
            if level == 1:
                level = 2
            sec += 1
            out.append(f'<h{level} id="s{sec}">{inline(heading.group(2))}</h{level}>')
            i += 1
            continue

        # 구분선
        if re.match(r"^(-{3,}|\*{3,}|_{3,})$", stripped):
            out.append("<hr>")
            i += 1
            continue

        # 인용
        if stripped.startswith(">"):
            buf = []
            while i < n and lines[i].strip().startswith(">"):
                buf.append(lines[i].strip()[1:].strip())
                i += 1
            out.append(f"<blockquote><p>{inline(' '.join(buf))}</p></blockquote>")
            continue

        # 표
        if "|" in stripped and is_table_sep(i + 1):
            header = [c.strip() for c in stripped.strip("|").split("|")]
            i += 2
            rows = []
            while i < n and "|" in lines[i] and lines[i].strip():
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            thead = "".join(f"<th>{inline(c)}</th>" for c in header)
            tbody = "".join(
                "<tr>" + "".join(f"<td>{inline(c)}</td>" for c in row) + "</tr>" for row in rows
            )
            out.append(
                f'<div class="table-wrap"><table><thead><tr>{thead}</tr></thead>'
                f"<tbody>{tbody}</tbody></table></div>"
            )
            continue

        # 순서 없는 목록
        if re.match(r"^[-*+]\s+", stripped):
            items = []
            while i < n and re.match(r"^[-*+]\s+", lines[i].strip()):
                items.append(re.sub(r"^[-*+]\s+", "", lines[i].strip(), count=1))
                i += 1
            out.append("<ul>" + "".join(f"<li>{inline(x)}</li>" for x in items) + "</ul>")
            continue

        # 순서 있는 목록
        if re.match(r"^\d+[.)]\s+", stripped):
            items = []
            while i < n and re.match(r"^\d+[.)]\s+", lines[i].strip()):
                items.append(re.sub(r"^\d+[.)]\s+", "", lines[i].strip(), count=1))
                i += 1
            out.append("<ol>" + "".join(f"<li>{inline(x)}</li>" for x in items) + "</ol>")
            continue

        # 문단
        buf = []
        while i < n and lines[i].strip() and not BLOCK_START.match(lines[i].strip()):
            if "|" in lines[i] and is_table_sep(i + 1):
                break
            buf.append(lines[i].strip())
            i += 1
        if buf:
            out.append(f"<p>{inline(' '.join(buf))}</p>")
        else:  # 안전장치: 진전이 없으면 한 줄 소비
            out.append(f"<p>{inline(stripped)}</p>")
            i += 1

    return "\n".join(out)


# --------------------------------------------------------------------------
# 커버 이미지 (글마다 결정론적으로 생성되는 SVG)
# --------------------------------------------------------------------------

def hex_to_rgb(color: str) -> tuple[int, int, int]:
    color = color.lstrip("#")
    if len(color) == 3:
        color = "".join(c * 2 for c in color)
    return tuple(int(color[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def mix(color: str, other: str, ratio: float) -> str:
    r1, g1, b1 = hex_to_rgb(color)
    r2, g2, b2 = hex_to_rgb(other)
    return "#%02x%02x%02x" % (
        round(r1 + (r2 - r1) * ratio),
        round(g1 + (g2 - g1) * ratio),
        round(b1 + (b2 - b1) * ratio),
    )


def wrap_title(title: str, width: int = 13, max_lines: int = 2) -> list[str]:
    words = title.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = (current + " " + word).strip()
        if len(candidate) <= width or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
            if len(lines) == max_lines:
                break
    if current and len(lines) < max_lines:
        lines.append(current)
    if not lines:
        lines = [title[:width]]
    last = lines[-1]
    if len(last) > width:
        lines[-1] = last[: width - 1] + "…"
    if len(" ".join(lines)) < len(title) and not lines[-1].endswith("…"):
        lines[-1] = lines[-1][: width - 1] + "…"
    return lines


def cover_svg(post: dict) -> str:
    base = post["category"].get("color", "#3b35ae")
    top = mix(base, "#0f172a", 0.55)
    bottom = mix(base, "#060919", 0.85)
    accent = mix(base, "#60a5fa", 0.45)
    seed = sum(ord(c) for c in post["slug"])
    cx = 310 + seed % 80
    cy = 72 + seed % 50
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 440 275" role="img" aria-label="{esc(post['title'])}">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="{top}"/>
      <stop offset="1" stop-color="{bottom}"/>
    </linearGradient>
    <pattern id="grid" width="24" height="24" patternUnits="userSpaceOnUse">
      <path d="M24 0H0V24" fill="none" stroke="#ffffff" stroke-opacity=".06" stroke-width="1"/>
    </pattern>
  </defs>
  <rect width="440" height="275" fill="url(#bg)"/>
  <rect width="440" height="275" fill="url(#grid)"/>
  <circle cx="{cx}" cy="{cy}" r="110" fill="{accent}" opacity=".16"/>
  <circle cx="{cx}" cy="{cy}" r="58" fill="#ffffff" opacity=".06"/>
  <path d="M0 215 Q140 165 260 190 T440 140 L440 275 L0 275 Z" fill="{accent}" opacity=".18"/>
</svg>
"""


DEFAULT_COVER = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 440 275" role="img" aria-label="Global Free Magazine">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#2b3781"/>
      <stop offset="1" stop-color="#0d1338"/>
    </linearGradient>
    <pattern id="grid" width="26" height="26" patternUnits="userSpaceOnUse">
      <path d="M26 0H0V26" fill="none" stroke="#ffffff" stroke-opacity=".08" stroke-width="1"/>
    </pattern>
  </defs>
  <rect width="440" height="275" fill="url(#bg)"/>
  <rect width="440" height="275" fill="url(#grid)"/>
  <circle cx="352" cy="84" r="98" fill="#6d5ef5" opacity=".22"/>
  <circle cx="352" cy="84" r="54" fill="#ffffff" opacity=".08"/>
  <text x="34" y="140" font-family="Pretendard, 'Apple SD Gothic Neo', sans-serif" font-size="34" font-weight="800" fill="#ffffff" letter-spacing="-.04em">Global Free Magazine</text>
  <text x="35" y="170" font-family="Pretendard, 'Apple SD Gothic Neo', sans-serif" font-size="12" font-weight="600" fill="#b9c0e8" letter-spacing=".12em">AI · GLOBAL ECONOMY · TECH</text>
</svg>
"""

FAVICON = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
  <rect width="64" height="64" rx="14" fill="#1b2559"/>
  <text x="32" y="43" font-family="Pretendard, Arial, sans-serif" font-size="26" font-weight="800" fill="#ffffff" text-anchor="middle">AI</text>
</svg>
"""


# --------------------------------------------------------------------------
# 공통 레이아웃
# --------------------------------------------------------------------------

NAV = [
    ("Home", "/", "home"),
    ("AI · Tech", "/category/ai-tech/", "ai-tech"),
    ("Global Macro", "/category/global-economy/", "global-economy"),
    ("Markets · Finance", "/category/market-analysis/", "market-analysis"),
    ("About", "/about/", "about"),
    ("Contact", "/contact/", "contact"),
]


def adsense_head() -> str:
    if not ADSENSE:
        return ""
    return (
        f'  <script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js'
        f'?client={esc(ADSENSE)}" crossorigin="anonymous"></script>\n'
        '  <meta name="google-adsense-account" content="' + esc(ADSENSE) + '">'
    )


def ga4_head() -> str:
    """Google Analytics 4 (gtag.js) — config.json 의 ga4_measurement_id 가 있을 때만 삽입."""
    if not GA4_ID:
        return ""
    return (
        f'  <script async src="https://www.googletagmanager.com/gtag/js?id={esc(GA4_ID)}"></script>\n'
        "  <script>\n"
        "    window.dataLayer = window.dataLayer || [];\n"
        "    function gtag(){dataLayer.push(arguments);}\n"
        "    gtag('js', new Date());\n"
        f"    gtag('config', '{esc(GA4_ID)}');\n"
        "  </script>"
    )


def ad_block(slot: str, inline: bool = False) -> str:
    if not ADSENSE:
        return ""
    if not slot:
        css = "ad-slot is-inline" if inline else "ad-slot"
        return f'<div class="{css}"><span>AD</span></div>'
    return (
        f'<ins class="adsbygoogle" style="display:block" data-ad-client="{esc(ADSENSE)}" '
        f'data-ad-slot="{esc(slot)}" data-ad-format="auto" data-full-width-responsive="true"></ins>\n'
        "<script>(adsbygoogle = window.adsbygoogle || []).push({});</script>"
    )


def layout(
    *,
    title: str,
    description: str,
    content: str,
    canonical_path: str,
    active: str = "",
    body_class: str = "",
    head_extra: str = "",
) -> str:
    full_title = title if title.startswith(SITE_TITLE) else f"{title} · {SITE_TITLE}"
    nav_html = "\n".join(
        f'        <a class="nav-link{" is-active" if key == active else ""}" href="{esc(site_path(href))}">{esc(label)}</a>'
        for label, href, key in NAV
    )
    today = now_kst()
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{esc(full_title)}</title>
  <meta name="description" content="{esc(description)}">
  <link rel="canonical" href="{esc(abs_url(canonical_path))}">
  <meta property="og:type" content="website">
  <meta property="og:site_name" content="{esc(SITE_TITLE)}">
  <meta property="og:title" content="{esc(full_title)}">
  <meta property="og:description" content="{esc(description)}">
  <meta property="og:url" content="{esc(abs_url(canonical_path))}">
  <meta property="og:image" content="{esc(abs_url('/assets/default-cover.png'))}">
  <meta property="og:locale" content="en_US">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="theme-color" content="#1b2559">
  <link rel="icon" href="{esc(site_path('/assets/logo.png'))}" type="image/png">
  <link rel="preconnect" href="https://cdn.jsdelivr.net" crossorigin>
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/static/pretendard-dynamic-subset.css">
  <link rel="stylesheet" href="{esc(site_path('/assets/style.css'))}?v=20261208c">
  <link rel="alternate" type="application/rss+xml" title="{esc(SITE_TITLE)} RSS" href="{esc(site_path('/feed.xml'))}">
{adsense_head()}
{ga4_head()}
{head_extra}
</head>
<body class="{esc(body_class)}">
<header class="site-header">
  <div class="topbar">
    <div class="wrap topbar-in">
      <a class="brand" href="{esc(site_path('/'))}">
        <img class="brand-mark" src="{esc(site_path('/assets/logo.png'))}" alt="{esc(SITE_TITLE)}">
        <span class="brand-text">
          <span class="brand-title">{esc(SITE_TITLE)}</span>
          <span class="brand-tag">{esc(SITE_TAGLINE)}</span>
        </span>
      </a>
      <div class="topbar-right">
        <span class="topbar-date">{kdate(today)} ({WEEKDAYS[today.weekday()]})</span>
        <a class="topbar-link" href="{esc(site_path('/contact/'))}">Tips · Contact</a>
      </div>
    </div>
  </div>
  <nav class="navbar" aria-label="Main navigation">
    <div class="wrap nav-in">
{nav_html}
    </div>
  </nav>
</header>
{content}
<footer class="site-footer">
  <div class="wrap footer-in">
    <div class="footer-brand">{esc(SITE_TITLE)}</div>
    <p class="footer-desc">{esc(SITE_DESC)}</p>
    <div class="footer-links">
      <a href="{esc(site_path('/about/'))}">About</a>
      <a href="{esc(site_path('/privacy/'))}">Privacy Policy</a>
      <a href="{esc(site_path('/contact/'))}">Contact</a>
      <a href="{esc(site_path('/feed.xml'))}">RSS</a>
      <a href="{esc(site_path('/sitemap.xml'))}">Sitemap</a>
    </div>
    <div class="footer-copy">
      © {now_kst().year} {esc(SITE_TITLE)}. All content is published for information purposes only
      and does not recommend buying or selling any security or product. Investment decisions and their
      consequences remain with the investor.
    </div>
  </div>
</footer>
</body>
</html>
"""


# --------------------------------------------------------------------------
# 목록 / 사이드바 조각
# --------------------------------------------------------------------------

def post_cover(post: dict) -> str:
    if post["image"]:
        img = post["image"]
        return img if img.startswith(("http://", "https://", "/")) else "/" + img
    for ext in ("png", "jpg", "jpeg", "webp"):
        if (ASSETS_DIR / "covers" / f"{post['slug']}.{ext}").exists():
            return f"/assets/covers/{post['slug']}.{ext}"
    return f"/assets/covers/{post['slug']}.svg"


def thumbnail(post: dict, css: str) -> str:
    src = post_cover(post)
    return (
        f'<span class="{css}"><img src="{esc(site_path(src))}" alt="" loading="lazy" '
        'width="220" height="138"></span>'
    )


def feed_item(post: dict) -> str:
    url = site_path(f"/posts/{post['slug']}/")
    return f"""      <article class="feed-item">
        <a class="feed-thumb" href="{esc(url)}" aria-hidden="true" tabindex="-1">
          <img src="{esc(site_path(post_cover(post)))}" alt="" loading="lazy" width="220" height="138">
        </a>
        <div class="feed-body">
          <h2 class="feed-title"><a href="{esc(url)}">{esc(post['title'])}</a></h2>
          <div class="feed-meta">
            <div class="feed-meta-date">📅 {kdate(post['date'])}</div>
            <div class="feed-meta-sub">
              <a href="{esc(site_path('/category/' + post['category']['slug'] + '/'))}">{esc(post['category']['name'])}</a>
              <span class="dot"></span>
              <span>{post['reading']} min read</span>
            </div>
          </div>
          <p class="feed-excerpt">{esc(post['summary'])}</p>
        </div>
      </article>"""


def weekly_widget(posts: list[dict]) -> str:
    picks = [p for p in posts if p["category"]["slug"] == "weekly-issues"][:TRENDING_SIZE]
    if not picks:
        return ""
    items = "\n".join(
        f"""          <li class="trend-item">
            <a class="trend-link" href="{esc(site_path(f'/posts/{p["slug"]}/'))}">
              <span class="trend-thumb"><img src="{esc(site_path(post_cover(p)))}" alt="" loading="lazy"></span>
              <span class="trend-title">{esc(p['title'])}</span>
            </a>
          </li>"""
        for p in picks
    )
    return f"""      <section class="widget">
        <div class="widget-head">
          <h3 class="widget-title">Weekly Issues</h3>
          <a class="widget-more" href="{esc(site_path('/category/weekly-issues/'))}">All →</a>
        </div>
        <div class="widget-body">
          <ol class="trend-list">
{items}
          </ol>
        </div>
      </section>"""


def trending_widget(posts: list[dict]) -> str:
    daily = [p for p in posts if p["category"]["slug"] != "weekly-issues"]
    featured = [p for p in daily if p["featured"]]
    rest = [p for p in daily if not p["featured"]]
    picks = (featured + rest)[:TRENDING_SIZE]
    if not picks:
        return ""
    items = "\n".join(
        f"""          <li class="trend-item">
            <a class="trend-link" href="{esc(site_path(f'/posts/{p["slug"]}/'))}">
              <span class="trend-thumb"><img src="{esc(site_path(post_cover(p)))}" alt="" loading="lazy"></span>
              <span class="trend-title">{esc(p['title'])}</span>
            </a>
          </li>"""
        for p in picks
    )
    return f"""      <section class="widget">
        <div class="widget-head">
          <h3 class="widget-title">Popular Posts</h3>
          <span class="widget-more">TOP {len(picks)}</span>
        </div>
        <div class="widget-body">
          <ol class="trend-list">
{items}
          </ol>
        </div>
      </section>"""


def category_widget(posts: list[dict]) -> str:
    counts: dict[str, int] = {}
    order = [c["name"] for c in CATEGORIES]
    for p in posts:
        counts[p["category"]["name"]] = counts.get(p["category"]["name"], 0) + 1
    entries = []
    for c in CATEGORIES:
        entries.append((c["name"], c["slug"], c["color"], counts.get(c["name"], 0)))
    for name, count in counts.items():
        if name not in CAT_BY_NAME:
            meta = category_meta(name)
            entries.append((name, meta["slug"], meta["color"], count))
    items = "\n".join(
        f"""            <li>
              <a class="cat-link" href="{esc(site_path(f'/category/{slug}/'))}">
                <span><span class="cat-dot" style="background:{esc(color)}"></span>{esc(name)}</span>
                <span class="cat-count">{count}</span>
              </a>
            </li>"""
        for name, slug, color, count in entries
    )
    return f"""      <section class="widget">
        <div class="widget-head">
          <h3 class="widget-title">Browse by Category</h3>
          <a class="widget-more" href="{esc(site_path('/'))}">All posts</a>
        </div>
        <div class="widget-body">
          <ul class="cat-list">
{items}
          </ul>
        </div>
      </section>"""


def sparkline_svg(series: list[float], stroke: str) -> str:
    if not series or len(series) < 2:
        return '<svg class="m-spark" viewBox="0 0 68 20" aria-hidden="true"><line x1="2" y1="10" x2="66" y2="10" stroke="#cbd5e1" stroke-width="1.5"/></svg>'
    lo, hi = min(series), max(series)
    span = (hi - lo) or 1.0
    w, h, pad = 68.0, 20.0, 2.5
    pts = []
    n = len(series)
    for i, v in enumerate(series):
        x = pad + (w - 2 * pad) * (i / (n - 1))
        y = h - pad - ((v - lo) / span) * (h - 2 * pad)
        pts.append(f"{x:.1f},{y:.1f}")
    poly = " ".join(pts)
    area = f"{pts[0].split(',')[0]},{h - 1:.1f} {poly} {pts[-1].split(',')[0]},{h - 1:.1f}"
    return (
        f'<svg class="m-spark" viewBox="0 0 68 20" aria-hidden="true">'
        f'<polygon points="{area}" fill="{stroke}" fill-opacity="0.12"/>'
        f'<polyline points="{poly}" fill="none" stroke="{stroke}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>'
        f'</svg>'
    )


MARKET_LABELS = {
    "kospi": "KOSPI",
    "kosdaq": "KOSDAQ",
    "usdkrw": "USD/KRW",
    "samsung": "Samsung Elec",
    "skhynix": "SK Hynix",
    "gold": "Gold",
    "silver": "Silver",
    "wti": "WTI Crude",
    "copper": "Copper",
    "sp500": "S&P 500",
    "nasdaq100": "Nasdaq 100",
    "russell2000": "Russell 2000",
    "dow": "Dow Jones",
    "sox": "PHLX Semiconductor",
    "nvda": "Nvidia",
    "tsla": "Tesla",
    "aapl": "Apple",
    "msft": "Microsoft",
    "us10y": "US 10Y Yield",
    "us30y": "US 30Y Yield",
    "dxy": "Dollar Index",
    "usdjpy": "USD/JPY",
    "vix": "VIX",
    "btc": "Bitcoin",
    "eth": "Ethereum",
    "sol": "Solana",
    "xrp": "XRP",
    "stoxx50": "Euro Stoxx 50",
    "nikkei": "Nikkei 225",
    "hsi": "Hang Seng",
    "acwi": "MSCI ACWI",
    "msci_em": "MSCI EM",
    "bcom": "Bloomberg Commodity",
    "fear_greed": "Fear & Greed",
}

MARKET_NOTES = {
    "kospi": "Benchmark index of the Korea Exchange main board",
    "kosdaq": "Korea's technology and growth-stock index",
    "usdkrw": "Key variable for foreign flows and import prices",
    "samsung": "Korea's largest company by market cap · chips and handsets",
    "skhynix": "Core HBM memory supplier and AI chip bellwether",
    "gold": "Safe-haven demand and inflation hedge (per troy ounce)",
    "silver": "Industrial metal and precious metal combined",
    "wti": "Core global energy and inflation variable",
    "copper": "Dr. Copper · leading indicator for global manufacturing",
    "sp500": "500 large US companies · global return benchmark",
    "nasdaq100": "Global AI and big tech risk appetite",
    "russell2000": "2,000 US small caps · domestic demand and rate sensitivity",
    "dow": "30 large US blue chips",
    "sox": "Global AI infrastructure and IT-cycle leading indicator",
    "nvda": "Global AI accelerator and data center leader",
    "tsla": "Autonomy, robotics, and EV bellwether",
    "aapl": "On-device AI and global consumer platform",
    "msft": "Cloud and enterprise AI software",
    "us10y": "The discount rate behind global asset valuations",
    "us30y": "Sensitive to long-run inflation and US fiscal health",
    "dxy": "Dollar against six major currencies · liquidity gauge",
    "usdjpy": "Japan policy and yen carry trade barometer",
    "vix": "Expected 30-day S&P 500 volatility",
    "btc": "Digital gold · global risk-appetite gauge",
    "eth": "Smart contracts and the altcoin ecosystem",
    "sol": "High-throughput layer-1 blockchain gauge",
    "xrp": "Cross-border payments and regulation-sensitive token",
    "stoxx50": "50 euro-area blue chips",
    "nikkei": "Japan's benchmark index and yen carry channel",
    "hsi": "Hong Kong and greater-China big tech flows",
    "acwi": "47 developed and emerging markets in one ETF",
    "msci_em": "Emerging-market risk asset flows (ETF)",
    "bcom": "Energy, metals, and agriculture inflation pressure (BCOM proxy)",
    "fear_greed": "CNN market sentiment gauge",
}

FG_RATINGS = {
    "extreme fear": "Extreme Fear",
    "fear": "Fear",
    "neutral": "Neutral",
    "greed": "Greed",
    "extreme greed": "Extreme Greed",
}


def market_name(it: dict) -> str:
    return MARKET_LABELS.get(str(it.get("id")), str(it.get("name") or ""))


def market_note(it: dict) -> str:
    return MARKET_NOTES.get(str(it.get("id")), str(it.get("note") or ""))


def market_widget() -> str:
    data_path = Path(__file__).resolve().parent.parent / "data" / "market_indices.json"
    if not data_path.exists():
        return ""
    try:
        payload = json.loads(data_path.read_text(encoding="utf-8"))
    except Exception:
        return ""
    items = payload.get("items") or []
    if not items:
        return ""
    updated = payload.get("updated_at", "")

    def fmt_val(it: dict) -> str:
        p = it.get("price")
        if p is None:
            return "-"
        dec = int(it.get("decimals", 2))
        unit = {"원": " KRW", "엔": ""}.get(it.get("unit", ""), it.get("unit", ""))
        s = f"{float(p):,.{dec}f}"
        if unit == "$":
            return f"${s}"
        if unit:
            return f"{s}{unit}"
        return s

    def row_html(it: dict) -> str:
        pct = float(it.get("change_pct") or 0.0)
        if pct > 0.005:
            cls, arrow, stroke = "m-up", "▲", "#dc2626"
        elif pct < -0.005:
            cls, arrow, stroke = "m-down", "▼", "#2563eb"
        else:
            cls, arrow, stroke = "m-flat", "−", "#64748b"

        if it.get("id") == "fear_greed":
            rating = str(it.get("rating", "")).lower()
            badge = FG_RATINGS.get(rating, str(it.get("badge", "")))
            bcls = "m-down" if "fear" in rating else ("m-up" if "greed" in rating else "m-flat")
            fstroke = "#2563eb" if "fear" in rating else ("#dc2626" if "greed" in rating else "#64748b")
            nums = f'<span class="m-nums"><span class="m-val">{esc(fmt_val(it))}</span><span class="m-pct {bcls}">{esc(badge)}</span></span>'
            spark = sparkline_svg(it.get("series") or [], fstroke)
        else:
            nums = f'<span class="m-nums"><span class="m-val">{esc(fmt_val(it))}</span><span class="m-pct {cls}">{arrow} {pct:+.2f}%</span></span>'
            spark = sparkline_svg(it.get("series") or [], stroke)

        tip = f'{market_name(it)}: {fmt_val(it)} ({pct:+.2f}%) — {market_note(it)}'
        return (
            f'<li class="m-row" data-mid="{esc(it["id"])}" title="{esc(tip)}">'
            f'<span class="m-label">{esc(market_name(it))}</span>'
            f'{spark}'
            f'{nums}'
            f'</li>'
        )

    key_ids = (
        "sp500", "nasdaq100", "dow", "sox",
        "nvda", "dxy", "us10y", "us30y",
        "eurusd", "usdjpy", "usdkrw", "gold",
        "wti", "copper", "btc", "eth",
        "vix", "fear_greed",
    )
    by_id = {it["id"]: it for it in items}
    key_rows = "\n".join(row_html(by_id[i]) for i in key_ids if i in by_id)
    raw_url = "https://raw.githubusercontent.com/hyunmyung7728-alt/global-free-magazine/main/data/market_indices.json"

    return f"""      <section class="widget market-widget" aria-label="Market indicators">
        <div class="widget-head">
          <h3 class="widget-title"><span class="market-dot" aria-hidden="true"></span>Global Market Pulse</h3>
          <div class="market-head-right">
            <span class="widget-more" id="market-updated">{esc(updated.replace(" KST", ""))}</span>
            <button type="button" class="m-nav-btn" id="m-prev-btn" title="Scroll left" aria-label="Scroll left">‹</button>
            <button type="button" class="m-nav-btn" id="m-next-btn" title="Scroll right" aria-label="Scroll right">›</button>
            <button type="button" class="m-refresh-btn" id="m-refresh-btn" title="Refresh quotes" aria-label="Refresh quotes">↻</button>
          </div>
        </div>
        <div class="widget-body market-body">
          <ul class="m-list m-hstrip" id="m-hstrip">
{key_rows}
          </ul>
        </div>
      </section>
      <div class="m-modal" id="m-chart-modal" hidden role="dialog" aria-modal="true" aria-labelledby="m-modal-title">
        <div class="m-modal-backdrop" id="m-modal-backdrop"></div>
        <div class="m-modal-card">
          <div class="m-modal-head">
            <div>
              <h4 class="m-modal-title" id="m-modal-title">-</h4>
              <div class="m-modal-note" id="m-modal-note"></div>
            </div>
            <button type="button" class="m-modal-close" id="m-modal-close" aria-label="Close">✕</button>
          </div>
          <div class="m-modal-stats">
            <span class="m-modal-val" id="m-modal-val">-</span>
            <span class="m-modal-chg" id="m-modal-chg"></span>
            <span class="m-modal-hover" id="m-modal-hover"></span>
          </div>
          <div class="m-modal-tabs" id="m-modal-tabs">
            <button type="button" class="m-tab" data-range="30">1M</button>
            <button type="button" class="m-tab" data-range="90">3M</button>
            <button type="button" class="m-tab" data-range="180">6M</button>
            <button type="button" class="m-tab is-active" data-range="365">1Y</button>
            <button type="button" class="m-tab" data-range="1825">5Y</button>
            <button type="button" class="m-tab" data-range="3650">10Y</button>
          </div>
          <div class="m-modal-chart-wrap">
            <svg class="m-modal-svg" id="m-modal-svg" viewBox="0 0 560 220" preserveAspectRatio="none"></svg>
          </div>
        </div>
      </div>
      <script>
      (function(){{
        var hstrip = document.getElementById("m-hstrip");
        var prevBtn = document.getElementById("m-prev-btn");
        var nextBtn = document.getElementById("m-next-btn");
        if (hstrip && prevBtn && nextBtn) {{
          prevBtn.addEventListener("click", function () {{ hstrip.scrollBy({{ left: -248, behavior: "smooth" }}); }});
          nextBtn.addEventListener("click", function () {{ hstrip.scrollBy({{ left: 248, behavior: "smooth" }}); }});
        }}
        var btn = document.getElementById("m-toggle-btn");
        var wrap = document.getElementById("m-more-wrap");
        if (btn && wrap) {{
          btn.addEventListener("click", function(){{
            var open = !wrap.hidden;
            wrap.hidden = open;
            btn.setAttribute("aria-expanded", String(!open));
            btn.textContent = open ? "More ▾" : "Less ▴";
          }});
        }}
        var refreshBtn = document.getElementById("m-refresh-btn");
        var marketMap = {{}};
        var activeId = null;
        var activeDays = 365;
        function mkSpark(s, c){{
          if (!s || s.length < 2) return "";
          var lo = Math.min.apply(null, s), hi = Math.max.apply(null, s), sp = (hi - lo) || 1;
          var pts = s.map(function(v, i){{
            var x = 2.5 + 63 * (i / (s.length - 1));
            var y = 17.5 - ((v - lo) / sp) * 15;
            return x.toFixed(1) + "," + y.toFixed(1);
          }}).join(" ");
          return '<polygon points="2.5,19 ' + pts + ' 65.5,19" fill="' + c + '" fill-opacity="0.12"/><polyline points="' + pts + '" fill="none" stroke="' + c + '" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>';
        }}
        function fmtNum(v, it){{
          var p = Number(v);
          var dec = it.decimals != null ? Number(it.decimals) : 2;
          var s = p.toLocaleString("en-US", {{minimumFractionDigits: dec, maximumFractionDigits: dec}});
          var u = it.unit || "";
          if (u === "$") return "$" + s;
          return u ? (s + u) : s;
        }}
        function fmtVal(it){{ return fmtNum(it.price, it); }}
        function renderModalChart(){{
          var it = marketMap[activeId];
          if (!it) return;
          document.getElementById("m-modal-title").textContent = it.name + (it.symbol ? " · " + it.symbol : "");
          document.getElementById("m-modal-note").textContent = it.note || "";
          document.getElementById("m-modal-val").textContent = it.price != null ? fmtVal(it) : "-";
          var hist = it.history || [];
          var cutoff = new Date(Date.now() - activeDays * 86400000).toISOString().slice(0, 10);
          var pts = hist.filter(function(p){{ return p[0] >= cutoff; }});
          if (pts.length < 2) pts = hist.slice(-Math.min(hist.length, 30));
          var svg = document.getElementById("m-modal-svg");
          var chgEl = document.getElementById("m-modal-chg");
          var hoverEl = document.getElementById("m-modal-hover");
          hoverEl.textContent = "Hover or tap the chart to see values by date";
          if (pts.length < 2) {{
            chgEl.textContent = "";
            svg.innerHTML = '<text x="280" y="110" text-anchor="middle" fill="#64748b" font-size="13">Loading long-term data...</text>';
            return;
          }}
          var first = pts[0][1], last = pts[pts.length - 1][1];
          var diffPct = first ? ((last - first) / first) * 100 : 0;
          var up = diffPct > 0.005, down = diffPct < -0.005;
          var col = up ? "#dc2626" : (down ? "#2563eb" : "#64748b");
          var arrow = up ? "▲" : (down ? "▼" : "−");
          var labelMap = {{30: "1M", 90: "3M", 180: "6M", 365: "1Y", 1825: "5Y", 3650: "10Y"}};
          chgEl.className = "m-modal-chg " + (up ? "m-up" : (down ? "m-down" : "m-flat"));
          chgEl.textContent = (labelMap[activeDays] || "") + " " + arrow + " " + (diffPct >= 0 ? "+" : "") + diffPct.toFixed(2) + "%";

          var vals = pts.map(function(p){{ return p[1]; }});
          var lo = Math.min.apply(null, vals), hi = Math.max.apply(null, vals), sp = (hi - lo) || 1;
          var padL = 12, padR = 548, padT = 16, padB = 186;
          var coords = pts.map(function(p, i){{
            var x = padL + (padR - padL) * (i / (pts.length - 1));
            var y = padB - ((p[1] - lo) / sp) * (padB - padT);
            return [x, y, p[0], p[1]];
          }});
          var poly = coords.map(function(c){{ return c[0].toFixed(1) + "," + c[1].toFixed(1); }}).join(" ");
          var area = padL + "," + padB + " " + poly + " " + padR + "," + padB;
          var midVal = (lo + hi) / 2;
          var midDate = pts[Math.floor(pts.length / 2)][0];
          svg.innerHTML =
            '<line x1="' + padL + '" y1="' + padT + '" x2="' + padR + '" y2="' + padT + '" stroke="#e2e8f0" stroke-dasharray="3,3"/>' +
            '<line x1="' + padL + '" y1="' + ((padT + padB)/2) + '" x2="' + padR + '" y2="' + ((padT + padB)/2) + '" stroke="#e2e8f0" stroke-dasharray="3,3"/>' +
            '<line x1="' + padL + '" y1="' + padB + '" x2="' + padR + '" y2="' + padB + '" stroke="#cbd5e1"/>' +
            '<text x="' + (padL + 2) + '" y="' + (padT + 11) + '" fill="#64748b" font-size="10.5">' + fmtNum(hi, it) + '</text>' +
            '<text x="' + (padL + 2) + '" y="' + ((padT + padB)/2 - 4) + '" fill="#94a3b8" font-size="10">' + fmtNum(midVal, it) + '</text>' +
            '<text x="' + (padL + 2) + '" y="' + (padB - 5) + '" fill="#64748b" font-size="10.5">' + fmtNum(lo, it) + '</text>' +
            '<polygon points="' + area + '" fill="' + col + '" fill-opacity="0.12"/>' +
            '<polyline points="' + poly + '" fill="none" stroke="' + col + '" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>' +
            '<text x="' + padL + '" y="208" fill="#64748b" font-size="10.5">' + pts[0][0] + '</text>' +
            '<text x="280" y="208" text-anchor="middle" fill="#94a3b8" font-size="10.5">' + midDate + '</text>' +
            '<text x="' + padR + '" y="208" text-anchor="end" fill="#64748b" font-size="10.5">' + pts[pts.length - 1][0] + '</text>' +
            '<line id="m-xhair" x1="0" y1="' + padT + '" x2="0" y2="' + padB + '" stroke="#94a3b8" stroke-width="1" stroke-dasharray="2,2" visibility="hidden"/>' +
            '<circle id="m-xdot" cx="0" cy="0" r="4.5" fill="' + col + '" stroke="#fff" stroke-width="1.5" visibility="hidden"/>';
          svg._coords = coords;
          svg._item = it;
        }}
        function openModal(id){{
          activeId = id;
          var modal = document.getElementById("m-chart-modal");
          modal.hidden = false;
          document.body.style.overflow = "hidden";
          renderModalChart();
        }}
        function closeModal(){{
          document.getElementById("m-chart-modal").hidden = true;
          document.body.style.overflow = "";
        }}
        document.getElementById("m-modal-close").addEventListener("click", closeModal);
        document.getElementById("m-modal-backdrop").addEventListener("click", closeModal);
        document.addEventListener("keydown", function(e){{ if (e.key === "Escape") closeModal(); }});
        document.getElementById("m-modal-tabs").addEventListener("click", function(e){{
          var t = e.target.closest(".m-tab");
          if (!t) return;
          activeDays = Number(t.getAttribute("data-range")) || 365;
          document.querySelectorAll("#m-modal-tabs .m-tab").forEach(function(b){{ b.classList.toggle("is-active", b === t); }});
          renderModalChart();
        }});
        var modalSvg = document.getElementById("m-modal-svg");
        function onMove(clientX){{
          if (!modalSvg._coords || !modalSvg._coords.length) return;
          var rect = modalSvg.getBoundingClientRect();
          var x = ((clientX - rect.left) / rect.width) * 560;
          var best = modalSvg._coords[0], minD = 1e9;
          modalSvg._coords.forEach(function(c){{ var d = Math.abs(c[0] - x); if (d < minD) {{ minD = d; best = c; }} }});
          var xh = document.getElementById("m-xhair"), xd = document.getElementById("m-xdot");
          if (xh && xd) {{
            xh.setAttribute("x1", best[0].toFixed(1)); xh.setAttribute("x2", best[0].toFixed(1)); xh.setAttribute("visibility", "visible");
            xd.setAttribute("cx", best[0].toFixed(1)); xd.setAttribute("cy", best[1].toFixed(1)); xd.setAttribute("visibility", "visible");
          }}
          document.getElementById("m-modal-hover").textContent = best[2] + " · " + fmtNum(best[3], modalSvg._item);
        }}
        modalSvg.addEventListener("mousemove", function(e){{ onMove(e.clientX); }});
        modalSvg.addEventListener("touchmove", function(e){{ if (e.touches && e.touches[0]) onMove(e.touches[0].clientX); }}, {{passive: true}});
        document.querySelectorAll(".m-row[data-mid]").forEach(function(row){{
          row.setAttribute("tabindex", "0");
          row.setAttribute("role", "button");
          row.addEventListener("click", function(){{ openModal(row.getAttribute("data-mid")); }});
          row.addEventListener("keydown", function(e){{ if (e.key === "Enter" || e.key === " ") {{ e.preventDefault(); openModal(row.getAttribute("data-mid")); }} }});
        }});
        function refreshMarkets(){{
          if (refreshBtn) refreshBtn.classList.add("is-loading");
          var u = "{raw_url}?t=" + Date.now();
          fetch(u, {{cache: "no-store"}}).then(function(r){{ return r.ok ? r.json() : null; }}).then(function(d){{
            if (!d || !d.items) return;
            var el = document.getElementById("market-updated");
            if (el && d.updated_at) el.textContent = d.updated_at.replace(" KST", "");
            d.items.forEach(function(it){{
              marketMap[it.id] = it;
              var row = document.querySelector('[data-mid="' + it.id + '"]');
              if (!row || it.price == null) return;
              var pct = Number(it.change_pct || 0);
              var cls = pct > 0.005 ? "m-up" : (pct < -0.005 ? "m-down" : "m-flat");
              var col = pct > 0.005 ? "#dc2626" : (pct < -0.005 ? "#2563eb" : "#64748b");
              var arrow = pct > 0.005 ? "▲" : (pct < -0.005 ? "▼" : "−");
              var valEl = row.querySelector(".m-val");
              if (valEl) valEl.textContent = fmtVal(it);
              var pctEl = row.querySelector(".m-pct");
              if (it.id === "fear_greed") {{
                var r = it.rating || "";
                cls = r.indexOf("fear") >= 0 ? "m-down" : (r.indexOf("greed") >= 0 ? "m-up" : "m-flat");
                col = r.indexOf("fear") >= 0 ? "#2563eb" : (r.indexOf("greed") >= 0 ? "#dc2626" : "#64748b");
                pctEl.className = "m-pct " + cls;
                pctEl.textContent = it.badge || "";
              }} else {{
                pctEl.className = "m-pct " + cls;
                pctEl.textContent = arrow + " " + (pct >= 0 ? "+" : "") + pct.toFixed(2) + "%";
              }}
              var svg = row.querySelector(".m-spark");
              if (svg && it.series) svg.innerHTML = mkSpark(it.series, col);
            }});
            if (activeId && !document.getElementById("m-chart-modal").hidden) renderModalChart();
          }}).catch(function(){{}}).finally(function(){{
            if (refreshBtn) setTimeout(function(){{ refreshBtn.classList.remove("is-loading"); }}, 320);
          }});
        }}
        if (refreshBtn) refreshBtn.addEventListener("click", refreshMarkets);
        refreshMarkets();
        setInterval(refreshMarkets, 180000);
      }})();
      </script>"""


def sidebar(posts: list[dict]) -> str:
    ad = ad_block(ADSENSE_SLOT_SIDEBAR)
    return f"""    <aside class="sidebar">
{weekly_widget(posts)}
{trending_widget(posts)}
{market_widget()}
      <section class="widget">
        <div class="widget-head"><h3 class="widget-title">About Global Free Magazine</h3></div>
        <div class="widget-body">
          <p class="widget-note">Twice a day — before the morning commute (6 AM) and before the evening one (5 PM) — we map the structural shifts in AI, the global economy, and the technology business. Advertising and partnerships do not influence our editorial judgment.</p>
          <a class="btn" href="{esc(site_path('/about/'))}">Our editorial principles</a>
        </div>
      </section>
{f'      <div class="ad-wrap">{ad}</div>' if ad else ''}
    </aside>"""


def pager(current: int, total: int, path_for) -> str:
    if total <= 1:
        return ""
    parts = []
    if current > 1:
        parts.append(f'<a href="{esc(path_for(current - 1))}" rel="prev">Prev</a>')
    for page in range(1, total + 1):
        if page == current:
            parts.append(f'<span class="is-current">{page}</span>')
        elif total <= 7 or page in (1, 2, total - 1, total) or abs(page - current) <= 1:
            parts.append(f'<a href="{esc(path_for(page))}">{page}</a>')
        elif page == 3 and current > 4:
            parts.append("<span>…</span>")
        elif page == total - 2 and current < total - 3:
            parts.append("<span>…</span>")
    if current < total:
        parts.append(f'<a href="{esc(path_for(current + 1))}" rel="next">Next</a>')
    return '      <nav class="pager" aria-label="Pagination">' + "".join(parts) + "</nav>"


def feed_block(posts: list[dict], heading: str, note: str = "") -> str:
    items = "\n".join(feed_item(p) for p in posts)
    return f"""      <div class="section-head">
        <h1 class="section-title">{esc(heading)}</h1>
        <span class="section-note">{esc(note)}</span>
      </div>
      <div class="feed">
{items}
      </div>"""


# --------------------------------------------------------------------------
# 페이지 생성
# --------------------------------------------------------------------------

def write(path: str, content: str) -> None:
    target = OUT_DIR / path.lstrip("/")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def build_index(posts: list[dict], all_posts: list[dict]) -> None:
    total_pages = max(1, -(-len(posts) // PAGE_SIZE))
    for page in range(1, total_pages + 1):
        chunk = posts[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]
        heading = "Latest Posts"
        note = f"{len(posts)} articles in total" if page == 1 else f"Page {page}"
        body = feed_block(chunk, heading, note)

        def path_for(p):
            return site_path("/") if p == 1 else site_path(f"/page/{p}/")

        body += "\n" + pager(page, total_pages, path_for)
        canonical = "/" if page == 1 else f"/page/{page}/"
        page_title = SITE_TITLE if page == 1 else f"{SITE_TITLE} · Page {page}"
        content = f"""<main class="wrap main">
  <div class="content">
{body}
  </div>
{sidebar(all_posts)}
</main>"""
        write("index.html" if page == 1 else f"page/{page}/index.html",
              layout(title=page_title, description=SITE_DESC, content=content,
                     canonical_path=canonical, active="home"))


def build_categories(posts: list[dict]) -> None:
    names = [c["name"] for c in CATEGORIES]
    grouped: dict[str, list[dict]] = {name: [] for name in names}
    for post in posts:
        grouped.setdefault(post["category"]["name"], []).append(post)

    for name, items in grouped.items():
        meta = category_meta(name)
        slug = meta["slug"]
        total_pages = max(1, -(-len(items) // PAGE_SIZE))
        for page in range(1, total_pages + 1):
            chunk = items[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]
            if not chunk and page == 1:
                chunk = []
            note = f"{len(items)} articles"

            def path_for(p, _slug=slug):
                return site_path(f"/category/{_slug}/") if p == 1 else site_path(f"/category/{_slug}/page/{p}/")

            body = feed_block(chunk, name, note)
            if items:
                body += "\n" + pager(page, total_pages, path_for)
            else:
                body = (
                    '      <div class="section-head"><h1 class="section-title">'
                    + esc(name)
                    + '</h1><span class="section-note">0 articles</span></div>'
                    '<div class="feed"><div class="empty">No articles in this category yet.</div></div>'
                )
            intro = f'<p class="category-intro">{esc(meta.get("description") or "")}</p>' if meta.get("description") else ""
            content = f"""<main class="wrap main">
  <div class="content">
{intro}
{body}
  </div>
{sidebar(posts)}
</main>"""
            page_title = name if page == 1 else f"{name} · Page {page}"
            path = f"/category/{slug}/index.html" if page == 1 else f"/category/{slug}/page/{page}/index.html"
            canonical = f"/category/{slug}/" if page == 1 else f"/category/{slug}/page/{page}/"
            write(path, layout(title=page_title, description=meta.get("description") or SITE_DESC,
                               content=content, canonical_path=canonical, active=slug))


RELATED_COUNT = 2


def select_related_posts(posts: list[dict], idx: int, limit: int = RELATED_COUNT) -> list[dict]:
    """Pick previous posts for the 'Keep Reading' footer: older same-category first,
    then the latest other older posts, then the latest newer posts as a fallback
    so every article (including the oldest) shows two internal links."""
    post = posts[idx]

    def same_category(p: dict) -> bool:
        return p["category"]["name"] == post["category"]["name"]

    older_posts = posts[idx + 1:]
    newer_posts = posts[:idx]
    ordered = (
        [p for p in older_posts if same_category(p)]
        + [p for p in older_posts if not same_category(p)]
        + [p for p in newer_posts if same_category(p)]
        + [p for p in newer_posts if not same_category(p)]
    )
    picked: list[dict] = []
    for candidate in ordered:
        if candidate["slug"] == post["slug"] or candidate in picked:
            continue
        picked.append(candidate)
        if len(picked) == limit:
            break
    return picked


def build_posts(posts: list[dict]) -> None:
    for idx, post in enumerate(posts):
        newer = posts[idx - 1] if idx > 0 else None
        older = posts[idx + 1] if idx + 1 < len(posts) else None
        related = select_related_posts(posts, idx)

        related_html = ""
        if related:
            cards = "\n".join(
                f"""          <a class="related-card" href="{esc(site_path(f'/posts/{r["slug"]}/'))}">
            <img src="{esc(site_path(post_cover(r)))}" alt="" loading="lazy">
            <span class="body">
              <span class="cat">{esc(r['category']['name'])}</span>
              <span class="title">{esc(r['title'])}</span>
            </span>
          </a>"""
                for r in related
            )
            related_html = f"""  <section class="related" aria-label="Related Analysis">
    <h2 class="related-head">Keep Reading</h2>
    <div class="related-grid">
{cards}
    </div>
  </section>"""

        prev_html = (
            f'<a href="{esc(site_path(f"/posts/{newer["slug"]}/"))}"><span class="label">Newer post</span>'
            f'<span class="title">{esc(newer["title"])}</span></a>'
            if newer
            else '<span class="is-empty"></span>'
        )
        next_html = (
            f'<a href="{esc(site_path(f"/posts/{older["slug"]}/"))}"><span class="label">Older post</span>'
            f'<span class="title">{esc(older["title"])}</span></a>'
            if older
            else '<span class="is-empty"></span>'
        )

        tags_html = ""
        if post["tags"]:
            tags_html = '<div class="tag-row">' + "".join(
                f'<span class="tag">#{esc(t)}</span>' for t in post["tags"]
            ) + "</div>"

        hero = post_cover(post)
        og_image = post_cover(post) if post_cover(post).endswith((".png", ".jpg", ".jpeg", ".webp")) else "/assets/default-cover.png"
        inline_ad = ad_block(ADSENSE_SLOT_ARTICLE, inline=True)
        jsonld = json.dumps(
            {
                "@context": "https://schema.org",
                "@type": "BlogPosting",
                "headline": post["title"],
                "description": post["summary"],
                "datePublished": post["date"].isoformat(),
                "dateModified": post["date"].isoformat(),
                "author": {"@type": "Organization", "name": AUTHOR},
                "publisher": {"@type": "Organization", "name": SITE_TITLE},
                "image": abs_url(hero),                "mainEntityOfPage": {"@type": "WebPage", "@id": abs_url(f"/posts/{post['slug']}/")},
                "articleSection": post["category"]["name"],
                "keywords": ", ".join(post["tags"]),
                "inLanguage": "en",
            },
            ensure_ascii=False,
            indent=2,
        )

        content = f"""<main class="wrap main">
  <div class="content">
    <article class="article">
      <nav class="breadcrumb" aria-label="Breadcrumb">
        <a href="{esc(site_path('/'))}">Home</a><span class="sep">›</span>
        <a href="{esc(site_path('/category/' + post['category']['slug'] + '/'))}">{esc(post['category']['name'])}</a>
      </nav>
      <h1 class="article-title">{esc(post['title'])}</h1>
      <div class="article-meta">
        <span class="author">{esc(AUTHOR)}</span>
        <span class="dot"></span>
        <span>📅 {kdate(post['date'])}</span>
        <span class="dot"></span>
        <span>{esc(post['category']['name'])}</span>
        <span class="dot"></span>
        <span>⏱ {post['reading']} min read</span>
      </div>
      <p class="article-lead">{esc(post['summary'])}</p>
      <figure class="article-hero"><img src="{esc(site_path(hero))}" alt="{esc(post['title'])}" width="880" height="495"></figure>
{f'      <div class="article-ad">{inline_ad}</div>' if inline_ad else ''}
      <div class="prose">
{post['html']}
      </div>
{tags_html}
      <div class="post-nav">
        {prev_html}
        {next_html}
      </div>
{related_html}
    </article>
  </div>
{sidebar(posts)}
</main>"""
        write(
            f"posts/{post['slug']}/index.html",
            layout(
                title=post["title"],
                description=post["summary"],
                content=content,
                canonical_path=f"/posts/{post['slug']}/",
                active=post["category"]["slug"],
                head_extra=(
                    '  <meta property="og:type" content="article">\n'
                    f'  <meta property="article:published_time" content="{post["date"].isoformat()}">\n'
                    f'  <meta property="article:section" content="{esc(post["category"]["name"])}">\n'
                    f'  <meta property="og:image" content="{esc(abs_url(og_image))}">\n'
                    f'  <script type="application/ld+json">\n{jsonld}\n  </script>'
                ),
            ),
        )


def build_static_pages(posts: list[dict]) -> None:
    about = f"""<main class="wrap main">
  <div class="content">
    <div class="page">
      <h1 class="page-title">About</h1>
      <p class="page-lead">{esc(SITE_TAGLINE)} — Global Free Magazine publishes twice a day (06:00 and 17:00 KST), timed to the commute, on the shifts that matter in AI, the global economy, and the technology industry.</p>

      <h2>What We Cover</h2>
      <ul class="principles-list">
        <li>
          <span class="p-num">01</span>
          <div><strong>AI · Tech</strong><p>How models and agents, semiconductors, cloud, and developer tools change the way businesses and work actually operate.</p></div>
        </li>
        <li>
          <span class="p-num">02</span>
          <div><strong>Global Macro</strong><p>How rates, currencies, trade, and policy interlock with the flow of capital into the technology industry.</p></div>
        </li>
        <li>
          <span class="p-num">03</span>
          <div><strong>Markets · Finance</strong><p>What the market is pricing right now, read through value chains, earnings, and flows.</p></div>
        </li>
      </ul>

      <h2>How We Report</h2>
      <p>Every morning and evening we collect headlines from major technology and business outlets at home and abroad, then choose the topics with structural significance and analyze them. Figures and quotes are used only after checking the original source, and any unverified number is labeled as an estimate.</p>

      <h2>Editorial &amp; Operating Principles</h2>
      <ul class="principles-list">
        <li>
          <span class="p-num">1</span>
          <div><strong>We separate fact from interpretation</strong><p>Verified facts, industry estimates, and the writer's interpretation are kept clearly apart within the sentence.</p></div>
        </li>
        <li>
          <span class="p-num">2</span>
          <div><strong>We do not make predictions in absolutes</strong><p>Directions and scenarios are offered; a specific price or date is not asserted.</p></div>
        </li>
        <li>
          <span class="p-num">3</span>
          <div><strong>This is not investment advice</strong><p>Every article is for information only and is not a recommendation to buy or sell any security or asset.</p></div>
        </li>
        <li>
          <span class="p-num">4</span>
          <div><strong>Advertising stays separate from editorial</strong><p>Advertisements and partnerships are labeled and kept apart from content, and never influence our arguments.</p></div>
        </li>
        <li>
          <span class="p-num">5</span>
          <div><strong>We correct errors immediately</strong><p>When a factual error is confirmed, the correction and the time of revision are recorded transparently in the article.</p></div>
        </li>
      </ul>

      <h2>Operations</h2>
      <p>{esc(SITE_TITLE)} is a personally operated publication. We do not provide investment advice or paid research.</p>
      <div class="info-grid">
        <div class="info-box"><div class="k">Publisher</div><div class="v">{esc(AUTHOR)}</div></div>
        <div class="info-box"><div class="k">Contact</div><div class="v"><a href="mailto:{esc(CONTACT_EMAIL)}">{esc(CONTACT_EMAIL)}</a></div></div>
        <div class="info-box"><div class="k">Publishing cadence</div><div class="v">2 posts a day (06:00 · 17:00 KST)</div></div>
        <div class="info-box"><div class="k">Language</div><div class="v">English</div></div>
      </div>
      <p class="muted" style="margin-top:22px">Last updated: {SITE_BUILD_DATE}</p>
    </div>
  </div>
{sidebar(posts)}
</main>"""

    privacy = f"""<main class="wrap main">
  <div class="content">
    <div class="page">
      <h1 class="page-title">Privacy Policy</h1>
      <p class="page-lead">{esc(SITE_TITLE)} (the "Site") treats your personal information with care and complies with applicable law. This policy explains what information the Site collects and how it is used.</p>

      <h2>1. Information We Collect</h2>
      <p>The Site has no sign-up function and does not directly collect information that identifies you, such as your name, resident registration number, or address. The following information may nevertheless be generated and collected automatically.</p>
      <ul>
        <li>Access logs: IP address, browser type and version, operating system, time of visit, pages visited, referring source</li>
        <li>Information stored through cookies and similar technologies (see section 3)</li>
      </ul>

      <h2>2. Purpose of Use</h2>
      <ul>
        <li>Statistical analysis to operate the Site and improve the quality of its content</li>
        <li>Delivery of advertising and prevention of invalid clicks and invalid traffic</li>
        <li>Responding to inquiries</li>
      </ul>

      <h2>3. Cookies and Third-Party Advertising</h2>
      <p>The Site may serve advertising through Google AdSense. Third-party vendors, including Google, use cookies to serve ads based on your prior visits to this Site or other sites.</p>
      <ul>
        <li>Google uses cookies (such as the DoubleClick cookie) to serve ads.</li>
        <li>You can opt out of personalized advertising in <a href="https://www.google.com/settings/ads" rel="nofollow noopener" target="_blank">Google Ads Settings</a>.</li>
        <li>To refuse third-party vendors' use of cookies, visit <a href="https://www.aboutads.info/choices/" rel="nofollow noopener" target="_blank">aboutads.info</a> or block cookies in your browser settings.</li>
        <li>How Google uses data is described in <a href="https://policies.google.com/technologies/partner-sites" rel="nofollow noopener" target="_blank">Google's partner sites policy</a>.</li>
      </ul>
      <p>Blocking cookies does not prevent you from reading articles on the Site; some ads may simply be shown without reference to your interests.</p>

      <h2>4. Retention and Deletion</h2>
      <p>The Site holds no personal information of its own. Email you voluntarily send in the course of an inquiry is retained only within the scope of handling that inquiry and is deleted without delay once the purpose is met.</p>

      <h2>5. Provision to Third Parties</h2>
      <p>The Site does not sell or provide your personal information to third parties. For ad delivery and statistical analysis, service providers such as Google LLC may process cookie-based information.</p>

      <h2>6. Children's Privacy</h2>
      <p>The Site is not directed at children under 14 and does not intentionally collect their personal information.</p>

      <h2>7. Your Rights</h2>
      <p>You may refuse or delete cookies at any time through your browser settings. Inquiries about personal information sent to the contact below are answered within 30 days.</p>

      <h2>8. Contact</h2>
      <ul>
        <li>Publisher: {esc(AUTHOR)}</li>
        <li>Email: <a href="mailto:{esc(CONTACT_EMAIL)}">{esc(CONTACT_EMAIL)}</a></li>
      </ul>

      <h2>9. Notification of Changes</h2>
      <p>If this policy is amended, the change is announced on the Site at least 7 days before it takes effect. Material changes that disadvantage users are announced 30 days in advance.</p>
      <p class="muted">Effective: {SITE_BUILD_DATE} · Last updated: {SITE_BUILD_DATE}</p>
    </div>
  </div>
{sidebar(posts)}
</main>"""

    contact_href = f"mailto:{CONTACT_EMAIL}?subject=" + quote(f"{SITE_TITLE} inquiry")
    contact = f"""<main class="wrap main">
  <div class="content">
    <div class="page">
      <h1 class="page-title">Contact</h1>
      <p class="page-lead">Press releases, tips, corrections, and advertising or partnership inquiries are all handled by email. We reply within two business days.</p>

      <div class="info-grid">
        <div class="info-box"><div class="k">Email</div><div class="v"><a href="{esc(contact_href)}">{esc(CONTACT_EMAIL)}</a></div></div>
        <div class="info-box"><div class="k">Response time</div><div class="v">Within 2 business days</div></div>
      </div>

      <h2>What to Send</h2>
      <ul>
        <li><strong>Tips and press releases</strong> — material on new technology, market shifts, and industry issues</li>
        <li><strong>Corrections</strong> — factual errors in an article, with supporting material. After verification we record the correction in that article.</li>
        <li><strong>Advertising and partnerships</strong> — include placement, format, and period. Advertising is always clearly labeled.</li>
        <li><strong>Copyright</strong> — if you believe a citation or attribution is improper</li>
      </ul>

      <h2>What We Cannot Answer</h2>
      <p>We do not answer questions about when to buy or sell a specific security, requests for investment advice, or personal legal or tax advice. Every article on the Site is analysis for information purposes and not a recommendation.</p>

      <p class="muted" style="margin-top:26px">Putting the type of inquiry in the subject line helps us respond faster.</p>
    </div>
  </div>
{sidebar(posts)}
</main>"""

    write("about/index.html", layout(title="About", description=f"{SITE_TITLE} publishes AI, global macro, and technology insight twice a day.",
                                    content=about, canonical_path="/about/", active="about"))
    write("privacy/index.html", layout(title="Privacy Policy", description=f"{SITE_TITLE} privacy policy — cookies, Google AdSense, and third-party advertising.",
                                      content=privacy, canonical_path="/privacy/", active=""))
    write("contact/index.html", layout(title="Contact", description=f"{SITE_TITLE} contact — tips, corrections, advertising and partnerships.",
                                      content=contact, canonical_path="/contact/", active="contact"))

    notfound = f"""<main class="wrap main">
  <div class="content">
    <div class="page notfound">
      <div class="code">404</div>
      <p>The page you are looking for does not exist. The address may have changed or the article may have been removed.</p>
      <a class="btn" href="{esc(site_path('/'))}">Back to the latest posts</a>
    </div>
  </div>
  <aside class="sidebar"></aside>
</main>"""
    write("404.html", layout(title="Page not found", description=SITE_DESC,
                             content=notfound, canonical_path="/404.html"))


def build_feeds(posts: list[dict]) -> None:
    # sitemap
    urls = [("/", posts[0]["date"] if posts else now_kst())]
    urls += [(f"/posts/{p['slug']}/", p["date"]) for p in posts]
    for c in CATEGORIES:
        cat_posts = [p for p in posts if p["category"]["name"] == c["name"]]
        urls.append((f"/category/{c['slug']}/", cat_posts[0]["date"] if cat_posts else now_kst()))
    static_updated = datetime.strptime(SITE_BUILD_DATE, "%Y-%m-%d").replace(tzinfo=KST)
    for static in ("/about/", "/privacy/", "/contact/"):
        urls.append((static, static_updated))
    entries = "\n".join(
        f"""  <url>
    <loc>{esc(abs_url(path))}</loc>
    <lastmod>{dt.date().isoformat()}</lastmod>
    <changefreq>{"daily" if path.startswith("/posts/") or path == "/" else "monthly"}</changefreq>
    <priority>{"1.0" if path == "/" else "0.8" if path.startswith("/posts/") else "0.5"}</priority>
  </url>"""
        for path, dt in urls
    )
    write(
        "sitemap.xml",
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{entries}\n</urlset>\n",
    )

    write(
        "robots.txt",
        "User-agent: *\n"
        "Allow: /\n"
        "\n"
        f"Sitemap: {abs_url('/sitemap.xml')}\n",
    )

    if ADSENSE:
        pub = ADSENSE if ADSENSE.startswith("pub-") else ADSENSE.replace("ca-", "")
        ads_txt = f"google.com, {pub}, DIRECT, f08c47fec0942fa0\n"
    else:
        ads_txt = (
            "# ads.txt — put the approved publisher ID (ca-pub-...) into adsense_client in config.json\n"
            "# and rebuild to generate the Google AdSense record automatically.\n"
        )
    write("ads.txt", ads_txt)

    items = "\n".join(
        f"""    <item>
      <title>{esc(p['title'])}</title>
      <link>{esc(abs_url(f'/posts/{p["slug"]}/'))}</link>
      <guid isPermaLink="true">{esc(abs_url(f'/posts/{p["slug"]}/'))}</guid>
      <pubDate>{p['date'].strftime('%a, %d %b %Y %H:%M:%S %z')}</pubDate>
      <category>{esc(p['category']['name'])}</category>
      <description>{esc(p['summary'])}</description>
    </item>"""
        for p in posts[:20]
    )
    write(
        "feed.xml",
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">\n'
        "  <channel>\n"
        f"    <title>{esc(SITE_TITLE)}</title>\n"
        f"    <link>{esc(abs_url('/'))}</link>\n"
        f"    <description>{esc(SITE_DESC)}</description>\n"
        "    <language>en</language>\n"
        f"    <lastBuildDate>{(posts[0]['date'] if posts else now_kst()).strftime('%a, %d %b %Y %H:%M:%S %z')}</lastBuildDate>\n"
        f'    <atom:link href="{esc(abs_url("/feed.xml"))}" rel="self" type="application/rss+xml"/>\n'
        f"{items}\n"
        "  </channel>\n"
        "</rss>\n",
    )


# --------------------------------------------------------------------------
# 실행
# --------------------------------------------------------------------------

def main() -> None:
    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)
    OUT_DIR.mkdir(parents=True)

    posts = load_posts()
    if not posts:
        print("경고: posts/ 에 글이 없습니다. 빈 목록으로 빌드합니다.")

    # 정적 자산
    (OUT_DIR / "assets").mkdir(parents=True, exist_ok=True)
    if ASSETS_DIR.exists():
        for item in ASSETS_DIR.iterdir():
            if item.is_file():
                shutil.copy2(item, OUT_DIR / "assets" / item.name)
    (OUT_DIR / "assets" / "favicon.svg").write_text(FAVICON, encoding="utf-8")
    (OUT_DIR / "assets" / "default-cover.svg").write_text(DEFAULT_COVER, encoding="utf-8")

    # 정적 커버 이미지(PNG/JPG) 복사 및 미지정 글 SVG 폴백
    covers_dir = OUT_DIR / "assets" / "covers"
    covers_dir.mkdir(parents=True, exist_ok=True)
    if (ASSETS_DIR / "covers").exists():
        for item in (ASSETS_DIR / "covers").rglob("*"):
            if item.is_file():
                rel = item.relative_to(ASSETS_DIR / "covers")
                dest = covers_dir / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, dest)
    for post in posts:
        if not post_cover(post).endswith(".svg"):
            continue
        (covers_dir / f"{post['slug']}.svg").write_text(cover_svg(post), encoding="utf-8")

    build_index(posts, posts)
    build_categories(posts)
    build_posts(posts)
    build_static_pages(posts)
    build_feeds(posts)

    (OUT_DIR / ".nojekyll").write_text("", encoding="utf-8")

    html_files = list(OUT_DIR.rglob("*.html"))
    print(f"빌드 완료 — 글 {len(posts)}편, HTML {len(html_files)}개 → {OUT_DIR}")
    for f in sorted(html_files):
        print(f"  · {f.relative_to(OUT_DIR)}")


if __name__ == "__main__":
    main()
