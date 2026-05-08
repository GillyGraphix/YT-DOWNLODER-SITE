import os
import time
import uuid
from pathlib import Path
from flask import Flask, render_template, request, jsonify, send_file
import yt_dlp

app = Flask(__name__)

BASE_DIR = Path(__file__).resolve().parent
DOWNLOAD_FOLDER = BASE_DIR / "downloads"
DOWNLOAD_FOLDER.mkdir(exist_ok=True)

MAX_FILE_AGE_SECONDS = 2 * 60 * 60  # Masaa 2

def cleanup_downloads():
    """Hufuta mafaili yaliyokaa muda mrefu kuzuia kujaa kwa disk."""
    now = time.time()
    try:
        for p in DOWNLOAD_FOLDER.glob("*"):
            try:
                if p.is_dir():
                    newest = 0.0
                    for f in p.rglob("*"):
                        if f.is_file():
                            newest = max(newest, f.stat().st_mtime)
                    if newest and (now - newest) > MAX_FILE_AGE_SECONDS:
                        for f in sorted(p.rglob("*"), reverse=True):
                            if f.is_file(): f.unlink(missing_ok=True)
                            elif f.is_dir(): 
                                try: f.rmdir()
                                except OSError: pass
                        try: p.rmdir()
                        except OSError: pass
                elif p.is_file() and (now - p.stat().st_mtime) > MAX_FILE_AGE_SECONDS:
                    p.unlink(missing_ok=True)
            except Exception:
                continue
    except Exception:
        pass

def format_duration(seconds):
    if seconds is None: return None
    try:
        seconds = int(seconds)
        h, m, s = seconds // 3600, (seconds % 3600) // 60, seconds % 60
        return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
    except: return None

def format_filesize(size_bytes):
    if not size_bytes: return "N/A"
    try:
        size_bytes = int(size_bytes)
        for unit in ['B', 'KB', 'MB', 'GB']:
            if size_bytes < 1024: return f"{size_bytes:.1f} {unit}"
            size_bytes /= 1024
    except: return "N/A"

def has_ffmpeg():
    import shutil
    return shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None

def is_valid_youtube_url(url):
    """Hakikisha link ni ya YouTube kweli."""
    valid_domains = ['youtube.com', 'youtu.be', 'www.youtube.com']
    return any(domain in url.lower() for domain in valid_domains)

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/fetch-info", methods=["POST"])
def fetch_info():
    payload = request.get_json(silent=True) or {}
    url = (payload.get("url") or "").strip()
    
    if not url or not is_valid_youtube_url(url):
        return jsonify({"error": "Tafadhali weka link sahihi ya YouTube."}), 400

    try:
        ydl_opts = {"quiet": True, "no_warnings": True, "noplaylist": True}
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)

        ffmpeg = has_ffmpeg()
        formats = []
        seen_heights = set()

        for f in info.get("formats", []):
            height = f.get("height")
            if not height or f.get("vcodec") == "none": continue
            
            ext = (f.get("ext") or "").lower()
            acodec = (f.get("acodec") or "none").lower()

            # Logic ya kuchuja formats kulingana na FFmpeg
            if not ffmpeg:
                if acodec == "none" or ext != "mp4": continue
            else:
                if ext != "mp4" or not (f.get("vcodec") or "").startswith("avc1"): continue

            if height in seen_heights: continue

            size = f.get("filesize") or f.get("filesize_approx")
            formats.append({
                "format_id": f.get("format_id"),
                "resolution": f"{height}p",
                "filesize": format_filesize(size),
            })
            seen_heights.add(height)

        formats.sort(key=lambda x: int(x["resolution"][:-1]), reverse=True)

        return jsonify({
            "title": info.get("title") or "Video",
            "thumbnail": info.get("thumbnail"),
            "duration": info.get("duration_string") or format_duration(info.get("duration")),
            "author": info.get("uploader") or "Unknown",
            "formats": formats[:6],
            "url": url,
            "ffmpeg": ffmpeg
        })
    except Exception as e:
        return jsonify({"error": "Imeshindikana kusoma taarifa. Jaribu tena."}), 500

@app.route("/download")
def download():
    cleanup_downloads()
    url = (request.args.get("url") or "").strip()
    format_id = request.args.get("format_id")
    dl_type = (request.args.get("type") or "video").lower()

    if not url or not is_valid_youtube_url(url):
        return "Link si sahihi.", 400

    token = uuid.uuid4().hex
    job_dir = DOWNLOAD_FOLDER / token
    job_dir.mkdir(parents=True, exist_ok=True)
    
    # Format ya jina la faili
    outtmpl = str(job_dir / "%(title).100s [%(id)s].%(ext)s")

    ydl_opts = {
        "quiet": True,
        "outtmpl": outtmpl,
        "noplaylist": True,
    }

    if dl_type == "audio":
        if not has_ffmpeg(): return "Server haina FFmpeg ya kutoa MP3.", 500
        ydl_opts.update({
            "format": "bestaudio/best",
            "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}]
        })
        expected_ext = ".mp3"
    else:
        if has_ffmpeg():
            ydl_opts["format"] = f"{format_id}+bestaudio/best" if format_id else "bestvideo[ext=mp4]+bestaudio/best"
            ydl_opts["merge_output_format"] = "mp4"
        else:
            ydl_opts["format"] = format_id if format_id else "best[ext=mp4]/best"
        expected_ext = ".mp4"

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.extract_info(url, download=True)

        candidates = list(job_dir.glob(f"*{expected_ext}"))
        if not candidates: candidates = list(job_dir.glob("*"))
        
        if not candidates: return "Faili halikupatikana.", 404
        
        final_path = candidates[0]
        return send_file(final_path, as_attachment=True)
    except Exception as e:
        return f"Download imefeli: {str(e)}", 500

if __name__ == "__main__":
    app.run(debug=True, port=8000)