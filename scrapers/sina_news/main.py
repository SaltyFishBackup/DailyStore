import datetime
import gzip
import hashlib
import html
import json
import sys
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

CHANNEL_LIDS = {
    "all": (2509, "全部要闻"),
    "china": (2510, "国内"),
    "world": (2511, "国际"),
    "sports": (2512, "体育"),
    "ent": (2513, "娱乐"),
    "military": (2514, "军事"),
    "tech": (2515, "科技"),
    "finance": (2516, "财经"),
    "society": (2669, "社会"),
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
            "Referer": "https://news.sina.com.cn/",
            "Accept": "application/json, text/plain, */*",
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


def norm_url(raw):
    u = str(raw or "").strip()
    if u.startswith("//"):
        return "https:" + u
    if u.startswith("http://"):
        return "https://" + u[len("http://"):]
    return u


def run():
    inp = json.load(sys.stdin)
    task_id = str(inp.get("task_id") or "").strip()
    cfg = inp.get("config") or {}
    channel = str(cfg.get("channel") or "all").strip().lower()
    proxy = str(cfg.get("proxy") or "").strip()
    try:
        max_items = max(1, min(100, int(str(cfg.get("max_items") or "25"))))
    except ValueError:
        max_items = 25

    lid, ch_label = CHANNEL_LIDS.get(channel, CHANNEL_LIDS["all"])
    url = f"https://feed.mix.sina.com.cn/api/roll/get?pageid=153&lid={lid}&k=&num={max_items}&page=1"
    opener = build_opener(proxy)
    res = fetch_json(opener, url)
    rows = (res.get("result") or {}).get("data") or []

    if task_id == "test":
        if not rows:
            raise RuntimeError("新浪新闻接口未返回条目")
        print(json.dumps({"status": "ok", "message": f"Sina News verified ({len(rows)} items)"}))
        return

    out = []
    for row in rows[:max_items]:
        title = str(row.get("title") or row.get("stitle") or "").strip()
        link = norm_url(row.get("url") or row.get("wapurl") or "")
        if not title or not link:
            continue

        intro = str(row.get("intro") or row.get("summary") or row.get("wapsummary") or "").strip()
        media_name = str(row.get("media_name") or row.get("author") or "新浪新闻").strip()
        keywords = str(row.get("keywords") or "").strip()
        oid = str(row.get("oid") or row.get("docid") or link).strip()

        ctime = row.get("ctime") or row.get("intime") or 0
        try:
            pub = datetime.datetime.fromtimestamp(int(ctime), tz=datetime.timezone.utc).isoformat()
        except Exception:
            pub = datetime.datetime.now(datetime.timezone.utc).isoformat()

        img_url = ""
        img_obj = row.get("img")
        if isinstance(img_obj, dict):
            img_url = norm_url(img_obj.get("u") or "")
        if not img_url and isinstance(row.get("images"), list) and row["images"]:
            first_img = row["images"][0]
            if isinstance(first_img, dict):
                img_url = norm_url(first_img.get("u") or "")

        summary = intro or title
        if keywords:
            summary = f"[{keywords}] {summary}"

        parts = ['<div class="sina-news-item">']
        if img_url:
            parts.append(
                f'<p><img src="{html.escape(img_url)}" alt="{html.escape(title)}" '
                f'style="max-width:600px;width:100%;border-radius:6px;" /></p>'
            )
        if keywords:
            parts.append(f'<p><strong>关键词：</strong>{html.escape(keywords)}</p>')
        if intro:
            parts.append(f"<p>{html.escape(intro)}</p>")
        parts.append(
            f'<p><a href="{html.escape(link)}" target="_blank" rel="noopener noreferrer">阅读新浪新闻原文</a></p></div>'
        )

        entry = {
            "title": title,
            "summary": summary[:300],
            "content": "".join(parts),
            "content_type": "html",
            "render_type": "html",
            "source": f"新浪新闻 ({ch_label})",
            "author": media_name,
            "from_url": link,
            "published_at": pub,
            "fingerprint": hashlib.sha256(f"sina_news|{oid}".encode("utf-8")).hexdigest(),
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
