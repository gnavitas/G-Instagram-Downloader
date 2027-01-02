"""Horizontal story tray and local preview window."""

from __future__ import annotations

import json
import sys
import tempfile
import time
import tkinter as tk
from pathlib import Path

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageOps

from app.config import list_saved_sessions, matching_saved_session
from app.runner import InstaloaderRunner
from app.story_state import mark_stories, story_flags
from app.story_tray import TRAY_EVENT
from app.inline_video import StreamPlayer
from app.window_position import center_over
from app.theme import (
    ACCENT, ACCENT_TEXT, BG_CONTROL, BG_CONTROL_HOVER, BG_SURFACE, BG_WINDOW,
    DANGER_RED, TEXT_MUTED, TEXT_PRIMARY,
)


def story_command():
    if getattr(sys, "frozen", False):
        return [sys.executable, "--story-tray-worker"]
    return [sys.executable, str(Path(__file__).resolve().parent.parent / "main.py"), "--story-tray-worker"]


def tray_event(line):
    if line.startswith(TRAY_EVENT):
        try:
            return json.loads(line[len(TRAY_EVENT):])
        except json.JSONDecodeError:
            pass
    return {}


def ring_picture(path, state):
    size = 72
    ring = Image.new("RGBA", (size, size))
    draw = ImageDraw.Draw(ring)
    if state == "new":
        for inset, color in ((0, "#e60086"), (1, "#f00068"), (2, "#ff7911")):
            draw.ellipse((inset, inset, size - 1 - inset, size - 1 - inset), fill=color)
    else:
        draw.ellipse((0, 0, size - 1, size - 1), fill="#ef4444" if state == "downloaded" else "#777777")
    draw.ellipse((4, 4, size - 5, size - 5), fill="#171717")
    try:
        with Image.open(path) as source:
            avatar = ImageOps.fit(source.convert("RGBA"), (60, 60))
    except (OSError, TypeError):
        avatar = Image.new("RGBA", (60, 60), "#444444")
    mask = Image.new("L", (60, 60))
    ImageDraw.Draw(mask).ellipse((0, 0, 59, 59), fill=255)
    ring.paste(avatar, (6, 6), mask)
    return ring


class StoryTray(ctk.CTkFrame):
    def __init__(self, parent, app):
        super().__init__(parent, fg_color=BG_SURFACE, corner_radius=10)
        self.app = app
        self.runner = InstaloaderRunner()
        self.temp = tempfile.TemporaryDirectory(prefix="gplus-story-tray-")
        self.account = ""
        self.request = {}
        self.records = []
        self.images = []
        self.avatar_widgets = {}
        self.closed = False
        self.pending = False
        self.error_text = ""
        self.job = None
        self.viewers = set()
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=8, pady=(4, 0))
        ctk.CTkLabel(header, text="Stories", text_color=TEXT_PRIMARY,
                     font=ctk.CTkFont(size=12, weight="bold")).pack(side="left")
        self.status = ctk.CTkLabel(header, text="Sign in to see stories", text_color=TEXT_MUTED,
                                   font=ctk.CTkFont(size=10))
        self.status.pack(side="left", padx=6)
        refresh_button = ctk.CTkButton(header, text="↻", width=28, height=22, fg_color=BG_CONTROL,
                      hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY,
                      font=ctk.CTkFont(size=16), command=self.refresh)
        refresh_button.pack(side="right")
        strip = ctk.CTkFrame(self, fg_color="transparent")
        strip.pack(fill="x", padx=4, pady=(0, 4))
        self.scroll = ctk.CTkScrollableFrame(strip, orientation="horizontal", height=92,
                                              fg_color="transparent")
        self.scroll.pack(side="left", fill="x", expand=True)
        self.scroll._scrollbar.grid_remove()
        ctk.CTkButton(strip, text="›", width=22, height=32, fg_color=BG_CONTROL,
                      hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY,
                      command=lambda: self.scroll._parent_canvas.xview_scroll(3, "units")).pack(side="right")
        ctk.CTkButton(strip, text="‹", width=22, height=32, fg_color=BG_CONTROL,
                      hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY,
                      command=lambda: self.scroll._parent_canvas.xview_scroll(-3, "units")).pack(side="left")

    def schedule_refresh(self):
        if self.closed:
            return
        if self.job:
            self.after_cancel(self.job)
        self.job = self.after(600, self.refresh)

    def _auth(self):
        mode = self.app.login_mode_var.get()
        username = self.app.username_var.get().strip()
        if mode == "none" or (mode == "session" and not username):
            username = matching_saved_session(username, list_saved_sessions())
            mode = "session" if username else "none"
        return dict(login_mode=mode, username=username, browser_name=self.app.browser_var.get(),
                    expected_account=username if mode == "session" else "")

    def refresh(self):
        self.job = None
        if self.closed:
            return
        if self.runner.is_running:
            self.pending = True
            self.runner.stop()
            return
        self.pending = False
        self.request = self._auth()
        self.error_text = ""
        self.account = ""
        self.records.clear()
        self._clear()
        if self.request["login_mode"] == "none":
            self.status.configure(text="Sign in to see stories")
            return
        if self.request["login_mode"] == "session":
            self.status.configure(text=f"Loading @{self.request['username']} stories...")
        else:
            self.status.configure(text=f"Loading {self.request['browser_name']} stories...")
        request = dict(self.request, action="tray", folder=self.temp.name)
        try:
            self.runner.start(story_command(), self.temp.name,
                              lambda line: self.app.after(0, self._event, line),
                              lambda rc, stopped: self.app.after(0, self._finish, rc))
            self.runner.send_input(json.dumps(request))
        except OSError as exc:
            self.status.configure(text=str(exc)[:42])

    def _clear(self):
        for widget in self.scroll.winfo_children():
            widget.destroy()
        self.images.clear()
        self.avatar_widgets.clear()
        self.scroll._parent_canvas.xview_moveto(0)

    def _event(self, line):
        if self.closed:
            return
        event = tray_event(line)
        if event.get("type") == "status":
            self.status.configure(text=str(event.get("text", "Loading stories..."))[:64])
        elif event.get("type") == "account":
            self.account = event["username"]
            self.status.configure(text=f"Using session: @{self.account}")
        elif event.get("type") == "story":
            self.records.append(event)
            self._card(event)
            self.status.configure(text=f"@{self.account} · {len(self.records)} stories")
        elif event.get("type") == "avatar":
            self._set_avatar(event.get("user_id", ""), event.get("picture", ""))
        elif event.get("type") == "done":
            self.status.configure(text=f"@{self.account} · {len(self.records)} stories ready")
        elif event.get("type") == "error":
            self.error_text = str(event.get("text") or "Story request failed")
            self.app._append_log(f"Story tray error: {self.error_text}")
            normalized = self.error_text.casefold()
            if event.get("logged_out") and event.get("account"):
                username = str(event["account"])
                summary = f"Instagram logged out @{username}. Use Refresh in Account."
            elif "400 bad request" in normalized and "feedback_required" in normalized:
                summary = "Instagram rejected this story request (400). Tap Refresh to retry later."
            elif "400 bad request" in normalized:
                summary = "Instagram rejected the story request (HTTP 400). See Log for details."
            else:
                summary = self.error_text[:64]
            self.status.configure(text=summary)

    def _finish(self, rc):
        if self.closed:
            self.temp.cleanup()
        elif self.pending:
            self.refresh()
        elif rc and not self.records and not self.error_text:
            self.status.configure(text="Could not load stories")
        elif not self.records and not self.error_text:
            if self.account:
                self.status.configure(text=f"@{self.account} · No stories available")
            else:
                self.status.configure(text="No stories available")

    def _card(self, record):
        state = record["state"]
        viewed, downloaded = story_flags(self.account)
        ids = set(record["ids"])
        if ids & downloaded:
            state = "downloaded"
        elif ids and ids <= viewed and state != "downloaded":
            state = "viewed"
        picture = ring_picture(record.get("picture"), state)
        image = ctk.CTkImage(light_image=picture, dark_image=picture, size=(68, 68))
        self.images.append(image)
        card = ctk.CTkFrame(self.scroll, fg_color="transparent")
        card.pack(side="left", padx=3)
        avatar = ctk.CTkLabel(card, text="", image=image, width=68, height=68)
        avatar.pack()
        label = ctk.CTkLabel(card, text=record["username"][:11], text_color=TEXT_PRIMARY,
                             font=ctk.CTkFont(size=10))
        label.pack()
        for widget in (avatar, label):
            widget.bind("<Button-1>", lambda e, r=record: self.open_story(r))
        self.avatar_widgets[str(record["user_id"])] = avatar

    def _set_avatar(self, user_id, path):
        if not path:
            return
        record = next((item for item in self.records if str(item.get("user_id")) == str(user_id)), None)
        avatar = self.avatar_widgets.get(str(user_id))
        if record is None or avatar is None:
            return
        record["picture"] = path
        picture = ring_picture(path, record.get("state", "new"))
        image = ctk.CTkImage(light_image=picture, dark_image=picture, size=(68, 68))
        self.images.append(image)
        avatar.configure(image=image, text="")

    def repaint(self):
        if self.closed:
            return
        position = self.scroll._parent_canvas.xview()[0]
        self._clear()
        for record in self.records:
            self._card(record)
        self.scroll._parent_canvas.xview_moveto(position)

    def open_story(self, record):
        if not self.account:
            return
        viewer = StoryViewer(self, record)
        self.viewers.add(viewer)

    def close(self):
        self.closed = True
        if self.job:
            self.after_cancel(self.job)
        for viewer in list(self.viewers):
            viewer.close()
        if self.runner.is_running:
            self.runner.stop()
        else:
            self.temp.cleanup()


class StoryViewer(ctk.CTkToplevel):
    def __init__(self, tray, record):
        super().__init__(tray.app)
        self.tray = tray
        self.record = record
        self.user_records = list(tray.records)
        self.user_index = next((i for i, item in enumerate(self.user_records)
                                if str(item.get("user_id")) == str(record.get("user_id"))), 0)
        self.account = tray.account
        self.request = dict(tray.request)
        self.temp = tempfile.TemporaryDirectory(prefix="gplus-story-preview-")
        self.preview_runner = InstaloaderRunner()
        self.download_runner = InstaloaderRunner()
        self.items = []
        self.index = 0
        self.image = None
        self.player = None
        self.playing = False
        self.paused = False
        self.poll_job = None
        self.play_started = 0
        self.pending_record = None
        self.closed = False
        self.downloading = False
        self.title(f"Story · @{record['username']}")
        self.geometry("430x640")
        self.configure(fg_color=BG_WINDOW)
        self.transient(tray.app)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        ctk.CTkLabel(self, text=f"@{record['username']}", text_color=TEXT_PRIMARY,
                     font=ctk.CTkFont(size=16, weight="bold")).grid(row=0, column=0, pady=8)
        self.preview = ctk.CTkLabel(self, text="Loading preview...", fg_color=BG_SURFACE,
                                    text_color=TEXT_PRIMARY, width=340, height=360)
        self.preview.grid(row=1, column=0, sticky="nsew", padx=12)
        self.preview.bind("<Button-1>", self._click_media)
        self.video_surface = tk.Frame(self, bg="black", width=340, height=360)
        self.video_surface.grid(row=1, column=0, sticky="nsew", padx=12)
        self.video_surface.grid_remove()
        self.video_surface.bind("<Button-1>", self._click_media)
        controls = ctk.CTkFrame(self, fg_color="transparent")
        controls.grid(row=2, column=0, pady=(6, 2))
        for label, command in (("Previous", lambda: self.change(-1)), ("Next", lambda: self.change(1))):
            ctk.CTkButton(controls, text=label, width=82, fg_color=BG_CONTROL,
                          hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY, command=command).pack(side="left", padx=4)
        user_controls = ctk.CTkFrame(self, fg_color="transparent")
        user_controls.grid(row=3, column=0, pady=(2, 4))
        ctk.CTkButton(user_controls, text="Previous user", width=112, fg_color=BG_CONTROL,
                      hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY,
                      command=lambda: self.change_user(-1)).pack(side="left", padx=4)
        ctk.CTkButton(user_controls, text="Next user", width=112, fg_color=BG_CONTROL,
                      hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY,
                      command=lambda: self.change_user(1)).pack(side="left", padx=4)
        ctk.CTkButton(self, text="Use profile in Download", width=155, height=28,
                      fg_color=BG_CONTROL, hover_color=BG_CONTROL_HOVER,
                      text_color=TEXT_PRIMARY, command=self.use_profile).grid(
                          row=4, column=0, pady=(2, 4))
        self.status = ctk.CTkLabel(self, text="Loading...", text_color=TEXT_MUTED)
        self.status.grid(row=5, column=0)
        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.grid(row=6, column=0, pady=(6, 12))
        self.current_btn = ctk.CTkButton(actions, text="Download story", fg_color=DANGER_RED,
                                         command=lambda: self.download(False), state="disabled")
        self.current_btn.pack(side="left", padx=4)
        self.all_btn = ctk.CTkButton(actions, text="Download all", fg_color=DANGER_RED,
                                     command=lambda: self.download(True), state="disabled")
        self.all_btn.pack(side="left", padx=4)
        self.protocol("WM_DELETE_WINDOW", self.close)
        center_over(self, tray.app)
        self.grab_set()
        self._run_preview()

    def _base_request(self, action):
        return dict(self.request, action=action, folder=self.temp.name,
                    expected_account=self.account, user_id=self.record["user_id"])

    def use_profile(self):
        username = self.record.get("username", "").strip().lstrip("@")
        if not username:
            return
        app = self.tray.app
        app.target_entry.delete(0, "end")
        app.target_entry.insert(0, username)
        app._select_tab("download")
        if hasattr(app, "_set_status"):
            app._set_status("#22c55e", f"@{username} added to the download target")

    def change_user(self, delta):
        if len(self.user_records) < 2:
            return
        self.user_index = (self.user_index + delta) % len(self.user_records)
        self.pending_record = self.user_records[self.user_index]
        self._stop_playback()
        if self.preview_runner.is_running:
            self.preview_runner.stop()
        else:
            self._start_pending_user()

    def _start_pending_user(self):
        if self.closed or self.pending_record is None:
            return
        self.record = self.pending_record
        self.pending_record = None
        self.items.clear()
        self.index = 0
        self.current_btn.configure(state="disabled")
        self.all_btn.configure(state="disabled")
        self.title(f"Story · @{self.record['username']}")
        self.preview.configure(image=None, text="Loading preview...")
        self.preview.grid()
        self.video_surface.grid_remove()
        self.status.configure(text=f"Loading @{self.record['username']}...")
        self._run_preview()

    def _run_preview(self):
        try:
            self.preview_runner.start(story_command(), self.temp.name, self._preview_event,
                                      lambda rc, stopped: self.tray.app.after(0, self._preview_finish, rc))
            self.preview_runner.send_input(json.dumps(self._base_request("preview")))
        except OSError as exc:
            self.status.configure(text=str(exc)[:50])

    def _preview_event(self, line):
        self.tray.app.after(0, self._handle_preview, line)

    def _handle_preview(self, line):
        if self.closed:
            return
        event = tray_event(line)
        if event.get("type") == "item":
            self.items.append(event)
            if len(self.items) == 1:
                self.show_item()
            self.current_btn.configure(state="normal")
        elif event.get("type") == "error":
            self.status.configure(text=event["text"][:50])

    def _preview_finish(self, rc):
        if self.closed:
            self._cleanup()
        elif self.pending_record is not None:
            self._start_pending_user()
        elif not rc and self.items:
            self.all_btn.configure(state="normal")
        elif not self.items:
            self.status.configure(text="Story unavailable")

    def change(self, delta):
        if self.items:
            self.index = (self.index + delta) % len(self.items)
            self.show_item()

    def show_item(self):
        item = self.items[self.index]
        self._stop_playback()
        try:
            with Image.open(item["picture"]) as source:
                picture = ImageOps.contain(source.convert("RGB"), (320, 340))
            self.image = ctk.CTkImage(light_image=picture, dark_image=picture, size=picture.size)
            self.preview.configure(image=self.image, text="")
            mark_stories(self.account, [item["id"]], "viewed")
            self.tray.repaint()
        except (OSError, TypeError):
            self.preview.configure(image=None, text="Preview unavailable")
        self.status.configure(text=f"{self.index + 1} / {len(self.items)}" +
                              (" · Click video to play" if item.get("video") and item.get("stream_url") else ""))

    def _click_media(self, _event=None):
        if self.items and self.items[self.index].get("video"):
            self._play()
        return "break"

    def _play(self):
        if not self.items:
            return
        if self.playing and self.player:
            if self.paused:
                self.player.resume()
                self.paused = False
                self.status.configure(text="Playing · click video to pause")
            else:
                self.player.pause()
                self.paused = True
                self.status.configure(text="Paused · click video to resume")
            return
        stream_url = self.items[self.index].get("stream_url")
        if not stream_url:
            self.status.configure(text="Video stream unavailable")
            return
        try:
            if not self.player:
                self.player = StreamPlayer(self.video_surface.winfo_id())
            self.preview.grid_remove()
            self.video_surface.grid()
            self.player.play(stream_url)
            self.playing = True
            self.paused = False
            self.play_started = time.monotonic()
            self._poll_job = self.after(250, self._poll_playback)
            self.status.configure(text="Playing · click video to pause")
        except Exception as exc:
            self.status.configure(text=f"Video unavailable: {str(exc)[:70]}")

    def _poll_playback(self):
        self._poll_job = None
        if self.closed or not self.playing or not self.player:
            return
        state = self.player.state()
        if state in ("error", "ended") or (state == "loading" and time.monotonic() - self.play_started > 20):
            self._stop_playback()
            if state == "error" or time.monotonic() - self.play_started > 20:
                self.status.configure(text="Video stream unavailable")
            return
        self._poll_job = self.after(250, self._poll_playback)

    def _stop_playback(self):
        if self.poll_job:
            self.after_cancel(self.poll_job)
            self.poll_job = None
        if self.player:
            self.player.stop()
        self.playing = False
        self.paused = False
        if hasattr(self, "video_surface"):
            self.video_surface.grid_remove()
            self.preview.grid()

    def download(self, all_items):
        if self.downloading or not self.items:
            return
        ids = [item["id"] for item in self.items] if all_items else [self.items[self.index]["id"]]
        self.downloading = True
        self.current_btn.configure(state="disabled")
        self.all_btn.configure(state="disabled")
        self.status.configure(text="Downloading...")
        request = dict(self._base_request("download"), ids=ids)
        try:
            self.download_runner.start(story_command(), self.tray.app.output_dir_var.get().strip() or self.temp.name,
                                       lambda line: self.tray.app.after(0, self._download_event, line),
                                       lambda rc, stopped: self.tray.app.after(0, self._download_finish, rc))
            self.download_runner.send_input(json.dumps(request))
        except OSError as exc:
            self.downloading = False
            self.status.configure(text=str(exc)[:50])
            self.current_btn.configure(state="normal")
            self.all_btn.configure(state="normal")

    def _download_event(self, line):
        if self.closed:
            return
        event = tray_event(line)
        if event.get("type") == "downloaded":
            self.status.configure(text="Downloaded")
            self.tray.repaint()
        elif event.get("type") == "error":
            self.status.configure(text=event["text"][:50])

    def _download_finish(self, rc):
        self.downloading = False
        if self.closed:
            self._cleanup()
            return
        self.current_btn.configure(state="normal")
        self.all_btn.configure(state="normal" if self.items else "disabled")
        if not rc:
            self.status.configure(text="Download complete")
        self.tray.repaint()

    def _cleanup(self):
        if not self.preview_runner.is_running and not self.download_runner.is_running:
            self.temp.cleanup()

    def close(self):
        self.closed = True
        self.tray.viewers.discard(self)
        self._stop_playback()
        for runner in (self.preview_runner, self.download_runner):
            if runner.is_running:
                runner.stop()
        self._cleanup()
        self.destroy()
