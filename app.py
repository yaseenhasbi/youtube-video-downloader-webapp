from flask import Flask, render_template_string, request, send_file, jsonify
import yt_dlp
import os
import uuid
import threading
import zipfile
import logging
import base64  # ✅ Base64 cookies decode کیلئے

# -------- logging setup --------
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("youtube-downloader")

app = Flask(__name__)

DOWNLOAD_FOLDER = "downloads"
os.makedirs(DOWNLOAD_FOLDER, exist_ok=True)

progress_data = {}
stop_flags = {}

# --- write cookies.txt from base64 environment variable (if provided) ---
cookies_b64 = os.environ.get("COOKIES_B64")
cookies_path = os.path.join(os.getcwd(), "cookies.txt")
if cookies_b64:
    try:
        cookies_decoded = base64.b64decode(cookies_b64).decode("utf-8")
        with open(cookies_path, "w", encoding="utf-8") as f:
            f.write(cookies_decoded)
        try:
            os.chmod(cookies_path, 0o600)
        except Exception:
            pass
        logger.info("cookies.txt created from base64 environment")
    except Exception as e:
        logger.error(f"Cookie decode error: {e}")


# =======================
# FRONTEND (HTML + JS)
# =======================
HTML_PAGE = """ 
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>YouTube Downloader</title>
<style>
  body {margin:0;padding:0;font-family:'Segoe UI',sans-serif;background:#f5f7fa;display:flex;justify-content:center;align-items:center;min-height:100vh;}
  .container {background:#42f593;max-width:650px;width:95%;padding:30px;border-radius:15px;box-shadow:0 10px 25px rgba(0,0,0,0.1);text-align:center;}
  h2 {color:#0073aa;margin-bottom:15px;font-size:2em;}
  input,button {width:100%;padding:12px 15px;margin:10px 0;border-radius:10px;border:1px solid #ccc;font-size:1em;box-sizing:border-box;}
  button {background:#0073aa;color:white;border:none;font-weight:bold;cursor:pointer;}
  button:hover {background:#005f86;}
  .progress-container {width:100%;background:#ddd;border-radius:10px;margin-top:15px;overflow:hidden;}
  .progress-bar {height:20px;width:0;background:#28a745;text-align:center;color:white;font-size:12px;transition:width 0.3s ease;}
  .result a {display:inline-block;margin-top:15px;background:#28a745;color:white;padding:12px 25px;border-radius:8px;text-decoration:none;font-weight:bold;}
  .result a:hover {background:#1e7e34;}
  .msg {margin-top:10px;color:#333;}
</style>
</head>
<body>
<div class="container">
  <h2>🎥 YouTube Downloader</h2>
  <input type="text" id="ytUrl" placeholder="Paste YouTube URL (Video or Playlist)">
  <button onclick="startDownload()">Download MP4</button>
  <button onclick="stopDownload()">⏹ Stop</button>
  <div class="progress-container">
    <div id="progressBar" class="progress-bar">0%</div>
  </div>
  <div id="result" class="result"></div>
  <div id="msg" class="msg"></div>
</div>

<script>
  let currentTaskId = null;

  function startDownload() {
    const url = document.getElementById("ytUrl").value;
    const progressBar = document.getElementById("progressBar");
    const resultDiv = document.getElementById("result");
    const msgDiv = document.getElementById("msg");

    if (!url) {alert("⚠️ Please paste a YouTube URL!");return;}

    resultDiv.innerHTML = "";
    msgDiv.innerText = "Starting...";
    progressBar.style.width = "0%";
    progressBar.innerText = "0%";

    fetch("/download", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: url })
    })
    .then(res => res.json())
    .then(data => {
      if (data.error) {alert("❌ Error: " + data.error);return;}
      currentTaskId = data.task_id;
      msgDiv.innerText = "Download started...";

      const interval = setInterval(() => {
        fetch("/progress/" + currentTaskId)
        .then(res => res.json())
        .then(progress => {
          if (progress.error) {
            clearInterval(interval);
            msgDiv.innerText = "Error: " + progress.error;
            return;
          }

          if (progress.percent !== null && progress.percent !== undefined) {
            progressBar.style.width = progress.percent + "%";
            progressBar.innerText = progress.percent + "%";
          }

          if (progress.status) {
            msgDiv.innerText = progress.status;
          }

          if (progress.status === "finished" || progress.status === "stopped") {
            clearInterval(interval);
            if (progress.status === "finished") {
              progressBar.style.width = "100%";
              progressBar.innerText = "100%";
              resultDiv.innerHTML = `<a href="${progress.download_url}" download>⬇️ Download ${progress.title}</a>`;
              msgDiv.innerText = "Ready!";
            } else {
              msgDiv.innerText = "Download stopped by user.";
            }
          }
        });
      }, 2000);
    });
  }

  function stopDownload() {
    if (!currentTaskId) {
      alert("⚠️ No active download to stop!");
      return;
    }
    fetch("/stop/" + currentTaskId, { method: "POST" })
    .then(res => res.json())
    .then(data => {
      alert(data.message);
    });
  }
</script>
</body>
</html>
"""


@app.route("/")
def home():
    return render_template_string(HTML_PAGE)


def run_download(task_id, url, folder_id):
    try:
        folder_path = os.path.join(DOWNLOAD_FOLDER, folder_id)
        os.makedirs(folder_path, exist_ok=True)
        downloaded_files = []

        def hook(d):
            if stop_flags.get(task_id):
                raise Exception("Download stopped by user")
            if d.get("status") == "downloading":
                percent = d.get("_percent_str", "0%")
                if percent:
                    try:
                        percent_val = int(float(percent.replace("%", "").strip()))
                        progress_data[task_id].update({"percent": percent_val, "status": "downloading"})
                    except:
                        pass
            elif d.get("status") == "finished":
                progress_data[task_id].update({"status": "processing"})

        ydl_opts = {
            "outtmpl": os.path.join(folder_path, "%(title)s-%(id)s.%(ext)s"),  # ✅ unique filenames
            "progress_hooks": [hook],
            "format": "bestvideo+bestaudio/best",  # ✅ fallback شامل کر دیا
            "quiet": True,
            "no_warnings": True,
            "retries": 3,
            "continuedl": True,
        }

        if os.path.exists(cookies_path):
            ydl_opts["cookiefile"] = cookies_path

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)

        if "entries" in info:
            # Playlist
            zip_filename = f"{folder_id}.zip"
            zip_filepath = os.path.join(DOWNLOAD_FOLDER, zip_filename)
            if os.listdir(folder_path):
                with zipfile.ZipFile(zip_filepath, "w") as zipf:
                    for file in os.listdir(folder_path):
                        zipf.write(os.path.join(folder_path, file), file)
                progress_data[task_id].update({
                    "status": "finished",
                    "download_url": f"/file/{zip_filename}",
                    "title": f"Playlist ({len(info['entries'])} videos)"
                })
            else:
                progress_data[task_id].update({"error": "No files downloaded"})
        else:
            for file in os.listdir(folder_path):
                downloaded_files.append(os.path.join(folder_path, file))
            if downloaded_files:
                filepath = downloaded_files[0]
                progress_data[task_id].update({
                    "status": "finished",
                    "download_url": f"/file/{folder_id}/{os.path.basename(filepath)}",
                    "title": info.get("title", "Video")
                })
            else:
                progress_data[task_id].update({"error": "Download finished but file not found."})

    except Exception as e:
        if "stopped by user" in str(e).lower():
            progress_data[task_id].update({"status": "stopped"})
        else:
            logger.exception(f"Task {task_id} failed: {e}")
            progress_data[task_id].update({"error": str(e)})


@app.route("/download", methods=["POST"])
def download():
    data = request.get_json()
    url = data.get("url")
    if not url:
        return jsonify({"error": "No URL provided"})

    task_id = str(uuid.uuid4())
    folder_id = str(uuid.uuid4())
    progress_data[task_id] = {"status": "starting", "percent": 0, "folder_id": folder_id, "url": url}
    stop_flags[task_id] = False

    # ✅ daemon thread
    t = threading.Thread(target=run_download, args=(task_id, url, folder_id), daemon=True)
    t.start()

    return jsonify({"task_id": task_id})


@app.route("/stop/<task_id>", methods=["POST"])
def stop(task_id):
    if task_id in stop_flags:
        stop_flags[task_id] = True
        return jsonify({"message": f"Download {task_id} stopping..."})
    return jsonify({"error": "Invalid task id"})


@app.route("/progress/<task_id>")
def progress(task_id):
    return jsonify(progress_data.get(task_id, {"error": "Invalid task id"}))


@app.route("/file/<filename>")
def serve_file(filename):
    filepath = os.path.abspath(os.path.join(DOWNLOAD_FOLDER, filename))
    if not filepath.startswith(os.path.abspath(DOWNLOAD_FOLDER)):
        return "Invalid path", 400
    return send_file(filepath, as_attachment=True)


@app.route("/file/<folder>/<filename>")
def serve_file_folder(folder, filename):
    filepath = os.path.abspath(os.path.join(DOWNLOAD_FOLDER, folder, filename))
    if not filepath.startswith(os.path.abspath(DOWNLOAD_FOLDER)):
        return "Invalid path", 400
    return send_file(filepath, as_attachment=True)


if __name__ == "__main__":
    # ✅ Local run: python app.py
    # ✅ Render/Production run: use Gunicorn (Procfile -> web: gunicorn app:app)
    app.run(host="0.0.0.0", port=5000, debug=False)