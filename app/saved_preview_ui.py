"""View a saved post from the account-copy chooser."""

import json
import tempfile
import time
import tkinter as tk

import customtkinter as ctk
from PIL import Image, ImageOps
from tkinter import messagebox

from app.runner import InstaloaderRunner
from app.saved import SAVED_EVENT
from app.inline_video import StreamPlayer
from app.theme import (
    ACCENT, ACCENT_TEXT, BG_CONTROL, BG_CONTROL_HOVER, BG_SURFACE, BG_WINDOW,
    DANGER_RED, DANGER_RED_HOVER, TEXT_PRIMARY,
)
from app.window_position import center_over


class SavedPreview(ctk.CTkToplevel):
    def __init__(self, parent, command, request, record, accounts=(), assigned=None, on_assign=None,
                 on_remove=None, on_next=None, on_previous=None, on_delete=None):
        super().__init__(parent)
        self.title(f"Post preview · @{record['owner']}")
        self.geometry("550x630" if on_delete else "490x630" if accounts and on_assign else "490x570")
        self.configure(fg_color=BG_WINDOW)
        self.transient(parent)
        self.parent_window = parent
        self.command = command
        self.request = request
        self.media_id = record["id"]
        self.owner = record["owner"]
        self.account = request.get("expected_account", "")
        self.operation = "preview"
        self.follow_result = None
        self.followed_accounts = {}
        self.follow_pending = None
        self.follow_error = ""
        self.on_assign = on_assign
        self.on_remove = on_remove
        self.on_next = on_next
        self.on_previous = on_previous
        self.on_delete = on_delete
        self.deleting = False
        self.accounts = accounts
        self.temp = tempfile.TemporaryDirectory(prefix="gplus-post-preview-", ignore_cleanup_errors=True)
        self.runner = InstaloaderRunner()
        self.items = []
        self.index = 0
        self.image = None
        self.closed = False
        self.busy = False
        self.player = None
        self.streaming = False
        self.paused = False
        self.poll_job = None
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.preview = ctk.CTkLabel(self, text="Loading preview...", fg_color=BG_SURFACE,
                                    text_color=TEXT_PRIMARY, width=380, height=380)
        self.preview.grid(row=0, column=0, sticky="nsew", padx=12, pady=12)
        self.preview.bind("<Button-1>", self._click_preview)
        self.video_surface = tk.Frame(self, bg="black", width=380, height=380)
        controls = ctk.CTkFrame(self, fg_color="transparent")
        controls.grid(row=1, column=0, pady=6)
        for label, command in (("Previous", lambda: self.change(-1)), ("Next", lambda: self.change(1))):
            ctk.CTkButton(controls, text=label, width=80, fg_color=BG_CONTROL,
                          hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY, command=command).pack(side="left", padx=4)
        self.play = ctk.CTkButton(controls, text="Play video", width=90, fg_color=ACCENT,
                                  text_color=ACCENT_TEXT, command=self._play, state="disabled")
        self.play.pack(side="left", padx=4)
        self.stop = ctk.CTkButton(controls, text="Stop", width=60, fg_color=BG_CONTROL,
                                 hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY,
                                 command=self._stop_stream, state="disabled")
        self.stop.pack(side="left", padx=4)
        self.status = ctk.CTkLabel(self, text="Loading...", text_color=TEXT_PRIMARY)
        self.status.grid(row=2, column=0)
        if accounts and on_assign:
            assignment = ctk.CTkFrame(self, fg_color="transparent")
            assignment.grid(row=3, column=0, pady=6)
            ctk.CTkLabel(assignment, text="Copy to", text_color=TEXT_PRIMARY).pack(side="left", padx=4)
            self.destination = ctk.StringVar(value=assigned if assigned in accounts else "Choose account")
            ctk.CTkOptionMenu(assignment, variable=self.destination, values=["Choose account", *accounts],
                              width=140, fg_color=BG_CONTROL, button_color=BG_CONTROL,
                              button_hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY,
                              command=self._sync_follow).pack(side="left", padx=4)
            ctk.CTkButton(assignment, text="Previous post", width=95, fg_color=BG_CONTROL,
                          hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY, command=self._previous,
                          state="normal" if on_previous else "disabled").pack(side="left", padx=4)
            ctk.CTkButton(assignment, text="Confirm and Next", width=125, fg_color=ACCENT,
                          text_color=ACCENT_TEXT, command=self._assign).pack(side="left", padx=4)
        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(row=4, column=0, pady=(4, 12))
        self.follow = ctk.CTkButton(footer, text="Follow user", width=90, fg_color=BG_CONTROL,
                                    hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY,
                                    command=self._follow, state="disabled")
        self.follow.pack(side="left", padx=4)
        if on_remove:
            ctk.CTkButton(footer, text="Remove from selection", width=155, fg_color=DANGER_RED,
                          hover_color=DANGER_RED_HOVER, text_color="#ffffff",
                          command=self._remove).pack(side="left", padx=4)
        if on_delete:
            ctk.CTkButton(footer, text="Delete from Saved", width=125, fg_color=DANGER_RED,
                          hover_color=DANGER_RED_HOVER, text_color="#ffffff",
                          command=self._delete).pack(side="left", padx=4)
        ctk.CTkButton(footer, text="Close", width=80, fg_color=BG_CONTROL,
                      hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY,
                      command=self.close).pack(side="left", padx=4)
        self.protocol("WM_DELETE_WINDOW", self.close)
        center_over(self, parent)
        self.grab_set()
        self._start("preview")

    def _assign(self):
        if self.deleting:
            return
        account = self.destination.get()
        if account not in self.accounts:
            messagebox.showinfo("Choose account", "Choose a destination account first.", parent=self)
            return
        if self.on_assign(account):
            self.close()
            if self.on_next:
                self.on_next()

    def _previous(self):
        if self.on_previous and not self.deleting:
            account = self.destination.get()
            self.close()
            self.on_previous(account)

    def _remove(self):
        if not self.deleting and self.on_remove and self.on_remove():
            self.close()
            if self.on_next:
                self.on_next()

    def _delete(self):
        if self.deleting or not self.on_delete:
            return
        if not messagebox.askyesno("Delete from Saved?",
                                   f"Remove this bookmark from @{self.account}'s Instagram Saved list?\n"
                                   "The original post will stay on Instagram.",
                                   parent=self, default=messagebox.NO):
            return
        self.deleting = True
        self.status.configure(text="Removing bookmark...")
        if not self.on_delete(self._delete_finished):
            self._delete_finished(False, "Could not start removal. Try again when other actions finish.")

    def _delete_finished(self, success, error=""):
        if self.closed:
            return
        self.deleting = False
        if success:
            self.close()
            if self.on_next:
                self.on_next()
        else:
            self.status.configure(text="Could not remove bookmark.")
            messagebox.showerror("Delete from Saved failed", error or "Instagram did not confirm removal.", parent=self)

    def _follow(self):
        target = self.destination.get() if hasattr(self, "destination") else ""
        if self.busy or self.deleting:
            return
        if target not in self.accounts:
            messagebox.showinfo("Choose account", "Choose a Copy to account first.", parent=self)
            return
        if target.casefold() == self.owner.casefold() or target in self.followed_accounts:
            return
        if not messagebox.askyesno("Follow user", f"Follow @{self.owner} using @{target}?", parent=self):
            return
        self.follow_error = ""
        self.follow_result = None
        self.follow_pending = target
        self.follow.configure(state="disabled")
        self.status.configure(text=f"@{target} is following @{self.owner}...")
        self._start("follow", owner=self.owner, follow_account=target)

    def _sync_follow(self, *args):
        target = self.destination.get() if hasattr(self, "destination") else ""
        state = self.followed_accounts.get(target)
        label = {"requested": "Request sent", "following": "Following", "sent": "Follow submitted"}.get(state, "Follow user")
        enabled = (bool(self.items) and not self.busy and not self.deleting and target in self.accounts
                   and target.casefold() != self.owner.casefold() and not state)
        self.follow.configure(text=label, width=110 if state else 90, state="normal" if enabled else "disabled")

    def _start(self, action, **values):
        self.operation = action
        self.busy = True
        self.play.configure(state="disabled")
        request = dict(self.request, action=action, folder=self.temp.name, id=self.media_id, **values)
        try:
            self.runner.start(self.command, self.temp.name,
                              lambda line: self.parent_window.after(0, self._event, line),
                              lambda rc, stopped: self.parent_window.after(0, self._finish, rc))
            self.runner.send_input(json.dumps(request))
        except (OSError, RuntimeError) as exc:
            self.busy = False
            self.status.configure(text=str(exc)[:60])
            if action == "follow":
                self._sync_follow()

    def _event(self, line):
        if self.closed or not line.startswith(SAVED_EVENT):
            return
        try:
            event = json.loads(line[len(SAVED_EVENT):])
        except json.JSONDecodeError:
            return
        if event["type"] == "preview-item":
            self.items.append(event)
            if len(self.items) == 1:
                self.show_item()
        elif event["type"] == "preview-picture":
            index = event["index"]
            if 0 <= index < len(self.items):
                self.items[index]["picture"] = event["picture"]
                if index == self.index and not self.streaming:
                    self.show_item()
        elif event["type"] == "error":
            if self.operation == "follow":
                self.follow_error = event["text"]
            self.status.configure(text=event["text"][:65])
        elif event["type"] == "follow-result":
            self.follow_result = event["state"]

    def _finish(self, rc):
        self.busy = False
        if not self.closed and self.operation == "preview" and self.items:
            self._sync_follow()
        if self.closed:
            self.temp.cleanup()
        elif self.operation == "follow":
            if self.follow_result:
                self.followed_accounts[self.follow_pending] = self.follow_result
                label = {"requested": "Follow request sent", "following": "Following",
                         "sent": "Follow submitted"}[self.follow_result]
                self.status.configure(text=f"{label} · @{self.follow_pending} → @{self.owner}")
            else:
                self.status.configure(text=(self.follow_error or "Follow failed. Check your session.")[:65])
            self._sync_follow()
            if self.items:
                item = self.items[self.index]
                self.play.configure(state="normal" if item["video"] and item.get("stream_url") else "disabled")
        elif self.items and not self.streaming:
            item = self.items[self.index]
            self.play.configure(state="normal" if item["video"] and item.get("stream_url") else "disabled")
        elif rc:
            self.preview.configure(text="Preview unavailable")

    def change(self, delta):
        if self.items:
            self._stop_stream()
            self.index = (self.index + delta) % len(self.items)
            self.show_item()

    def _click_preview(self, event=None):
        if self.items and not self.streaming:
            item = self.items[self.index]
            if item.get("video") and item.get("stream_url"):
                self._play()

    def show_item(self):
        item = self.items[self.index]
        try:
            with Image.open(item["picture"]) as source:
                picture = ImageOps.contain(source.convert("RGB"), (380, 380))
            self.image = ctk.CTkImage(light_image=picture, dark_image=picture, size=picture.size)
            self.preview.configure(image=self.image, text="")
        except (OSError, TypeError):
            self.preview.configure(image=None, text="Image unavailable")
        playable = bool(item.get("video") and item.get("stream_url"))
        hint = " · Click video to play" if playable else (" · Video" if item["video"] else "")
        self.status.configure(text=f"{self.index + 1} / {len(self.items)}" + hint)
        self.preview.configure(cursor="hand2" if playable else "")
        self.play.configure(state="normal" if playable else "disabled")

    def _play(self):
        if self.streaming:
            if self.paused:
                self.player.resume()
                self.paused = False
                self.play.configure(text="Pause")
            else:
                self.player.pause()
                self.paused = True
                self.play.configure(text="Resume")
            return
        if not self.items:
            return
        url = self.items[self.index].get("stream_url")
        if not url:
            self.status.configure(text="Video stream unavailable")
            return
        try:
            self.preview.grid_remove()
            self.video_surface.grid(row=0, column=0, sticky="nsew", padx=12, pady=12)
            self.video_surface.update_idletasks()
            if self.player is None:
                self.player = StreamPlayer(self.video_surface.winfo_id())
            self.player.play(url)
            self.streaming = True
            self.paused = False
            self.started = time.monotonic()
            self.play.configure(text="Pause")
            self.stop.configure(state="normal")
            self.status.configure(text="Streaming...")
            self._poll_stream()
        except Exception as exc:
            self._stop_stream()
            messagebox.showerror("Inline playback", str(exc), parent=self)

    def _poll_stream(self):
        self.poll_job = None
        if self.closed or not self.streaming:
            return
        state = self.player.state()
        if state == "error" or (state == "loading" and time.monotonic() - self.started > 20):
            self._stop_stream()
            self.status.configure(text="Stream unavailable. Reopen the preview to retry.")
            return
        if state == "ended":
            self._stop_stream()
            return
        if state == "playing" and not self.paused:
            self.status.configure(text="Playing")
        self.poll_job = self.after(250, self._poll_stream)

    def _stop_stream(self):
        if self.poll_job:
            self.after_cancel(self.poll_job)
            self.poll_job = None
        if self.player:
            self.player.stop()
        self.streaming = False
        self.paused = False
        self.video_surface.grid_remove()
        self.preview.grid()
        self.play.configure(text="Play video")
        self.stop.configure(state="disabled")
        if self.items:
            self.show_item()

    def close(self):
        self.closed = True
        if self.poll_job:
            self.after_cancel(self.poll_job)
        if self.player:
            self.player.close()
            self.player = None
        if self.runner.is_running:
            self.runner.stop()
        else:
            self.temp.cleanup()
        self.destroy()
        if self.parent_window.winfo_exists():
            self.parent_window.grab_set()
