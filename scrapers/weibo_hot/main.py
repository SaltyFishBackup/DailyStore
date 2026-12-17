import datetime
import gzip
import hashlib
import html
import json
import sys
import urllib.parse
import urllib.request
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
HOT_BAND_URL = "https://weibo.com/ajax/statuses/hot_band"
GUEST_FALLBACK_URL = (
    "https://api.weibo.cn/2/guest/page"
    "?containerid=106003type%3D25%26t%3D3%26disable_hot%3D1%26filter_type%3Drealtimehot"
)


def as_bool(val, default=False):
    if isinstance(val, bool):
        return val
    if val is None or str(val).strip() == "":
        return default
    return str(val).strip().lower() in ("true", "1", "yes", "on")


def build_opener(proxy_url):
    handlers = []
    proxy_url = str(proxy_url or "").strip()
    if proxy_url:
        handlers.append(urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url}))
    return urllib.request.build_opener(*handlers)


def fetch_json(opener, url):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Referer": "https://weibo.com/",
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.7",
            "Accept-Encoding": "gzip, deflate",
            "X-Requested-With": "XMLHttpRequest",
        },
    )
    with opener.open(req, timeout=20) as resp:
        raw = resp.read(4 * 1024 * 1024)
        enc = (resp.headers.get("Content-Encoding") or "").lower()
        if "gzip" in enc:
            raw = gzip.decompress(raw)
        elif "deflate" in enc:
            try:
                raw = zlib.decompress(raw)
            except zlib.error:
                raw = zlib.decompress(raw, -zlib.MAX_WBITS)
        return json.loads(raw.decode("utf-8", errors="replace"))


def format_hot(val):
    try:
        n = int(val or 0)
    except (TypeError, ValueError):
        return ""
    if n <= 0:
        return ""
    if n >= 10000:
        return f"{n / 10000:.1f}万"
    return str(n)


def build_item(rank, word, hot_val, category, badge, onboard_ts, today_str):
    query = urllib.parse.quote(f"#{word}#")
    link = f"https://s.weibo.com/weibo?q={query}"
    hot_text = format_hot(hot_val)
    prefix = f"#{rank} " if rank else ""
    badge_text = f"[{badge}] " if badge else ""
    title = f"{prefix}{badge_text}{word}".strip()

    meta_parts = []
    if badge:
        meta_parts.append(f"标识: {badge}")
    if category:
        meta_parts.append(f"分类: {category}")
    if hot_text:
        meta_parts.append(f"热度: {hot_text}")
    summary = " | ".join(meta_parts) if meta_parts else word

    if onboard_ts:
        try:
            pub = datetime.datetime.fromtimestamp(int(onboard_ts), tz=datetime.timezone.utc).isoformat()
        except Exception:
            pub = datetime.datetime.now(datetime.timezone.utc).isoformat()
    else:
        pub = datetime.datetime.now(datetime.timezone.utc).isoformat()

    content = (
        f'<div class="weibo-hot-item">'
        f'<p><strong>话题：</strong>{html.escape(word)}</p>'
        f'<p>{html.escape(summary)}</p>'
        f'<p><a href="{html.escape(link)}" target="_blank" rel="noopener noreferrer">在微博查看热搜话题</a></p>'
        f'</div>'
    )

    return {
        "title": title,
        "summary": summary[:300],
        "content": content,
        "content_type": "html",
        "render_type": "html",
        "source": "微博热搜",
        "author": "Weibo",
        "from_url": link,
        "published_at": pub,
        "fingerprint": hashlib.sha256(f"weibo_hot|{today_str}|{word}".encode("utf-8")).hexdigest(),
    }


def fetch_hot_band(opener, include_ads, max_items):
    data = fetch_json(opener, HOT_BAND_URL)
    band_list = (data.get("data") or {}).get("band_list") or []
    today_str = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y-%m-%d")
    out = []
    rank_idx = 0
    for row in band_list:
        if not include_ads and (row.get("is_ad") or row.get("ad_channel")):
            continue
        word = str(row.get("word") or row.get("note") or "").strip()
        if not word:
            continue
        rank_idx += 1
        rank = row.get("realpos") or row.get("rank") or rank_idx
        try:
            rank = int(rank)
            if row.get("rank") is not None and row.get("realpos") is None:
                rank += 1
        except (TypeError, ValueError):
            rank = rank_idx
        hot_val = row.get("raw_hot") or row.get("num") or 0
        category = str(row.get("category") or "").strip()
        badge = str(row.get("icon_desc") or row.get("label_name") or "").strip()
        onboard_ts = row.get("onboard_time") or 0
        out.append(build_item(rank, word, hot_val, category, badge, onboard_ts, today_str))
        if max_items > 0 and len(out) >= max_items:
            break
    return out


def fetch_guest_fallback(opener, include_ads, max_items):
    data = fetch_json(opener, GUEST_FALLBACK_URL)
    cards = data.get("cards") or []
    today_str = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y-%m-%d")
    out = []
    rank = 0
    for card in cards:
        for row in card.get("card_group") or []:
            desc = str(row.get("desc") or "").strip()
            if not desc:
                continue
            if not include_ads and row.get("promotion"):
                continue
            rank += 1
            hot_val = row.get("desc_extr") or ""
            out.append(build_item(rank, desc, 0, "", str(hot_val).strip(), 0, today_str))
            if max_items > 0 and len(out) >= max_items:
                return out
    return out


def run():
    inp = json.load(sys.stdin)
    task_id = str(inp.get("task_id") or "").strip()
    cfg = inp.get("config") or {}
    include_ads = as_bool(cfg.get("include_ads"), False)
    proxy = str(cfg.get("proxy") or "").strip()
    try:
        max_items = max(1, int(str(cfg.get("max_items") or "30")))
    except ValueError:
        max_items = 30

    opener = build_opener(proxy)
    items = []
    try:
        items = fetch_hot_band(opener, include_ads, max_items)
    except Exception:
        items = []
    if not items:
        items = fetch_guest_fallback(opener, include_ads, max_items)

    if task_id == "test":
        if not items:
            raise RuntimeError("微博热搜未获取到词条")
        print(json.dumps({"status": "ok", "message": f"Weibo Hot Search verified ({len(items)} items)"}))
        return

    print(json.dumps({"status": "ok", "data": items}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        print(json.dumps({"status": "error", "message": str(exc)}, ensure_ascii=False))
