"""User registration, reward unlock, and GitHub release auto-update checker."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Optional

import requests

from .pipeline import CONFIG_FILE

APP_VERSION = "1.4.1"
GITHUB_REPO = "officialmailsubhadip-ux/SS-Video-Clipper"
GITHUB_REPO_URL = f"https://github.com/{GITHUB_REPO}"
GITHUB_RELEASES_URL = f"{GITHUB_REPO_URL}/releases"
GITHUB_LATEST_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"

# Paste your deployed Google Apps Script Web App URL here (ends with /exec)
REGISTRATION_ENDPOINT = "https://script.google.com/macros/s/AKfycbwnMV45MhPE6BFiwmnsaE0ie4OiTjTYx4qsphBeyoDEaeMb3Oq3nypfkMESg5aqjC0J/exec"

GRACE_PERIOD_SECONDS = 3 * 24 * 60 * 60  # 3 days before update becomes forced


@dataclass
class UpdateInfo:
    """Details about an available GitHub release update."""

    latest_version: str
    download_url: str
    release_notes: str
    is_forced: bool
    days_remaining: int


def _load_config() -> dict:
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except (OSError, json.JSONDecodeError):
            pass
    return {}


def _save_config(data: dict) -> None:
    CONFIG_FILE.write_text(
        json.dumps(data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def _parse_version(tag: str) -> tuple[int, ...]:
    cleaned = tag.strip().lstrip("vV")
    parts = re.findall(r"\d+", cleaned)
    return tuple(int(p) for p in parts) if parts else (0,)


def is_user_registered() -> bool:
    """Return True if the user has already completed first-time registration."""
    return bool(_load_config().get("registered", False))


def get_registered_user() -> tuple[str, str]:
    """Return (name, email) of the registered user."""
    cfg = _load_config()
    return str(cfg.get("user_name", "")), str(cfg.get("user_email", ""))


def is_valid_email(email: str) -> bool:
    return bool(re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email.strip()))


def register_user(
    name: str,
    email: str,
    rating: int,
    comment: str,
    starred_clicked: bool,
) -> tuple[bool, str]:
    """Send user registration to Google Apps Script and save local unlock state."""
    name = name.strip()
    email = email.strip()
    if len(name) < 2:
        return False, "Please enter your name."
    if not is_valid_email(email):
        return False, "Please enter a valid email address."

    payload = {
        "name": name,
        "email": email,
        "platform": "Windows Desktop",
        "version": f"v{APP_VERSION}",
        "rating": rating,
        "comment": comment.strip(),
        "starred_clicked": starred_clicked,
    }

    if REGISTRATION_ENDPOINT.strip():
        try:
            resp = requests.post(REGISTRATION_ENDPOINT.strip(), json=payload, timeout=10)
            if resp.status_code >= 400:
                return False, f"Server error ({resp.status_code}). Please try again."
        except requests.RequestException as exc:
            return False, f"Network error: please check your internet connection.\n{exc}"

    cfg = _load_config()
    cfg["registered"] = True
    cfg["user_name"] = name
    cfg["user_email"] = email
    cfg["registered_at"] = int(time.time())
    _save_config(cfg)
    return True, "Reward unlocked!"


def check_for_updates() -> Optional[UpdateInfo]:
    """Check GitHub Releases for a newer version; enforce after 3-day grace period."""
    try:
        resp = requests.get(
            GITHUB_LATEST_API,
            headers={"Accept": "application/vnd.github+json"},
            timeout=4,
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
    except Exception:
        return None

    latest_tag = str(data.get("tag_name") or "").strip()
    if not latest_tag or _parse_version(latest_tag) <= _parse_version(APP_VERSION):
        return None

    # Prefer direct .exe asset URL if present, otherwise release page
    download_url = str(data.get("html_url") or GITHUB_RELEASES_URL)
    for asset in data.get("assets") or []:
        name = str(asset.get("name") or "")
        if name.lower().endswith(".exe"):
            download_url = str(asset.get("browser_download_url") or download_url)
            break

    notes = str(data.get("body") or "Bug fixes and improvements.").strip()
    if len(notes) > 400:
        notes = notes[:397].rstrip() + "..."

    cfg = _load_config()
    seen_map = cfg.get("update_first_seen")
    if not isinstance(seen_map, dict):
        seen_map = {}

    now = int(time.time())
    if latest_tag not in seen_map:
        seen_map[latest_tag] = now
        cfg["update_first_seen"] = seen_map
        _save_config(cfg)

    first_seen = int(seen_map[latest_tag])
    elapsed = max(0, now - first_seen)
    is_forced = elapsed >= GRACE_PERIOD_SECONDS
    remaining_sec = max(0, GRACE_PERIOD_SECONDS - elapsed)
    days_remaining = max(1, (remaining_sec + 86399) // 86400) if not is_forced else 0

    return UpdateInfo(
        latest_version=latest_tag,
        download_url=download_url,
        release_notes=notes,
        is_forced=is_forced,
        days_remaining=days_remaining,
    )
