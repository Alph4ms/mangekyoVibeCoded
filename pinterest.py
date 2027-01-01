"""Pinterest görsel pinleri: yt-dlp yalnızca video indirdiği için ayrı çözülür."""
import html, re
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

PAGES = ("pinterest.com", "pinterest.com.tr", "pin.it")
IMAGES = ("pinimg.com",)
MAX = 30 * 1024 * 1024


def allowed(url: str, domains) -> bool:
    u = urlparse(url)
    host = (u.hostname or "").lower()
    return u.scheme in ("http", "https") and any(host == d or host.endswith("." + d) for d in domains)


def fetch(url: str, domains) -> bytes:
    return fetch_as(url, domains, "Mozilla/5.0")


def fetch_as(url: str, domains, agent: str) -> bytes:
    class Guard(HTTPRedirectHandler):  # yönlendirmeler de izinli adreslerde kalmalı
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            if not allowed(newurl, domains):
                raise ValueError("izinsiz yönlendirme")
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    if not allowed(url, domains):
        raise ValueError("izinsiz adres")
    req = Request(url, headers={"User-Agent": agent})
    with build_opener(Guard).open(req, timeout=20) as r:
        data = r.read(MAX + 1)
    if len(data) > MAX:
        raise ValueError("dosya çok büyük")
    return data


def download_image(url: str, folder: str) -> Path:
    page = fetch(url, PAGES).decode("utf-8", "ignore")
    tag = next((t for t in re.findall(r"<meta[^>]+>", page) if '"og:image"' in t), "")
    found = re.search(r'content="([^"]+)"', tag)
    if not found:
        raise ValueError("görsel bulunamadı")
    image = html.unescape(found.group(1))
    try:  # önce orijinal boyutu dene
        data = fetch(re.sub(r"/\d+x/", "/originals/", image), IMAGES)
    except Exception:
        data = fetch(image, IMAGES)
    ext = Path(urlparse(image).path).suffix.lower()
    path = Path(folder) / f"pinterest{ext if ext in ('.jpg', '.png', '.gif', '.webp') else '.jpg'}"
    path.write_bytes(data)
    return path