#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Global Free Magazine — daily auto-publish script.

1) Collect recent headlines from Korean and global tech/economy RSS feeds
2) Draft an English analytical article through the Gemini REST API
3) Save it as posts/YYYY-MM-DD-{slug}.md

Environment
    GEMINI_API_KEY   Required. Without it the script exits cleanly and does nothing.
    GEMINI_MODEL     Optional. Defaults to gemini-2.5-flash
    FORCE            "1" regenerates a post even if one already exists for today.

In the workflow, created=true/false is written to GITHUB_OUTPUT so the
commit and deploy steps can decide whether to run.
"""

from __future__ import annotations

import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

KST = timezone(timedelta(hours=9))
BASE_DIR = Path(__file__).resolve().parent.parent
POSTS_DIR = BASE_DIR / "posts"
CONFIG = json.loads((BASE_DIR / "config.json").read_text(encoding="utf-8"))
CATEGORY_NAMES = [c["name"] for c in CONFIG.get("categories", [])]

API_KEY = (os.environ.get("GEMINI_API_KEY") or "").strip()
_RAW_MODEL = (os.environ.get("GEMINI_MODEL") or "").strip()
MODEL = "gemini-3.5-flash-lite" if _RAW_MODEL in ("", "gemini-2.5-flash") else _RAW_MODEL
FORCE = os.environ.get("FORCE", "").strip() == "1"
API_URL = (
    f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
)
USER_AGENT = (
    "Mozilla/5.0 (compatible; GlobalFreeMagazineBot/1.0; +https://hyunmyung7728-alt.github.io/global-free-magazine/)"
)

FEEDS = [
    ("BBC Business", "https://feeds.bbci.co.uk/news/business/rss.xml"),
    ("BBC Tech", "https://feeds.bbci.co.uk/news/technology/rss.xml"),
    ("CNBC Finance", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=10000664"),
    ("CNBC Tech", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=19854910"),
    ("MIT Tech Review", "https://www.technologyreview.com/feed/"),
    ("Ars Technica", "https://feeds.arstechnica.com/arstechnica/technology-lab"),
    ("The Hacker News", "https://feeds.feedburner.com/TheHackersNews"),
    ("Bloomberg Markets", "https://feeds.bloomberg.com/markets/news.rss"),
    ("Financial Times", "https://www.ft.com/rss/home"),
    ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_topstories"),
]

REQUIRED_SECTIONS = ["Executive Summary", "Market & Industry Implications", "Key Takeaways for Investors", "Bottom Line"]

# Words too generic to signal that two articles are about the same story.
GENERIC_TOPIC_WORDS = {
    "global", "market", "markets", "stock", "stocks", "share", "shares", "investor", "investors",
    "growth", "outlook", "faces", "risks", "risk", "wins", "wins", "among", "amid", "after",
    "before", "says", "reports", "surge", "surges", "fall", "falls", "test", "tests", "rate",
    "rates", "policy", "deal", "deals", "stakes", "shift", "shifts", "world", "year", "years",
    "next", "nbsp", "this", "that", "with", "from", "into", "over", "more", "than", "what",
    "when", "where", "will", "could", "would", "should", "their", "there", "these", "those",
    "sparks", "spark", "pressure", "pressures", "mount", "mounts", "fresh", "first", "again",
}

SYSTEM_PROMPT = """You are the senior editor of 'Global Free Magazine', an English-language technology and economics insight publication.
Readers are individual investors and working professionals who want to follow the flow of global technology and capital despite busy schedules. Instead of generic commentary, you point to specific companies, policies, and value-chain cause and effect.

Writing rules:
- Separate fact from interpretation strictly. Reflect specific company names, product names, figures, and institutions from the sources accurately, but never invent figures, quotes, or dates that are not in the sources.
- Do not advise when to buy or sell any specific security. This is not investment advice; offer a framework for judgment together with the opposing scenario (risk).
- Keep sentences short and clear. Three to five sentences per paragraph. Avoid boilerplate openings ("AI is advancing") and translationese; land the central issue in the first sentence.
- Use exactly these four subheads, in this order: '## Executive Summary', '## Market & Industry Implications', '## Key Takeaways for Investors', '## Bottom Line'.
- 'Executive Summary' is four bullets, each with a bold lead-in; the first bullet's opening sentence must lead with the same concrete keyword combination as the title (company, ticker, product/event, key figure). 'Market & Industry Implications' contrasts the beneficiary structure with the pressure and risk structure; 'Key Takeaways for Investors' is four to five bullets with specific indicators or calendar checkpoints to watch; 'Bottom Line' is a single blockquote line.
- In particular, never use figurative or literary flourishes in 'Bottom Line'. Summarize only the core facts and the practical impact, directly, in one sentence. Keep a plain, first-person editorial tone ("looks likely to", "appears to be"), without quotation marks.
- The body should run 600-750 words (never under 450 words; write 2-3 rich paragraphs in Market & Industry Implications and full 2-sentence bullets in Executive Summary and Key Takeaways). Mention the main outlets you drew on (for example BBC, CNBC, MIT Tech Review, Financial Times) naturally in context to support credibility.
- SEO keyword rule (mandatory — most readers arrive from Google): the title, the summary (meta description), and the first Executive Summary bullet must lead with the concrete keyword combination a US or global investor would actually type into Google: company name, stock ticker in parentheses if public, the specific product/service/event name, and the key number. Put that combination in the first 3-7 words of the title, and open the first sentence of the summary and the first Executive Summary bullet with the same terms, naturally.
- Title: 40-75 characters, concrete, clickable without being clickbait, with no quotes or colon abuse. Start with the keyword combination — for example "Google (GOOGL) Gemini Helium API Pricing Cuts Coding Costs 30%", "Anthropic $100M AI Bio Grants Reshape Health R&D", "Nvidia (NVDA) AI Chip Probe Halves Stock on Supply Concentration". Never lead with vague framing ("The Real Battleground", "When AI..."), rhetorical questions, or puns, and never bury the company, ticker, or product at the end of the title.
- Summary (120-200 characters, two sentences, used both as the article lead paragraph and the Google meta description): sentence 1 opens with the same keyword combination and states the news; sentence 2 states the concrete consequence. No generic lead-ins.
- Keep political neutrality: when covering Trump statements, Fed/FOMC remarks, or wars/geopolitics, focus strictly on verified policy facts, corporate impact, rates, supply chains, and market figures without partisan commentary.
- body is Markdown. Do not use tables or code blocks.
- Write everything in English, in the register of a professional financial and technology publication."""


def log(message: str) -> None:
    print(message, flush=True)


def github_output(key: str, value: str) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(f"{key}={value}\n")


def step_summary(text: str) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(text.rstrip() + "\n")


def http_get(url: str, timeout: int = 25) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def parse_feed_date(text: str) -> datetime | None:
    text = (text or "").strip()
    if not text:
        return None
    try:
        dt = parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (TypeError, ValueError):
        pass
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(text, fmt)
            return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt
        except ValueError:
            continue
    return None


def strip_tags(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def load_saveticker_headlines(max_age_hours: int = 16) -> list[dict]:
    path = Path(__file__).resolve().parent.parent / "data" / "saveticker_headlines.json"
    if not path.exists():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        updated_raw = payload.get("updated_at", "")
        updated_dt = datetime.fromisoformat(updated_raw.replace("Z", "+00:00"))
        if (datetime.now(timezone.utc) - updated_dt) > timedelta(hours=max_age_hours):
            return []
        items = payload.get("items", [])
        results: list[dict] = []
        for it in items[:8]:
            title = (it.get("title") or "").strip()
            if not title:
                continue
            src = (it.get("source") or "SAVE").strip()
            results.append(
                {
                    "source": f"SAVE · {src}" if not src.startswith("SAVE") else src,
                    "title": title,
                    "link": (it.get("link") or "https://saveticker.com/news").strip(),
                    "published": (it.get("published") or "").strip(),
                    "excerpt": (it.get("excerpt") or "").strip()[:600],
                }
            )
        if results:
            log(f"  · {len(results)} SAVE briefing headlines merged")
        return results
    except Exception as exc:
        log(f"  · Failed to read SAVE headlines file: {exc}")
        return []


def collect_headlines(max_age_hours: int = 16) -> list[dict]:
    now = datetime.now(timezone.utc)
    save_items = load_saveticker_headlines(max_age_hours=max_age_hours)
    collected: list[dict] = []
    seen_titles: set[str] = {re.sub(r"\W+", "", x["title"].lower())[:40] for x in save_items}

    for source, url in FEEDS:
        try:
            raw = http_get(url)
            root = ET.fromstring(raw)
        except (urllib.error.URLError, TimeoutError, ET.ParseError, OSError) as exc:
            log(f"  · RSS fetch failed [{source}] {exc}")
            continue

        entries = []
        for item in root.iter("item"):
            entries.append(
                (
                    item.findtext("title"),
                    item.findtext("link"),
                    item.findtext("pubDate") or item.findtext("date"),
                    item.findtext("description"),
                )
            )
        if not entries:  # Atom
            ns = {"a": "http://www.w3.org/2005/Atom"}
            for entry in root.findall(".//a:entry", ns):
                link_el = entry.find("a:link[@rel='alternate']", ns)
                if link_el is None:
                    link_el = entry.find("a:link", ns)
                entries.append(
                    (
                        entry.findtext("a:title", default="", namespaces=ns),
                        link_el.get("href") if link_el is not None else "",
                        entry.findtext("a:updated", default="", namespaces=ns),
                        entry.findtext("a:summary", default="", namespaces=ns),
                    )
                )

        for title, link, date_text, desc in entries:
            title = strip_tags(title or "")
            if not title or len(title) < 8:
                continue
            key = re.sub(r"\W+", "", title.lower())[:60]
            if key in seen_titles:
                continue
            published = parse_feed_date(date_text or "")
            if published and (now - published) > timedelta(hours=max_age_hours):
                continue
            seen_titles.add(key)
            collected.append(
                {
                    "source": source,
                    "title": title,
                    "link": (link or "").strip(),
                    "published": published.astimezone(KST).strftime("%m-%d %H:%M") if published else "",
                    "excerpt": strip_tags(desc or "")[:600],
                    "sort": published or now - timedelta(hours=47),
                }
            )

    collected.sort(key=lambda item: item["sort"], reverse=True)
    log(f"  · collected {len(collected)} headlines (last {max_age_hours}h)")

    # Round-robin across outlets so no single source dominates the list.
    by_source: dict[str, list[dict]] = {}
    for item in collected:
        by_source.setdefault(item["source"], []).append(item)
    queues = [by_source[name][:6] for name, _ in FEEDS if name in by_source]
    mixed: list[dict] = list(save_items)
    while queues and len(mixed) < 22:
        for queue in queues:
            if queue and len(mixed) < 22:
                mixed.append(queue.pop(0))
        queues = [queue for queue in queues if queue]
    return mixed


def build_prompt(headlines: list[dict]) -> str:
    lines = []
    for idx, item in enumerate(headlines, 1):
        lines.append(
            f"{idx}. [{item['source']}] {item['title']}"
            + (f" ({item['published']})" if item["published"] else "")
            + (f"\n   Excerpt: {item['excerpt']}" if item["excerpt"] else "")
            + (f"\n   Link: {item['link']}" if item["link"] else "")
        )
    headline_block = "\n".join(lines) if lines else "(No headlines collected. Choose one recent structural shift in the industry and write about it.)"
    categories = " / ".join(CATEGORY_NAMES) if CATEGORY_NAMES else "AI · Tech / Global Macro / Markets · Finance"
    categories_block = "\n".join(f'- "{c}"' for c in CATEGORY_NAMES) if CATEGORY_NAMES else '- "AI · Tech"'

    recent = load_recent_posts(7)
    recent_block = (
        "\n".join(
            f"- {p['date']} · {p['title']}" + (f"  [tags: {p['tags']}]" if p["tags"] else "")
            for p in recent
        )
        if recent
        else "(none)"
    )

    return f"""Recently published articles (choose a new issue that does not overlap with these):
{recent_block}

Today's candidate headlines (newest first, mixed across outlets):

{headline_block}

From the list above, select ONE topic following this weekly editorial mix (Dec 21–27 target weights, balanced across the past 7 days — do not invent figures that are absent from the sources):
- **Individual Company News — 35%** (prioritize AI financing/debt, capex, earnings, hardware vs. software margins, and token pricing wars when present)
- **Fed & Global Central Banks — 30%** (FOMC, Fed Chair, BOJ, ECB, BOE rates, bond yields, FX carry-trade dynamics, and yield-gap effects)
- **Wars & Geopolitics — 20%** (military escalations, chokepoints like Strait of Hormuz, oil/freight/insurance shocks, and defense supply chains)
- **Trump & Policy Moves — 15%** (verified tariff, trade, export-control, or macro policy actions without partisan commentary)

Selection rules:
1. Check the "Recently published articles" list to avoid repeating the same theme day after day and keep the rolling 7-day mix close to the targets above.
2. When a breaking major central-bank rate decision, geopolitical escalation affecting energy/shipping, or major policy shock appears and is not yet covered, prioritize it ahead of routine company news.
3. Priority angles worth surfacing when supported by today's headlines: (a) BOJ rate hikes vs. persistent yen weakness / yield-gap mechanics, (b) AI capex/debt financing stress vs. high Treasury yields and energy costs, and (c) LLM token-pricing competition and inference economics.

**Hard rule — no repeats with the "Recently published articles" list above**:
- The event, company, and angle of those articles are already published. Do NOT write about the same company and the same event again, and do not reframe it with different wording (for example: if Tesla's EU assisted-driving / FSD approval already appears in the list, do not write about Tesla's EU assisted-driving or FSD approval, and do not retitle the same approval).
- Do not repeat a company from those recent articles as the main subject unless the headline is unmistakably a different, new event; prefer a completely different company's or institution's news.
- When the hottest story of the day is already in that list, skip it and choose another item from today's candidate headlines (for example Donald Trump statements, FOMC/Federal Reserve, war/geopolitics, Nvidia, Oracle, Anthropic, OpenAI, Nasdaq, Apple, Microsoft, Samsung, SK Hynix, or another large-cap earnings/policy item) that has not been covered.

Do not summarize the news. Move through the sequence: why this matters now → what changes in the industry and market → what to watch next.
Do not copy sentences from any single article. Reconstruct one argument that runs across several headlines.
Do not use figures you cannot verify; where needed, label uncertainty as an "industry estimate".

**Category rule (mandatory)**: the "category" field must be exactly ONE of these strings, copied character for character — never combine two categories and never put "/" in the value:
{categories_block}
Valid example: "AI · Tech". Invalid examples: "Tech / Global Macro", "AI · Tech / Global Macro".

**SEO keyword rule (mandatory — most readers find us through Google)**:
- Title: put the concrete search keyword combination (company name, ticker, product/service/event name, key figure) in the first 3-7 words — for example "Google (GOOGL) Gemini Helium API Pricing Cuts Coding Costs 30%" or "Anthropic $100M AI Bio Grants Reshape Health R&D" — then add the specific angle. No vague openings, puns, rhetorical questions, or quotes.
- summary (the meta description and the article's first paragraph): sentence 1 must open with the same keyword combination and state the news; sentence 2 gives the concrete consequence.
- body: the first bullet under '## Executive Summary' must open with the same keyword combination in its first sentence.
- Use exact company names, tickers, product names, and figures from the sources; never invent a ticker or number.

Reply only in the JSON format below.
{{
  "title": "SEO-first headline (40-75 chars): starts with the concrete keyword combination — company + ticker + product/event + key number — in the first 3-7 words, then the specific angle; no vague preamble, quotes, or colon abuse",
  "slug": "english-lowercase-hyphen-slug (3-6 words)",
  "category": "{CATEGORY_NAMES[0] if CATEGORY_NAMES else 'AI · Tech'}",
  "summary": "two-sentence meta description (120-200 chars): sentence 1 opens with the same concrete keyword combination and states the news, sentence 2 states the consequence — no generic lead-in",
  "tags": ["tag1", "tag2", "tag3", "tag4"],
  "cover_theme": "security | ai-software | datacenter | semiconductor | economy-trade | mobile-ai",
  "image_prompt": "Dark minimalist editorial photography representing the specific company product, architecture, or macro theme (e.g. glowing emerald GPU chip for Nvidia, sleek silver EV for Tesla, marble central bank columns for Fed, maritime oil tankers for conflict), 16:9 widescreen, dramatic studio lighting, ultra sharp, strictly NO company logos, NO real human faces, NO text, NO words, NO letters",
  "body": "Markdown body (## Executive Summary ... ## Market & Industry Implications ... ## Key Takeaways for Investors ... ## Bottom Line). The first bullet under ## Executive Summary must open with the same keyword combination."
}}"""


def call_gemini(prompt: str, attempt: int = 1) -> dict | None:
    payload = {
        "system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.85,
            "maxOutputTokens": 8192,
            "responseMimeType": "application/json",
        },
    }
    request = urllib.request.Request(
        f"{API_URL}?key={API_KEY}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "ignore")[:400]
        log(f"  · Gemini HTTP {exc.code}: {detail}")
        if exc.code in (429, 500, 503) and attempt < 3:
            wait = 15 * attempt
            log(f"  · retrying in {wait}s ({attempt + 1}/3)")
            time.sleep(wait)
            return call_gemini(prompt, attempt + 1)
        return None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        log(f"  · Gemini call failed: {exc}")
        if attempt < 3:
            time.sleep(10 * attempt)
            return call_gemini(prompt, attempt + 1)
        return None

    try:
        parts = body["candidates"][0]["content"]["parts"]
        text = "".join(part.get("text", "") for part in parts)
    except (KeyError, IndexError, TypeError):
        log(f"  · unexpected response shape: {json.dumps(body, ensure_ascii=False)[:400]}")
        return None

    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.S)
        if match:
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError:
                pass
    log("  · JSON parse failed")
    return None


def normalize_title(title: str) -> str:
    return re.sub(r"[^0-9a-z가-힣]+", "", (title or "").lower())


SEO_LEAD_STOPWORDS = {
    "the", "a", "an", "and", "but", "or", "for", "to", "of", "in", "on", "at", "as", "by",
    "with", "from", "is", "are", "was", "were", "be", "when", "why", "how", "what", "who",
    "where", "which", "that", "this", "these", "those", "it", "its", "new", "after", "before",
    "amid", "inside", "weekly", "dec", "can", "will", "could", "should", "does", "do",
}


def seo_keywords(title: str) -> list[str]:
    """Concrete search keywords a Google reader would type: ticker, acronym, figure, lead name."""
    found: list[str] = []

    def add(token: str) -> None:
        token = token.strip().strip(".,;:")
        if token and token.lower() not in {x.lower() for x in found}:
            found.append(token)

    for match in re.finditer(r"\(([A-Z]{1,5})\)", title):
        add(match.group(1))
    for match in re.finditer(r"\$?\d[\d,.]*\s?(?:%|percent|billion|million|trillion|[BMKT]\b)?", title):
        if any(ch.isdigit() for ch in match.group(0)):
            add(match.group(0))
    for match in re.finditer(r"\b[A-Z]{2,}\b", title):
        add(match.group(0))
    words = re.findall(r"[A-Za-z][A-Za-z0-9&.'\-]*", title)
    if words and words[0].lower().strip(".'-") not in SEO_LEAD_STOPWORDS:
        add(words[0])
    return found


def seo_keyword_issue(data: dict) -> str:
    """Ensure title, meta summary, and first Executive Summary bullet lead with concrete keywords."""
    title = str(data.get("title") or "").strip()
    summary = str(data.get("summary") or "").strip()
    body = str(data.get("body") or "").strip()
    keywords = seo_keywords(title)
    if not keywords:
        return "title has no concrete search keyword (company, ticker, product, or figure)"
    lowered = [k.lower() for k in keywords]

    title_head = " ".join(title.split()[:7]).lower()
    if not any(k in title_head for k in lowered):
        return "title must place the concrete keyword combination in its first 3-7 words"

    sentences = re.split(r"(?<=[.!?])\s+", summary)
    summary_head = " ".join((sentences[0] if sentences else summary).split()[:18]).lower()
    if not any(k in summary_head for k in lowered):
        return "summary first sentence must open with the same concrete keywords as the title"

    block = re.search(r"##\s*Executive Summary\s*\n+(.+?)(?:\n\s*\n|\n##\s)", body, re.S)
    first_bullet = block.group(1).strip() if block else ""
    first_bullet = re.sub(r"^[-*+]\s+", "", first_bullet)
    bullet_head = " ".join(first_bullet.split()[:24]).lower()
    if not any(k in bullet_head for k in lowered):
        return "first Executive Summary bullet must open with the same concrete keywords as the title"
    return ""


def validate(data: dict) -> tuple[bool, str]:
    if not isinstance(data, dict):
        return False, "response is not an object"
    title = str(data.get("title") or "").strip()
    body = str(data.get("body") or "").strip()
    category = str(data.get("category") or "").strip()
    summary = str(data.get("summary") or "").strip()

    if not (10 <= len(title) <= 120):
        return False, f"bad title length ({len(title)} chars)"
    if category not in CATEGORY_NAMES:
        return False, f"category mismatch: {category}"
    if not (60 <= len(summary) <= 320):
        return False, f"bad summary length ({len(summary)} chars)"
    words = len(re.findall(r"[A-Za-z0-9][A-Za-z0-9'\-]*", body))
    if len(body) < 1900 or words < 360:
        return False, f"body too short ({len(body)} chars, {words} words)"
    missing = [s for s in REQUIRED_SECTIONS if s not in body]
    if missing:
        return False, f"missing required section: {', '.join(missing)}"
    if not re.match(r"^[a-z0-9]+(?:-[a-z0-9]+)*$", str(data.get("slug") or "")):
        return False, "bad slug format"
    seo_issue = seo_keyword_issue(data)
    if seo_issue:
        return False, f"SEO rule: {seo_issue}"
    return True, ""


def existing_titles() -> list[str]:
    titles = []
    for path in sorted(POSTS_DIR.glob("*.md"), reverse=True):
        try:
            head = path.read_text(encoding="utf-8")[:600]
        except OSError:
            continue
        match = re.search(r"^title:\s*(.+)$", head, re.M)
        if match:
            titles.append(normalize_title(match.group(1).strip().strip("'\"")))
    return titles


def frontmatter_value(head: str, key: str) -> str:
    match = re.search(rf"^{key}:\s*(.+)$", head, re.M)
    return match.group(1).strip().strip("'\"") if match else ""


def load_recent_posts(limit: int = 7) -> list[dict]:
    """Most recently published posts, newest first (file names are date-prefixed)."""
    posts: list[dict] = []
    for path in sorted(POSTS_DIR.glob("*.md"), reverse=True):
        if not re.match(r"^\d{4}-\d{2}-\d{2}-", path.name):
            continue
        try:
            head = path.read_text(encoding="utf-8")[:900]
        except OSError:
            continue
        title = frontmatter_value(head, "title")
        if not title:
            continue
        posts.append(
            {
                "stem": path.stem,
                "date": path.name[:10],
                "title": title,
                "tags": frontmatter_value(head, "tags").strip("[]"),
                "summary": frontmatter_value(head, "summary"),
            }
        )
        if len(posts) >= limit:
            break
    return posts


def topic_tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    return {w for w in words if len(w) >= 4 and w not in GENERIC_TOPIC_WORDS}


# Central banks whose names start with a generic word ("Bank", "Reserve", ...).
# Without canonicalising these, principal_entity() reduces "Bank of Japan" and
# "Bank of England" both to "bank" and flags unrelated monetary-policy stories
# as duplicates. Acronym forms map to the same canonical name.
ENTITY_ALIASES = {
    "boj": "bank of japan",
    "boe": "bank of england",
    "bok": "bank of korea",
    "pboc": "people's bank of china",
    "rbi": "reserve bank of india",
    "rba": "reserve bank of australia",
    "rbnz": "reserve bank of new zealand",
    "ecb": "european central bank",
}
ENTITY_ALIAS_FORMS: dict[str, list[str]] = {}
for _alias, _canonical in ENTITY_ALIASES.items():
    ENTITY_ALIAS_FORMS.setdefault(_canonical, []).append(_alias)
ENTITY_ALIAS_FORMS.setdefault("people's bank of china", []).append("peoples bank of china")

_MULTIWORD_BANK_RE = re.compile(
    r"^(?:The\s+)?((?:(?:Reserve|People['’]?s|Central)\s+)?Bank\s+of\s+(?:the\s+)?)"
    r"([A-Z][A-Za-z0-9&.'\-]+)(?:\s+([A-Z][A-Za-z0-9&.'\-]+))?"
)
_MULTIWORD_BANK_PREFIXES = {"New", "South", "Sri", "North", "Saudi", "United"}


def principal_entity(title: str) -> str:
    """Leading proper noun of a headline (usually the company or institution), lowercased."""
    head = (title or "").split(":")[0].strip()
    bank = _MULTIWORD_BANK_RE.match(head)
    if bank:
        prefix = " ".join(bank.group(1).split())
        words = [bank.group(2)]
        if bank.group(3) and bank.group(2) in _MULTIWORD_BANK_PREFIXES:
            words.append(bank.group(3))
        entity = f"{prefix} {' '.join(words)}".lower().replace("’", "'")
        return ENTITY_ALIASES.get(entity, entity)
    match = re.search(r"[A-Z][A-Za-z0-9&.\-]{2,}", head)
    entity = match.group(0).lower() if match else ""
    return ENTITY_ALIASES.get(entity, entity)


def entity_mentioned(entity: str, title: str) -> bool:
    """Whether a headline names the entity, including its central-bank acronym aliases."""
    if not entity:
        return False
    lowered = (title or "").lower().replace("’", "'")
    if entity in lowered:
        return True
    for alias in ENTITY_ALIAS_FORMS.get(entity, ()):
        if re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", lowered):
            return True
    return False


def find_recent_duplicate(data: dict, recent: list[dict], window: int = 5) -> dict | None:
    """Return the recent post that covers the same company+story, if any."""
    title = str(data.get("title") or "")
    if not title:
        return None
    tags = " ".join(str(t) for t in (data.get("tags") or []))[:300]
    my_tokens = topic_tokens(f"{title} {tags}")
    my_entity = principal_entity(title)
    my_norm = normalize_title(title)
    for post in recent[:window]:
        if normalize_title(post["title"]) == my_norm:
            return post
        their_tokens = topic_tokens(f"{post['title']} {post.get('tags', '')}")
        shared = my_tokens & their_tokens
        entity_hit = entity_mentioned(my_entity, post["title"])
        if entity_hit:
            # Same company: a duplicate when any other topic word is shared too.
            entity_words = topic_tokens(my_entity)
            if len(shared - entity_words) >= 1:
                return post
        elif len(shared) >= 4:
            return post
    return None


def recent_images(limit: int = 1000) -> set[str]:
    used: set[str] = set()
    for p in sorted(POSTS_DIR.glob("*.md"), reverse=True)[:limit]:
        try:
            head = p.read_text(encoding="utf-8")[:700]
        except OSError:
            continue
        m = re.search(r'^image:\s*["\']?([^"\'\n]+)', head, re.M)
        if m and m.group(1).strip():
            used.add(m.group(1).strip())
        else:
            used.add(f"/assets/covers/{p.stem}.png")
    return used


def generate_cover_image(image_prompt: str, out_path: Path) -> bool:
    if not API_KEY or not image_prompt:
        return False
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-image:generateContent?key={API_KEY}"
    body = json.dumps({
        "contents": [{"parts": [{"text": image_prompt}]}],
        "generationConfig": {"responseModalities": ["IMAGE"]},
    }).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            res = json.loads(resp.read().decode("utf-8"))
        for cand in res.get("candidates", []):
            for part in cand.get("content", {}).get("parts", []):
                inline = part.get("inlineData") or part.get("inline_data")
                if inline and inline.get("data"):
                    import base64
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    out_path.write_bytes(base64.b64decode(inline["data"]))
                    log(f"  · generated a dedicated cover image: {out_path.name}")
                    return True
    except Exception as exc:
        log(f"  · skipped cover generation ({exc})")
    return False


def write_post(data: dict, today: datetime) -> Path:
    slug = str(data["slug"]).strip()[:60].strip("-")
    stem = f"{today.strftime('%Y-%m-%d')}-{slug}"
    path = POSTS_DIR / f"{stem}.md"
    title = str(data["title"]).strip().replace('"', "'")
    summary = str(data["summary"]).strip().replace("\n", " ")
    tags = [str(t).strip() for t in (data.get("tags") or [])][:6]
    body = str(data["body"]).strip()

    COVER_MAP = {
        "security": "/assets/covers/2026-12-07-ai-cryptography-vulnerability-security-market.png",
        "ai-software": "/assets/covers/2026-12-07-ai-agent-software-pricing.png",
        "datacenter": "/assets/covers/2026-12-06-ai-capex-liquidity-2027.png",
        "semiconductor": "/assets/covers/2026-12-05-hbm-memory-contract-cycle.png",
        "economy-trade": "/assets/covers/2026-12-04-tariffs-supply-chain-korea.png",
        "mobile-ai": "/assets/covers/2026-12-03-ondevice-ai-data-sovereignty.png",
    }
    cover_file = BASE_DIR / "assets" / "covers" / f"{stem}.png"
    image_prompt = str(data.get("image_prompt") or "").strip()
    if generate_cover_image(image_prompt, cover_file):
        image_path = f"/assets/covers/{stem}.png"
    else:
        used = recent_images(1000)
        recent_used = recent_images(8)
        cover_theme = str(data.get("cover_theme") or "").strip().lower()
        pool_dir = BASE_DIR / "assets" / "covers" / "pool"
        pool_themed = [f"/assets/covers/pool/{p.name}" for p in sorted(pool_dir.glob(f"{cover_theme}-*.png"))] if pool_dir.exists() and cover_theme else []
        pool_all = [f"/assets/covers/pool/{p.name}" for p in sorted(pool_dir.glob("*.png"))] if pool_dir.exists() else []
        root_all = [f"/assets/covers/{p.name}" for p in sorted((BASE_DIR / "assets" / "covers").glob("*.png"))]
        candidates = [c for c in (pool_themed + pool_all + root_all) if c not in used]
        if not candidates:
            candidates = [c for c in (pool_themed + pool_all + root_all) if c not in recent_used]
        if candidates:
            image_path = candidates[0]
        else:
            preferred = COVER_MAP.get(cover_theme, "")
            image_path = preferred if (preferred and preferred not in recent_used) else "/assets/covers/2026-12-07-ai-agent-software-pricing.png"

    frontmatter = [
        "---",
        f'title: "{title}"',
        f"date: {today.strftime('%Y-%m-%d %H:%M')}",
        f"category: {data['category']}",
        f'summary: "{summary}"',
        f"tags: [{', '.join(tags)}]",
        f'image: "{image_path}"',
        "featured: false",
        "---",
        "",
    ]
    path.write_text("\n".join(frontmatter) + body + "\n", encoding="utf-8")
    return path


def main() -> int:
    if not API_KEY:
        log("GEMINI_API_KEY is missing. Skipping auto-publish.")
        log("Add GEMINI_API_KEY under Settings → Secrets and variables → Actions and a post will publish automatically twice a day.")
        github_output("created", "false")
        step_summary("### Auto-publish skipped\n\nThe `GEMINI_API_KEY` secret is missing. Add it under Settings → Secrets and posts will be generated from the next run.")
        return 0

    today = datetime.now(KST)
    POSTS_DIR.mkdir(exist_ok=True)

    if not FORCE:
        today_posts = sorted(POSTS_DIR.glob(f"{today.strftime('%Y-%m-%d')}-*.md"))
        if len(today_posts) >= 2:
            log(f"Already {len(today_posts)} posts for {today.strftime('%Y-%m-%d')}. Skipping.")
            github_output("created", "false")
            step_summary(f"### {len(today_posts)} posts already published today\n\n`{today_posts[-1].name}`")
            return 0
        is_am = today.hour < 12
        for p in today_posts:
            m = re.search(r"^date:\s*\d{4}-\d{2}-\d{2}\s+(\d{2}):\d{2}", p.read_text(encoding="utf-8")[:500], re.M)
            if m:
                post_is_am = int(m.group(1)) < 12
                if post_is_am == is_am:
                    slot = "morning" if is_am else "evening"
                    log(f"The {slot} post already exists today ({p.name}). Skipping.")
                    github_output("created", "false")
                    step_summary(f"### {slot} post already published today\n\n`{p.name}`")
                    return 0

    log("1) Collecting RSS headlines")
    headlines = collect_headlines()
    prompt = build_prompt(headlines)

    recent = load_recent_posts(7)
    data = None
    retry_note = ""
    for attempt in range(4):
        log(f"2) Gemini draft attempt {attempt + 1}/4")
        candidate = call_gemini(prompt + retry_note)
        if not candidate:
            retry_note = "\n\nThe previous response did not match the required format. Include exactly the four subheads and output JSON only."
            continue
        ok, reason = validate(candidate)
        if not ok:
            log(f"  · validation failed: {reason}")
            if reason.startswith("SEO rule:"):
                seo_reason = reason.split(":", 1)[1].strip()
                retry_note = (
                    f"\n\nThe previous response was rejected: {seo_reason}. "
                    "Rewrite it so the title, the first sentence of the summary, and the first Executive Summary bullet "
                    "all open with the same concrete search keyword combination (company, ticker in parentheses if public, "
                    "product/event, key figure) in the first few words. "
                    "Include exactly the four subheads and output JSON only."
                )
            else:
                allowed = ", ".join(f'"{c}"' for c in CATEGORY_NAMES) if CATEGORY_NAMES else '"AI · Tech"'
                retry_note = (
                    f"\n\nThe previous response was rejected: {reason}. "
                    f"The category field must be exactly one of these strings, copied verbatim and never combined: {allowed}. "
                    "Include exactly the four subheads and output JSON only."
                )
            continue
        duplicate = find_recent_duplicate(candidate, recent)
        if duplicate:
            log(
                f"  · rejected draft \"{candidate.get('title', '')}\" as duplicate of recent post "
                f"[{duplicate['stem']}]: {duplicate['title']}"
            )
            retry_note = (
                "\n\nThe previous response repeated an already published article and was rejected: "
                f"\"{candidate.get('title', '')}\". It overlaps with \"{duplicate['title']}\" ({duplicate['date']}), which is already published. "
                "Choose a clearly different topic — a different company or institution and a different event — and answer in JSON only. "
                "Prefer the newest candidate headline in the list that is unrelated to every article above."
            )
            continue
        data = candidate
        break

    if not data:
        log("Article generation failed. Nothing published today.")
        github_output("created", "false")
        step_summary("### Auto-publish failed\n\nNo usable Gemini response, or the format check did not pass. Check the run log.")
        return 0

    # Guard against duplicate titles
    new_title = normalize_title(data["title"])
    for old in existing_titles():
        if old == new_title or (len(old) > 12 and (old in new_title or new_title in old)):
            log(f"A post with a similar title already exists: {data['title']}")
            github_output("created", "false")
            step_summary("### Skipped as a duplicate title\n\n" + data["title"])
            return 0

    path = write_post(data, today)
    rel = path.relative_to(BASE_DIR)
    log(f"3) Saved: {rel} ({len(data['body'])} chars)")
    github_output("created", "true")
    github_output("title", data["title"])
    step_summary(
        "### New post published\n\n"
        f"- **{data['title']}**\n"
        f"- Category: {data['category']}\n"
        f"- File: `{rel}`\n"
        f"- Length: {len(data['body'])} chars"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
