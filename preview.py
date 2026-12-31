"""Önizleme: gönderideki medyayı indirmeden listeler."""
import html, json, math, re
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

import yt_dlp
import pinterest

MEDIA = ("twimg.com", "pinimg.com")


def open_media(url: str):
    class Guard(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            if not pinterest.allowed(newurl, MEDIA):
                raise ValueError("izinsiz yönlendirme")
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    if not pinterest.allowed(url, MEDIA):
        raise ValueError("izinsiz adres")
    return build_opener(Guard).open(Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=30)


def token(tid: str) -> str:
    # X'in gömme betiğindeki hesap: (id / 1e15 * pi), 36 tabanında, sıfırlar ve nokta atılır
    value = int(tid) / 1e15 * math.pi
    whole, frac = int(value), value - int(value)
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    head = ""
    while whole:
        whole, r = divmod(whole, 36)
        head = digits[r] + head
    tail = ""
    for _ in range(10):
        frac *= 36
        tail += digits[int(frac)]
        frac -= int(frac)
    return (head + tail).replace("0", "")


def tweet(tid: str) -> dict:
    # Gömülü gönderilerin kullandığı herkese açık veri (resmi API değil)
    url = f"https://cdn.syndication.twimg.com/tweet-result?id={tid}&token={token(tid)}&lang=tr"
    with build_opener().open(Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=20) as r:
        return json.load(r)


def x_items(data: dict) -> list:
    items = []
    for m in data.get("mediaDetails") or []:
        thumb = m["media_url_https"]
        if m["type"] == "photo":
            ext = thumb.rsplit(".", 1)[-1]
            items.append({"type": "photo", "thumb": thumb + "?name=small",
                          "url": thumb + "?name=orig", "ext": ext})
        else:
            mp4 = [v for v in m["video_info"]["variants"] if v.get("content_type") == "video/mp4"]
            if mp4:
                best = max(mp4, key=lambda v: v.get("bitrate", 0))
                items.append({"type": "video", "thumb": thumb, "url": best["url"], "ext": "mp4"})
    return items


def build(link: str) -> dict:
    u = urlparse(link)
    host = (u.hostname or "").lower()
    found = re.search(r"/status/(\d+)", u.path)
    if found and pinterest.allowed(link, ("x.com", "twitter.com")):
        data = tweet(found.group(1))
        items = x_items(data)
        if any(i["type"] == "photo" for i in items):
            return {"author": "@" + data.get("user", {}).get("screen_name", ""),
                    "title": data.get("text", "")[:120], "items": items}
    # yalnız video olan gönderiler ve diğer siteler: yt-dlp (kalite / ses seçimi korunur)
    try:
        with yt_dlp.YoutubeDL({"quiet": True, "noplaylist": True, "no_warnings": True}) as ydl:
            info = ydl.extract_info(link, download=False)
        return {"author": info.get("uploader") or host, "title": (info.get("title") or "")[:120],
                "items": [{"type": "video", "thumb": info.get("thumbnail") or "", "url": None}]}
    except Exception:
        if not pinterest.allowed(link, pinterest.PAGES):
            raise
    page = pinterest.fetch(link, pinterest.PAGES).decode("utf-8", "ignore")
    tag = next(t for t in re.findall(r"<meta[^>]+>", page) if '"og:image"' in t)
    image = html.unescape(re.search(r'content="([^"]+)"', tag).group(1))
    ext = image.rsplit(".", 1)[-1][:4]
    return {"author": "Pinterest", "title": "",
            "items": [{"type": "photo", "thumb": image, "url": image, "ext": ext}]}
