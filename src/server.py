"""Local Flask web server for Phone Mode in SS-Video Clipper."""

from __future__ import annotations

import socket
import threading
from pathlib import Path
from typing import Callable, Optional

import qrcode
from flask import Flask, jsonify, render_template_string, request, send_from_directory
from PIL import Image
from werkzeug.serving import make_server

from .pipeline import ClipResult, DEFAULT_OUTPUT_DIR, PipelineError, load_api_key, run_pipeline

MOBILE_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>SS-Video Clipper - Phone Mode</title>
  <style>
    :root {
      --bg: #0f172a;
      --card: #1e293b;
      --text: #f8fafc;
      --muted: #94a3b8;
      --accent: #3b82f6;
      --accent-hover: #2563eb;
      --success: #22c55e;
      --error: #ef4444;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      padding: 16px;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
    }
    .container { max-width: 560px; margin: 0 auto; }
    h1 { font-size: 1.4rem; margin: 0 0 4px; }
    .subtitle { color: var(--muted); font-size: 0.9rem; margin-bottom: 16px; }
    .card {
      background: var(--card);
      border-radius: 14px;
      padding: 16px;
      margin-bottom: 16px;
      box-shadow: 0 4px 16px rgba(0, 0, 0, 0.25);
    }
    label { display: block; font-size: 0.85rem; color: var(--muted); margin: 10px 0 6px; }
    input, select, button {
      width: 100%;
      padding: 12px;
      border-radius: 10px;
      border: 1px solid #334155;
      background: #0f172a;
      color: var(--text);
      font-size: 1rem;
    }
    .row { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 8px; }
    button {
      margin-top: 14px;
      background: var(--accent);
      border: none;
      font-weight: 600;
      cursor: pointer;
    }
    button:disabled { opacity: 0.55; cursor: not-allowed; }
    .progress-wrap {
      width: 100%;
      height: 10px;
      background: #0f172a;
      border-radius: 999px;
      overflow: hidden;
      margin: 10px 0;
    }
    .progress-bar {
      height: 100%;
      width: 0%;
      background: var(--accent);
      transition: width 0.3s ease;
    }
    .log-box {
      background: #0b1120;
      border-radius: 8px;
      padding: 10px;
      font-family: monospace;
      font-size: 0.78rem;
      max-height: 150px;
      overflow-y: auto;
      white-space: pre-wrap;
      color: #cbd5e1;
    }
    .clip-item {
      border-top: 1px solid #334155;
      padding-top: 12px;
      margin-top: 12px;
    }
    .clip-item:first-child { border-top: none; padding-top: 0; margin-top: 0; }
    .clip-title { font-weight: 600; margin-bottom: 6px; }
    .clip-meta { font-size: 0.82rem; color: var(--muted); white-space: pre-wrap; margin-bottom: 8px; }
    .dl-btn {
      display: inline-block;
      text-decoration: none;
      background: var(--success);
      color: #052e16;
      font-weight: 700;
      padding: 9px 14px;
      border-radius: 8px;
      font-size: 0.9rem;
      margin-right: 8px;
    }
    .error-msg { color: var(--error); font-size: 0.9rem; margin-top: 8px; }
  </style>
</head>
<body>
  <div class="container">
    <h1>SS-Video Clipper</h1>
    <div class="subtitle">Phone Mode &middot; Same-WiFi Remote</div>

    <div class="card">
      <form id="clipForm">
        <label for="url">YouTube Link</label>
        <input id="url" name="url" type="url" placeholder="https://www.youtube.com/watch?v=..." required />

        <div class="row">
          <div>
            <label for="model">Whisper</label>
            <select id="model" name="model">
              <option value="tiny">tiny</option>
              <option value="base">base</option>
              <option value="small" selected>small</option>
              <option value="medium">medium</option>
            </select>
          </div>
          <div>
            <label for="num_clips">Clips</label>
            <select id="num_clips" name="num_clips">
              <option value="1">1</option>
              <option value="2">2</option>
              <option value="3">3</option>
              <option value="4">4</option>
              <option value="5" selected>5</option>
            </select>
          </div>
          <div>
            <label for="clip_length">Length</label>
            <select id="clip_length" name="clip_length">
              <option value="15-30s">15-30s</option>
              <option value="30-60s" selected>30-60s</option>
              <option value="45-60s">45-60s</option>
            </select>
          </div>
        </div>

        <label for="layout">Layout</label>
        <select id="layout" name="layout">
          <option value="Auto Face-Track" selected>Auto Face-Track (Smart)</option>
          <option value="Fit + Blur">Fit + Blur (No Crop)</option>
          <option value="Split Top/Bottom">Split Top/Bottom (Podcasts)</option>
          <option value="Center Crop">Center Crop (Solo)</option>
        </select>

        <button id="submitBtn" type="submit">Create Short Clips</button>
        <div id="errBox" class="error-msg"></div>
      </form>
    </div>

    <div class="card">
      <div><strong>Status:</strong> <span id="statusText">Idle</span></div>
      <div class="progress-wrap"><div id="progressBar" class="progress-bar"></div></div>
      <div id="logBox" class="log-box">Ready.</div>
    </div>

    <div class="card">
      <strong>Finished Clips</strong>
      <div id="clipsList" style="margin-top:10px;">No clips yet.</div>
    </div>
  </div>

  <script>
    const form = document.getElementById("clipForm");
    const submitBtn = document.getElementById("submitBtn");
    const errBox = document.getElementById("errBox");
    const statusText = document.getElementById("statusText");
    const progressBar = document.getElementById("progressBar");
    const logBox = document.getElementById("logBox");
    const clipsList = document.getElementById("clipsList");

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      errBox.textContent = "";
      submitBtn.disabled = true;
      const payload = {
        url: document.getElementById("url").value.trim(),
        model: document.getElementById("model").value,
        num_clips: parseInt(document.getElementById("num_clips").value, 10),
        clip_length: document.getElementById("clip_length").value,
        layout: document.getElementById("layout").value
      };
      try {
        const res = await fetch("/api/start", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload)
        });
        const data = await res.json();
        if (!res.ok) {
          errBox.textContent = data.error || "Failed to start job.";
          submitBtn.disabled = false;
        }
      } catch (err) {
        errBox.textContent = "Connection error: " + err;
        submitBtn.disabled = false;
      }
    });

    async function poll() {
      try {
        const res = await fetch("/api/status");
        const data = await res.json();
        statusText.textContent = data.status;
        progressBar.style.width = Math.round((data.progress || 0) * 100) + "%";
        submitBtn.disabled = data.running;
        if (data.logs && data.logs.length) {
          logBox.textContent = data.logs.join("\\n");
          logBox.scrollTop = logBox.scrollHeight;
        }
        if (data.clips && data.clips.length) {
          clipsList.innerHTML = data.clips.map(c => `
            <div class="clip-item">
              <div class="clip-title">${c.title}</div>
              <div class="clip-meta">${c.description}</div>
              <a class="dl-btn" href="/download/${encodeURIComponent(c.video_name)}" download>Download MP4</a>
              <a class="dl-btn" style="background:#38bdf8;color:#082f49;" href="/download/${encodeURIComponent(c.txt_name)}" download>Metadata TXT</a>
            </div>
          `).join("");
        }
      } catch (_) {}
      setTimeout(poll, 2000);
    }
    poll();
  </script>
</body>
</html>
"""


def get_local_ip() -> str:
    """Return the PC's local WiFi/LAN IPv4 address."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def generate_qr_image(url: str) -> Image.Image:
    """Generate a PIL QR code image for the given URL."""
    qr = qrcode.QRCode(version=1, box_size=8, border=2)
    qr.add_data(url)
    qr.make(fit=True)
    return qr.make_image(fill_color="black", back_color="white").convert("RGB")


class PhoneModeServer:
    """Manage the local Flask server lifecycle for Phone Mode."""

    def __init__(
        self,
        output_dir_getter: Callable[[], Path],
        port: int = 5050,
    ) -> None:
        self._output_dir_getter = output_dir_getter
        self.port = port
        self._server = None
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._state = {
            "running": False,
            "status": "Idle",
            "progress": 0.0,
            "logs": [],
            "clips": [],
        }

        self.app = Flask(__name__)
        self._register_routes()

    def _log(self, message: str) -> None:
        with self._lock:
            self._state["logs"].append(message)
            if len(self._state["logs"]) > 200:
                self._state["logs"] = self._state["logs"][-200:]

    def _register_routes(self) -> None:
        @self.app.route("/")
        def index():
            return render_template_string(MOBILE_HTML)

        @self.app.route("/api/status")
        def status():
            with self._lock:
                return jsonify(self._state)

        @self.app.route("/api/start", methods=["POST"])
        def start_job():
            data = request.get_json(silent=True) or {}
            url = str(data.get("url") or "").strip()
            model = str(data.get("model") or "small").strip()
            num_clips = int(data.get("num_clips") or 5)
            clip_length = str(data.get("clip_length") or "30-60s").strip()
            layout = str(data.get("layout") or "Auto Face-Track").strip()

            if not url:
                return jsonify({"error": "Please enter a YouTube URL."}), 400

            with self._lock:
                if self._state["running"]:
                    return jsonify({"error": "A job is already running."}), 409
                self._state["running"] = True
                self._state["status"] = "Starting..."
                self._state["progress"] = 0.0
                self._state["logs"] = [f"Received URL from phone: {url}"]
                self._state["clips"] = []

            def worker():
                try:
                    out_dir = self._output_dir_getter() or DEFAULT_OUTPUT_DIR
                    results: list[ClipResult] = run_pipeline(
                        source=url,
                        output_dir=out_dir,
                        whisper_model=model,
                        num_clips=num_clips,
                        clip_length=clip_length,
                        layout=layout,
                        api_key=load_api_key(),
                        log=self._log,
                        progress=self._set_progress,
                    )
                    with self._lock:
                        self._state["clips"] = [
                            {
                                "title": r.title,
                                "description": r.description,
                                "video_name": Path(r.video_path).name,
                                "txt_name": Path(r.txt_path).name,
                            }
                            for r in results
                        ]
                        self._state["status"] = "Completed"
                        self._state["progress"] = 1.0
                except PipelineError as exc:
                    self._log(f"ERROR: {exc}")
                    with self._lock:
                        self._state["status"] = f"Error: {exc}"
                except Exception as exc:
                    self._log(f"Unexpected error: {exc}")
                    with self._lock:
                        self._state["status"] = f"Error: {exc}"
                finally:
                    with self._lock:
                        self._state["running"] = False

            threading.Thread(target=worker, daemon=True).start()
            return jsonify({"ok": True})

        @self.app.route("/download/<path:filename>")
        def download_file(filename: str):
            out_dir = self._output_dir_getter() or DEFAULT_OUTPUT_DIR
            return send_from_directory(str(out_dir.resolve()), filename, as_attachment=True)

    def _set_progress(self, value: float) -> None:
        with self._lock:
            self._state["progress"] = value
            self._state["status"] = f"Processing ({int(value * 100)}%)"

    @property
    def is_running(self) -> bool:
        return self._server is not None

    def start(self) -> str:
        """Start the local server and return the LAN URL."""
        if self._server is None:
            self._server = make_server("0.0.0.0", self.port, self.app, threaded=True)
            self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
            self._thread.start()
        ip = get_local_ip()
        return f"http://{ip}:{self.port}"

    def stop(self) -> None:
        """Stop the local server if running."""
        if self._server is not None:
            self._server.shutdown()
            self._server = None
            self._thread = None
