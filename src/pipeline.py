"""Core video clipping pipeline for SS-Video Clipper."""

from __future__ import annotations

import csv
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import numpy as np
import imageio_ffmpeg
import yt_dlp
from dotenv import load_dotenv
from faster_whisper import WhisperModel
from google import genai
from google.genai import types


class PipelineError(Exception):
    """User-friendly error raised during the clipping pipeline."""


def get_app_dir() -> Path:
    """Return the application base directory (handles frozen PyInstaller exe)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


APP_DIR = get_app_dir()
DEFAULT_OUTPUT_DIR = APP_DIR / "output"
MODELS_DIR = APP_DIR / "models"
ENV_FILE = APP_DIR / ".env"
CONFIG_FILE = APP_DIR / "config.json"

LANGUAGE_NAMES = {
    "en": "English",
    "bn": "Bangla (Bengali)",
    "hi": "Hindi",
    "es": "Spanish",
    "fr": "French",
    "de": "German",
    "pt": "Portuguese",
    "ar": "Arabic",
    "ur": "Urdu",
    "id": "Indonesian",
    "ja": "Japanese",
    "ko": "Korean",
    "zh": "Chinese",
}

CLIP_LENGTH_RANGES = {
    "15-30s": (15, 30),
    "30-60s": (30, 60),
    "45-60s": (45, 60),
}

LAYOUT_MODES = {
    "Auto Face-Track": "auto",
    "Split Top/Bottom": "split",
    "Fit + Blur": "blur",
    "Center Crop": "center",
}


@dataclass
class WordTimestamp:
    """Single transcribed word with start/end times in seconds."""

    word: str
    start: float
    end: float


@dataclass
class TranscriptSegment:
    """Transcribed segment containing text and word-level timestamps."""

    start: float
    end: float
    text: str
    words: list[WordTimestamp] = field(default_factory=list)


@dataclass
class ClipResult:
    """Metadata and output paths for a generated short clip."""

    index: int
    start: float
    end: float
    title: str
    description: str
    tags: list[str]
    hook_text: str
    language: str
    video_path: str
    txt_path: str
    json_path: str


def load_api_key() -> str:
    """Load Gemini API key from environment, .env file, or config.json."""
    if ENV_FILE.exists():
        load_dotenv(ENV_FILE, override=False)

    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if key:
        return key

    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            key = str(data.get("gemini_api_key", "")).strip()
            if key:
                os.environ["GEMINI_API_KEY"] = key
                return key
        except (OSError, json.JSONDecodeError):
            pass

    return ""


def save_api_key(api_key: str) -> None:
    """Persist Gemini API key locally in .env (never hardcoded or committed)."""
    cleaned = api_key.strip()
    lines: list[str] = []
    if ENV_FILE.exists():
        existing = ENV_FILE.read_text(encoding="utf-8").splitlines()
        lines = [ln for ln in existing if not ln.startswith("GEMINI_API_KEY=")]
    lines.append(f"GEMINI_API_KEY={cleaned}")
    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.environ["GEMINI_API_KEY"] = cleaned


def get_ffmpeg_exe() -> str:
    """Return path to bundled or system FFmpeg executable."""
    try:
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).exists():
            return exe
    except Exception:
        pass

    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        return system_ffmpeg

    raise PipelineError(
        "FFmpeg executable not found. Please reinstall imageio-ffmpeg or install FFmpeg."
    )


def _is_url(value: str) -> bool:
    return bool(re.match(r"^https?://", value.strip(), re.IGNORECASE))


def _format_ass_time(seconds: float) -> str:
    """Format seconds as ASS timestamp H:MM:SS.CC."""
    seconds = max(0.0, seconds)
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = seconds % 60
    return f"{hours}:{minutes:02d}:{secs:05.2f}"


def _escape_ass_text(text: str) -> str:
    """Escape characters that have special meaning in ASS dialogue lines."""
    return text.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}").replace("\n", r"\N")


def download_video(
    source: str,
    work_dir: Path,
    log: Callable[[str], None],
) -> tuple[Path, str]:
    """Download a YouTube video with yt-dlp or validate a local video file.

    Returns (video_path, video_title).
    """
    source = source.strip()
    if not source:
        raise PipelineError("Please enter a YouTube URL or choose a local video file.")

    if not _is_url(source):
        local_path = Path(source)
        if not local_path.exists() or not local_path.is_file():
            raise PipelineError(f"Local video file not found: {source}")
        log(f"Using local video: {local_path.name}")
        return local_path, local_path.stem

    ffmpeg_exe = get_ffmpeg_exe()
    log(f"Downloading video with yt-dlp: {source}")

    ydl_opts = {
        "format": (
            "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/"
            "best[height<=1080][ext=mp4]/best"
        ),
        "merge_output_format": "mp4",
        "outtmpl": str(work_dir / "%(id)s.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "ffmpeg_location": ffmpeg_exe,
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(source, download=True)
            if not info:
                raise PipelineError("Could not extract video information from that URL.")
            filename = ydl.prepare_filename(info)
            video_path = Path(filename)
            if not video_path.exists():
                mp4_candidate = video_path.with_suffix(".mp4")
                if mp4_candidate.exists():
                    video_path = mp4_candidate
            if not video_path.exists():
                raise PipelineError("Video download completed but output file was not found.")
            title = str(info.get("title") or video_path.stem)
            log(f"Downloaded: {title}")
            return video_path, title
    except yt_dlp.utils.DownloadError as exc:
        raise PipelineError(f"Failed to download video. Check the URL and your connection.\n{exc}") from exc
    except PipelineError:
        raise
    except Exception as exc:
        raise PipelineError(f"Unexpected error downloading video: {exc}") from exc


def transcribe_video(
    video_path: Path,
    model_size: str,
    log: Callable[[str], None],
) -> tuple[list[TranscriptSegment], str, float]:
    """Transcribe video using faster-whisper with word-level timestamps.

    Returns (segments, detected_language_code, total_duration_seconds).
    """
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    log(
        f"Loading Whisper '{model_size}' model on CPU "
        "(downloads automatically on first run, please wait)..."
    )

    try:
        model = WhisperModel(
            model_size,
            device="cpu",
            compute_type="int8",
            download_root=str(MODELS_DIR),
        )
    except Exception as exc:
        raise PipelineError(f"Failed to load Whisper model '{model_size}': {exc}") from exc

    log("Extracting audio and transcribing with word-level timestamps...")
    try:
        ffmpeg_exe = get_ffmpeg_exe()
        pcm_proc = subprocess.run(
            [
                ffmpeg_exe,
                "-nostdin",
                "-threads",
                "0",
                "-i",
                str(video_path),
                "-f",
                "f32le",
                "-ac",
                "1",
                "-acodec",
                "pcm_f32le",
                "-ar",
                "16000",
                "-",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        if pcm_proc.returncode != 0 or not pcm_proc.stdout:
            tail = "\n".join(pcm_proc.stderr.decode("utf-8", errors="replace").splitlines()[-10:])
            raise PipelineError(f"Failed to extract audio from video:\n{tail}")

        audio_array = np.frombuffer(pcm_proc.stdout, dtype=np.float32)
        raw_segments, info = model.transcribe(
            audio_array,
            word_timestamps=True,
            vad_filter=True,
        )
        segments: list[TranscriptSegment] = []
        for seg in raw_segments:
            words = [
                WordTimestamp(
                    word=w.word.strip(),
                    start=float(w.start),
                    end=float(w.end),
                )
                for w in (seg.words or [])
                if w.word and w.word.strip()
            ]
            text = seg.text.strip()
            if text:
                segments.append(
                    TranscriptSegment(
                        start=float(seg.start),
                        end=float(seg.end),
                        text=text,
                        words=words,
                    )
                )
    except PipelineError:
        raise
    except Exception as exc:
        raise PipelineError(f"Transcription failed: {exc}") from exc

    if not segments:
        raise PipelineError("No speech was detected in this video.")

    lang_code = str(getattr(info, "language", "en") or "en")
    duration = float(getattr(info, "duration", 0.0) or segments[-1].end)
    lang_name = LANGUAGE_NAMES.get(lang_code, lang_code)
    log(f"Transcription complete. Detected language: {lang_name} ({lang_code}), duration: {duration:.1f}s")
    return segments, lang_code, duration


def _format_transcript_for_llm(segments: list[TranscriptSegment]) -> str:
    lines = []
    for seg in segments:
        lines.append(f"[{seg.start:.2f}s - {seg.end:.2f}s] {seg.text}")
    return "\n".join(lines)


def select_viral_moments(
    segments: list[TranscriptSegment],
    language_code: str,
    total_duration: float,
    num_clips: int,
    min_len: int,
    max_len: int,
    api_key: str,
    log: Callable[[str], None],
) -> list[dict]:
    """Use Gemini API free tier to select best viral moments and generate metadata."""
    if not api_key.strip():
        raise PipelineError(
            "Gemini API key is not set. Open Settings and paste your free Gemini API key."
        )

    lang_name = LANGUAGE_NAMES.get(language_code, language_code)
    transcript_text = _format_transcript_for_llm(segments)

    # Adjust effective bounds if the source video itself is shorter than requested clip length
    effective_min = min(min_len, max(5, int(total_duration * 0.5)))
    effective_max = min(max_len, max(effective_min + 2, int(total_duration)))
    actual_clips = num_clips if total_duration >= effective_min * 2 else min(num_clips, 2)

    prompt = f"""You are an expert YouTube Shorts algorithm & growth strategist.
Analyze the timestamped transcript below (total video duration: {total_duration:.1f} seconds) and pick the {actual_clips} highest-retention viral moments.

Algorithm & Selection Rules:
1. HOOK & VIEWED-VS-SWIPED: Start each clip on an immediate bold claim, surprising stat, contrarian insight, or emotional peak (never slow greetings or filler). Each clip MUST be between {effective_min} and {effective_max} seconds long (if the video is shorter than {min_len}s, pick the strongest self-contained segment(s) within 0 to {total_duration:.1f}s).
2. COMPLETION & REWATCH: End each clip right after a clear payoff/punchline so viewers watch 100%+.
3. Exact `start` and `end` timestamps in seconds (numbers, within 0 and {total_duration:.1f}).
4. ALL metadata (`title`, `description`, `tags`, `hook_text`) MUST be written in {lang_name} to match the spoken language of the video.
5. For each clip return:
   - `start`: number (seconds)
   - `end`: number (seconds)
   - `title`: max 65 characters, front-load the main searchable keyword in the first 35 characters (before mobile Shorts truncation), spark curiosity, include exactly 1 relevant emoji, NO false clickbait
   - `description`: Line 1: keyword-rich 1-sentence summary for YouTube Search indexing; Line 2: an engaging question to trigger comments; Line 3: short like/subscribe CTA + 4 relevant hashtags including #Shorts (1 broad + 2-3 specific)
   - `tags`: array of 12-15 mixed SEO keywords (long-tail search phrases + broad niche + topic/entity keywords)
   - `hook_text`: 5-8 punchy curiosity-gap words to display on screen for the first 2 seconds

Return ONLY a JSON array of objects with those exact keys.

Transcript:
{transcript_text}
"""

    log(f"Sending transcript to Gemini API to select {actual_clips} viral moments in {lang_name}...")
    client = genai.Client(api_key=api_key.strip())

    last_error: Optional[Exception] = None
    candidate_models = ["gemini-3.8-flash", "gemini-2.5-flash"]

    def _try_model(model_name: str) -> Optional[list[dict]]:
        nonlocal last_error
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.7,
                ),
            )
            raw_text = (response.text or "").strip()
            if raw_text.startswith("```"):
                raw_text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text, flags=re.DOTALL)
            parsed = json.loads(raw_text)
            if isinstance(parsed, dict) and "clips" in parsed:
                parsed = parsed["clips"]
            if not isinstance(parsed, list) or not parsed:
                raise PipelineError("Gemini returned an empty or invalid clip list.")
            return _sanitize_clips(parsed[:num_clips], total_duration)
        except PipelineError:
            raise
        except Exception as exc:
            last_error = exc
            log(f"Model {model_name} failed ({exc}), trying fallback if available...")
            return None

    for model_name in candidate_models:
        res = _try_model(model_name)
        if res is not None:
            return res

    # Dynamic discovery fallback in case model names change in the future
    try:
        for m in client.models.list():
            m_name = (getattr(m, "name", "") or "").replace("models/", "")
            methods = getattr(m, "supported_actions", None) or getattr(m, "supported_generation_methods", None) or []
            if "flash" in m_name.lower() and m_name not in candidate_models and (not methods or "generateContent" in methods):
                res = _try_model(m_name)
                if res is not None:
                    return res
    except Exception:
        pass

    raise PipelineError(f"Gemini API error: {last_error}")


def _sanitize_clips(clips: list[dict], total_duration: float) -> list[dict]:
    """Validate and normalize clip timestamps and metadata."""
    sanitized: list[dict] = []
    for item in clips:
        try:
            start = max(0.0, float(item.get("start", 0.0)))
            end = min(total_duration, float(item.get("end", total_duration)))
        except (TypeError, ValueError):
            continue

        if end <= start + 2.0:
            end = min(total_duration, start + 30.0)
        if end <= start + 1.0:
            continue

        title = str(item.get("title") or "Viral Moment 🔥").strip()
        if len(title) > 70:
            title = title[:67].rstrip() + "..."

        description = str(item.get("description") or "").strip()
        if "#Shorts" not in description and "#shorts" not in description:
            description = f"{description}\n\n#Shorts #Viral".strip()

        raw_tags = item.get("tags") or []
        if isinstance(raw_tags, str):
            tags = [t.strip() for t in raw_tags.split(",") if t.strip()]
        else:
            tags = [str(t).strip() for t in raw_tags if str(t).strip()]
        tags = tags[:15]

        hook_text = str(item.get("hook_text") or title).strip()
        hook_words = hook_text.split()
        if len(hook_words) > 10:
            hook_text = " ".join(hook_words[:8])

        sanitized.append(
            {
                "start": round(start, 2),
                "end": round(end, 2),
                "title": title,
                "description": description,
                "tags": tags,
                "hook_text": hook_text,
            }
        )

    if not sanitized:
        raise PipelineError("No valid clip timestamps were returned by Gemini.")
    return sanitized


def _collect_words_in_range(
    segments: list[TranscriptSegment],
    clip_start: float,
    clip_end: float,
) -> list[WordTimestamp]:
    """Extract words falling inside [clip_start, clip_end] with relative timestamps."""
    words: list[WordTimestamp] = []
    for seg in segments:
        if seg.end < clip_start or seg.start > clip_end:
            continue
        if seg.words:
            for w in seg.words:
                if w.end < clip_start or w.start > clip_end:
                    continue
                rel_start = max(0.0, w.start - clip_start)
                rel_end = max(rel_start + 0.08, min(clip_end - clip_start, w.end - clip_start))
                words.append(WordTimestamp(word=w.word, start=rel_start, end=rel_end))
        else:
            # Fallback if word timestamps are missing for a segment
            seg_words = seg.text.split()
            if not seg_words:
                continue
            rel_s = max(0.0, seg.start - clip_start)
            rel_e = max(rel_s + 0.2, min(clip_end - clip_start, seg.end - clip_start))
            step = (rel_e - rel_s) / len(seg_words)
            for idx, token in enumerate(seg_words):
                words.append(
                    WordTimestamp(
                        word=token,
                        start=rel_s + idx * step,
                        end=rel_s + (idx + 1) * step,
                    )
                )
    return words


def _build_ass_subtitles(
    words: list[WordTimestamp],
    hook_text: str,
    ass_path: Path,
) -> None:
    """Create an ASS subtitle file with 2s hook banner and word-highlighted captions."""
    header = """[Script Info]
Title: SS-Video Clipper Subtitles
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Nirmala UI,74,&H00FFFFFF,&H0000FFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,6,3,2,60,60,280,1
Style: Hook,Nirmala UI,66,&H0000FFFF,&H00FFFFFF,&H00000000,&HC0000000,-1,0,0,0,100,100,0,0,3,10,0,8,70,70,180,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: list[str] = []

    if hook_text.strip():
        escaped_hook = _escape_ass_text(hook_text.strip().upper())
        events.append(
            f"Dialogue: 1,0:00:00.00,0:00:02.00,Hook,,0,0,0,,{escaped_hook}"
        )

    # Group words into chunks of 3-4 words for crisp vertical readability
    chunk_size = 3
    for i in range(0, len(words), chunk_size):
        chunk = words[i : i + chunk_size]
        for active_idx, active_word in enumerate(chunk):
            line_start = active_word.start
            if active_idx + 1 < len(chunk):
                line_end = max(active_word.end, chunk[active_idx + 1].start)
            else:
                line_end = active_word.end

            parts: list[str] = []
            for j, w in enumerate(chunk):
                escaped = _escape_ass_text(w.word)
                if j == active_idx:
                    parts.append(r"{\c&H0000FFFF&\fscx112\fscy112}" + escaped + r"{\r}")
                else:
                    parts.append(escaped)

            text_line = " ".join(parts)
            events.append(
                f"Dialogue: 0,{_format_ass_time(line_start)},{_format_ass_time(line_end)},"
                f"Default,,0,0,0,,{text_line}"
            )

    ass_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")


def _analyze_face_segments(
    source_video: Path,
    clip_start: float,
    clip_end: float,
) -> list[tuple[float, float, str, float]]:
    """Analyze clip frames with OpenCV Haar cascade to pick per-shot crop mode.

    Returns list of (rel_start, rel_end, mode, center_x_norm) where mode is
    'face', 'split', or 'blur'. Falls back to Fit+Blur if OpenCV is unavailable.
    """
    duration = max(1.0, clip_end - clip_start)
    try:
        import cv2
    except Exception:
        return [(0.0, duration, "blur", 0.5)]

    cascade_path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
    if not cascade_path.exists():
        return [(0.0, duration, "blur", 0.5)]

    face_cascade = cv2.CascadeClassifier(str(cascade_path))
    cap = cv2.VideoCapture(str(source_video))
    if not cap.isOpened():
        return [(0.0, duration, "blur", 0.5)]

    sample_step = 0.5
    samples: list[tuple[float, str, float]] = []
    try:
        t = 0.0
        while t < duration - 0.1:
            cap.set(cv2.CAP_PROP_POS_MSEC, (clip_start + t) * 1000.0)
            ok, frame = cap.read()
            if not ok or frame is None:
                break

            h, w = frame.shape[:2]
            target_w = 480
            scale = target_w / float(w)
            small = cv2.resize(frame, (target_w, max(1, int(h * scale))))
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)

            faces = face_cascade.detectMultiScale(
                gray,
                scaleFactor=1.15,
                minNeighbors=5,
                minSize=(28, 28),
            )

            if len(faces) >= 2:
                sorted_faces = sorted(faces, key=lambda f: f[2] * f[3], reverse=True)
                f1, f2 = sorted_faces[0], sorted_faces[1]
                c1 = (f1[0] + f1[2] * 0.5) / target_w
                c2 = (f2[0] + f2[2] * 0.5) / target_w
                if abs(c1 - c2) > 0.25:
                    samples.append((t, "split", 0.5))
                else:
                    samples.append((t, "face", c1))
            elif len(faces) == 1:
                f1 = faces[0]
                cx = (f1[0] + f1[2] * 0.5) / target_w
                samples.append((t, "face", cx))
            else:
                samples.append((t, "blur", 0.5))

            t += sample_step
    finally:
        cap.release()

    if not samples:
        return [(0.0, duration, "blur", 0.5)]

    # Group consecutive samples into stable shot segments (min 1.0s to avoid flicker)
    raw_segs: list[tuple[float, float, str, list[float]]] = []
    for t, mode, cx in samples:
        if not raw_segs:
            raw_segs.append((t, min(duration, t + sample_step), mode, [cx]))
            continue
        prev_s, _, prev_m, prev_cxs = raw_segs[-1]
        prev_avg = sum(prev_cxs) / len(prev_cxs)
        same_shot = (mode == prev_m) and (mode != "face" or abs(cx - prev_avg) < 0.14)
        if same_shot:
            prev_cxs.append(cx)
            raw_segs[-1] = (prev_s, min(duration, t + sample_step), prev_m, prev_cxs)
        else:
            raw_segs.append((t, min(duration, t + sample_step), mode, [cx]))

    merged: list[tuple[float, float, str, float]] = []
    for s, e, m, cxs in raw_segs:
        avg_cx = sum(cxs) / len(cxs)
        if merged and (e - s) < 1.0:
            ps, _, pm, pcx = merged[-1]
            merged[-1] = (ps, e, pm, pcx)
        else:
            merged.append((s, e, m, avg_cx))

    if merged:
        ps, _, pm, pcx = merged[-1]
        merged[-1] = (ps, duration, pm, pcx)
    return merged


def _build_video_filter_args(
    mode: str,
    cx: float,
    ass_name: Optional[str],
    include_audio: bool = True,
) -> list[str]:
    """Return FFmpeg filter arguments for a 1080x1920 layout mode."""
    ass_suffix = f",ass={ass_name}" if ass_name else ""
    audio_map = ["-map", "0:a?"] if include_audio else []
    if mode == "split":
        fc = (
            "[0:v]split=2[left][right];"
            "[left]crop=iw/2:ih:0:0,scale=1080:960:force_original_aspect_ratio=increase,crop=1080:960[top];"
            "[right]crop=iw/2:ih:iw/2:0,scale=1080:960:force_original_aspect_ratio=increase,crop=1080:960[bot];"
            f"[top][bot]vstack=inputs=2{ass_suffix}[vout]"
        )
        return ["-filter_complex", fc, "-map", "[vout]", *audio_map]
    if mode == "blur":
        fc = (
            "[0:v]split=2[bg][fg];"
            "[bg]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=20:5[bg_blur];"
            "[fg]scale=1080:-2[fg_scaled];"
            f"[bg_blur][fg_scaled]overlay=(W-w)/2:(H-h)/2{ass_suffix}[vout]"
        )
        return ["-filter_complex", fc, "-map", "[vout]", *audio_map]
    if mode == "face":
        clamped_cx = max(0.0, min(1.0, cx))
        vf = (
            "scale=1080:1920:force_original_aspect_ratio=increase,"
            f"crop=1080:1920:x='max(0,min(iw-1080,iw*{clamped_cx:.4f}-540))':y='(ih-1920)/2'"
            f"{ass_suffix}"
        )
        return ["-vf", vf]

    vf = (
        "scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920"
        f"{ass_suffix}"
    )
    return ["-vf", vf]


def render_clip(
    source_video: Path,
    output_mp4: Path,
    clip_start: float,
    clip_end: float,
    hook_text: str,
    segments: list[TranscriptSegment],
    ffmpeg_exe: str,
    layout: str = "Auto Face-Track",
) -> None:
    """Cut, format to 9:16 (1080x1920), and burn hook_text + word-highlighted subtitles."""
    duration = max(1.0, clip_end - clip_start)
    words = _collect_words_in_range(segments, clip_start, clip_end)
    mode = LAYOUT_MODES.get(layout, layout.lower())

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        ass_path = tmp_path / "subtitles.ass"
        _build_ass_subtitles(words, hook_text, ass_path)

        if mode == "auto":
            shot_segments = _analyze_face_segments(source_video, clip_start, clip_end)
        else:
            shot_segments = [(0.0, duration, mode, 0.5)]

        if len(shot_segments) == 1:
            _, _, seg_mode, seg_cx = shot_segments[0]
            cmd = [
                ffmpeg_exe,
                "-y",
                "-ss",
                f"{clip_start:.3f}",
                "-i",
                str(source_video.resolve()),
                "-t",
                f"{duration:.3f}",
                *_build_video_filter_args(seg_mode, seg_cx, ass_path.name),
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "23",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                "-movflags",
                "+faststart",
                str(output_mp4.resolve()),
            ]
            proc = subprocess.run(
                cmd,
                cwd=tmpdir,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            if proc.returncode != 0 or not output_mp4.exists():
                tail = "\n".join(proc.stderr.splitlines()[-15:])
                raise PipelineError(f"FFmpeg failed rendering {output_mp4.name}:\n{tail}")
            return

        # Multi-shot clip: render each shot segment (video-only), concat, mux audio + subtitles
        part_files: list[Path] = []
        for idx, (s_rel, e_rel, seg_mode, seg_cx) in enumerate(shot_segments):
            part_mp4 = tmp_path / f"part_{idx}.mp4"
            seg_dur = max(0.2, e_rel - s_rel)
            filter_args = _build_video_filter_args(seg_mode, seg_cx, None, include_audio=False)
            part_cmd = [
                ffmpeg_exe,
                "-y",
                "-ss",
                f"{clip_start + s_rel:.3f}",
                "-i",
                str(source_video.resolve()),
                "-t",
                f"{seg_dur:.3f}",
                *filter_args,
                "-an",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-crf",
                "20",
                str(part_mp4),
            ]
            p = subprocess.run(
                part_cmd,
                cwd=tmpdir,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            if p.returncode != 0 or not part_mp4.exists():
                tail = "\n".join(p.stderr.splitlines()[-15:])
                raise PipelineError(f"FFmpeg failed rendering shot {idx} of {output_mp4.name}:\n{tail}")
            part_files.append(part_mp4)

        concat_txt = tmp_path / "concat.txt"
        concat_txt.write_text(
            "\n".join(f"file '{pf.name}'" for pf in part_files),
            encoding="utf-8",
        )

        final_cmd = [
            ffmpeg_exe,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            concat_txt.name,
            "-ss",
            f"{clip_start:.3f}",
            "-t",
            f"{duration:.3f}",
            "-i",
            str(source_video.resolve()),
            "-map",
            "0:v:0",
            "-map",
            "1:a?",
            "-vf",
            f"ass={ass_path.name}",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(output_mp4.resolve()),
        ]
        proc = subprocess.run(
            final_cmd,
            cwd=tmpdir,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode != 0 or not output_mp4.exists():
            tail = "\n".join(proc.stderr.splitlines()[-15:])
            raise PipelineError(f"FFmpeg failed assembling {output_mp4.name}:\n{tail}")


def save_clip_metadata(
    output_dir: Path,
    clips_data: list[dict],
    language_code: str,
    rendered_paths: list[Path],
) -> list[ClipResult]:
    """Write clip_N.txt, clip_N.json, and metadata.csv in output_dir."""
    results: list[ClipResult] = []
    csv_path = output_dir / "metadata.csv"

    with csv_path.open("w", newline="", encoding="utf-8-sig") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(
            ["clip", "start", "end", "language", "title", "hook_text", "description", "tags", "video_file"]
        )

        for idx, (clip, mp4_path) in enumerate(zip(clips_data, rendered_paths), start=1):
            txt_path = output_dir / f"clip_{idx}.txt"
            json_path = output_dir / f"clip_{idx}.json"

            tags_str = ", ".join(clip["tags"])
            txt_content = (
                f"TITLE:\n{clip['title']}\n\n"
                f"DESCRIPTION:\n{clip['description']}\n\n"
                f"TAGS:\n{tags_str}\n\n"
                f"HOOK TEXT (first 2s):\n{clip['hook_text']}\n"
            )
            txt_path.write_text(txt_content, encoding="utf-8")

            json_payload = {
                "clip": idx,
                "start": clip["start"],
                "end": clip["end"],
                "language": language_code,
                "title": clip["title"],
                "description": clip["description"],
                "tags": clip["tags"],
                "hook_text": clip["hook_text"],
                "video_file": mp4_path.name,
            }
            json_path.write_text(
                json.dumps(json_payload, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )

            writer.writerow(
                [
                    idx,
                    clip["start"],
                    clip["end"],
                    language_code,
                    clip["title"],
                    clip["hook_text"],
                    clip["description"],
                    tags_str,
                    mp4_path.name,
                ]
            )

            results.append(
                ClipResult(
                    index=idx,
                    start=clip["start"],
                    end=clip["end"],
                    title=clip["title"],
                    description=clip["description"],
                    tags=clip["tags"],
                    hook_text=clip["hook_text"],
                    language=language_code,
                    video_path=str(mp4_path),
                    txt_path=str(txt_path),
                    json_path=str(json_path),
                )
            )

    return results


def run_pipeline(
    source: str,
    output_dir: Path | str,
    whisper_model: str = "small",
    num_clips: int = 5,
    clip_length: str = "30-60s",
    layout: str = "Auto Face-Track",
    api_key: Optional[str] = None,
    log: Optional[Callable[[str], None]] = None,
    progress: Optional[Callable[[float], None]] = None,
) -> list[ClipResult]:
    """Run the full end-to-end video clipping pipeline."""
    log_fn = log or (lambda msg: print(msg, flush=True))
    prog_fn = progress or (lambda val: None)

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    resolved_key = (api_key if api_key is not None else load_api_key()).strip()
    if not resolved_key:
        raise PipelineError(
            "Gemini API key is missing. Please add your free Gemini API key in Settings."
        )

    min_len, max_len = CLIP_LENGTH_RANGES.get(clip_length, (30, 60))
    ffmpeg_exe = get_ffmpeg_exe()

    prog_fn(0.05)
    with tempfile.TemporaryDirectory() as work_tmp:
        video_path, _ = download_video(source, Path(work_tmp), log_fn)
        prog_fn(0.25)

        segments, lang_code, total_duration = transcribe_video(video_path, whisper_model, log_fn)
        prog_fn(0.50)

        clips_data = select_viral_moments(
            segments=segments,
            language_code=lang_code,
            total_duration=total_duration,
            num_clips=num_clips,
            min_len=min_len,
            max_len=max_len,
            api_key=resolved_key,
            log=log_fn,
        )
        prog_fn(0.65)

        rendered_paths: list[Path] = []
        total = len(clips_data)
        for idx, clip in enumerate(clips_data, start=1):
            mp4_path = out_dir / f"clip_{idx}.mp4"
            log_fn(
                f"Rendering clip {idx}/{total} ({clip['start']:.1f}s - {clip['end']:.1f}s): "
                f"{clip['title']}"
            )
            render_clip(
                source_video=video_path,
                output_mp4=mp4_path,
                clip_start=clip["start"],
                clip_end=clip["end"],
                hook_text=clip["hook_text"],
                segments=segments,
                ffmpeg_exe=ffmpeg_exe,
                layout=layout,
            )
            rendered_paths.append(mp4_path)
            prog_fn(0.65 + 0.30 * (idx / total))

        results = save_clip_metadata(out_dir, clips_data, lang_code, rendered_paths)
        prog_fn(1.0)
        log_fn(f"Done! Saved {len(results)} clips and metadata to {out_dir}")
        return results
