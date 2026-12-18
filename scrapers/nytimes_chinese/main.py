import datetime
import email.utils
import gzip
import hashlib
import html
import json
import re
import sys
import urllib.parse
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
RSS_URL = "https://cn.nytimes.com/rss/"
MOBILE_URL = "https://m.cn.nytimes.com/"
TAG_RE = re.compile(r"<[^>]+>")
SPACE_RE = re.compile(r"\s+")
IMG_RE = re.compile(r"<img[^>]+src=['\"]([^'\"]+)['\"]", re.I)


def as_bool(val, default=True):
    if isinstance(val, bool):
        return val
    if val is None or str(val).strip() == "":
        return default
    return str(val).strip().lower() in ("true", "1", "yes", "on")


def as_list(val):
    if isinstance(val, list):
        return [str(x).strip().lower() for x in val if str(x).strip() and str(x).strip().lower() != "all"]
    if isinstance(val, str) and val.strip() and val.strip().lower() != "all":
        return [s.strip().lower() for s in val.split(",") if s.strip() and s.strip().lower() != "all"]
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
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.7",
            "Accept-Encoding": "gzip, deflate",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read(8 * 1024 * 1024)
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


def normalize_link(raw_url, prefer_mobile):
    parsed = urllib.parse.urlparse(raw_url)
    query_pairs = [
        (k, v) for k, v in urllib.parse.parse_qsl(parsed.query)
        if not k.startswith("utm_")
    ]
    netloc = "m.cn.nytimes.com" if prefer_mobile else (parsed.netloc or "cn.nytimes.com")
    return urllib.parse.urlunparse((
        parsed.scheme or "https",
        netloc,
        parsed.path,
        parsed.params,
        urllib.parse.urlencode(query_pairs),
        "",
    ))


def matches_sections(raw_link, sections):
    if not sections:
        return True
    return any(f"/{sec}/" in raw_link for sec in sections)


def fetch_rss(sections, prefer_mobile, max_items):
    raw_xml = fetch_bytes(RSS_URL)
    root = ET.fromstring(raw_xml)
    out = []
    for item in root.findall(".//item"):
        title = strip_html(item.findtext("title"))
        raw_link = (item.findtext("link") or "").strip()
        if not title or not raw_link:
            continue
        if not matches_sections(raw_link, sections):
            continue

        link = normalize_link(raw_link, prefer_mobile)
        desc_html = (item.findtext("description") or "").strip()
        desc_text = strip_html(desc_html)
        cats = [strip_html(c.text) for c in item.findall("category") if (c.text or "").strip()]
        creator = ""
        for ch in item:
            if ch.tag.endswith("}creator") or ch.tag == "author":
                creator = strip_html(ch.text)
                if creator:
                    break
        pub = parse_rfc2822(item.findtext("pubDate"))
        guid = (item.findtext("guid") or link).strip()

        media = [
            {"type": "image", "url": u}
            for u in IMG_RE.findall(desc_html)[:3]
            if u.startswith(("http://", "https://"))
        ]
        cat_prefix = f"[{' · '.join(cats[:2])}] " if cats else ""
        summary = f"{cat_prefix}{desc_text}" if desc_text else title
        content = desc_html or f"<p>{html.escape(title)}</p>"
        if cats:
            content = f"<p><strong>栏目：</strong>{html.escape(' / '.join(cats))}</p>" + content
        content += f'<p><a href="{html.escape(link)}" target="_blank" rel="noopener noreferrer">阅读纽约时报中文网原文</a></p>'

        entry = {
            "title": title,
            "summary": summary[:300],
            "content": content,
            "content_type": "html",
            "render_type": "html",
            "source": "纽约时报中文网",
            "author": creator or "The New York Times",
            "from_url": link,
            "published_at": pub,
            "fingerprint": hashlib.sha256(f"nytimes_chinese|{guid}".encode("utf-8")).hexdigest(),
        }
        if media:
            entry["media"] = media
        out.append(entry)
        if max_items > 0 and len(out) >= max_items:
            break
    return out


def fetch_mobile_fallback(sections, prefer_mobile, max_items):
    page_html = fetch_bytes(MOBILE_URL).decode("utf-8", errors="replace")
    pattern = re.compile(
        r'<a[^>]+href="(https?://[^"]*cn\.nytimes\.com/[^"]+/202\d[^"]+)"[^>]*>(.*?)</a>',
        re.S,
    )
    seen = set()
    out = []
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    for raw_link, inner in pattern.finditer(page_html):
        if not matches_sections(raw_link, sections):
            continue
        title = strip_html(inner)
        if len(title) < 6:
            continue
        link = normalize_link(raw_link, prefer_mobile)
        if link in seen:
            continue
        seen.add(link)
        out.append({
            "title": title,
            "summary": title,
            "content": f'<p>{html.escape(title)}</p><p><a href="{html.escape(link)}" target="_blank" rel="noopener noreferrer">阅读纽约时报中文网原文</a></p>',
            "content_type": "html",
            "render_type": "html",
            "source": "纽约时报中文网",
            "author": "The New York Times",
            "from_url": link,
            "published_at": now_iso,
            "fingerprint": hashlib.sha256(f"nytimes_chinese|{link}".encode("utf-8")).hexdigest(),
        })
        if max_items > 0 and len(out) >= max_items:
            break
    return out


def run():
    inp = json.load(sys.stdin)
    task_id = str(inp.get("task_id") or "").strip()
    cfg = inp.get("config") or {}
    sections = as_list(cfg.get("section"))
    prefer_mobile = as_bool(cfg.get("prefer_mobile_link"), True)
    try:
        max_items = max(1, int(str(cfg.get("max_items") or "25")))
    except ValueError:
        max_items = 25

    items = fetch_rss(sections, prefer_mobile, max_items)
    if not items:
        items = fetch_mobile_fallback(sections, prefer_mobile, max_items)

    if task_id == "test":
        if not items:
            raise RuntimeError("纽约时报中文网未获取到文章")
        print(json.dumps({"status": "ok", "message": f"NYT Chinese verified ({len(items)} articles)"}))
        return

    print(json.dumps({"status": "ok", "data": items}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        print(json.dumps({"status": "error", "message": str(exc)}, ensure_ascii=False))
