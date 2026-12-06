"""CustomTkinter desktop GUI for SS-Video Clipper."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from .pipeline import (
    ClipResult,
    DEFAULT_OUTPUT_DIR,
    PipelineError,
    load_api_key,
    run_pipeline,
    save_api_key,
)
from .server import PhoneModeServer, generate_qr_image
from .user_system import (
    APP_VERSION,
    GITHUB_REPO_URL,
    UpdateInfo,
    check_for_updates,
    is_user_registered,
    register_user,
)

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")


class SettingsDialog(ctk.CTkToplevel):
    """Modal dialog for configuring and saving the Gemini API key locally."""

    def __init__(self, parent: ctk.CTk) -> None:
        super().__init__(parent)
        self.title("Settings - Gemini API Key")
        self.geometry("480x250")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        ctk.CTkLabel(
            self,
            text="Gemini API Key (Free Tier)",
            font=ctk.CTkFont(size=16, weight="bold"),
        ).pack(anchor="w", padx=20, pady=(18, 4))

        ctk.CTkLabel(
            self,
            text="Saved locally to .env (never hardcoded or committed).\n"
            "Get a free key at: https://aistudio.google.com/apikey",
            justify="left",
            text_color="#94a3b8",
            font=ctk.CTkFont(size=12),
        ).pack(anchor="w", padx=20, pady=(0, 12))

        self.key_var = ctk.StringVar(value=load_api_key())
        self.entry = ctk.CTkEntry(
            self,
            textvariable=self.key_var,
            placeholder_text="AIza...",
            show="*",
            width=440,
            height=36,
        )
        self.entry.pack(padx=20, pady=(0, 8))

        self.show_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            self,
            text="Show API key",
            variable=self.show_var,
            command=self._toggle_show,
        ).pack(anchor="w", padx=20, pady=(0, 14))

        btn_row = ctk.CTkFrame(self, fg_color="transparent")
        btn_row.pack(fill="x", padx=20)

        ctk.CTkButton(btn_row, text="Save", width=110, command=self._save).pack(side="right")
        ctk.CTkButton(
            btn_row,
            text="Cancel",
            width=100,
            fg_color="#334155",
            hover_color="#475569",
            command=self.destroy,
        ).pack(side="right", padx=(0, 10))

    def _toggle_show(self) -> None:
        self.entry.configure(show="" if self.show_var.get() else "*")

    def _save(self) -> None:
        key = self.key_var.get().strip()
        if not key:
            messagebox.showwarning("Missing Key", "Please paste a valid Gemini API key.", parent=self)
            return
        save_api_key(key)
        messagebox.showinfo("Saved", "Gemini API key saved locally to .env.", parent=self)
        self.destroy()


class PhoneModeDialog(ctk.CTkToplevel):
    """Modal dialog displaying the Phone Mode URL and QR code."""

    def __init__(self, parent: ctk.CTk, server: PhoneModeServer, url: str) -> None:
        super().__init__(parent)
        self.server = server
        self.title("Phone Mode - Local WiFi Remote")
        self.geometry("380x460")
        self.resizable(False, False)
        self.transient(parent)

        ctk.CTkLabel(
            self,
            text="Scan with your phone",
            font=ctk.CTkFont(size=17, weight="bold"),
        ).pack(pady=(16, 4))

        ctk.CTkLabel(
            self,
            text="Make sure your phone is on the same WiFi network.",
            text_color="#94a3b8",
            font=ctk.CTkFont(size=12),
        ).pack(pady=(0, 12))

        qr_pil = generate_qr_image(url)
        self.qr_img = ctk.CTkImage(light_image=qr_pil, dark_image=qr_pil, size=(230, 230))
        ctk.CTkLabel(self, image=self.qr_img, text="").pack(pady=(0, 12))

        url_box = ctk.CTkEntry(self, width=300, justify="center")
        url_box.insert(0, url)
        url_box.configure(state="readonly")
        url_box.pack(pady=(0, 14))

        ctk.CTkButton(
            self,
            text="Stop Phone Mode Server",
            fg_color="#dc2626",
            hover_color="#b91c1c",
            command=self._stop_and_close,
        ).pack()

        self.protocol("WM_DELETE_WINDOW", self.destroy)

    def _stop_and_close(self) -> None:
        self.server.stop()
        self.destroy()


class UpdateDialog(ctk.CTkToplevel):
    """Update notification dialog with 3-day grace period before forcing update."""

    def __init__(self, parent: ctk.CTk, info: UpdateInfo) -> None:
        super().__init__(parent)
        self.parent = parent
        self.info = info
        self.title("Update Available" if not info.is_forced else "Update Required")
        self.geometry("460x320")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        heading = (
            f"Update Required ({info.latest_version})"
            if info.is_forced
            else f"New Version Available: {info.latest_version}"
        )
        ctk.CTkLabel(
            self,
            text=heading,
            font=ctk.CTkFont(size=17, weight="bold"),
            text_color="#f87171" if info.is_forced else "#38bdf8",
        ).pack(anchor="w", padx=20, pady=(18, 6))

        sub = (
            "Your 3-day grace period has ended. Please update to continue using SS-Video Clipper."
            if info.is_forced
            else f"Current version: v{APP_VERSION} · You can skip for {info.days_remaining} more day(s)."
        )
        ctk.CTkLabel(
            self,
            text=sub,
            wraplength=420,
            justify="left",
            text_color="#94a3b8",
            font=ctk.CTkFont(size=12),
        ).pack(anchor="w", padx=20, pady=(0, 10))

        notes_box = ctk.CTkTextbox(self, height=130)
        notes_box.insert("1.0", info.release_notes)
        notes_box.configure(state="disabled")
        notes_box.pack(fill="x", padx=20, pady=(0, 14))

        btn_row = ctk.CTkFrame(self, fg_color="transparent")
        btn_row.pack(fill="x", padx=20)

        ctk.CTkButton(
            btn_row,
            text="Download Update",
            width=150,
            command=self._download,
        ).pack(side="right")

        if not info.is_forced:
            ctk.CTkButton(
                btn_row,
                text=f"Later ({info.days_remaining}d left)",
                width=140,
                fg_color="#334155",
                hover_color="#475569",
                command=self.destroy,
            ).pack(side="right", padx=(0, 10))
            self.protocol("WM_DELETE_WINDOW", self.destroy)
        else:
            self.protocol("WM_DELETE_WINDOW", self._exit_app)

    def _download(self) -> None:
        webbrowser.open(self.info.download_url)
        if self.info.is_forced:
            self._exit_app()
        else:
            self.destroy()

    def _exit_app(self) -> None:
        self.destroy()
        self.parent.destroy()


class OnboardingDialog(ctk.CTkToplevel):
    """First-time login + GitHub star/rating/comment + reward unlock dialog."""

    def __init__(self, parent: ctk.CTk) -> None:
        super().__init__(parent)
        self.parent = parent
        self.title("Welcome to SS-Video Clipper")
        self.geometry("490x500")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        self.protocol("WM_DELETE_WINDOW", self._exit_app)

        self._starred_clicked = False

        ctk.CTkLabel(
            self,
            text="Unlock Free Access",
            font=ctk.CTkFont(size=20, weight="bold"),
        ).pack(anchor="w", padx=22, pady=(18, 4))

        ctk.CTkLabel(
            self,
            text="Sign in once with your Name & Email, star our GitHub repo,\nand leave a quick rating/comment to unlock your reward!",
            justify="left",
            text_color="#94a3b8",
            font=ctk.CTkFont(size=12),
        ).pack(anchor="w", padx=22, pady=(0, 14))

        ctk.CTkLabel(self, text="Your Name").pack(anchor="w", padx=22)
        self.name_var = ctk.StringVar()
        ctk.CTkEntry(self, textvariable=self.name_var, placeholder_text="Enter your name", width=446, height=34).pack(
            padx=22, pady=(2, 10)
        )

        ctk.CTkLabel(self, text="Your Email").pack(anchor="w", padx=22)
        self.email_var = ctk.StringVar()
        ctk.CTkEntry(self, textvariable=self.email_var, placeholder_text="you@example.com", width=446, height=34).pack(
            padx=22, pady=(2, 12)
        )

        star_row = ctk.CTkFrame(self, fg_color="transparent")
        star_row.pack(fill="x", padx=22, pady=(0, 10))

        self.star_btn = ctk.CTkButton(
            star_row,
            text="⭐ Star on GitHub",
            width=180,
            fg_color="#ca8a04",
            hover_color="#a16207",
            command=self._open_star,
        )
        self.star_btn.pack(side="left")

        ctk.CTkLabel(star_row, text="Rating:", padx=12).pack(side="left")
        self.rating_var = ctk.StringVar(value="5")
        ctk.CTkOptionMenu(
            star_row,
            values=["5", "4", "3", "2", "1"],
            variable=self.rating_var,
            width=80,
        ).pack(side="left")

        ctk.CTkLabel(self, text="Comment / Feedback (optional)").pack(anchor="w", padx=22)
        self.comment_box = ctk.CTkTextbox(self, height=70, width=446)
        self.comment_box.pack(padx=22, pady=(4, 14))

        self.submit_btn = ctk.CTkButton(
            self,
            text="Claim Reward & Unlock Access",
            height=40,
            font=ctk.CTkFont(size=14, weight="bold"),
            command=self._submit,
        )
        self.submit_btn.pack(fill="x", padx=22)

    def _open_star(self) -> None:
        self._starred_clicked = True
        self.star_btn.configure(text="⭐ Starred on GitHub ✓", fg_color="#16a34a", hover_color="#15803d")
        webbrowser.open(GITHUB_REPO_URL)

    def _submit(self) -> None:
        name = self.name_var.get().strip()
        email = self.email_var.get().strip()
        rating = int(self.rating_var.get())
        comment = self.comment_box.get("1.0", "end").strip()

        self.submit_btn.configure(state="disabled", text="Unlocking...")

        def worker() -> None:
            ok, msg = register_user(name, email, rating, comment, self._starred_clicked)
            if ok:
                self.after(0, self._on_success)
            else:
                self.after(0, lambda: self._on_error(msg))

        threading.Thread(target=worker, daemon=True).start()

    def _on_success(self) -> None:
        messagebox.showinfo(
            "Reward Unlocked!",
            "🎉 Reward Unlocked!\nThank you for signing in and supporting SS-Video Clipper. You now have full access!",
            parent=self,
        )
        self.destroy()

    def _on_error(self, msg: str) -> None:
        self.submit_btn.configure(state="normal", text="Claim Reward & Unlock Access")
        messagebox.showerror("Registration Failed", msg, parent=self)

    def _exit_app(self) -> None:
        self.destroy()
        self.parent.destroy()


class ClipperApp(ctk.CTk):
    """Main desktop window for SS-Video Clipper."""

    def __init__(self) -> None:
        super().__init__()
        self.title("SS-Video Clipper")
        self.geometry("960x760")
        self.minsize(820, 660)

        self._is_running = False
        self._output_dir = DEFAULT_OUTPUT_DIR
        self._output_dir.mkdir(parents=True, exist_ok=True)
        self._phone_server = PhoneModeServer(lambda: self._output_dir)
        self._phone_dialog: PhoneModeDialog | None = None

        self._build_ui()
        self.after(300, self._run_startup_checks)

    def _run_startup_checks(self) -> None:
        if not is_user_registered():
            OnboardingDialog(self)

        def _check_update() -> None:
            info = check_for_updates()
            if info is not None:
                self.after(0, lambda: UpdateDialog(self, info))

        threading.Thread(target=_check_update, daemon=True).start()

    def _build_ui(self) -> None:
        # Header
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=20, pady=(16, 10))

        ctk.CTkLabel(
            header,
            text="SS-Video Clipper",
            font=ctk.CTkFont(size=22, weight="bold"),
        ).pack(side="left")

        ctk.CTkButton(
            header,
            text="Settings (API Key)",
            width=140,
            fg_color="#334155",
            hover_color="#475569",
            command=self._open_settings,
        ).pack(side="right")

        ctk.CTkButton(
            header,
            text="Phone Mode",
            width=120,
            fg_color="#0f766e",
            hover_color="#0d9488",
            command=self._open_phone_mode,
        ).pack(side="right", padx=(0, 10))

        # Source input card
        source_frame = ctk.CTkFrame(self)
        source_frame.pack(fill="x", padx=20, pady=6)

        ctk.CTkLabel(source_frame, text="YouTube Link or Local Video:", font=ctk.CTkFont(weight="bold")).pack(
            anchor="w", padx=14, pady=(10, 4)
        )

        input_row = ctk.CTkFrame(source_frame, fg_color="transparent")
        input_row.pack(fill="x", padx=14, pady=(0, 12))

        self.source_var = ctk.StringVar()
        self.source_entry = ctk.CTkEntry(
            input_row,
            textvariable=self.source_var,
            placeholder_text="Paste YouTube URL (https://youtube.com/watch?v=...) or choose a local file",
            height=36,
        )
        self.source_entry.pack(side="left", fill="x", expand=True, padx=(0, 10))

        ctk.CTkButton(
            input_row,
            text="Choose Local Video",
            width=160,
            height=36,
            fg_color="#334155",
            hover_color="#475569",
            command=self._pick_local_video,
        ).pack(side="right")

        # Options card
        opts_frame = ctk.CTkFrame(self)
        opts_frame.pack(fill="x", padx=20, pady=6)

        grid = ctk.CTkFrame(opts_frame, fg_color="transparent")
        grid.pack(fill="x", padx=14, pady=12)

        # Whisper Model
        ctk.CTkLabel(grid, text="Whisper Model").grid(row=0, column=0, sticky="w", padx=(0, 16))
        self.model_var = ctk.StringVar(value="small")
        ctk.CTkOptionMenu(
            grid,
            values=["tiny", "base", "small", "medium"],
            variable=self.model_var,
            width=130,
        ).grid(row=1, column=0, sticky="w", padx=(0, 16), pady=(4, 0))

        # Number of clips
        ctk.CTkLabel(grid, text="Number of Clips").grid(row=0, column=1, sticky="w", padx=(0, 16))
        self.num_clips_var = ctk.StringVar(value="5")
        ctk.CTkOptionMenu(
            grid,
            values=["1", "2", "3", "4", "5"],
            variable=self.num_clips_var,
            width=110,
        ).grid(row=1, column=1, sticky="w", padx=(0, 16), pady=(4, 0))

        # Clip length
        ctk.CTkLabel(grid, text="Clip Length").grid(row=0, column=2, sticky="w", padx=(0, 16))
        self.length_var = ctk.StringVar(value="30-60s")
        ctk.CTkOptionMenu(
            grid,
            values=["15-30s", "30-60s", "45-60s"],
            variable=self.length_var,
            width=120,
        ).grid(row=1, column=2, sticky="w", padx=(0, 16), pady=(4, 0))

        # Video Layout (Auto Face-Track handles 1-person, 2-person, and B-roll shots)
        ctk.CTkLabel(grid, text="Layout").grid(row=0, column=3, sticky="w", padx=(0, 16))
        self.layout_var = ctk.StringVar(value="Auto Face-Track")
        ctk.CTkOptionMenu(
            grid,
            values=["Auto Face-Track", "Fit + Blur", "Split Top/Bottom", "Center Crop"],
            variable=self.layout_var,
            width=155,
        ).grid(row=1, column=3, sticky="w", padx=(0, 16), pady=(4, 0))

        # Output folder picker
        ctk.CTkLabel(grid, text="Output Folder").grid(row=0, column=4, sticky="w")
        out_row = ctk.CTkFrame(grid, fg_color="transparent")
        out_row.grid(row=1, column=4, sticky="ew", pady=(4, 0))
        grid.columnconfigure(4, weight=1)

        self.output_var = ctk.StringVar(value=str(self._output_dir))
        ctk.CTkEntry(out_row, textvariable=self.output_var, state="readonly").pack(
            side="left", fill="x", expand=True, padx=(0, 8)
        )
        ctk.CTkButton(
            out_row,
            text="Browse",
            width=90,
            fg_color="#334155",
            hover_color="#475569",
            command=self._pick_output_folder,
        ).pack(side="right")

        # Controls + Progress
        ctrl_frame = ctk.CTkFrame(self, fg_color="transparent")
        ctrl_frame.pack(fill="x", padx=20, pady=8)

        self.start_btn = ctk.CTkButton(
            ctrl_frame,
            text="Start Clipping",
            height=40,
            font=ctk.CTkFont(size=14, weight="bold"),
            command=self._start_pipeline,
        )
        self.start_btn.pack(side="left", padx=(0, 10))

        self.open_out_btn = ctk.CTkButton(
            ctrl_frame,
            text="Open Output Folder",
            height=40,
            fg_color="#16a34a",
            hover_color="#15803d",
            command=self._open_output_folder,
        )
        self.open_out_btn.pack(side="left")

        self.progress_bar = ctk.CTkProgressBar(ctrl_frame)
        self.progress_bar.set(0)
        self.progress_bar.pack(side="right", fill="x", expand=True, padx=(16, 0))

        # Live Log
        ctk.CTkLabel(self, text="Live Log:", font=ctk.CTkFont(weight="bold")).pack(
            anchor="w", padx=20, pady=(4, 2)
        )
        self.log_box = ctk.CTkTextbox(self, height=140, state="disabled")
        self.log_box.pack(fill="x", padx=20, pady=(0, 8))

        # Results Panel
        ctk.CTkLabel(self, text="Generated Clips & YouTube Metadata:", font=ctk.CTkFont(weight="bold")).pack(
            anchor="w", padx=20, pady=(2, 4)
        )
        self.results_scroll = ctk.CTkScrollableFrame(self)
        self.results_scroll.pack(fill="both", expand=True, padx=20, pady=(0, 16))

    def _append_log(self, msg: str) -> None:
        def _update() -> None:
            self.log_box.configure(state="normal")
            self.log_box.insert("end", msg + "\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")

        self.after(0, _update)

    def _set_progress(self, value: float) -> None:
        self.after(0, lambda: self.progress_bar.set(value))

    def _open_settings(self) -> None:
        SettingsDialog(self)

    def _open_phone_mode(self) -> None:
        url = self._phone_server.start()
        self._append_log(f"Phone Mode active at {url}")
        if self._phone_dialog is not None and self._phone_dialog.winfo_exists():
            self._phone_dialog.focus()
            return
        self._phone_dialog = PhoneModeDialog(self, self._phone_server, url)

    def _pick_local_video(self) -> None:
        path = filedialog.askopenfilename(
            title="Select Video File",
            filetypes=[("Video Files", "*.mp4 *.mkv *.mov *.avi *.webm"), ("All Files", "*.*")],
        )
        if path:
            self.source_var.set(path)

    def _pick_output_folder(self) -> None:
        folder = filedialog.askdirectory(title="Choose Output Folder")
        if folder:
            self._output_dir = Path(folder)
            self.output_var.set(str(self._output_dir))

    def _open_output_folder(self) -> None:
        self._output_dir.mkdir(parents=True, exist_ok=True)
        if sys.platform.startswith("win"):
            os.startfile(str(self._output_dir))
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(self._output_dir)])
        else:
            subprocess.Popen(["xdg-open", str(self._output_dir)])

    def _copy_to_clipboard(self, text: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(text)
        self.update()

    def _render_results(self, results: list[ClipResult]) -> None:
        for widget in self.results_scroll.winfo_children():
            widget.destroy()

        for clip in results:
            card = ctk.CTkFrame(self.results_scroll)
            card.pack(fill="x", padx=6, pady=6)

            top = ctk.CTkFrame(card, fg_color="transparent")
            top.pack(fill="x", padx=12, pady=(10, 4))

            ctk.CTkLabel(
                top,
                text=f"Clip {clip.index} ({clip.start:.1f}s - {clip.end:.1f}s) · {clip.title}",
                font=ctk.CTkFont(size=14, weight="bold"),
                anchor="w",
            ).pack(side="left", fill="x", expand=True)

            full_meta = (
                f"{clip.title}\n\n{clip.description}\n\nTags: {', '.join(clip.tags)}"
            )
            ctk.CTkButton(
                top,
                text="Copy All",
                width=90,
                height=28,
                command=lambda txt=full_meta: self._copy_to_clipboard(txt),
            ).pack(side="right")

            ctk.CTkLabel(
                card,
                text=f"Hook (0-2s): {clip.hook_text}",
                text_color="#facc15",
                anchor="w",
            ).pack(fill="x", padx=12, pady=(0, 4))

            ctk.CTkLabel(
                card,
                text=clip.description,
                justify="left",
                anchor="w",
                wraplength=820,
                text_color="#cbd5e1",
            ).pack(fill="x", padx=12, pady=(0, 4))

            ctk.CTkLabel(
                card,
                text="Tags: " + ", ".join(clip.tags),
                justify="left",
                anchor="w",
                wraplength=820,
                text_color="#94a3b8",
                font=ctk.CTkFont(size=12),
            ).pack(fill="x", padx=12, pady=(0, 10))

    def _start_pipeline(self) -> None:
        if self._is_running:
            return

        source = self.source_var.get().strip()
        if not source:
            messagebox.showwarning("Input Required", "Please paste a YouTube link or choose a local video.")
            return

        api_key = load_api_key()
        if not api_key:
            messagebox.showwarning(
                "API Key Missing",
                "Please add your free Gemini API key in Settings first.",
            )
            self._open_settings()
            return

        self._is_running = True
        self.start_btn.configure(state="disabled", text="Processing...")
        self.progress_bar.set(0)
        self._append_log("--- Starting new job ---")

        model = self.model_var.get()
        num_clips = int(self.num_clips_var.get())
        clip_length = self.length_var.get()
        layout = self.layout_var.get()
        out_dir = self._output_dir

        def worker() -> None:
            try:
                results = run_pipeline(
                    source=source,
                    output_dir=out_dir,
                    whisper_model=model,
                    num_clips=num_clips,
                    clip_length=clip_length,
                    layout=layout,
                    api_key=api_key,
                    log=self._append_log,
                    progress=self._set_progress,
                )
                self.after(0, lambda: self._render_results(results))
                self.after(
                    0,
                    lambda: messagebox.showinfo(
                        "Complete",
                        f"Generated {len(results)} short clips in:\n{out_dir}",
                    ),
                )
            except PipelineError as exc:
                self._append_log(f"ERROR: {exc}")
                self.after(0, lambda err=str(exc): messagebox.showerror("Error", err))
            except Exception as exc:
                self._append_log(f"Unexpected error: {exc}")
                self.after(0, lambda err=str(exc): messagebox.showerror("Unexpected Error", err))
            finally:
                def _reset() -> None:
                    self._is_running = False
                    self.start_btn.configure(state="normal", text="Start Clipping")

                self.after(0, _reset)

        threading.Thread(target=worker, daemon=True).start()


def launch_gui() -> None:
    """Start the CustomTkinter desktop application."""
    app = ClipperApp()
    app.mainloop()
