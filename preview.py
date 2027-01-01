"""Önizleme: gönderideki medyayı indirmeden listeler."""
import html, json, math, re, time
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

import yt_dlp
from yt_dlp.extractor.tiktok import TikTokIE
from yt_dlp.networking import HEADRequest
import pinterest

MEDIA = ("twimg.com", "pinimg.com", "cdninstagram.com", "fbcdn.net",
         "tiktokcdn.com", "tiktokcdn-us.com", "tiktokcdn-eu.com")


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


def fx_tweet(tid: str) -> dict:
    # Yedek kaynak: FxTwitter (üçüncü taraf, açık API)
    req = Request(f"https://api.fxtwitter.com/status/{tid}", headers={"User-Agent": "MangekyoDownloader/1.0"})
    with build_opener().open(req, timeout=20) as r:
        t = json.load(r)["tweet"]
    items = []
    for m in (t.get("media") or {}).get("all") or []:
        if m["type"] == "photo":
            base = m["url"].split("?")[0]
            items.append({"type": "photo", "thumb": base + "?name=small",
                          "url": base + "?name=orig", "ext": base.rsplit(".", 1)[-1]})
        elif m["type"] in ("video", "gif"):
            items.append({"type": "video", "thumb": m.get("thumbnail_url", ""), "url": m["url"], "ext": "mp4"})
    return {"author": "@" + t["author"]["screen_name"], "title": t.get("text", "")[:120], "items": items}


def x_post(tid: str) -> dict:
    try:
        data = tweet(tid)
        post = {"author": "@" + data.get("user", {}).get("screen_name", ""),
                "title": data.get("text", "")[:120], "items": x_items(data)}
        if post["items"]:
            return post
    except Exception as e:
        print("X gömme verisi alınamadı:", type(e).__name__, getattr(e, "code", ""))
    return fx_tweet(tid)


def retry(action, on_retry=lambda: None):
    """YouTube'un ara sıra verdiği bot kontrolünde birkaç saniye bekleyip yeniden dener."""
    for wait in (3, 8):
        try:
            return action()
        except Exception as e:
            if "not a bot" not in str(e):
                raise
            print("bot kontrolü, yeniden denenecek", flush=True)
            on_retry()
            time.sleep(wait)
    return action()


def instagram_cover(link: str) -> dict:
    # Herkese açık sayfanın paylaşım görseli: yalnızca kapak fotoğrafı gelir
    page = pinterest.fetch_as(link, ("instagram.com",), "facebookexternalhit/1.1").decode("utf-8", "ignore")
    tag = next(t for t in re.findall(r"<meta[^>]+>", page) if '"og:image"' in t)
    image = html.unescape(re.search(r'content="([^"]+)"', tag).group(1))
    return {"author": "Instagram", "title": "Yalnızca kapak fotoğrafı indirilebiliyor.",
            "items": [{"type": "photo", "thumb": image, "url": image, "ext": "jpg", "proxy": True}]}


def find_key(data, key):
    """İç içe yapıda anahtarı arar; içine gömülü JSON metinlerini de açar."""
    if isinstance(data, str) and key in data and data.startswith("{"):
        data = json.loads(data)
    if isinstance(data, dict):
        if key in data:
            return data[key]
        data = list(data.values())
    if isinstance(data, list):
        for value in data:
            found = find_key(value, key)
            if found is not None:
                return found


def embed_media(page: str):
    # Veri sayfada ya doğrudan ya da "contextJSON" metni içinde durur
    for match in re.finditer(r'"contextJSON"\s*:\s*|"shortcode_media"\s*:\s*', page):
        try:
            value = json.JSONDecoder().raw_decode(page, match.end())[0]
            media = value if "shortcode_media" in match.group() else find_key(value, "shortcode_media")
        except ValueError:
            continue
        if media:
            return media


def instagram_post(code: str) -> dict:
    url = f"https://www.instagram.com/p/{code}/embed/captioned/"
    page = pinterest.fetch_as(url, ("instagram.com",), "curl/8.5.0").decode("utf-8", "ignore")
    media = embed_media(page)
    if not media:
        raise ValueError("gömme verisi bulunamadı")
    nodes = [e["node"] for e in (media.get("edge_sidecar_to_children") or {}).get("edges", [])] or [media]
    items = []
    for node in nodes:
        video = node.get("is_video")
        source = node.get("video_url") if video else node.get("display_url")
        if source:
            items.append({"type": "video" if video else "photo", "thumb": node["display_url"],
                          "url": source, "ext": "mp4" if video else "jpg", "proxy": True})
    return {"author": "@" + (media.get("owner") or {}).get("username", "instagram"),
            "title": "", "items": items}


def pin_carousel(page: str) -> list:
    """Çok görselli pinler: her yuvanın en büyük boyutunu alır."""
    items = []
    match = re.search(r'"carouselData"\s*:\s*(?=\{)', page)
    if not match:
        return items
    data = json.JSONDecoder().raw_decode(page, match.end())[0]
    for slot in data.get("carouselSlots") or []:
        sizes = [v for k, v in slot.items() if k.startswith("images_") and v]
        if sizes:
            image = max(sizes, key=lambda v: v.get("width", 0))["url"]
            items.append({"type": "photo", "url": image, "ext": image.rsplit(".", 1)[-1],
                          "thumb": (slot.get("images_474x") or {}).get("url", image)})
    return items


def tiktok_photos(data: dict) -> list:
    items = []
    for image in (data.get("imagePost") or {}).get("images") or []:
        urls = (image.get("imageURL") or {}).get("urlList") or []
        if urls:
            items.append({"type": "photo", "thumb": urls[0], "url": urls[0], "ext": "jpg", "proxy": True})
    return items


def tiktok_post(link: str):
    """Kaydırmalı fotoğraf gönderisi; video gönderilerinde None döner."""
    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True}) as ydl:
        if not re.search(r"/(video|photo)/\d+", urlparse(link).path):
            # vm./vt./t/ kısa bağlantıları: gerçek adresi bul
            request = HEADRequest(link, headers={"User-Agent": "facebookexternalhit/1.1"})
            link = ydl.urlopen(request).url
        found = re.search(r"/(?:video|photo)/(\d+)", urlparse(link).path)
        if not found or not pinterest.allowed(link, ("tiktok.com",)):
            return None
        pid = found.group(1)
        # yt-dlp /photo/ adresini tanımıyor; aynı veri /video/ adresinden okunuyor.
        # Dahili bir yt-dlp metodu: yt-dlp güncellemesinde bozulursa ilk buraya bak.
        ie = TikTokIE(ydl)
        data, status = ie._extract_web_data_and_status(f"https://www.tiktok.com/@_/video/{pid}", pid)
    items = tiktok_photos(data or {})
    if not items:
        if "/photo/" in link:
            raise ValueError(f"fotoğraflar alınamadı (durum {status})")
        return None
    author = (data.get("author") or {}).get("uniqueId")
    return {"author": "@" + author if author else "TikTok",
            "title": (data.get("desc") or "")[:120], "items": items}


def build(link: str) -> dict:
    u = urlparse(link)
    host = (u.hostname or "").lower()
    found = re.search(r"/status/(\d+)", u.path)
    if found and pinterest.allowed(link, ("x.com", "twitter.com")):
        try:
            post = x_post(found.group(1))
            # tek video ise yt-dlp yolu kalsın (kalite / ses seçimi)
            if len(post["items"]) > 1 or any(i["type"] == "photo" for i in post["items"]):
                return post
        except Exception as e:
            print("FxTwitter verisi alınamadı:", type(e).__name__, getattr(e, "code", ""))
    code = re.search(r"/p/([\w-]+)", u.path)
    if code and pinterest.allowed(link, ("instagram.com",)):
        try:
            post = instagram_post(code.group(1))
            # tek video ise yt-dlp yolu kalsın (kalite / ses seçimi)
            if len(post["items"]) > 1 or any(i["type"] == "photo" for i in post["items"]):
                return post
        except Exception as e:
            print("Instagram gömme verisi alınamadı:", type(e).__name__, flush=True)
    if pinterest.allowed(link, ("tiktok.com",)):
        try:
            post = tiktok_post(link)
            if post:
                return post
        except Exception as e:
            print("TikTok fotoğrafları okunamadı:", type(e).__name__, flush=True)
    if pinterest.allowed(link, pinterest.PAGES):
        try:
            # Pinterest aynı pin için bazen galeri verisi olmayan sayfa verebiliyor
            for attempt in range(1, 4):
                items = pin_carousel(pinterest.fetch(link, pinterest.PAGES).decode("utf-8", "ignore"))
                print(f"Pinterest galeri denemesi {attempt}: {len(items)} görsel", flush=True)
                if items:
                    break
                time.sleep(1)
            if len(items) > 1:
                return {"author": "Pinterest", "title": "", "items": items}
        except Exception as e:
            print("Pinterest galerisi okunamadı:", type(e).__name__, flush=True)
    # yalnız video olan gönderiler ve diğer siteler: yt-dlp (kalite / ses seçimi korunur)
    try:
        with yt_dlp.YoutubeDL({"quiet": True, "noplaylist": True, "no_warnings": True}) as ydl:
            info = retry(lambda: ydl.extract_info(link, download=False))
        return {"author": info.get("uploader") or host, "title": (info.get("title") or "")[:120],
                "items": [{"type": "video", "thumb": info.get("thumbnail") or "", "url": None}]}
    except Exception as e:
        # yalnızca "video yok" hatasında ve gönderi (/p/) bağlantılarında fotoğraf dene
        if (pinterest.allowed(link, ("instagram.com",)) and "/p/" in u.path
                and "No video formats" in str(e)):
            return instagram_cover(link)
        if not pinterest.allowed(link, pinterest.PAGES):
            raise
    page = pinterest.fetch(link, pinterest.PAGES).decode("utf-8", "ignore")
    tag = next(t for t in re.findall(r"<meta[^>]+>", page) if '"og:image"' in t)
    image = html.unescape(re.search(r'content="([^"]+)"', tag).group(1))
    ext = image.rsplit(".", 1)[-1][:4]
    return {"author": "Pinterest", "title": "",
            "items": [{"type": "photo", "thumb": image, "url": image, "ext": ext}]}