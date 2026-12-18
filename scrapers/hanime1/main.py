import datetime
import gzip
import hashlib
import html
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import zlib


def _ensure_utf8_stdio():
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


_ensure_utf8_stdio()

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
BASE_URL = "https://hanime1.me"

SORT_MAP = {
    "latest": "最新上市",
    "upload": "最新上傳",
    "daily": "本日排行",
    "weekly": "本週排行",
    "monthly": "本月排行",
    "views": "觀看次數",
}

TAG_RE = re.compile(r"<[^>]+>")
SPACE_RE = re.compile(r"\s+")
CARD_RE = re.compile(
    r'<a[^>]+href="(https://hanime1\.me/watch\?v=(\d+))"[^>]*>(.*?)</a>',
    re.S,
)


def as_bool(val, default=True):
    if isinstance(val, bool):
        return val
    if val is None or str(val).strip() == "":
        return default
    return str(val).strip().lower() in ("true", "1", "yes", "on")


def as_list(val):
    if isinstance(val, list):
        return [str(x).strip() for x in val if str(x).strip() and str(x).strip() != "all"]
    if isinstance(val, str) and val.strip() and val.strip() != "all":
        return [s.strip() for s in val.split(",") if s.strip() and s.strip() != "all"]
    return []


def clean_text(raw):
    if not raw:
        return ""
    return SPACE_RE.sub(" ", html.unescape(TAG_RE.sub(" ", raw))).strip()


def decode_body(raw_bytes, encoding):
    enc = (encoding or "").lower()
    if "gzip" in enc:
        raw_bytes = gzip.decompress(raw_bytes)
    elif "deflate" in enc:
        try:
            raw_bytes = zlib.decompress(raw_bytes)
        except zlib.error:
            raw_bytes = zlib.decompress(raw_bytes, -zlib.MAX_WBITS)
    return raw_bytes.decode("utf-8", errors="replace")


def is_cloudflare_challenge(text, status=200):
    lower = text.lower()
    if "<title>just a moment...</title>" in lower or "checking your browser before accessing" in lower:
        return True
    if status in (403, 503) and (
        "cloudflare" in lower or "cf-turnstile" in lower or "__cf_chl_" in lower or "challenge-platform" in lower
    ):
        return True
    return False


def fetch_html(url, ua, cookie=""):
    headers = {
        "User-Agent": ua or DEFAULT_UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-TW,zh;q=0.9,zh-CN;q=0.8,ja;q=0.7,en;q=0.6",
        "Accept-Encoding": "gzip, deflate",
        "Referer": BASE_URL + "/",
    }
    if cookie:
        headers["Cookie"] = cookie
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            text = decode_body(resp.read(8 * 1024 * 1024), resp.headers.get("Content-Encoding"))
            if is_cloudflare_challenge(text, resp.status):
                raise RuntimeError(
                    "Hanime1.me returned a Cloudflare verification page. "
                    "Please check your system proxy or provide valid Cookie (cf_clearance) and matching User-Agent."
                )
            return text
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = decode_body(exc.read(512 * 1024), exc.headers.get("Content-Encoding"))
        except Exception:
            pass
        if is_cloudflare_challenge(body, exc.code) or exc.code in (403, 503):
            raise RuntimeError(
                f"Hanime1.me blocked request (HTTP {exc.code}, possible Cloudflare check). "
                "Check system proxy or configure a valid browser Cookie (cf_clearance) and matching User-Agent."
            ) from exc
        raise RuntimeError(f"Hanime1.me HTTP {exc.code} for {url}: {exc.reason}") from exc


def parse_search_cards(page_html, genre_label=""):
    items = []
    seen_ids = set()
    for match in CARD_RE.finditer(page_html):
        watch_url = html.unescape(match.group(1)).strip()
        vid = match.group(2).strip()
        if vid in seen_ids:
            continue
        inner = match.group(3)
        if "home-rows-videos-title" not in inner and "search-videos" not in inner:
            continue
        seen_ids.add(vid)

        title_m = re.search(r'class="home-rows-videos-title"[^>]*>(.*?)</div>', inner, re.S)
        title = clean_text(title_m.group(1)) if title_m else f"Hanime1 #{vid}"

        img_m = re.search(r'<img[^>]+src="([^"]+)"', inner)
        cover = html.unescape(img_m.group(1)).strip() if img_m else ""

        items.append({
            "id": vid,
            "url": watch_url,
            "title": title,
            "cover": cover,
            "genre": genre_label,
        })
    return items


def parse_watch_detail(watch_html):
    detail = {
        "title": "",
        "cover": "",
        "artist": "",
        "views": "",
        "date": "",
        "description": "",
        "tags": [],
    }

    title_m = re.search(r'<h3[^>]+id="shareBtn-title"[^>]*>(.*?)</h3>', watch_html, re.S)
    if title_m:
        detail["title"] = clean_text(title_m.group(1))

    og_m = re.search(r'<meta property="og:image" content="([^"]+)"', watch_html)
    if og_m:
        detail["cover"] = html.unescape(og_m.group(1)).strip()

    artist_m = re.search(r'id="video-artist-name"[^>]*>(.*?)</a>', watch_html, re.S)
    if not artist_m:
        artist_m = re.search(r'id="video-artist-name"[^>]*>(.*?)<', watch_html, re.S)
    if artist_m:
        detail["artist"] = clean_text(artist_m.group(1))

    dv_m = re.search(r"觀看次數：([^\s<]+).*?(\d{4}-\d{2}-\d{2})", watch_html, re.S)
    if dv_m:
        detail["views"] = clean_text(dv_m.group(1))
        detail["date"] = dv_m.group(2).strip()

    cap_m = re.search(r'class="video-caption-text[^"]*"[^>]*>(.*?)</div>', watch_html, re.S)
    if cap_m:
        detail["description"] = html.unescape(TAG_RE.sub("", cap_m.group(1))).strip()

    seen_tags = set()
    for tag_block in re.findall(r'<div class="single-video-tag"[^>]*>(.*?)</div>', watch_html, re.S):
        tag_text = re.sub(r"<span[^>]*>.*?</span>", "", tag_block, flags=re.S)
        tag_name = clean_text(tag_text)
        if tag_name and tag_name not in seen_tags:
            seen_tags.add(tag_name)
            detail["tags"].append(tag_name)

    return detail


def parse_published_at(date_str):
    if date_str:
        try:
            dt = datetime.datetime.strptime(date_str, "%Y-%m-%d").replace(
                tzinfo=datetime.timezone(datetime.timedelta(hours=8))
            )
            return dt.astimezone(datetime.timezone.utc).isoformat()
        except ValueError:
            pass
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def build_article_html(item, detail):
    title = detail.get("title") or item["title"]
    cover = detail.get("cover") or item.get("cover") or ""
    tags = detail.get("tags") or []
    genre = item.get("genre") or ""
    artist = detail.get("artist") or ""
    date = detail.get("date") or ""
    views = detail.get("views") or ""
    desc = detail.get("description") or ""

    parts = ['<div class="hanime1-entry">']
    if cover:
        parts.append(
            f'<p><img src="{html.escape(cover)}" alt="{html.escape(title)}" '
            f'style="max-width:480px;width:100%;border-radius:6px;" /></p>'
        )

    if tags:
        badges = "".join(
            f'<span style="display:inline-block;margin:2px 6px 2px 0;padding:2px 8px;'
            f'border-radius:999px;background:#f3f4f6;color:#111827;font-size:12px;">'
            f'{html.escape(tag)}</span>'
            for tag in tags
        )
        parts.append(f'<p><strong>标签：</strong>{badges}</p>')

    meta = []
    if genre:
        meta.append(f"分类：{genre}")
    if artist:
        meta.append(f"社团/作者：{artist}")
    if date:
        meta.append(f"发布日期：{date}")
    if views:
        meta.append(f"观看：{views}")
    if meta:
        parts.append(f'<p style="color:#4b5563;font-size:13px;">{html.escape(" | ".join(meta))}</p>')

    if desc:
        desc_html = "<br />".join(html.escape(line) for line in desc.splitlines())
        parts.append(f"<p>{desc_html}</p>")

    parts.append(
        f'<p><a href="{html.escape(item["url"])}" target="_blank" rel="noopener noreferrer">'
        f'在 Hanime1.me 查看</a></p>'
    )
    parts.append("</div>")
    return "".join(parts)


def build_search_url(genre, sort_key, query):
    params = {}
    if genre:
        params["genre"] = genre
    if sort_key in SORT_MAP:
        params["sort"] = SORT_MAP[sort_key]
    if query:
        params["query"] = query
    if not params:
        return f"{BASE_URL}/search"
    return f"{BASE_URL}/search?{urllib.parse.urlencode(params)}"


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
                if it["id"] not in seen:
                    seen.add(it["id"])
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

    ua = str(cfg.get("user_agent") or DEFAULT_UA).strip()
    cookie = str(cfg.get("cookie") or "").strip()
    genres = as_list(cfg.get("genre"))
    sort_key = str(cfg.get("sort") or "latest").strip().lower()
    query = str(cfg.get("query") or "").strip()
    fetch_detail = as_bool(cfg.get("fetch_detail"), True)
    try:
        max_items = max(1, int(str(cfg.get("max_items") or "20")))
    except ValueError:
        max_items = 20

    targets = genres if genres else [""]
    per_genre = []
    for g in targets:
        target_url = build_search_url(g, sort_key, query)
        search_html = fetch_html(target_url, ua, cookie)
        per_genre.append(parse_search_cards(search_html, g))

    cards = merge_round_robin(per_genre, max_items)

    if task_id == "test":
        if not cards:
            raise RuntimeError("Connected to Hanime1.me, but parsed 0 video cards.")
        print(json.dumps({"status": "ok", "message": f"Hanime1.me verified ({len(cards)} videos visible)"}))
        return

    out = []
    for item in cards:
        detail = {}
        if fetch_detail:
            try:
                watch_html = fetch_html(item["url"], ua, cookie)
                detail = parse_watch_detail(watch_html)
            except Exception:
                detail = {}

        title = detail.get("title") or item["title"]
        tags = detail.get("tags") or []
        artist = detail.get("artist") or ""
        date = detail.get("date") or ""
        cover = detail.get("cover") or item.get("cover") or ""

        summary_parts = []
        if tags:
            summary_parts.append("标签: " + ", ".join(tags))
        if artist:
            summary_parts.append("作者: " + artist)
        if date:
            summary_parts.append("日期: " + date)
        if detail.get("description"):
            summary_parts.append(clean_text(detail["description"])[:120])
        summary = " | ".join(summary_parts) if summary_parts else title

        entry = {
            "title": title,
            "summary": summary[:400],
            "content": build_article_html(item, detail),
            "content_type": "html",
            "render_type": "html",
            "source": "Hanime1.me",
            "author": artist or "Hanime1",
            "from_url": item["url"],
            "published_at": parse_published_at(date),
            "fingerprint": hashlib.sha256(f"hanime1|{item['id']}".encode("utf-8")).hexdigest(),
        }
        if cover:
            entry["media"] = [{"type": "image", "url": cover}]
        out.append(entry)

    print(json.dumps({"status": "ok", "data": out}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        print(json.dumps({"status": "error", "message": str(exc)}, ensure_ascii=False))
