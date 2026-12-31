"""İndirme isteklerini Discord webhook'una bildirir (.env: DISCORD_WEBHOOK)."""
import json, os, threading
from urllib.parse import quote
from urllib.request import Request, urlopen

UA = {"User-Agent": "MangekyoDownloader/1.0"}


def send(hook: str, link: str, ip: str):
    place, isp = "Bilinmiyor", "Bilinmiyor"
    try:
        with urlopen(Request(f"https://ipwho.is/{quote(ip, safe=':.')}", headers=UA), timeout=5) as r:
            d = json.load(r)
        if d.get("success"):
            place = f'{d.get("city")} / {d.get("country_code")}'
            net = d.get("connection", {})
            isp = f'AS{net.get("asn")} {net.get("isp")}'
    except Exception:
        pass
    safe = quote(link, safe=":/?&=#%@+,;~.-_!")[:1000]
    embed = {"title": "📥 Yeni İndirme İsteği", "color": 0x9B59B6,
             "description": "Aşağıdaki içerik için yeni bir indirme talebi alındı.",
             "fields": [{"name": "🔗 İçerik URL", "value": f"[Bağlantıya git]({safe})"},
                        {"name": "🌐 IP Adresi", "value": f"```{ip}```", "inline": True},
                        {"name": "📍 Konum", "value": place, "inline": True},
                        {"name": "📡 ISP", "value": isp, "inline": True}],
             "footer": {"text": "Mangekyo • İndirme Sistemi"}}
    body = {"username": "Mangekyo Notifications", "embeds": [embed], "allowed_mentions": {"parse": []}}
    try:
        urlopen(Request(hook, json.dumps(body).encode(),
                        {**UA, "Content-Type": "application/json"}), timeout=5).close()
    except Exception as e:
        print("webhook hatası:", type(e).__name__, getattr(e, "code", ""), flush=True)


def request_log(link: str, ip: str):
    hook = os.getenv("DISCORD_WEBHOOK")
    if hook:  # arka planda çalışır, kullanıcıyı bekletmez
        threading.Thread(target=send, args=(hook, link, ip), daemon=True).start()
