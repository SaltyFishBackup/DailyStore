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
DEFAULT_BASE = "https://javdb.com"

CATEGORY_PATHS = {
    "daily_censored": "/rankings/movies?p=daily&t=censored",
    "weekly_censored": "/rankings/movies?p=weekly&t=censored",
    "monthly_censored": "/rankings/movies?p=monthly&t=censored",
    "daily_uncensored": "/rankings/movies?p=daily&t=uncensored",
    "weekly_uncensored": "/rankings/movies?p=weekly&t=uncensored",
    "monthly_uncensored": "/rankings/movies?p=monthly&t=uncensored",
    "latest_censored": "/",
    "latest_uncensored": "/uncensored",
}

TAG_RE = re.compile(r"<[^>]+>")
SPACE_RE = re.compile(r"\s+")
BLOCK_RE = re.compile(
    r'<div class="item">\s*<a href="(/v/[^"]+)"[^>]*class="box"[^>]*title="([^"]*)"[^>]*>(.*?)</a>\s*</div>',
    re.S,
)
PANEL_BLOCK_RE = re.compile(
    r'<div class="panel-block[^"]*">\s*<strong>(.*?)</strong>\s*(?:&nbsp;|\s)*<span class="value">(.*?)</span>\s*</div>',
    re.S,
)


def as_bool(val, default=True):
    if isinstance(val, bool):
        return val
    if val is None or str(val).strip() == "":
        return default
    return str(val).strip().lower() in ("true", "1", "yes", "on")


def as_list(val, default):
    if isinstance(val, list):
        items = [str(x).strip() for x in val if str(x).strip()]
        return items or list(default)
    if isinstance(val, str) and val.strip():
        return [s.strip() for s in val.split(",") if s.strip()]
    return list(default)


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


def fetch_html(url, ua, cookie=""):
    headers = {
        "User-Agent": ua or DEFAULT_UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,ja;q=0.8,en;q=0.7",
        "Accept-Encoding": "gzip, deflate",
        "Cookie": f"over18=1; {cookie}".strip("; ") if cookie else "over18=1",
    }
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            text = decode_body(resp.read(8 * 1024 * 1024), resp.headers.get("Content-Encoding"))
            if "cf-turnstile" in text or "Just a moment..." in text:
                raise RuntimeError("JavDB returned an anti-bot/Cloudflare challenge page; check system proxy or provide Cookie/User-Agent.")
            return text
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"JavDB HTTP {exc.code} for {url}: {exc.reason}") from exc


def parse_list_items(page_html, base_url):
    items = []
    for match in BLOCK_RE.finditer(page_html):
        rel_href = match.group(1).strip()
        attr_title = html.unescape(match.group(2)).strip()
        inner = match.group(3)

        cover_m = re.search(r'<img[^>]+src="([^"]+)"', inner)
        cover = html.unescape(cover_m.group(1)).strip() if cover_m else ""
        if cover.startswith("//"):
            cover = "https:" + cover

        code_m = re.search(r'<div class="video-title">\s*<strong>(.*?)</strong>(.*?)</div>', inner, re.S)
        code = clean_text(code_m.group(1)) if code_m else ""
        body_title = clean_text(code_m.group(2)) if code_m else attr_title
        full_title = f"{code} {body_title}".strip() if code else body_title

        score_m = re.search(r'<div class="score">(.*?)</div>', inner, re.S)
        score = clean_text(score_m.group(1)) if score_m else ""

        meta_m = re.search(r'<div class="meta">(.*?)</div>', inner, re.S)
        release_date = clean_text(meta_m.group(1)) if meta_m else ""

        list_tags = [
            clean_text(t)
            for t in re.findall(r'<span class="tag[^"]*">(.*?)</span>', inner, re.S)
            if clean_text(t)
        ]

        items.append({
            "code": code,
            "title": full_title,
            "url": urllib.parse.urljoin(base_url, rel_href),
            "cover": cover,
            "score": score,
            "release_date": release_date,
            "list_tags": list_tags,
        })
    return items


def parse_detail(detail_html):
    info = {
        "code": "",
        "release_date": "",
        "duration": "",
        "director": "",
        "maker": "",
        "series": "",
        "score": "",
        "tags": [],
        "actors": [],
        "cover": "",
        "title": "",
        "magnet_count": 0,
    }

    h2_m = re.search(r'<h2 class="title[^"]*">(.*?)</h2>', detail_html, re.S)
    if h2_m:
        info["title"] = clean_text(h2_m.group(1))

    cover_m = re.search(r'<img[^>]+class="[^"]*video-cover[^"]*"[^>]*src="([^"]+)"', detail_html)
    if cover_m:
        cover = html.unescape(cover_m.group(1)).strip()
        if cover.startswith("//"):
            cover = "https:" + cover
        info["cover"] = cover

    panel_start = detail_html.find("movie-panel-info")
    panel_html = detail_html[panel_start:panel_start + 16000] if panel_start >= 0 else detail_html

    for label_raw, val_raw in PANEL_BLOCK_RE.findall(panel_html):
        label = clean_text(label_raw).rstrip(":：")
        if label in ("番號", "番号", "ID"):
            info["code"] = clean_text(val_raw)
        elif label in ("日期", "Released Date"):
            info["release_date"] = clean_text(val_raw)
        elif label in ("時長", "时长", "Duration"):
            info["duration"] = clean_text(val_raw)
        elif label in ("導演", "导演", "Director"):
            info["director"] = clean_text(val_raw)
        elif label in ("片商", "Maker"):
            info["maker"] = clean_text(val_raw)
        elif label in ("系列", "Series"):
            info["series"] = clean_text(val_raw)
        elif label in ("評分", "评分", "Rating"):
            info["score"] = clean_text(val_raw)
        elif label in ("類別", "类别", "Tags"):
            tags = [clean_text(t) for t in re.findall(r"<a[^>]*>(.*?)</a>", val_raw, re.S)]
            info["tags"] = [t for t in tags if t]
        elif label in ("演員", "演员", "Actor(s)"):
            actors = [clean_text(a) for a in re.findall(r"<a[^>]*>(.*?)</a>", val_raw, re.S)]
            info["actors"] = [a for a in actors if a]

    info["magnet_count"] = len(re.findall(r'class="magnet-name', detail_html))
    return info


def parse_published_at(date_str):
    date_str = (date_str or "").strip()
    m = re.search(r"(\d{4}-\d{2}-\d{2})", date_str)
    if m:
        try:
            dt = datetime.datetime.strptime(m.group(1), "%Y-%m-%d").replace(
                tzinfo=datetime.timezone(datetime.timedelta(hours=9))
            )
            return dt.astimezone(datetime.timezone.utc).isoformat()
        except ValueError:
            pass
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def build_article_html(item, detail):
    cover = detail.get("cover") or item.get("cover") or ""
    tags = detail.get("tags") or item.get("list_tags") or []
    actors = detail.get("actors") or []
    code = detail.get("code") or item.get("code") or ""
    release_date = detail.get("release_date") or item.get("release_date") or ""
    duration = detail.get("duration") or ""
    maker = detail.get("maker") or ""
    series = detail.get("series") or ""
    director = detail.get("director") or ""
    score = detail.get("score") or item.get("score") or ""
    magnet_count = detail.get("magnet_count") or 0

    parts = ['<div class="javdb-entry">']
    if cover:
        parts.append(
            f'<p><img src="{html.escape(cover)}" alt="{html.escape(item["title"])}" '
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

    rows = []
    if code:
        rows.append(("番号", code))
    if actors:
        rows.append(("演员", " / ".join(actors)))
    if maker:
        rows.append(("片商", maker))
    if series:
        rows.append(("系列", series))
    if director:
        rows.append(("导演", director))
    if duration:
        rows.append(("时长", duration))
    if release_date:
        rows.append(("发行日期", release_date))
    if score:
        rows.append(("评分", score))
    if magnet_count:
        rows.append(("磁链数", str(magnet_count)))

    if rows:
        parts.append('<ul style="padding-left:18px;line-height:1.7;">')
        for label, value in rows:
            parts.append(f"<li><strong>{html.escape(label)}：</strong>{html.escape(value)}</li>")
        parts.append("</ul>")

    parts.append(
        f'<p><a href="{html.escape(item["url"])}" target="_blank" rel="noopener noreferrer">'
        f'在 JavDB 查看详情</a></p>'
    )
    parts.append("</div>")
    return "".join(parts)


def resolve_target_urls(cfg):
    base_url = str(cfg.get("base_url") or DEFAULT_BASE).strip().rstrip("/")
    categories = as_list(cfg.get("category"), ["daily_censored"])
    custom_url = str(cfg.get("custom_url") or "").strip()

    urls = []
    for cat in categories:
        if cat == "custom_url":
            if custom_url:
                urls.append(custom_url)
        elif cat in CATEGORY_PATHS:
            urls.append(base_url + CATEGORY_PATHS[cat])

    if not urls:
        urls.append(base_url + CATEGORY_PATHS["daily_censored"])
    return urls, base_url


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
                key = it.get("code") or it["url"]
                if key not in seen:
                    seen.add(key)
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
    fetch_detail = as_bool(cfg.get("fetch_detail"), True)
    try:
        max_items = max(1, int(str(cfg.get("max_items") or "20")))
    except ValueError:
        max_items = 20

    target_urls, base_url = resolve_target_urls(cfg)
    per_list = []
    for url in target_urls:
        list_html = fetch_html(url, ua, cookie)
        per_list.append(parse_list_items(list_html, base_url))

    items = merge_round_robin(per_list, max_items)

    if task_id == "test":
        if not items:
            raise RuntimeError(f"Connected to {target_urls[0]}, but parsed 0 movie items.")
        print(json.dumps({"status": "ok", "message": f"JavDB verified ({len(items)} items visible)"}))
        return

    out = []
    for item in items:
        detail = {}
        if fetch_detail:
            try:
                detail_html = fetch_html(item["url"], ua, cookie)
                detail = parse_detail(detail_html)
            except Exception:
                detail = {}

        title = detail.get("title") or item["title"]
        tags = []
        seen_tags = set()
        for t in (detail.get("tags") or []) + (item.get("list_tags") or []):
            if t and t not in seen_tags:
                seen_tags.add(t)
                tags.append(t)
        detail["tags"] = tags

        actors = detail.get("actors") or []
        maker = detail.get("maker") or ""
        duration = detail.get("duration") or ""
        release_date = detail.get("release_date") or item.get("release_date") or ""
        cover = detail.get("cover") or item.get("cover") or ""

        summary_parts = []
        if tags:
            summary_parts.append("标签: " + ", ".join(tags))
        if actors:
            summary_parts.append("演员: " + ", ".join(actors[:5]))
        if maker:
            summary_parts.append("片商: " + maker)
        if duration:
            summary_parts.append("时长: " + duration)
        if release_date:
            summary_parts.append("日期: " + release_date)
        summary = " | ".join(summary_parts) if summary_parts else title

        author = ", ".join(actors[:3]) if actors else (maker or "JavDB")
        fp_key = f"javdb|{detail.get('code') or item['url']}"
        entry = {
            "title": title,
            "summary": summary[:400],
            "content": build_article_html(item, detail),
            "content_type": "html",
            "render_type": "html",
            "source": f"JavDB ({maker})" if maker else "JavDB",
            "author": author,
            "from_url": item["url"],
            "published_at": parse_published_at(release_date),
            "fingerprint": hashlib.sha256(fp_key.encode("utf-8")).hexdigest(),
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
