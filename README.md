# 🎥 YouTube Downloader (Flask + yt-dlp)

A simple YouTube video downloader built with **Flask** and **yt-dlp**.  
Supports single videos & playlists (MP4).  
Includes Stop/Resume support and cookies.txt auto-generation from env var.

## 🚀 Features
- Download YouTube videos (MP4, includes audio)
- Playlist download (zipped)
- Progress bar with real-time updates
- Stop downloads
- Cookies.txt auto-generated from environment variable COOKIES

## 🛠️ Installation
```bash
git clone https://github.com/your-username/youtube-downloader.git
cd youtube-downloader
pip install -r requirements.txt
```

Run locally:
```bash
python app.py
```

Open browser:
```
http://127.0.0.1:5000
```

## 🌍 Deployment (Render Example)
1. Push to GitHub  
2. Create new Web Service on Render  
3. Build Command: `pip install -r requirements.txt`  
4. Start Command: (from Procfile) `gunicorn app:app`  
5. Add environment variable `COOKIES` with cookies.txt content  
6. Deploy 🚀
