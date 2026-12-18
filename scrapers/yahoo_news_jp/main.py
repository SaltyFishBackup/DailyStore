import datetime
import email.utils
import gzip
import hashlib
import html
import json
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
import zlib


def _ensure_utf8_stdio():
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


_ensure_utf8_stdio()

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

CATEGORIES = {
    "top-picks": "主要",
    "domestic": "国内",
    "world": "国際",
    "business": "経済",
    "entertainment": "エンタメ",
    "sports": "スポーツ",
    "it": "IT",
    "science": "科学",
    "local": "地域",
}

TAG_RE = re.compile(r"<[^>]+>")
SPACE_RE = re.compile(r"\s+")


def as_list(val):
    if isinstance(val, list):
        return [str(x).strip().lower() for x in val if str(x).strip()]
    if isinstance(val, str) and val.strip():
        return [s.strip().lower() for s in val.split(",") if s.strip()]
    return []


def strip_html(raw):
    if not raw:
        return ""
    return SPACE_RE.sub(" ", html.unescape(TAG_RE.sub(" ", raw))).strip()


def fetch_bytes(url):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept": "application/rss+xml, application/xml, text/xml, */*",
            "Accept-Language": "ja,en;q=0.8",
            "Accept-Encoding": "gzip, deflate",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read(4 * 1024 * 1024)
        enc = (resp.headers.get("Content-Encoding") or "").lower()
        if "gzip" in enc:
            raw = gzip.decompress(raw)
        elif "deflate" in enc:
            try:
                raw = zlib.decompress(raw)
            except zlib.error:
                raw = zlib.decompress(raw, -zlib.MAX_WBITS)
        return raw


def parse_rfc2822(raw):
    s = str(raw or "").strip()
    if not s:
        return datetime.datetime.now(datetime.timezone.utc).isoformat()
    try:
        dt = email.utils.parsedate_to_datetime(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc).isoformat()
    except Exception:
        return datetime.datetime.now(datetime.timezone.utc).isoformat()


def fetch_category(cat_key):
    url = f"https://news.yahoo.co.jp/rss/topics/{cat_key}.xml"
    raw_xml = fetch_bytes(url)
    root = ET.fromstring(raw_xml)
    cat_label = CATEGORIES.get(cat_key, cat_key)
    out = []
    for item in root.findall(".//item"):
        title = strip_html(item.findtext("title"))
        link = (item.findtext("link") or "").strip()
        desc = strip_html(item.findtext("description"))
        pub = parse_rfc2822(item.findtext("pubDate"))
        img = (item.findtext("image") or "").strip()
        if not title or not link:
            continue

        clean_link = link.split("?")[0]
        summary = f"[{cat_label}] {desc or title}"
        content_parts = ['<div class="yahoo-news-jp">']
        if img:
            content_parts.append(
                f'<p><img src="{html.escape(img)}" alt="{html.escape(title)}" '
                f'style="max-width:480px;width:100%;border-radius:6px;" /></p>'
            )
        content_parts.append(f"<p><strong>カテゴリ：</strong>{html.escape(cat_label)}</p>")
        if desc:
            content_parts.append(f"<p>{html.escape(desc)}</p>")
        content_parts.append(
            f'<p><a href="{html.escape(link)}" target="_blank" rel="noopener noreferrer">'
            f'Yahoo!ニュースで読む</a></p></div>'
        )

        entry = {
            "title": title,
            "summary": summary[:300],
            "content": "".join(content_parts),
            "content_type": "html",
            "render_type": "html",
            "source": f"Yahoo!ニュース ({cat_label})",
            "author": "Yahoo!ニュース",
            "from_url": link,
            "published_at": pub,
            "fingerprint": hashlib.sha256(f"yahoo_news_jp|{clean_link}".encode("utf-8")).hexdigest(),
        }
        if img:
            entry["media"] = [{"type": "image", "url": img}]
        out.append(entry)
    return out


def merge_round_robin(lists, max_items):
    merged = []
    seen = set()
    idx = 0
    while len(merged) < max_items:
        progressed = False
        for lst in lists:
            if idx < len(lst):
                progressed = True
                it = lst[idx]
                fp = it["fingerprint"]
                if fp not in seen:
                    seen.add(fp)
                    merged.append(it)
                    if len(merged) >= max_items:
                        break
        if not progressed:
            break
        idx += 1
    return merged


def run():
    inp = json.load(sys.stdin)
    task_id = str(inp.get("task_id") or "").strip()
    cfg = inp.get("config") or {}
    selected = as_list(cfg.get("category"))
    try:
        max_items = max(1, int(str(cfg.get("max_items") or "25")))
    except ValueError:
        max_items = 25

    if "all" in selected:
        target_cats = ["top-picks", "domestic", "world", "business", "it", "science", "entertainment", "sports"]
    else:
        target_cats = [c for c in selected if c in CATEGORIES]
    if not target_cats:
        target_cats = ["top-picks"]

    per_cat = [fetch_category(cat) for cat in target_cats]
    out = merge_round_robin(per_cat, max_items)

    if task_id == "test":
        if not out:
            raise RuntimeError("Yahoo!ニュース未获取到条目")
        print(json.dumps({"status": "ok", "message": f"Yahoo! News JP verified ({len(out)} articles)"}))
        return

    print(json.dumps({"status": "ok", "data": out}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        print(json.dumps({"status": "error", "message": str(exc)}, ensure_ascii=False))
