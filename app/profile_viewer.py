"""In-app profile viewer with public media tabs."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import customtkinter as ctk
from PIL import Image, ImageOps

from app.preview import EVENT_PREFIX, friendly_preview_error
from app.runner import InstaloaderRunner
from app.theme import ACCENT, BG_ACTIVE_TAB, BG_CONTROL, BG_CONTROL_HOVER, BG_SURFACE, BG_WINDOW, TEXT_PRIMARY
from app.window_position import center_over


class ProfileViewer(ctk.CTkToplevel):
    MEDIA_KINDS = (("posts", "Posts"), ("reels", "Reels"),
                   ("stories", "Stories"), ("highlights", "Highlights"))
    LOAD_LIMIT = 30

    def __init__(self, parent, command: list[str], request: dict) -> None:
        super().__init__(parent)
        self.title("Profile viewer")
        self.geometry("660x700")
        self.configure(fg_color=BG_WINDOW)
        self.transient(parent)
        self._parent = parent
        self._command = command
        self._request = request
        self._runner = InstaloaderRunner()
        self._temp = tempfile.TemporaryDirectory(prefix="gplus-profile-")
        self._images = []
        self._closed = False
        self._profile_loaded = False
        self._profile_error = ""
        self._profile_data = {}
        self._active_kind = None
        self._checks = 0
        self._media_cache = {}
        self._loaded_kinds = set()
        self._category_buttons = {}
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        self.status = ctk.CTkLabel(self, text="Loading profile...", text_color=TEXT_PRIMARY,
                                   anchor="w", wraplength=620)
        self.status.grid(row=0, column=0, sticky="ew", padx=16, pady=(10, 4))
        card = ctk.CTkFrame(self, fg_color=BG_SURFACE, corner_radius=12)
        card.grid(row=1, column=0, sticky="ew", padx=14, pady=8)
        card.grid_columnconfigure(1, weight=1)
        self.avatar = ctk.CTkLabel(card, text="", width=100, height=100)
        self.avatar.grid(row=0, column=0, rowspan=3, padx=14, pady=12, sticky="n")
        self.name = ctk.CTkLabel(card, text="", text_color=TEXT_PRIMARY,
                                 font=ctk.CTkFont(size=19, weight="bold"), anchor="w")
        self.name.grid(row=0, column=1, sticky="ew", padx=(0, 14), pady=(12, 2))
        self.username = ctk.CTkLabel(card, text="", text_color=TEXT_PRIMARY,
                                     font=ctk.CTkFont(size=13), anchor="w")
        self.username.grid(row=1, column=1, sticky="ew", padx=(0, 14), pady=2)
        self.stats = ctk.CTkLabel(card, text="", text_color=TEXT_PRIMARY,
                                  font=ctk.CTkFont(size=12), anchor="w", justify="left")
        self.stats.grid(row=2, column=1, sticky="ew", padx=(0, 14), pady=4)
        self.account_status = ctk.CTkLabel(card, text="", text_color=TEXT_PRIMARY,
                                           font=ctk.CTkFont(size=12), anchor="w")
        self.account_status.grid(row=3, column=0, columnspan=2, sticky="w", padx=14, pady=(0, 4))
        self.bio = ctk.CTkLabel(card, text="", text_color=TEXT_PRIMARY, anchor="nw", justify="left",
                                wraplength=600)
        self.bio.grid(row=4, column=0, columnspan=2, sticky="ew", padx=14, pady=(0, 12))

        categories = ctk.CTkFrame(self, fg_color="transparent")
        categories.grid(row=2, column=0, sticky="ew", padx=12, pady=(2, 6))
        for kind, label in self.MEDIA_KINDS:
            button = ctk.CTkButton(
                categories, text=label, width=125, height=30,
                fg_color=BG_CONTROL, hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY,
                command=lambda k=kind: self._load_kind(k),
            )
            button.pack(side="left", padx=4)
            self._category_buttons[kind] = button
            button.configure(state="disabled")

        self.gallery = ctk.CTkScrollableFrame(self, fg_color=BG_SURFACE, corner_radius=10)
        self.gallery.grid(row=3, column=0, sticky="nsew", padx=14, pady=4)
        self.gallery.grid_columnconfigure((0, 1, 2), weight=1)
        ctk.CTkButton(self, text="Close", width=90, fg_color=BG_CONTROL,
                      command=self._close).grid(row=4, column=0, pady=(8, 12))
        self.protocol("WM_DELETE_WINDOW", self._close)
        center_over(self, parent)
        self._start_profile_request()
        self.grab_set()

    def _start_profile_request(self) -> None:
        request = dict(self._request, folder=self._temp.name, profile_only=True)
        self._profile_error = ""
        mode = self._request.get("login_mode", "none")
        if mode == "session":
            auth_label = f"session @{self._request.get('username', '')}"
        elif mode == "browser":
            auth_label = f"{self._request.get('browser_name', 'browser')} session"
        else:
            auth_label = "Anon mode"
        target = (self._request.get("targets") or [""])[0]
        self.status.configure(text=f"Loading @{target} with {auth_label}…")
        try:
            self._runner.start(self._command, self._temp.name,
                               lambda line: self._parent.after(0, self._event, line),
                               lambda rc, stopped: self._parent.after(0, self._finish, rc))
            self._runner.send_input(json.dumps(request))
        except (OSError, RuntimeError) as exc:
            self.status.configure(text=f"Could not load profile: {exc}")

    def _load_kind(self, kind: str) -> None:
        if kind in ("stories", "highlights") and self._request.get("login_mode") == "none":
            self._clear_gallery("Stories and highlights require a saved Instagram session. Choose one in the top menu.")
            self.status.configure(text=f"{kind.title()} need a saved session; public posts and reels can load anonymously.")
            return
        if kind in self._loaded_kinds:
            self._active_kind = kind
            self._set_category_state("normal", active=kind)
            self._clear_gallery()
            for event in self._media_cache.get(kind, []):
                self._render_media_item(event)
            self.status.configure(text=f"{kind.title()}: {len(self._media_cache.get(kind, []))} items loaded")
            return
        self._active_kind = kind
        self._checks = 0
        self._media_cache[kind] = []
        self._clear_gallery()
        self._set_category_state("disabled", active=kind)
        self.status.configure(text=f"Loading {kind} for @{self._profile_data.get('username', '')}...")
        request = dict(self._request, folder=self._temp.name, profile_only=False,
                       kind=kind, count=str(self.LOAD_LIMIT))
        try:
            self._runner.start(self._command, self._temp.name,
                               lambda line: self._parent.after(0, self._event, line),
                               lambda rc, stopped: self._parent.after(0, self._finish, rc))
            self._runner.send_input(json.dumps(request))
        except (OSError, RuntimeError) as exc:
            self.status.configure(text=f"Could not load {kind}: {exc}")
            self._set_category_state("normal", active=kind)

    def _event(self, line: str) -> None:
        if self._closed or not line.startswith(EVENT_PREFIX):
            return
        try:
            event = json.loads(line[len(EVENT_PREFIX):])
        except json.JSONDecodeError:
            return
        event_type = event.get("type")
        if event_type == "status":
            self.status.configure(text=event.get("text", "Loading media..."))
        elif event_type == "error":
            text = friendly_preview_error(event.get("text", "Unknown error"))
            self._profile_error = text
            if event.get("logged_out") and event.get("account"):
                self._parent._set_status(
                    "#f59e0b", f"Session @{event['account']} may be logged out. Use Refresh in Account.")
            self.status.configure(text=f"Could not load profile: {text}")
            if self._active_kind:
                self._clear_gallery(text)
        elif event_type == "profile":
            self._set_profile(event)
        elif event_type == "profile-avatar":
            self._set_avatar(event.get("avatar", ""))
        elif event_type == "item":
            self._add_media_item(event)
        elif event_type == "done":
            count = event.get("count", self._checks)
            if self._active_kind:
                self._loaded_kinds.add(self._active_kind)
            try:
                reported_posts = int(self._profile_data.get("posts") or 0)
            except (TypeError, ValueError, OverflowError):
                reported_posts = 0
            if self._active_kind == "posts" and reported_posts == 0:
                self._update_stats(post_label=f"{count}{'+' if count >= self.LOAD_LIMIT else ''} loaded")
            if self._active_kind:
                self.status.configure(text=f"{self._active_kind.title()}: {count} items loaded")

    def _set_profile(self, event: dict) -> None:
        self._profile_loaded = True
        self._profile_data = event
        username = event.get("username", "")
        self.name.configure(text=event.get("full_name") or f"@{username}")
        self.username.configure(text=f"@{username}")
        self._update_stats()
        flags = ["Private account" if event.get("is_private") else "Public account"]
        if event.get("is_verified"):
            flags.append("Verified")
        self.account_status.configure(text=" · ".join(flags))
        self.bio.configure(text=event.get("biography") or "No bio")
        self.status.configure(text=f"Profile loaded: @{username}")

    def _update_stats(self, post_label: str | None = None) -> None:
        data = self._profile_data
        if post_label is None:
            post_label = f"{self._format_count(data.get('posts'))} posts"
        self.stats.configure(text=(
            f"{post_label}    {self._format_count(data.get('followers'))} followers    "
            f"{self._format_count(data.get('followees'))} following"
        ))

    def _set_avatar(self, path: str) -> None:
        if not path:
            return
        try:
            with Image.open(Path(path)) as source:
                picture = source.convert("RGB").resize((100, 100))
            image = ctk.CTkImage(light_image=picture, dark_image=picture, size=(100, 100))
            self._images.append(image)
            self.avatar.configure(image=image, text="")
        except OSError:
            self.avatar.configure(text="No photo")

    def _add_media_item(self, event: dict) -> None:
        if self._active_kind:
            self._media_cache.setdefault(self._active_kind, []).append(event)
        self._render_media_item(event)

    def _render_media_item(self, event: dict) -> None:
        code = str(event.get("code", ""))
        if not code:
            return
        index = len(self.gallery.winfo_children())
        self._checks += 1
        card = ctk.CTkFrame(self.gallery, fg_color=BG_CONTROL, corner_radius=8)
        card.grid(row=index // 3, column=index % 3, padx=5, pady=5, sticky="n")
        image = None
        if event.get("thumbnail"):
            try:
                with Image.open(Path(event["thumbnail"])) as source:
                    picture = ImageOps.contain(source.convert("RGB"), (190, 155))
                image = ctk.CTkImage(light_image=picture, dark_image=picture, size=picture.size)
                self._images.append(image)
            except OSError:
                pass
        preview = ctk.CTkLabel(card, text="No preview" if image is None else "", image=image,
                               width=190, height=155, cursor="hand2")
        preview.pack(padx=4, pady=4)
        preview.bind("<Button-1>", lambda _event, e=dict(event): self._open_media(e))
        label = code
        if event.get("group"):
            label = f"{event['group']} · {code}"
        if event.get("video"):
            label += " · video"
        elif event.get("carousel"):
            label += " · album"
        ctk.CTkLabel(card, text=label, text_color=TEXT_PRIMARY, wraplength=185,
                     font=ctk.CTkFont(size=11), cursor="hand2").pack(padx=4, pady=(0, 2))
        card.bind("<Button-1>", lambda _event, e=dict(event): self._open_media(e))
        ctk.CTkButton(card, text="View / download", width=130, height=24,
                      fg_color=BG_SURFACE, hover_color=BG_CONTROL_HOVER,
                      text_color=TEXT_PRIMARY, font=ctk.CTkFont(size=10),
                      command=lambda e=dict(event): self._open_media(e)).pack(padx=4, pady=(2, 6))

    def _open_media(self, event: dict) -> None:
        request = dict(self._request, target=event.get("profile", ""),
                       kind=self._active_kind or "posts", code=event.get("code", ""),
                       group=event.get("group", ""), thumbnail=event.get("thumbnail", ""),
                       output_dir=self._request.get("output_dir", ""))
        from app.media_viewer import MediaViewer

        MediaViewer(self, self._command, request)

    def _clear_gallery(self, message: str = "") -> None:
        for child in self.gallery.winfo_children():
            child.destroy()
        self._checks = 0
        if message:
            ctk.CTkLabel(self.gallery, text=message, text_color=TEXT_PRIMARY,
                         wraplength=560, justify="left").grid(row=0, column=0, sticky="nw", padx=12, pady=12)

    def _set_category_state(self, state: str, active: str | None = None) -> None:
        for kind, button in self._category_buttons.items():
            button.configure(state=state,
                             fg_color=BG_ACTIVE_TAB if kind == active else BG_CONTROL)

    @staticmethod
    def _format_count(value) -> str:
        try:
            return f"{int(value or 0):,}"
        except (TypeError, ValueError, OverflowError):
            return "—"

    def _finish(self, return_code: int) -> None:
        if self._closed:
            return
        if self._active_kind is None:
            if self._profile_loaded:
                self._set_category_state("normal")
                self._load_kind("posts")
            elif return_code:
                detail = self._profile_error or "Check the account name, selected login, and connection."
                if self._request.get("login_mode") == "none":
                    detail += " Anon mode cannot access private profiles; choose a saved account that follows this profile."
                self.status.configure(text=f"Could not load profile: {detail}")
            return
        self._set_category_state("normal", active=self._active_kind)
        if return_code and not self._checks and not self._profile_error:
            self.status.configure(text=f"Could not load {self._active_kind}. Check the selected login and try again.")

    def _close(self) -> None:
        self._closed = True
        if self._runner.is_running:
            self._runner.stop()
        self._temp.cleanup()
        self.destroy()
