# SS-Video Clipper

Turn any YouTube video or local video into vertical **9:16 YouTube Shorts** with AI-selected viral moments, word-highlighted burned-in subtitles, a 2-second hook banner, and ready-to-copy YouTube metadata (title, description, tags) matching the spoken language (**Bangla, Hindi, English**, and more).

## Features

- **One-Click Download**: Paste a YouTube link (`yt-dlp`) or pick a local video file.
- **CPU-Friendly Transcription**: Automatic language detection & word-level timestamps with `faster-whisper` (`tiny`, `base`, `small`, `medium`). Models download automatically on first run.
- **AI Viral Moment Selection**: Uses the **Gemini API (free tier)** to pick the best 30–60s moments and generate Shorts titles (max 70 chars, 1 emoji), descriptions with `#Shorts`, 10–15 tags, and 5–8 word hook text in the video's language.
- **9:16 Vertical Render & Subtitles**: Bundles FFmpeg via `imageio-ffmpeg` (no separate install needed) to crop to `1080x1920`, show the hook text for the first 2 seconds, and burn in bold word-highlighted subtitles.
- **Ready-to-Publish Outputs**: Saves `clip_N.mp4`, `clip_N.txt`, `clip_N.json`, and `metadata.csv`.
- **Phone Mode**: Starts a local WiFi web server with a QR code so you can submit links and download finished clips directly from your phone.

---

## Download (Windows `.exe` & Android `.apk`)

1. Go to the **[Releases](../../releases)** page.
2. Download:
   - **`SS-Video-Clipper.exe`** for Windows PC (FFmpeg bundled; Whisper model downloads on first run).
   - **`SS-Video-Clipper.apk`** for Android phones (uses Gemini API for audio analysis + Android FFmpeg, no PC required).
3. Install / run and paste your free Gemini API key in **Settings**.

---

## How to Get a Free Gemini API Key

1. Visit [Google AI Studio](https://aistudio.google.com/apikey).
2. Sign in with your Google account and click **Create API Key**.
3. Open **SS-Video Clipper** → click **Settings (API Key)** → paste your key and click **Save**.
   - Your key is stored locally in `.env` and is never hardcoded or committed.

---

## How to Use

1. Paste a **YouTube link** or click **Choose Local Video**.
2. Choose your **Whisper Model** (`small` is the default), **Number of Clips**, **Clip Length**, and **Output Folder**.
3. Click **Start Clipping** and watch the live log and progress bar.
4. When finished, click **Open Output Folder** or use the **Copy All** button on each clip card to copy its title, description, and tags.

---

## Phone Mode (Same WiFi)

1. Click **Phone Mode** in the top-right corner of the desktop app.
2. A local web server starts and displays a **QR code** and local IP link (e.g., `http://192.168.x.x:5050`).
3. Make sure your phone is on the **same WiFi network**, scan the QR code (or open the URL in your phone's browser).
4. Paste a YouTube link on your phone, tap **Create Short Clips**, and download the finished `.mp4` and `.txt` files directly to your phone.

---

## Build from Source

```bash
git clone https://github.com/<your-username>/SS-Video-Clipper.git
cd SS-Video-Clipper
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m src.main
```

To build a single-file Windows `.exe`:

```bash
pyinstaller --noconfirm --clean SS-Video-Clipper.spec
```

The executable will be created at `dist/SS-Video-Clipper.exe`.

## License

MIT License — see [LICENSE](LICENSE).
