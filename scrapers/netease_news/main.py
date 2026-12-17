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

CHANNELS = {
    "headline": ("BBM54PGAwangning", "要闻"),
    "finance": ("BA8EE5GMwangning", "财经"),
    "tech": ("BA8D4A3Rwangning", "科技"),
    "military": ("BAI67OGGwangning", "军事"),
    "sports": ("BA8E6OEOwangning", "体育"),
    "ent": ("BA10TA81wangning", "娱乐"),
}

PC_YAOWEN_URL = "https://temp.163.com/special/00804KVA/cm_yaowen20200213.js"


def build_opener(proxy_url):
    handlers = []
    proxy_url = str(proxy_url or "").strip()
    if proxy_url:
        handlers.append(urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url}))
    return urllib.request.build_opener(*handlers)


def fetch_raw(opener, url, referer="https://news.163.com/"):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Referer": referer,
            "Accept": "*/*",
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
        return raw


def norm_url(raw):
    u = str(raw or "").strip()
    if u.startswith("//"):
        return "https:" + u
    if u.startswith("http://"):
        return "https://" + u[len("http://"):]
    return u


def parse_cn_time(raw):
    s = str(raw or "").strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%m/%d/%Y %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            dt = datetime.datetime.strptime(s, fmt).replace(
                tzinfo=datetime.timezone(datetime.timedelta(hours=8))
            )
            return dt.astimezone(datetime.timezone.utc).isoformat()
        except ValueError:
            continue
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def fetch_3g_channel(opener, cid, ch_label, max_items):
    count = max(10, min(40, max_items))
    url = f"https://3g.163.com/touch/reconstruct/article/list/{cid}/0-{count}.html"
    txt = fetch_raw(opener, url, "https://3g.163.com/").decode("utf-8", errors="replace")
    start = txt.find("{")
    end = txt.rfind("}")
    if start < 0 or end <= start:
        return []
    obj = json.loads(txt[start:end + 1])
    rows = obj.get(cid) or []

    out = []
    for row in rows:
        title = str(row.get("title") or "").strip()
        link = norm_url(row.get("url") or "")
        if not title or not link:
            continue
        if not link.startswith("http"):
            docid = str(row.get("docid") or "").strip()
            if not docid:
                continue
            link = f"https://www.163.com/dy/article/{docid}.html"

        digest = str(row.get("digest") or "").strip()
        source_author = str(row.get("source") or "网易新闻").strip()
        img = norm_url(row.get("imgsrc") or "")
        ptime = parse_cn_time(row.get("ptime"))
        docid = str(row.get("docid") or link).strip()

        parts = ['<div class="netease-news-item">']
        if img:
            parts.append(
                f'<p><img src="{html.escape(img)}" alt="{html.escape(title)}" '
                f'style="max-width:600px;width:100%;border-radius:6px;" /></p>'
            )
        if digest:
            parts.append(f"<p>{html.escape(digest)}</p>")
        parts.append(
            f'<p><a href="{html.escape(link)}" target="_blank" rel="noopener noreferrer">'
            f'阅读网易新闻原文</a></p></div>'
        )

        entry = {
            "title": title,
            "summary": (digest or title)[:300],
            "content": "".join(parts),
            "content_type": "html",
            "render_type": "html",
            "source": f"网易新闻 ({ch_label})",
            "author": source_author,
            "from_url": link,
            "published_at": ptime,
            "fingerprint": hashlib.sha256(f"netease_news|{docid}".encode("utf-8")).hexdigest(),
        }
        if img:
            entry["media"] = [{"type": "image", "url": img}]
        out.append(entry)
        if len(out) >= max_items:
            break
    return out


def fetch_pc_fallback(opener, max_items):
    txt = fetch_raw(opener, PC_YAOWEN_URL).decode("gb18030", errors="replace")
    start = txt.find("[")
    end = txt.rfind("]")
    if start < 0 or end <= start:
        return []
    rows = json.loads(txt[start:end + 1])
    out = []
    for row in rows[:max_items]:
        title = str(row.get("title") or "").strip()
        link = norm_url(row.get("docurl") or "")
        if not title or not link:
            continue
        digest = str(row.get("digest") or "").strip()
        img = norm_url(row.get("imgurl") or "")
        source_author = str(row.get("source") or "网易新闻").strip()
        ptime = parse_cn_time(row.get("time"))
        parts = ['<div class="netease-news-item">']
        if img:
            parts.append(
                f'<p><img src="{html.escape(img)}" alt="{html.escape(title)}" '
                f'style="max-width:600px;width:100%;border-radius:6px;" /></p>'
            )
        if digest:
            parts.append(f"<p>{html.escape(digest)}</p>")
        parts.append(
            f'<p><a href="{html.escape(link)}" target="_blank" rel="noopener noreferrer">阅读网易新闻原文</a></p></div>'
        )
        entry = {
            "title": title,
            "summary": (digest or title)[:300],
            "content": "".join(parts),
            "content_type": "html",
            "render_type": "html",
            "source": "网易新闻 (要闻)",
            "author": source_author,
            "from_url": link,
            "published_at": ptime,
            "fingerprint": hashlib.sha256(f"netease_news|{link}".encode("utf-8")).hexdigest(),
        }
        if img:
            entry["media"] = [{"type": "image", "url": img}]
        out.append(entry)
    return out


def run():
    inp = json.load(sys.stdin)
    task_id = str(inp.get("task_id") or "").strip()
    cfg = inp.get("config") or {}
    channel = str(cfg.get("channel") or "headline").strip().lower()
    proxy = str(cfg.get("proxy") or "").strip()
    try:
        max_items = max(1, int(str(cfg.get("max_items") or "25")))
    except ValueError:
        max_items = 25

    cid, ch_label = CHANNELS.get(channel, CHANNELS["headline"])
    opener = build_opener(proxy)
    items = fetch_3g_channel(opener, cid, ch_label, max_items)
    if not items and channel == "headline":
        items = fetch_pc_fallback(opener, max_items)

    if task_id == "test":
        if not items:
            raise RuntimeError("网易新闻未获取到文章")
        print(json.dumps({"status": "ok", "message": f"NetEase News verified ({len(items)} items)"}))
        return

    print(json.dumps({"status": "ok", "data": items}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        print(json.dumps({"status": "error", "message": str(exc)}, ensure_ascii=False))
