"""Thumbnail browser for Instagram posts, highlights, stories, and reels."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Callable

import customtkinter as ctk
from PIL import Image

from app.preview import EVENT_PREFIX, MEDIA_KINDS
from app.runner import InstaloaderRunner
from app.range_selection import bind_shift_click, range_ids
from app.theme import ACCENT, ACCENT_TEXT, BG_ACTIVE_TAB, BG_CONTROL, BG_CONTROL_HOVER, BG_SURFACE, BG_WINDOW, TEXT_PRIMARY


class PhotoPicker(ctk.CTkToplevel):
    def __init__(self, parent, command: list[str], request: dict, selected: list[str],
                 on_select: Callable[[str, list[str]], None]) -> None:
        super().__init__(parent)
        self.title("View / select media")
        self.geometry("650x530")
        self.configure(fg_color=BG_WINDOW)
        self.transient(parent)
        self._parent = parent
        self._command = command
        self._request = request
        self._on_select = on_select
        self._runner = InstaloaderRunner()
        self._temp = tempfile.TemporaryDirectory(prefix="gplus-preview-")
        self._kind = request.get("kind", "posts")
        self._pending_kind = None
        self._selections = {self._kind: set(selected)}
        self._closed = False
        self._finished = True
        self._checks: dict[str, ctk.BooleanVar] = {}
        self._anchor = None
        self._images = []
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=12, pady=8)
        ctk.CTkLabel(header, text="Browse").pack(side="left", padx=6)
        self.category = ctk.CTkOptionMenu(header, values=[k.title() for k in MEDIA_KINDS],
                                          fg_color=BG_CONTROL, button_color=BG_ACTIVE_TAB,
                                          button_hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY,
                                          command=self._change_kind)
        self.category.set(self._kind.title())
        self.category.pack(side="left", padx=6)
        self.status = ctk.CTkLabel(header, text="Connecting to Instagram...")
        self.status.pack(side="left", padx=8)
        ctk.CTkLabel(self, text="Shift-click to select a range", text_color=TEXT_PRIMARY).grid(
            row=3, column=0, sticky="w", padx=16, pady=(0, 6))
        self.gallery = ctk.CTkScrollableFrame(self, fg_color=BG_SURFACE)
        self.gallery.grid(row=1, column=0, sticky="nsew", padx=12)
        self.gallery.grid_columnconfigure((0, 1, 2), weight=1)
        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(row=2, column=0, sticky="ew", padx=12, pady=12)
        for label, action in (("Select all", lambda: self._set_all(True)),
                              ("Clear", lambda: self._set_all(False)),
                              ("Download all", self._use_all), ("Cancel", self._close),
                              ("Use selection", self._confirm)):
            ctk.CTkButton(footer, text=label, width=100, fg_color=ACCENT, hover_color=BG_ACTIVE_TAB,
                          text_color=ACCENT_TEXT, command=action).pack(side="left", padx=4)
        self._start()
        self.grab_set()

    def _start(self) -> None:
        self._finished = False
        self.status.configure(text="Connecting to Instagram...")
        request = dict(self._request, folder=self._temp.name, kind=self._kind)
        try:
            self._runner.start(self._command, self._temp.name,
                               lambda line: self._parent.after(0, self._event, line),
                               lambda rc, stopped: self._parent.after(0, self._finish, rc))
            self._runner.send_input(json.dumps(request))
        except OSError as exc:
            self.status.configure(text=str(exc))
            self._finished = True

    def _change_kind(self, label: str) -> None:
        kind = label.lower()
        self._pending_kind = kind
        if not self._finished:
            self._runner.stop()
        else:
            self._switch()

    def _switch(self) -> None:
        self._selections[self._kind] = {code for code, var in self._checks.items() if var.get()}
        self._kind = self._pending_kind
        self._pending_kind = None
        for card in self.gallery.winfo_children():
            card.destroy()
        self._checks.clear()
        self._anchor = None
        self._images.clear()
        self._start()

    def _event(self, line: str) -> None:
        if self._closed or self._pending_kind or not line.startswith(EVENT_PREFIX):
            return
        try:
            event = json.loads(line[len(EVENT_PREFIX):])
        except json.JSONDecodeError:
            return
        kind = event.get("type")
        if kind in ("status", "error"):
            self.status.configure(text=event["text"])
        elif kind == "item":
            code = event["code"]
            index = len(self._checks)
            card = ctk.CTkFrame(self.gallery, fg_color=BG_CONTROL)
            card.grid(row=index // 3, column=index % 3, padx=5, pady=5, sticky="n")
            image = None
            if event.get("thumbnail"):
                try:
                    with Image.open(Path(event["thumbnail"])) as source:
                        picture = source.copy()
                    image = ctk.CTkImage(light_image=picture, dark_image=picture, size=picture.size)
                    self._images.append(image)
                except OSError:
                    pass
            preview = ctk.CTkLabel(card, text="" if image else "No preview", image=image,
                                   width=160, height=120)
            preview.pack(padx=4, pady=4)
            preview.bind("<Button-1>", lambda e, c=code: self._click_preview(c, False))
            preview.bind("<Shift-Button-1>", lambda e, c=code: self._click_preview(c, True))
            label = f"@{event['profile']} · {code}"
            if event.get("group"):
                label = f"{event['group']} · {code}"
            if event.get("video"):
                label += " (video)"
            elif event.get("carousel"):
                label += " (album)"
            var = ctk.BooleanVar(value=code in self._selections.get(self._kind, set()))
            self._checks[code] = var
            checkbox = ctk.CTkCheckBox(card, text=label, variable=var, checkbox_width=16,
                                       checkbox_height=16, fg_color=ACCENT, checkmark_color=ACCENT_TEXT,
                                       command=lambda c=code: self._mark_anchor(c))
            checkbox.pack(padx=4, pady=6)
            bind_shift_click(checkbox, lambda c=code: self._select_range(c))
            self.status.configure(text=f"Loaded {len(self._checks)} items...")
        elif kind == "done":
            self.status.configure(text=f"{len(self._checks)} items. Albums download as a whole.")

    def _finish(self, rc: int) -> None:
        self._finished = True
        if self._closed:
            self._temp.cleanup()
        elif self._pending_kind:
            self._switch()
        elif rc and self.status.cget("text") == "Connecting to Instagram...":
            self.status.configure(text="Could not load previews. Check your session and connection.")

    def _set_all(self, value: bool) -> None:
        for var in self._checks.values():
            var.set(value)
        self._anchor = None

    def _mark_anchor(self, code):
        self._anchor = code

    def _select_range(self, code):
        for item in range_ids(self._checks, self._anchor, code):
            self._checks[item].set(True)
        if self._anchor not in self._checks:
            self._anchor = code

    def _click_preview(self, code, shift):
        if shift:
            self._select_range(code)
        else:
            self._checks[code].set(not self._checks[code].get())
            self._mark_anchor(code)
        return "break"

    def _confirm(self) -> None:
        codes = [code for code, var in self._checks.items() if var.get()]
        if not codes:
            self.status.configure(text="Select at least one item.")
            return
        self._on_select(self._kind, codes)
        self._close()

    def _use_all(self) -> None:
        self._on_select(self._kind, [])
        self._close()

    def _close(self) -> None:
        self._closed = True
        if self._runner.is_running:
            self._runner.stop()
        if self._finished:
            self._temp.cleanup()
        self.destroy()
