import os, re, shutil, sys, tempfile, threading, time, uuid
from pathlib import Path
from urllib.parse import urlparse

import uvicorn
import yt_dlp
import notify
import pinterest
import preview
import zipfile
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask
from pydantic import BaseModel

# PM2 venv'i "activate" etmez; deno gibi araçların bulunabilmesi için PATH'e eklenir
os.environ["PATH"] = str(Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", "")

# Yalnızca bu siteler kabul edilir (sunucunun kötüye kullanılmasını önler)
ALLOWED = ("youtube.com", "youtu.be", "vimeo.com", "soundcloud.com",
           "tiktok.com", "instagram.com", "x.com", "twitter.com",
           "pinterest.com", "pinterest.com.tr", "pin.it")
TAG = "mangekyo_downloader_by_alphams"  # her dosya adına eklenir
jobs: dict[str, dict] = {}
slots = threading.Semaphore(2)  # aynı anda en fazla 2 indirme
app = FastAPI()
ROOT = Path(__file__).parent
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
hits: dict[str, list[float]] = {}
posts: dict[str, dict] = {}  # önizlemeler


def drop(jid: str):
    job = jobs.pop(jid, None)
    if job:
        shutil.rmtree(job["dir"], ignore_errors=True)


def cleaner():
    """Alınmayan dosyaları ve eski IP kayıtlarını siler."""
    while True:
        time.sleep(60)
        now = time.time()
        for k, j in list(jobs.items()):
            if j["state"] != "working" and now - j["time"] > 600:
                drop(k)
        for k, p in list(posts.items()):
            if now - p["time"] > 600:
                posts.pop(k, None)
        for ip, times in list(hits.items()):
            if not times or now - times[-1] > 600:
                hits.pop(ip, None)


threading.Thread(target=cleaner, daemon=True).start()


class Quiet:  # bağlantılar loglara yazılmasın
    def debug(self, msg): pass
    def warning(self, msg): pass
    def error(self, msg): pass


def limit(ip: str):
    """IP başına 10 dakikada en fazla 10 istek."""
    now = time.time()
    recent = [t for t in hits.get(ip, []) if now - t < 600]
    if len(recent) >= 10:
        raise HTTPException(429, "Çok fazla istek. Biraz sonra tekrar dene.")
    hits[ip] = recent + [now]


class Req(BaseModel):
    url: str
    mode: str = "video"  # "video" | "audio"
    quality: int = 1080  # 1080 | 720 | 480


@app.get("/")
def home():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/sw.js")
def sw():
    return FileResponse(ROOT / "static" / "sw.js", media_type="application/javascript")


def check(url: str):
    u = urlparse(url.strip())
    host = (u.hostname or "").lower()
    if u.scheme not in ("http", "https") or not any(
            host == d or host.endswith("." + d) for d in ALLOWED):
        raise HTTPException(400, "Bu adres desteklenmiyor.")


@app.post("/api/preview")
def make_preview(req: Req, request: Request):
    limit("p:" + request.client.host)
    check(req.url)
    notify.request_log(req.url.strip(), request.client.host)
    try:
        post = preview.build(req.url.strip())
    except Exception as e:
        print("önizleme hatası:", type(e).__name__, getattr(e, "code", ""))
        raise HTTPException(502, "Önizleme alınamadı. Gönderi gizli veya silinmiş olabilir.")
    pid = uuid.uuid4().hex
    posts[pid] = {**post, "time": time.time()}
    return {"id": pid, "author": post["author"], "title": post["title"],
            "items": [{"type": i["type"], "thumb": f"/api/media/{pid}/{n}" if i.get("proxy") else i["thumb"],
                       "direct": bool(i["url"])} for n, i in enumerate(post["items"])]}


def item_of(pid: str, n: int) -> dict:
    post = posts.get(pid)
    if not post or not 0 <= n < len(post["items"]) or not post["items"][n]["url"]:
        raise HTTPException(404, "Önizleme süresi doldu, bağlantıyı tekrar gir.")
    return post["items"][n]


@app.get("/api/media/{pid}/{n}")
def media(pid: str, n: int):
    item = item_of(pid, n)
    try:
        r = preview.open_media(item["url"])
    except Exception:
        raise HTTPException(502, "Dosya alınamadı.")

    def chunks():
        with r:
            while part := r.read(64 * 1024):
                yield part

    return StreamingResponse(chunks(), media_type=r.headers.get_content_type(), headers={
        "Content-Disposition": f'attachment; filename="{n + 1:02}_{TAG}.{item["ext"]}"'})


@app.get("/api/zip/{pid}")
def zip_all(pid: str):
    post = posts.get(pid)
    if not post:
        raise HTTPException(404, "Önizleme süresi doldu, bağlantıyı tekrar gir.")
    if not slots.acquire(blocking=False):
        raise HTTPException(429, "Sunucu meşgul, biraz sonra tekrar dene.")
    tmp = tempfile.mkdtemp()
    try:
        path, size = Path(tmp) / "medya.zip", 0
        with zipfile.ZipFile(path, "w") as z:
            for n in range(len(post["items"])):
                item = item_of(pid, n)
                with preview.open_media(item["url"]) as r, z.open(f'{n + 1:02}_{TAG}.{item["ext"]}', "w") as out:
                    while part := r.read(64 * 1024):
                        size += len(part)
                        if size > 500 * 1024 * 1024:
                            raise ValueError("çok büyük")
                        out.write(part)
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise HTTPException(502, "ZIP hazırlanamadı.")
    finally:
        slots.release()
    return FileResponse(path, filename=f"medya_{TAG}.zip",
                        background=BackgroundTask(shutil.rmtree, tmp, ignore_errors=True))


@app.post("/api/download")
def download(req: Req, request: Request):
    limit(request.client.host)
    check(req.url)
    if not slots.acquire(blocking=False):
        raise HTTPException(429, "Sunucu meşgul, biraz sonra tekrar dene.")

    jid = uuid.uuid4().hex
    jobs[jid] = {"state": "working", "percent": 0, "text": "Bağlantı okunuyor",
                 "dir": tempfile.mkdtemp(), "time": time.time()}
    threading.Thread(target=work, args=(jid, req), daemon=True).start()
    return {"id": jid}


def work(jid: str, req: Req):
    job = jobs[jid]
    tmp = job["dir"]

    def progress(d):
        total = d.get("total_bytes") or d.get("total_bytes_estimate")
        if d["status"] == "downloading":
            job["text"] = "İndiriliyor"
            job["percent"] = min(100, int(d.get("downloaded_bytes", 0) * 100 / total)) if total else None
        elif d["status"] == "finished":
            job.update(text="Dosya hazırlanıyor", percent=None)

    h = req.quality if req.quality in (1080, 720, 480) else 1080
    opts = {"outtmpl": f"{tmp}/%(title).80s.%(ext)s", "noplaylist": True,
            "max_filesize": 500 * 1024 * 1024, "quiet": True, "logger": Quiet(),
            "noprogress": True, "progress_hooks": [progress]}
    if req.mode == "audio":
        opts.update(format="bestaudio/best", postprocessors=[
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3"}])
    else:
        # res = kısa kenar; dikey videolarda da doğru çalışır
        opts.update(format="bv*+ba/b", format_sort=[f"res:{h}"],
                    merge_output_format="mp4")
    try:
        link = req.url.strip()
        is_pin = pinterest.allowed(link, pinterest.PAGES)
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                preview.retry(lambda: ydl.download([link]),
                              lambda: job.update(text="Tekrar deneniyor", percent=None))
        except Exception:
            if not is_pin or req.mode == "audio":
                raise
        files = [f for f in Path(tmp).iterdir() if f.suffix != ".part"]
        if not files and is_pin and req.mode != "audio":
            files = [pinterest.download_image(link, tmp)]
        if not files:
            raise ValueError("dosya yok")
        job.update(state="done", percent=100, file=max(files, key=lambda p: p.stat().st_size))
    except Exception as e:
        print("indirme hatası:", type(e).__name__, re.sub(r"https?://\S+", "<link>", str(e))[:300], flush=True)
        job.update(state="error", text="İndirilemedi. Bağlantı gizli, silinmiş veya çok büyük olabilir.")
    finally:
        job["time"] = time.time()
        slots.release()


@app.get("/api/status/{jid}")
def status(jid: str):
    j = jobs.get(jid)
    if not j:
        raise HTTPException(404, "İndirme bulunamadı.")
    return {k: j[k] for k in ("state", "percent", "text")}


@app.get("/api/file/{jid}")
def file(jid: str):
    j = jobs.get(jid)
    if not j or j["state"] != "done":
        raise HTTPException(404, "Dosya bulunamadı.")
    j.update(state="sent", time=time.time())  # dosya yalnızca bir kez alınır
    return FileResponse(j["file"], filename=f'{j["file"].stem}_{TAG}{j["file"].suffix}',
                        background=BackgroundTask(drop, jid))


if __name__ == "__main__":
    load_dotenv(ROOT / ".env")
    uvicorn.run(app, host=os.getenv("HOST", "0.0.0.0"), port=int(os.getenv("PORT", "8000")))