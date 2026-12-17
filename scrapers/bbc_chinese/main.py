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
PAGE_URL = "https://www.bbc.com/zhongwen/simp"
RSS_URL = "https://feeds.bbci.co.uk/zhongwen/simp/rss.xml"
NEXT_DATA_RE = re.compile(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', re.S)


def build_opener(proxy_url):
    handlers = []
    proxy_url = str(proxy_url or "").strip()
    if proxy_url:
        handlers.append(urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url}))
    return urllib.request.build_opener(*handlers)


def fetch_bytes(opener, url):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.7",
            "Accept-Encoding": "gzip, deflate",
        },
    )
    with opener.open(req, timeout=20) as resp:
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


def parse_iso_or_rfc2822(raw):
    s = str(raw or "").strip()
    if not s:
        return datetime.datetime.now(datetime.timezone.utc).isoformat()
    try:
        dt = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc).isoformat()
    except Exception:
        pass
    try:
        dt = email.utils.parsedate_to_datetime(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc).isoformat()
    except Exception:
        return datetime.datetime.now(datetime.timezone.utc).isoformat()


def normalize_bbc_image(raw_url):
    url = str(raw_url or "").strip()
    if not url:
        return ""
    return url.replace("{width}", "800")


def fetch_from_homepage(opener, max_items):
    raw_html = fetch_bytes(opener, PAGE_URL).decode("utf-8", errors="replace")
    m = NEXT_DATA_RE.search(raw_html)
    if not m:
        return []
    data = json.loads(m.group(1))
    curations = (
        data.get("props", {})
        .get("pageProps", {})
        .get("pageData", {})
        .get("curations", [])
    )

    out = []
    seen = set()
    for cur in curations:
        topic_fallback = str(cur.get("title") or "").strip()
        for s in cur.get("summaries") or []:
            link = str(s.get("link") or "").strip()
            title = str(s.get("title") or "").strip()
            if not link or not title:
                continue
            if link.startswith("/"):
                link = "https://www.bbc.com" + link
            uid = str(s.get("id") or link)
            if uid in seen:
                continue
            seen.add(uid)

            desc = str(s.get("description") or "").strip()
            img = normalize_bbc_image(s.get("imageUrl"))
            pub = parse_iso_or_rfc2822(s.get("lastPublished") or s.get("firstPublished"))
            topic = str((s.get("relatedTopic") or {}).get("topicName") or topic_fallback).strip()

            summary = f"[{topic}] {desc}" if topic and desc else (desc or title)
            content_parts = ['<div class="bbc-article">']
            if img:
                content_parts.append(
                    f'<p><img src="{html.escape(img)}" alt="{html.escape(title)}" '
                    f'style="max-width:640px;width:100%;border-radius:6px;" /></p>'
                )
            if topic:
                content_parts.append(f'<p><strong>栏目：</strong>{html.escape(topic)}</p>')
            if desc:
                content_parts.append(f"<p>{html.escape(desc)}</p>")
            content_parts.append(
                f'<p><a href="{html.escape(link)}" target="_blank" rel="noopener noreferrer">阅读 BBC 原文</a></p></div>'
            )

            entry = {
                "title": title,
                "summary": summary[:300],
                "content": "".join(content_parts),
                "content_type": "html",
                "render_type": "html",
                "source": "BBC 中文网",
                "author": "BBC News",
                "from_url": link,
                "published_at": pub,
                "fingerprint": hashlib.sha256(f"bbc_chinese|{uid}".encode("utf-8")).hexdigest(),
            }
            if img:
                entry["media"] = [{"type": "image", "url": img}]
            out.append(entry)
            if max_items > 0 and len(out) >= max_items:
                return out
    return out


def fetch_from_rss(opener, max_items):
    raw_xml = fetch_bytes(opener, RSS_URL)
    root = ET.fromstring(raw_xml)
    out = []
    for item in root.findall(".//item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        desc = (item.findtext("description") or "").strip()
        pub = parse_iso_or_rfc2822(item.findtext("pubDate"))
        guid = (item.findtext("guid") or link or title).strip()
        if not title or not link:
            continue
        out.append({
            "title": title,
            "summary": (desc or title)[:300],
            "content": f"<p>{html.escape(desc or title)}</p><p><a href=\"{html.escape(link)}\" target=\"_blank\" rel=\"noopener noreferrer\">阅读 BBC 原文</a></p>",
            "content_type": "html",
            "render_type": "html",
            "source": "BBC 中文网",
            "author": "BBC News",
            "from_url": link,
            "published_at": pub,
            "fingerprint": hashlib.sha256(f"bbc_chinese|{guid}".encode("utf-8")).hexdigest(),
        })
        if max_items > 0 and len(out) >= max_items:
            break
    return out


def run():
    inp = json.load(sys.stdin)
    task_id = str(inp.get("task_id") or "").strip()
    cfg = inp.get("config") or {}
    proxy = str(cfg.get("proxy") or "").strip()
    try:
        max_items = max(1, int(str(cfg.get("max_items") or "25")))
    except ValueError:
        max_items = 25

    opener = build_opener(proxy)
    items = fetch_from_homepage(opener, max_items)
    if not items:
        items = fetch_from_rss(opener, max_items)

    if task_id == "test":
        if not items:
            raise RuntimeError("BBC 中文网未解析到新闻条目")
        print(json.dumps({"status": "ok", "message": f"BBC Chinese verified ({len(items)} articles)"}))
        return

    print(json.dumps({"status": "ok", "data": items}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        print(json.dumps({"status": "error", "message": str(exc)}, ensure_ascii=False))
