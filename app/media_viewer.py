"""Large in-app preview and download actions for a profile media item."""

from __future__ import annotations

import json
import os
import tempfile
import time
import tkinter as tk
from pathlib import Path

import customtkinter as ctk
from PIL import Image, ImageOps

from app.inline_video import StreamPlayer
from app.preview import EVENT_PREFIX, friendly_preview_error
from app.runner import InstaloaderRunner
from app.theme import ACCENT, ACCENT_TEXT, BG_CONTROL, BG_CONTROL_HOVER, BG_SURFACE, BG_WINDOW, TEXT_PRIMARY
from app.config import default_download_dir
from app.window_position import center_over


class MediaViewer(ctk.CTkToplevel):
    def __init__(self, parent, command: list[str], request: dict) -> None:
        super().__init__(parent)
        self.title("Media preview")
        self.geometry("650x650")
        self.configure(fg_color=BG_WINDOW)
        self.transient(parent)
        self._parent = parent
        self._command = command
        self._request = request
        self._runner = InstaloaderRunner()
        self._temp = tempfile.TemporaryDirectory(prefix="gplus-media-preview-")
        self._closed = False
        self._items = []
        self._index = 0
        self._image = None
        self._player = None
        self._playing = False
        self._paused = False
        self._poll_job = None
        self._started = 0
        self._operation = "detail"
        output_dir = request.get("output_dir") or str(default_download_dir())
        self._output_dir = Path(output_dir).expanduser()
        self._request["output_dir"] = str(self._output_dir)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self.preview = ctk.CTkLabel(self, text="Loading full preview...", fg_color=BG_SURFACE,
                                    text_color=TEXT_PRIMARY, width=580, height=470)
        self.preview.grid(row=0, column=0, sticky="nsew", padx=12, pady=12)
        self.preview.bind("<Button-1>", self._click_preview)
        self._show_cached_thumbnail(request.get("thumbnail", ""))
        self.video_surface = tk.Frame(self, bg="black", width=580, height=470)
        self.video_surface.grid(row=0, column=0, sticky="nsew", padx=12, pady=12)
        self.video_surface.grid_remove()
        self.video_surface.bind("<Button-1>", self._click_preview)
        controls = ctk.CTkFrame(self, fg_color="transparent")
        controls.grid(row=1, column=0, pady=4)
        for label, delta in (("Previous", -1), ("Next", 1)):
            ctk.CTkButton(controls, text=label, width=86, fg_color=BG_CONTROL,
                          hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY,
                          command=lambda d=delta: self._change(d)).pack(side="left", padx=4)
        self.stop_btn = ctk.CTkButton(controls, text="Stop", width=60, fg_color=BG_CONTROL,
                                      hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY,
                                      command=self._stop, state="disabled")
        self.stop_btn.pack(side="left", padx=4)
        self.status = ctk.CTkLabel(self, text="Loading media...", text_color=TEXT_PRIMARY)
        self.status.grid(row=2, column=0, pady=2)
        if self._image is not None:
            self.status.configure(text="Loading full media…")
        location = ctk.CTkFrame(self, fg_color="transparent")
        location.grid(row=3, column=0, sticky="ew", padx=16, pady=(2, 0))
        location.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(location, text="Save to", text_color=TEXT_PRIMARY,
                     font=ctk.CTkFont(size=11)).grid(row=0, column=0, sticky="w", padx=(0, 6))
        path_text = str(self._output_dir)
        short_path = path_text if len(path_text) <= 68 else "…" + path_text[-67:]
        self.location_label = ctk.CTkLabel(location, text=short_path, text_color=TEXT_PRIMARY,
                                           anchor="w", font=ctk.CTkFont(size=10))
        self.location_label.grid(row=0, column=1, sticky="ew")
        self.open_folder_btn = ctk.CTkButton(location, text="📂", width=30, height=24,
                                             fg_color=BG_CONTROL, hover_color=BG_CONTROL_HOVER,
                                             text_color=TEXT_PRIMARY, command=self._open_output_folder)
        self.open_folder_btn.grid(row=0, column=2, padx=(6, 0))
        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.grid(row=4, column=0, pady=(4, 12))
        self.download_item_btn = ctk.CTkButton(
            actions, text="Download this item", width=145, fg_color=ACCENT,
            hover_color=ACCENT, text_color=ACCENT_TEXT, command=lambda: self._download("item"), state="disabled",
        )
        self.download_item_btn.pack(side="left", padx=4)
        whole_label = {"posts": "Download whole post", "reels": "Download reel",
                       "stories": "Download all stories", "highlights": "Download whole highlight"}.get(
                           request.get("kind"), "Download whole post")
        self.download_whole_btn = ctk.CTkButton(
            actions, text=whole_label, width=175, fg_color=BG_CONTROL,
            hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY,
            command=lambda: self._download("whole"), state="disabled",
        )
        self.download_whole_btn.pack(side="left", padx=4)
        ctk.CTkButton(actions, text="Close", width=80, fg_color=BG_CONTROL,
                      hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY,
                      command=self._close).pack(side="left", padx=4)
        self.protocol("WM_DELETE_WINDOW", self._close)
        center_over(self, parent)
        self._start("detail")
        self.grab_set()

    def _show_cached_thumbnail(self, path: str) -> None:
        if not path:
            return
        try:
            with Image.open(Path(path)) as source:
                picture = ImageOps.contain(source.convert("RGB"), (580, 470))
            self._image = ctk.CTkImage(light_image=picture, dark_image=picture, size=picture.size)
            self.preview.configure(image=self._image, text="")
        except (OSError, AttributeError):
            pass

    def _open_output_folder(self) -> None:
        try:
            self._output_dir.mkdir(parents=True, exist_ok=True)
            os.startfile(str(self._output_dir))
        except (OSError, AttributeError) as exc:
            self.status.configure(text=f"Could not open folder: {str(exc)[:80]}")

    def _start(self, operation: str, scope: str = "item") -> None:
        self._operation = operation
        request = dict(self._request, folder=self._temp.name,
                       action="media-detail" if operation == "detail" else "media-download",
                       scope=scope)
        self._set_action_state("disabled")
        try:
            self._runner.start(self._command, self._temp.name,
                               lambda line: self._parent.after(0, self._event, line),
                               lambda rc, stopped: self._parent.after(0, self._finish, rc))
            self._runner.send_input(json.dumps(request))
        except (OSError, RuntimeError) as exc:
            self.status.configure(text=str(exc)[:120])

    def _event(self, line: str) -> None:
        if self._closed or not line.startswith(EVENT_PREFIX):
            return
        try:
            event = json.loads(line[len(EVENT_PREFIX):])
        except json.JSONDecodeError:
            return
        kind = event.get("type")
        if kind == "status":
            self.status.configure(text=event.get("text", "Loading media..."))
        elif kind == "error":
            self.status.configure(text=friendly_preview_error(event.get("text", "Media unavailable"))[:120])
            self.preview.configure(image=None, text="Media unavailable")
        elif kind == "media-part":
            self._items.append(event)
            if len(self._items) == 1:
                self._show_item()
        elif kind == "download-result":
            self.status.configure(text=event.get("text", "Download complete"))

    def _finish(self, return_code: int) -> None:
        if self._closed:
            return
        if self._operation == "detail":
            if self._items:
                self._set_action_state("normal")
                self._show_item()
            elif return_code:
                self.preview.configure(text="Could not load media preview")
        else:
            if return_code and not self.status.cget("text").startswith("Could not"):
                self.status.configure(text="Download failed. Check the log in the main app.")
            self._set_action_state("normal" if self._items else "disabled")

    def _show_item(self) -> None:
        if not self._items:
            return
        item = self._items[self._index]
        self._stop()
        try:
            if item.get("picture"):
                with Image.open(Path(item["picture"])) as source:
                    picture = ImageOps.contain(source.convert("RGB"), (580, 470))
                self._image = ctk.CTkImage(light_image=picture, dark_image=picture, size=picture.size)
                self.preview.configure(image=self._image, text="")
            else:
                self.preview.configure(image=None, text="Preview unavailable")
        except OSError:
            self.preview.configure(image=None, text="Preview unavailable")
        total = item.get("total", len(self._items))
        group_label = " · Album" if total > 1 else ""
        if item.get("group"):
            group_label = f" · {item['group']}"
        video = bool(item.get("video") and item.get("stream_url"))
        self.status.configure(text=f"{self._index + 1} / {max(total, len(self._items))}{group_label}"
                                   + (" · Click video to play" if video else ""))

    def _change(self, delta: int) -> None:
        if self._items:
            self._stop()
            self._index = (self._index + delta) % len(self._items)
            self._show_item()

    def _click_preview(self, _event=None):
        if self._items and self._items[self._index].get("video"):
            self._play()
        return "break"

    def _play(self) -> None:
        if not self._items:
            return
        if self._playing and self._player:
            if self._paused:
                self._player.resume()
                self._paused = False
                self.status.configure(text="Playing · click video to pause")
            else:
                self._player.pause()
                self._paused = True
                self.status.configure(text="Paused · click video to resume")
            return
        stream_url = self._items[self._index].get("stream_url")
        if not stream_url:
            return
        try:
            if not self._player:
                self._player = StreamPlayer(self.video_surface.winfo_id())
            self.preview.grid_remove()
            self.video_surface.grid()
            self.preview.configure(image=None, text="")
            self._player.play(stream_url)
            self._playing = True
            self._paused = False
            self._started = time.monotonic()
            self.stop_btn.configure(state="normal")
            self._poll_job = self.after(250, self._poll)
        except Exception as exc:
            self.status.configure(text=f"Video unavailable: {str(exc)[:90]}")

    def _poll(self) -> None:
        self._poll_job = None
        if self._closed or not self._playing or not self._player:
            return
        state = self._player.state()
        if state == "error" or (state == "loading" and time.monotonic() - self._started > 20):
            self._stop()
            self.status.configure(text="Video stream unavailable")
            return
        if state == "ended":
            self._stop()
            return
        if state == "playing":
            self.status.configure(text="Paused" if self._paused else "Playing · click Pause to pause")
        self._poll_job = self.after(250, self._poll)

    def _stop(self) -> None:
        if self._poll_job:
            self.after_cancel(self._poll_job)
            self._poll_job = None
        if self._player:
            self._player.stop()
        was_playing = self._playing
        self._playing = False
        self._paused = False
        self.video_surface.grid_remove()
        self.preview.grid()
        self.stop_btn.configure(state="disabled")

    def _download(self, scope: str) -> None:
        if self._runner.is_running or not self._items:
            return
        self._request["index"] = self._index
        self._start("download", scope)

    def _set_action_state(self, state: str) -> None:
        self.download_item_btn.configure(state=state)
        self.download_whole_btn.configure(state=state)

    def _close(self) -> None:
        self._closed = True
        if self._poll_job:
            self.after_cancel(self._poll_job)
        if self._player:
            self._player.close()
            self._player = None
        if self._runner.is_running:
            self._runner.stop()
        self._temp.cleanup()
        self.destroy()
