from flask import Flask, render_template, request, jsonify, send_file
import yt_dlp
import os
import uuid
import threading
import re

app = Flask(__name__)

# Configurações de diretório
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DOWNLOAD_DIR = os.path.join(BASE_DIR, "downloads")
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

# Armazenamento de estados em memória
progress_dict = {}

# Função para remover códigos de terminal (ANSI)
def clean_ansi(text):
    return re.sub(r'\x1b\[[0-9;]*m', '', str(text))

def download_worker(url, quality, download_id, is_playlist):
    outtmpl = os.path.join(DOWNLOAD_DIR, "%(playlist_title)s/%(title)s.%(ext)s" if is_playlist else "%(title)s.%(ext)s")
    ext_format = 'mkv' if quality in ['1440', '2160'] else 'mp4'

    def progress_hook(d):
        if d['status'] == 'downloading':
            current_idx = d.get('playlist_index', 1)
            total_idx = d.get('n_entries', 1)
            downloaded = d.get('downloaded_bytes', 0)
            total = d.get('total_bytes') or d.get('total_bytes_estimate', 1)
            file_percent = (downloaded / total) * 100
            overall_percent = ((current_idx - 1) / total_idx * 100) + (file_percent / total_idx)
            
            progress_dict[download_id] = {
                "status": "downloading",
                "percent": round(overall_percent, 1),
                "speed": clean_ansi(d.get('_speed_str', '0MiB/s')),
                "eta": clean_ansi(d.get('_eta_str', '--:--')),
                "current_item": current_idx,
                "total_items": total_idx,
                "title": d.get('info_dict', {}).get('title', 'Processando...')
            }

    ydl_opts = {
        'outtmpl': outtmpl,
        'progress_hooks': [progress_hook],
        'quiet': True,
        'noplaylist': not is_playlist,
        'merge_output_format': ext_format,
        # ESSENCIAL PARA O RENDER:
        'nocheckcertificate': True,
        'user_agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
    }

    if quality == 'mp3':
        ydl_opts.update({
            'format': 'bestaudio/best',
            'postprocessors': [{'key': 'FFmpegExtractAudio', 'preferredcodec': 'mp3', 'preferredquality': '192'}]
        })
    else:
        ydl_opts['format'] = f'bestvideo[height<={quality}]+bestaudio/best'

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            if not is_playlist:
                # Se for vídeo único, salva o caminho exato para o botão de baixar
                filepath = ydl.prepare_filename(info)
                if quality != 'mp3':
                    filepath = os.path.splitext(filepath)[0] + "." + ext_format
                else:
                    filepath = os.path.splitext(filepath)[0] + ".mp3"
                progress_dict[download_id]['filepath'] = filepath

        progress_dict[download_id]['status'] = 'finished'
    except Exception as e:
        progress_dict[download_id] = {"status": "error", "message": str(e)}

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/info", methods=["POST"])
def get_info():
    url = request.form.get("url")
    if not url:
        return jsonify({"error": "URL vazia"})
    
    try:
        # Opções leves apenas para pegar a thumb e título
        opts = {
            'quiet': True, 
            'skip_download': True,
            'nocheckcertificate': True,
            'user_agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        }
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
        
        # Lógica de Thumbnail Robusta
        thumb_url = info.get('thumbnail')
        if not thumb_url and info.get('thumbnails'):
            thumb_url = info['thumbnails'][-1]['url']

        return jsonify({
            "title": info.get("title", "Sem título"),
            "thumbnail": thumb_url,
            "is_playlist": "entries" in info,
            "count": len(info.get("entries", [])) if "entries" in info else 1
        })
    except Exception as e:
        return jsonify({"error": str(e)})

@app.route("/start_download", methods=["POST"])
def start_download():
    download_id = str(uuid.uuid4())
    url = request.form.get("url")
    quality = request.form.get("quality")
    is_playlist = request.form.get("playlist") == "on"
    
    progress_dict[download_id] = {"status": "starting", "percent": 0}
    
    thread = threading.Thread(target=download_worker, args=(url, quality, download_id, is_playlist))
    thread.start()
    
    return jsonify({"download_id": download_id})

@app.route("/progress/<download_id>")
def get_progress(download_id):
    return jsonify(progress_dict.get(download_id, {"status": "unknown"}))

@app.route("/get_file/<download_id>")
def get_file(download_id):
    data = progress_dict.get(download_id)
    if data and data.get('status') == 'finished' and 'filepath' in data:
        path = data['filepath']
        if os.path.exists(path):
            return send_file(path, as_attachment=True)
    return "Arquivo não disponível ou já expirou.", 404

if __name__ == "__main__":
    # Configuração final para Render
    port = int(os.environ.get("PORT", 5000))
    app.run(host='0.0.0.0', port=port)