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
HOT_BOARD_URL = "https://www.toutiao.com/hot-event/hot-board/?origin=toutiao_pc"

LABEL_NAMES = {
    "hot": "热",
    "new": "新",
    "boil": "沸",
    "boom": "爆",
    "refute": "辟谣",
}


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
            "Referer": "https://www.toutiao.com/",
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.7",
            "Accept-Encoding": "gzip, deflate",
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


def clean_toutiao_url(raw_url, cluster_id):
    u = str(raw_url or "").strip()
    if u:
        parsed = urllib.parse.urlparse(u)
        if parsed.scheme and parsed.netloc:
            return f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
    if cluster_id:
        return f"https://www.toutiao.com/trending/{cluster_id}/"
    return "https://www.toutiao.com/"


def run():
    inp = json.load(sys.stdin)
    task_id = str(inp.get("task_id") or "").strip()
    cfg = inp.get("config") or {}
    proxy = str(cfg.get("proxy") or "").strip()
    try:
        max_items = max(1, int(str(cfg.get("max_items") or "30")))
    except ValueError:
        max_items = 30

    opener = build_opener(proxy)
    res = fetch_json(opener, HOT_BOARD_URL)
    rows = res.get("data") or []

    if task_id == "test":
        if not rows:
            raise RuntimeError("今日头条热榜未返回条目")
        print(json.dumps({"status": "ok", "message": f"Toutiao Hot Board verified ({len(rows)} items)"}))
        return

    now_utc = datetime.datetime.now(datetime.timezone.utc)
    today_str = now_utc.astimezone(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y-%m-%d")
    pub_iso = now_utc.isoformat()

    out = []
    for idx, row in enumerate(rows[:max_items], start=1):
        title = str(row.get("Title") or "").strip()
        if not title:
            continue
        cluster_id = str(row.get("ClusterIdStr") or row.get("ClusterId") or idx).strip()
        link = clean_toutiao_url(row.get("Url"), cluster_id)
        hot_text = format_hot(row.get("HotValue"))
        label_raw = str(row.get("Label") or "").strip().lower()
        label_cn = LABEL_NAMES.get(label_raw, label_raw.upper() if label_raw else "")
        img_url = str((row.get("Image") or {}).get("url") or "").strip()

        badge_prefix = f"[{label_cn}] " if label_cn else ""
        full_title = f"#{idx} {badge_prefix}{title}"
        meta_parts = [f"排名: #{idx}"]
        if label_cn:
            meta_parts.append(f"状态: {label_cn}")
        if hot_text:
            meta_parts.append(f"热度: {hot_text}")
        summary = " | ".join(meta_parts)

        parts = ['<div class="toutiao-hot-item">']
        if img_url:
            parts.append(
                f'<p><img src="{html.escape(img_url)}" alt="{html.escape(title)}" '
                f'style="max-width:480px;width:100%;border-radius:6px;" /></p>'
            )
        parts.append(f"<p><strong>{html.escape(title)}</strong></p>")
        parts.append(f"<p>{html.escape(summary)}</p>")
        parts.append(
            f'<p><a href="{html.escape(link)}" target="_blank" rel="noopener noreferrer">'
            f'在今日头条查看详情</a></p></div>'
        )

        entry = {
            "title": full_title,
            "summary": summary[:300],
            "content": "".join(parts),
            "content_type": "html",
            "render_type": "html",
            "source": "今日头条热榜",
            "author": "今日头条",
            "from_url": link,
            "published_at": pub_iso,
            "fingerprint": hashlib.sha256(f"toutiao_hot|{today_str}|{cluster_id}".encode("utf-8")).hexdigest(),
        }
        if img_url:
            entry["media"] = [{"type": "image", "url": img_url}]
        out.append(entry)

    print(json.dumps({"status": "ok", "data": out}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        print(json.dumps({"status": "error", "message": str(exc)}, ensure_ascii=False))
