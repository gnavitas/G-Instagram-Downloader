"""Minimalist G+ desktop GUI for Instaloader."""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk
from PIL import Image

from app.config import (
    AppConfig,
    default_download_dir,
    instaloader_data_dir,
    list_saved_sessions,
    matching_saved_session,
)
from app.runner import (
    DownloadOptions,
    InstaloaderRunner,
    build_command,
    format_command_preview,
    import_session_by_cookie,
    parse_targets,
)
from app.preview import preview_profiles
from app.theme import (
    ACCENT, ACCENT_HOVER, ACCENT_TEXT, BG_WINDOW, BG_SURFACE, BG_CONTROL,
    BG_CONTROL_HOVER, BG_ACTIVE_TAB, BORDER_SUBTLE, DANGER_RED, DANGER_RED_HOVER,
    TEXT_PRIMARY, TEXT_MUTED, TEXT_DIM,
)


def resource_path(relative: str) -> Path:
    """Resolve bundled asset paths for both source and PyInstaller builds."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / relative


class InstaloaderApp(ctk.CTk):
    """Compact, minimalist G+ Instagram Downloader window."""

    def __init__(self) -> None:
        super().__init__()

        self.config_data = AppConfig.load()
        self.appearance_mode = self.config_data.appearance_mode
        if self.appearance_mode not in ("Light", "Dark"):
            self.appearance_mode = "Dark"
        ctk.set_appearance_mode(self.appearance_mode)
        ctk.set_default_color_theme("blue")

        self.title("G+ Instagram Downloader")
        self._base_width = 512
        screen_height = self.winfo_screenheight()
        self._compact_height = min(715, max(560, screen_height - 210))
        self._expanded_height = min(885, max(self._compact_height + 120, screen_height - 100))
        self._log_visible = False

        self.geometry(f"{self._base_width}x{self._compact_height}")
        self.resizable(False, False)
        self.configure(fg_color=BG_WINDOW)
        self.overrideredirect(True)

        # Center on screen
        self.update_idletasks()
        sx = (self.winfo_screenwidth() - self._base_width) // 2
        sy = (self.winfo_screenheight() - self._compact_height) // 2
        self.geometry(f"{self._base_width}x{self._compact_height}+{sx}+{sy}")

        self._setup_windows_taskbar()
        self._drag_x = 0
        self._drag_y = 0

        self.runner = InstaloaderRunner()
        self._tabs: dict[str, ctk.CTkFrame] = {}
        self._tab_buttons: dict[str, ctk.CTkButton] = {}
        self._mode_buttons: dict[str, ctk.CTkButton] = {}
        self._auth_buttons: dict[str, ctk.CTkButton] = {}
        self._top_auth_choices: dict[str, tuple[str, str]] = {}
        self._content_mode = "posts"
        self._selected_codes: list[str] | None = None
        self._selection_kind = "posts"
        self._selection_targets: list[str] = []
        self._selection_settings = ("", "")
        self._progress_known = False

        # Shared state vars
        self.output_dir_var = ctk.StringVar(value=self.config_data.output_dir)
        self.login_mode_var = ctk.StringVar(value=self.config_data.login_mode)
        self.username_var = ctk.StringVar(value=self.config_data.username)
        self.browser_var = ctk.StringVar(value=self.config_data.browser_name)

        self.var_fast_update = ctk.BooleanVar(value=self.config_data.fast_update)
        self.var_captions = ctk.BooleanVar(value=True)
        self.var_metadata_json = ctk.BooleanVar(value=True)
        self.var_sanitize_paths = ctk.BooleanVar(value=self.config_data.sanitize_paths)

        self.var_pictures = ctk.BooleanVar(value=True)
        self.var_videos = ctk.BooleanVar(value=True)
        self.var_thumbnails = ctk.BooleanVar(value=True)
        self.var_profile_pic = ctk.BooleanVar(value=True)
        self.var_highlights = ctk.BooleanVar(value=False)
        self.var_tagged = ctk.BooleanVar(value=False)
        self.var_igtv = ctk.BooleanVar(value=False)
        self.var_no_compress_json = ctk.BooleanVar(value=self.config_data.no_compress_json)
        self.var_geotags = ctk.BooleanVar(value=False)
        self.var_comments = ctk.BooleanVar(value=False)
        self.var_latest_stamps = ctk.BooleanVar(value=False)

        self._build_shell()
        self._select_tab("download")
        self._select_content_mode("posts")
        from app.story_watch_ui import StoryWatchScheduler
        self.story_watch = StoryWatchScheduler(self)
        self.story_tray.schedule_refresh()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(150, self._center_window)

    # ------------------------------------------------------------------
    # Windows Frameless Taskbar & Dragging
    # ------------------------------------------------------------------
    def _setup_windows_taskbar(self) -> None:
        if os.name != "nt":
            return
        try:
            ico_path = self._theme_icon_path("ico")
            if ico_path.exists():
                self.iconbitmap(str(ico_path))
            hwnd = ctypes.windll.user32.GetParent(self.winfo_id())
            GWL_EXSTYLE = -20
            WS_EX_APPWINDOW = 0x00040000
            WS_EX_TOOLWINDOW = 0x00000080
            style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            style = (style & ~WS_EX_TOOLWINDOW) | WS_EX_APPWINDOW
            ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
            self.after(10, self._refresh_taskbar)
        except Exception:
            pass

    def _theme_icon_path(self, extension: str) -> Path:
        suffix = "_light" if self.appearance_mode == "Light" else ""
        return resource_path(f"assets/gplus_icon{suffix}.{extension}")

    def _toggle_appearance(self) -> None:
        self.appearance_mode = "Light" if self.appearance_mode == "Dark" else "Dark"
        ctk.set_appearance_mode(self.appearance_mode)
        self.theme_btn.configure(text="☾" if self.appearance_mode == "Light" else "☀")
        if os.name == "nt" and self._theme_icon_path("ico").exists():
            self.iconbitmap(str(self._theme_icon_path("ico")))
        self.config_data.appearance_mode = self.appearance_mode
        self.config_data.save()

    def _refresh_taskbar(self) -> None:
        self.withdraw()
        self.deiconify()

    def _center_window(self) -> None:
        if not self.winfo_exists():
            return
        self.update_idletasks()
        width = self.winfo_width()
        height = self.winfo_height()
        x = max(0, (self.winfo_screenwidth() - width) // 2)
        y = max(0, (self.winfo_screenheight() - height) // 2)
        self.geometry(f"+{x}+{y}")

    def _minimize_window(self) -> None:
        self.overrideredirect(False)
        self.iconify()
        self.bind("<Map>", self._on_restore)

    def _on_restore(self, _event: object) -> None:
        if self.state() == "normal":
            self.overrideredirect(True)
            self.unbind("<Map>")
            self._setup_windows_taskbar()

    def _start_drag(self, event: object) -> None:
        self._drag_x = getattr(event, "x_root", 0) - self.winfo_x()
        self._drag_y = getattr(event, "y_root", 0) - self.winfo_y()

    def _on_drag(self, event: object) -> None:
        x = getattr(event, "x_root", 0) - self._drag_x
        y = getattr(event, "y_root", 0) - self._drag_y
        self.geometry(f"+{x}+{y}")

    # ------------------------------------------------------------------
    # Shell Layout
    # ------------------------------------------------------------------
    def _build_shell(self) -> None:
        outer = ctk.CTkFrame(
            self,
            fg_color=BG_WINDOW,
            border_width=1,
            border_color=BORDER_SUBTLE,
            corner_radius=14,
        )
        outer.pack(fill="both", expand=True)
        outer.grid_columnconfigure(0, weight=1)
        outer.grid_rowconfigure(4, weight=1)

        # 1. Custom Title Bar
        title_bar = ctk.CTkFrame(outer, fg_color="transparent", height=42)
        title_bar.grid(row=0, column=0, sticky="ew", padx=14, pady=(10, 6))
        title_bar.grid_columnconfigure(1, weight=1)
        title_bar.bind("<Button-1>", self._start_drag)
        title_bar.bind("<B1-Motion>", self._on_drag)

        icon_path = resource_path("assets/gplus_icon.png")
        light_icon_path = resource_path("assets/gplus_icon_light.png")
        if icon_path.exists() and light_icon_path.exists():
            with Image.open(icon_path) as source:
                dark_icon = source.copy()
            with Image.open(light_icon_path) as source:
                light_icon = source.copy()
            self._header_icon = ctk.CTkImage(light_image=light_icon, dark_image=dark_icon, size=(28, 28))
            icon_lbl = ctk.CTkLabel(title_bar, image=self._header_icon, text="")
            icon_lbl.grid(row=0, column=0, padx=(0, 8))
            icon_lbl.bind("<Button-1>", self._start_drag)
            icon_lbl.bind("<B1-Motion>", self._on_drag)

        title_lbl = ctk.CTkLabel(
            title_bar,
            text="G+ Instagram Downloader",
            font=ctk.CTkFont(size=14, weight="bold"),
            text_color=TEXT_PRIMARY,
        )
        title_lbl.grid(row=0, column=1, sticky="w")
        title_lbl.bind("<Button-1>", self._start_drag)
        title_lbl.bind("<B1-Motion>", self._on_drag)

        controls = ctk.CTkFrame(title_bar, fg_color="transparent")
        controls.grid(row=0, column=2, sticky="e")

        self.top_session_var = ctk.StringVar(value="Anon")
        self.top_session_menu = ctk.CTkOptionMenu(
            controls, variable=self.top_session_var, values=["Anon", "Browser"],
            width=112, height=26, fg_color=BG_SURFACE,
            button_color=BG_CONTROL, button_hover_color=BG_CONTROL_HOVER,
            text_color=TEXT_PRIMARY, font=ctk.CTkFont(size=11, weight="bold"),
            command=self._choose_top_auth,
        )
        self.top_session_menu.pack(side="left", padx=(0, 6))

        self.theme_btn = ctk.CTkButton(
            controls, text="☾" if self.appearance_mode == "Light" else "☀",
            width=30, height=26, corner_radius=7, fg_color=BG_CONTROL,
            hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(size=16), command=self._toggle_appearance,
        )
        self.theme_btn.pack(side="left", padx=(0, 7))

        self.header_dot = ctk.CTkLabel(
            controls,
            text="●",
            font=ctk.CTkFont(size=12),
            text_color=ACCENT,
        )
        self.header_dot.pack(side="left", padx=(0, 10))

        ctk.CTkButton(
            controls,
            text="—",
            width=26,
            height=24,
            fg_color="transparent",
            hover_color=BG_CONTROL,
            text_color=TEXT_MUTED,
            font=ctk.CTkFont(size=13),
            command=self._minimize_window,
        ).pack(side="left", padx=2)

        ctk.CTkButton(
            controls,
            text="×",
            width=26,
            height=24,
            fg_color="transparent",
            hover_color=("#f1d9dc", "#3b1d22"),
            text_color=TEXT_MUTED,
            font=ctk.CTkFont(size=15),
            command=self._on_close,
        ).pack(side="left")

        # 2. Target Input Pill
        target_pill = ctk.CTkFrame(
            outer,
            fg_color=BG_SURFACE,
            border_width=1,
            border_color=BORDER_SUBTLE,
            corner_radius=10,
            height=44,
        )
        target_pill.grid(row=2, column=0, sticky="ew", padx=16, pady=(2, 10))
        target_pill.grid_columnconfigure(0, weight=1)

        self.target_entry = ctk.CTkEntry(
            target_pill,
            height=34,
            border_width=0,
            fg_color="transparent",
            placeholder_text="Profile, URL, #tag, :saved...",
            placeholder_text_color=TEXT_MUTED,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(size=13),
        )
        self.target_entry.grid(row=0, column=0, padx=(10, 6), pady=4, sticky="ew")
        self.target_entry.bind("<Return>", self._submit_target)
        self.target_entry.bind("<KP_Enter>", self._submit_target)

        ctk.CTkButton(
            target_pill,
            text="⎘",
            width=34,
            height=28,
            corner_radius=7,
            fg_color=BG_CONTROL,
            hover_color=BG_CONTROL_HOVER,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(size=17),
            command=self._paste_target,
        ).grid(row=0, column=1, padx=(0, 5), pady=6)
        ctk.CTkButton(
            target_pill,
            text="◉",
            width=34,
            height=28,
            corner_radius=7,
            fg_color=BG_CONTROL,
            hover_color=BG_CONTROL_HOVER,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(size=16),
            command=self._view_profile,
        ).grid(row=0, column=2, padx=(0, 6), pady=6)

        from app.story_tray_ui import StoryTray
        self.story_tray = StoryTray(outer, self)
        self.story_tray.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 8))

        # 3. Segmented Tab Switcher
        tab_bar = ctk.CTkFrame(
            outer,
            fg_color=BG_SURFACE,
            border_width=1,
            border_color=BORDER_SUBTLE,
            corner_radius=10,
            height=36,
        )
        tab_bar.grid(row=3, column=0, sticky="ew", padx=16, pady=(0, 12))
        tab_bar.grid_columnconfigure((0, 1, 2), weight=1)

        for idx, (key, label) in enumerate(
            [("download", "Download"), ("options", "Options"), ("account", "Account")]
        ):
            btn = ctk.CTkButton(
                tab_bar,
                text=label,
                height=28,
                corner_radius=7,
                fg_color="transparent",
                hover_color=BG_CONTROL,
                text_color=TEXT_MUTED,
                font=ctk.CTkFont(size=12, weight="bold"),
                command=lambda k=key: self._select_tab(k),
            )
            btn.grid(row=0, column=idx, padx=3, pady=3, sticky="ew")
            self._tab_buttons[key] = btn

        # 4. Tab Content Area
        self.content_area = ctk.CTkFrame(outer, fg_color="transparent")
        self.content_area.grid(row=4, column=0, sticky="nsew", padx=16)
        self.content_area.grid_columnconfigure(0, weight=1)
        self.content_area.grid_rowconfigure(0, weight=1)

        self._tabs["download"] = self._build_download_tab(self.content_area)
        self._tabs["options"] = self._build_options_tab(self.content_area)
        self._tabs["account"] = self._build_account_tab(self.content_area)

        # 5. Primary Action + Status + Collapsible Log + Footer
        bottom = ctk.CTkFrame(outer, fg_color="transparent")
        bottom.grid(row=5, column=0, sticky="ew", padx=16, pady=(6, 12))
        bottom.grid_columnconfigure(0, weight=1)

        self.action_btn = ctk.CTkButton(
            bottom,
            text="↓   Start Download",
            height=42,
            corner_radius=10,
            fg_color=ACCENT,
            hover_color=ACCENT_HOVER,
            text_color=ACCENT_TEXT,
            font=ctk.CTkFont(size=14, weight="bold"),
            command=self._on_primary_action,
        )
        self.action_btn.grid(row=0, column=0, sticky="ew", pady=(0, 10))

        # Status row
        status_row = ctk.CTkFrame(bottom, fg_color="transparent")
        status_row.grid(row=1, column=0, sticky="ew")
        status_row.grid_columnconfigure(1, weight=1)

        self.status_dot = ctk.CTkLabel(
            status_row, text="●", font=ctk.CTkFont(size=11), text_color="#f59e0b"
        )
        self.status_dot.grid(row=0, column=0, padx=(2, 6))

        self.status_lbl = ctk.CTkLabel(
            status_row,
            text="Ready — enter a profile or URL",
            font=ctk.CTkFont(size=12),
            text_color=TEXT_MUTED,
            anchor="w",
        )
        self.status_lbl.grid(row=0, column=1, sticky="ew")

        self.log_toggle_btn = ctk.CTkButton(
            status_row,
            text="▤",
            width=32,
            height=22,
            corner_radius=6,
            fg_color=BG_SURFACE,
            hover_color=BG_CONTROL,
            text_color=TEXT_MUTED,
            font=ctk.CTkFont(size=15),
            command=self._toggle_log,
        )
        self.log_toggle_btn.grid(row=0, column=2, sticky="e")

        self.progress_bar = ctk.CTkProgressBar(bottom, height=6, progress_color=ACCENT,
                                               fg_color=BG_CONTROL)
        self.progress_bar.grid(row=2, column=0, sticky="ew", pady=(7, 0))
        self.progress_bar.set(0)

        # Collapsible console frame
        self.log_frame = ctk.CTkFrame(
            bottom,
            fg_color=BG_SURFACE,
            border_width=1,
            border_color=BORDER_SUBTLE,
            corner_radius=8,
        )
        self.log_frame.grid_columnconfigure(0, weight=1)

        self.log_box = ctk.CTkTextbox(
            self.log_frame,
            height=115,
            fg_color="transparent",
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family="Consolas", size=11),
            wrap="word",
            state="disabled",
        )
        self.log_box.grid(row=0, column=0, columnspan=2, padx=8, pady=(6, 4), sticky="ew")

        self.stdin_entry = ctk.CTkEntry(
            self.log_frame,
            height=28,
            fg_color=BG_CONTROL,
            border_width=0,
            placeholder_text="2FA / prompt input...",
            font=ctk.CTkFont(size=11),
        )
        self.stdin_entry.grid(row=1, column=0, padx=(8, 4), pady=(0, 8), sticky="ew")
        self.stdin_entry.bind("<Return>", lambda _e: self._send_stdin())

        ctk.CTkButton(
            self.log_frame,
            text="Send",
            width=56,
            height=28,
            fg_color=BG_CONTROL,
            hover_color=BG_CONTROL_HOVER,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(size=11),
            command=self._send_stdin,
        ).grid(row=1, column=1, padx=(0, 8), pady=(0, 8))

        # Footer
        ctk.CTkLabel(
            bottom,
            text="gnavitas.site · github/gnavitas",
            font=ctk.CTkFont(size=11),
            text_color=TEXT_DIM,
        ).grid(row=4, column=0, pady=(10, 0))

    # ------------------------------------------------------------------
    # Tabs
    # ------------------------------------------------------------------
    def _build_download_tab(self, parent: ctk.CTkFrame) -> ctk.CTkFrame:
        tab = ctk.CTkFrame(parent, fg_color="transparent")
        tab.grid_columnconfigure(1, weight=1)

        # Row 0: Content mode pill
        ctk.CTkLabel(tab, text="Mode", text_color=TEXT_MUTED, font=ctk.CTkFont(size=13)).grid(
            row=0, column=0, sticky="w", pady=8
        )
        mode_pill = ctk.CTkFrame(tab, fg_color=BG_SURFACE, corner_radius=8)
        mode_pill.grid(row=0, column=1, sticky="e", pady=8)
        for key, label, width in [
            ("posts", "Posts", 39),
            ("reels", "Reels", 39),
            ("stories", "Stories", 44),
            ("highlights", "Highlights", 63),
            ("profile", "Profile pic", 58),
            ("all", "All", 26),
        ]:
            btn = ctk.CTkButton(
                mode_pill,
                text=label,
                width=width,
                height=26,
                corner_radius=6,
                fg_color="transparent",
                hover_color=BG_CONTROL_HOVER,
                text_color=TEXT_MUTED,
                font=ctk.CTkFont(size=11, weight="bold"),
                command=lambda k=key: self._select_content_mode(k),
            )
            btn.pack(side="left", padx=1, pady=2)
            self._mode_buttons[key] = btn

        # Row 1: Save To folder
        ctk.CTkLabel(tab, text="Folder", text_color=TEXT_MUTED, font=ctk.CTkFont(size=13)).grid(
            row=1, column=0, sticky="w", pady=8
        )
        folder_right = ctk.CTkFrame(tab, fg_color="transparent")
        folder_right.grid(row=1, column=1, sticky="e", pady=8)

        self.folder_preview = ctk.CTkLabel(
            folder_right,
            text=self._short_path(self.output_dir_var.get()),
            text_color=TEXT_MUTED,
            font=ctk.CTkFont(size=12),
        )
        self.folder_preview.pack(side="left", padx=(0, 8))

        open_folder_btn = ctk.CTkButton(
            folder_right,
            text="Pick",
            width=52,
            height=28,
            corner_radius=7,
            fg_color=BG_CONTROL,
            hover_color=BG_CONTROL_HOVER,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(size=12, weight="bold"),
            command=self._browse_output_dir,
        ).pack(side="left", padx=(0, 4))

        open_folder_btn = ctk.CTkButton(
            folder_right,
            text="📂",
            width=34,
            height=28,
            corner_radius=7,
            fg_color=BG_SURFACE,
            hover_color=BG_CONTROL,
            text_color=TEXT_MUTED,
            font=ctk.CTkFont(size=16),
            command=lambda: self._open_in_explorer(self.output_dir_var.get()),
        )
        open_folder_btn.pack(side="left")

        # Row 2: Limit + Fast Update
        ctk.CTkLabel(tab, text="Limit", text_color=TEXT_MUTED, font=ctk.CTkFont(size=13)).grid(
            row=2, column=0, sticky="w", pady=8
        )
        limit_right = ctk.CTkFrame(tab, fg_color="transparent")
        limit_right.grid(row=2, column=1, sticky="ew", pady=8)
        limit_right.grid_columnconfigure(2, weight=1)

        self.count_entry = ctk.CTkEntry(
            limit_right,
            width=68,
            height=30,
            fg_color=BG_SURFACE,
            border_color=BORDER_SUBTLE,
            placeholder_text="All",
            justify="center",
            font=ctk.CTkFont(size=12),
        )
        self.count_entry.grid(row=0, column=0, padx=(0, 6))
        ctk.CTkLabel(
            limit_right, text="posts", text_color=TEXT_MUTED, font=ctk.CTkFont(size=12)
        ).grid(row=0, column=1)

        ctk.CTkCheckBox(
            limit_right,
            text="Fast update",
            variable=self.var_fast_update,
            fg_color=ACCENT,
            checkmark_color=ACCENT_TEXT,
            hover_color=ACCENT_HOVER,
            border_color=BG_CONTROL_HOVER,
            checkbox_width=18,
            checkbox_height=18,
            font=ctk.CTkFont(size=12),
        ).grid(row=0, column=2, sticky="e")

        # Row 3: Quick Extras
        ctk.CTkLabel(tab, text="Extras", text_color=TEXT_MUTED, font=ctk.CTkFont(size=13)).grid(
            row=3, column=0, sticky="w", pady=8
        )
        extras_right = ctk.CTkFrame(tab, fg_color="transparent")
        extras_right.grid(row=3, column=1, sticky="e", pady=8)

        for label, var in [
            ("Captions", self.var_captions),
            ("JSON", self.var_metadata_json),
            ("Safe Path", self.var_sanitize_paths),
        ]:
            ctk.CTkCheckBox(
                extras_right,
                text=label,
                variable=var,
                fg_color=ACCENT,
                checkmark_color=ACCENT_TEXT,
                hover_color=ACCENT_HOVER,
                border_color=BG_CONTROL_HOVER,
                checkbox_width=18,
                checkbox_height=18,
                font=ctk.CTkFont(size=12),
            ).pack(side="left", padx=(8, 0))

        # Row 4: Quick target chips
        ctk.CTkLabel(tab, text="Quick", text_color=TEXT_MUTED, font=ctk.CTkFont(size=13)).grid(
            row=4, column=0, sticky="w", pady=8
        )
        quick_right = ctk.CTkFrame(tab, fg_color="transparent")
        quick_right.grid(row=4, column=1, sticky="e", pady=8)
        for chip in (":feed", ":stories", "Copy CLI"):
            if chip == "Copy CLI":
                cmd = self._copy_command
            else:
                cmd = lambda c=chip: self._set_target(c)
            ctk.CTkButton(
                quick_right,
                text=chip,
                width=58,
                height=26,
                corner_radius=6,
                fg_color=BG_SURFACE,
                hover_color=BG_CONTROL,
                text_color=TEXT_MUTED,
                font=ctk.CTkFont(size=11),
                command=cmd,
            ).pack(side="left", padx=(4, 0))

        ctk.CTkLabel(tab, text="Preview", text_color=TEXT_MUTED, font=ctk.CTkFont(size=13)).grid(
            row=5, column=0, sticky="w", pady=(10, 2)
        )
        preview_actions = ctk.CTkFrame(tab, fg_color="transparent")
        preview_actions.grid(row=5, column=1, sticky="e", pady=(10, 2))
        self.picker_btn = ctk.CTkButton(preview_actions, text="View / select photos", width=140, height=30,
                                       fg_color=BG_SURFACE, hover_color=BG_CONTROL, text_color=TEXT_PRIMARY,
                                       command=self._open_photo_picker)
        self.picker_btn.pack(side="left", padx=(0, 5))
        self.anon_btn = ctk.CTkButton(
            preview_actions, text="Anon", width=54, height=30, corner_radius=7,
            fg_color=BG_ACTIVE_TAB if self.login_mode_var.get() == "none" else BG_SURFACE,
            hover_color=BG_CONTROL, text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(size=12, weight="bold"), command=self._use_anon_mode,
        )
        self.anon_btn.pack(side="left")
        return tab

    def _build_options_tab(self, parent: ctk.CTkFrame) -> ctk.CTkFrame:
        tab = ctk.CTkFrame(parent, fg_color="transparent")
        tab.grid_columnconfigure((0, 1), weight=1)

        checks = [
            ("Pictures", self.var_pictures),
            ("Videos", self.var_videos),
            ("Thumbnails", self.var_thumbnails),
            ("Profile Pic", self.var_profile_pic),
            ("Highlights (Login)", self.var_highlights),
            ("Tagged Posts", self.var_tagged),
            ("IGTV", self.var_igtv),
            ("Pretty JSON", self.var_no_compress_json),
            ("Geotags (Login)", self.var_geotags),
            ("Comments (Login)", self.var_comments),
            ("Latest Stamps", self.var_latest_stamps),
        ]
        for idx, (label, var) in enumerate(checks):
            ctk.CTkCheckBox(
                tab,
                text=label,
                variable=var,
                fg_color=ACCENT,
                checkmark_color=ACCENT_TEXT,
                hover_color=ACCENT_HOVER,
                border_color=BG_CONTROL_HOVER,
                checkbox_width=18,
                checkbox_height=18,
                font=ctk.CTkFont(size=12),
            ).grid(row=idx // 2, column=idx % 2, sticky="w", padx=4, pady=5)

        self.post_filter_entry = ctk.CTkEntry(
            tab,
            height=30,
            fg_color=BG_SURFACE,
            border_color=BORDER_SUBTLE,
            placeholder_text="Post filter (e.g. likes > 500)",
            font=ctk.CTkFont(size=12),
        )
        self.post_filter_entry.grid(row=6, column=0, columnspan=2, sticky="ew", pady=(8, 4))

        self.filename_entry = ctk.CTkEntry(
            tab,
            height=30,
            fg_color=BG_SURFACE,
            border_color=BORDER_SUBTLE,
            placeholder_text="Custom filename (default: username-date-type)",
            font=ctk.CTkFont(size=12),
        )
        self.filename_entry.grid(row=7, column=0, columnspan=2, sticky="ew", pady=4)
        return tab

    def _build_account_tab(self, parent: ctk.CTkFrame) -> ctk.CTkFrame:
        tab = ctk.CTkFrame(parent, fg_color="transparent")
        tab.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(tab, text="Auth", text_color=TEXT_MUTED, font=ctk.CTkFont(size=13)).grid(
            row=0, column=0, sticky="w", pady=6
        )
        auth_pill = ctk.CTkFrame(tab, fg_color=BG_SURFACE, corner_radius=8)
        auth_pill.grid(row=0, column=1, sticky="e", pady=6)
        for key, label in [("none", "Anon"), ("session", "Session"), ("browser", "Browser")]:
            btn = ctk.CTkButton(
                auth_pill,
                text=label,
                width=74,
                height=26,
                corner_radius=6,
                fg_color="transparent",
                hover_color=BG_CONTROL_HOVER,
                text_color=TEXT_MUTED,
                font=ctk.CTkFont(size=12, weight="bold"),
                command=lambda k=key: self._select_auth_mode(k),
            )
            btn.pack(side="left", padx=2, pady=2)
            self._auth_buttons[key] = btn

        ctk.CTkLabel(tab, text="User", text_color=TEXT_MUTED, font=ctk.CTkFont(size=13)).grid(
            row=1, column=0, sticky="w", pady=6
        )
        ctk.CTkEntry(
            tab,
            textvariable=self.username_var,
            height=30,
            fg_color=BG_SURFACE,
            border_color=BORDER_SUBTLE,
            placeholder_text="Instagram username",
            font=ctk.CTkFont(size=12),
        ).grid(row=1, column=1, sticky="ew", pady=6)

        ctk.CTkLabel(tab, text="Pass", text_color=TEXT_MUTED, font=ctk.CTkFont(size=13)).grid(
            row=2, column=0, sticky="w", pady=6
        )
        self.password_entry = ctk.CTkEntry(
            tab,
            show="*",
            height=30,
            fg_color=BG_SURFACE,
            border_color=BORDER_SUBTLE,
            placeholder_text="Password (for new session)",
            font=ctk.CTkFont(size=12),
        )
        self.password_entry.grid(row=2, column=1, sticky="ew", pady=6)

        ctk.CTkLabel(tab, text="Browser", text_color=TEXT_MUTED, font=ctk.CTkFont(size=13)).grid(
            row=3, column=0, sticky="w", pady=5
        )
        browser_right = ctk.CTkFrame(tab, fg_color="transparent")
        browser_right.grid(row=3, column=1, sticky="e", pady=5)
        ctk.CTkOptionMenu(
            browser_right,
            variable=self.browser_var,
            values=["firefox", "chrome", "edge", "brave", "opera"],
            fg_color=BG_SURFACE,
            button_color=BG_CONTROL,
            button_hover_color=BG_CONTROL_HOVER,
            width=110,
            height=28,
            font=ctk.CTkFont(size=12),
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            browser_right, text="ⓘ", width=26, height=28, corner_radius=7,
            fg_color=BG_SURFACE, hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(size=14, weight="bold"), command=self._show_browser_hint,
        ).pack(side="left", padx=(0, 5))
        ctk.CTkButton(
            browser_right,
            text="Open IG",
            width=72,
            height=28,
            corner_radius=7,
            fg_color=BG_CONTROL,
            hover_color=BG_CONTROL_HOVER,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(size=12, weight="bold"),
            command=self._open_selected_browser,
        ).pack(side="left")

        ctk.CTkLabel(tab, text="Cookie", text_color=TEXT_MUTED, font=ctk.CTkFont(size=13)).grid(
            row=4, column=0, sticky="w", pady=5
        )
        cookie_right = ctk.CTkFrame(tab, fg_color="transparent")
        cookie_right.grid(row=4, column=1, sticky="ew", pady=5)
        cookie_right.grid_columnconfigure(0, weight=1)
        self.sessionid_entry = ctk.CTkEntry(
            cookie_right,
            show="*",
            height=28,
            fg_color=BG_SURFACE,
            border_color=BORDER_SUBTLE,
            placeholder_text="Or paste sessionid cookie",
            font=ctk.CTkFont(size=12),
        )
        self.sessionid_entry.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        ctk.CTkButton(
            cookie_right,
            text="Save",
            width=56,
            height=28,
            corner_radius=7,
            fg_color=BG_CONTROL,
            hover_color=BG_CONTROL_HOVER,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(size=12, weight="bold"),
            command=self._save_cookie_session,
        ).grid(row=0, column=1)
        ctk.CTkButton(
            cookie_right, text="Guide", width=52, height=28, corner_radius=7,
            fg_color=BG_CONTROL, hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(size=12, weight="bold"), command=self._open_account_guide,
        ).grid(row=0, column=2, padx=(6, 0))

        btn_row = ctk.CTkFrame(tab, fg_color="transparent")
        btn_row.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(6, 2))
        self.login_action_btn = ctk.CTkButton(
            btn_row,
            text="↪",
            width=38,
            height=30,
            corner_radius=7,
            fg_color=BG_CONTROL,
            hover_color=BG_CONTROL_HOVER,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(size=17, weight="bold"),
            command=self._test_login_session,
        )
        self.login_action_btn.pack(side="left")
        saved_btn = ctk.CTkButton(
            btn_row, text="▣", height=30, width=38, corner_radius=7,
            fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color=ACCENT_TEXT,
            font=ctk.CTkFont(size=16), command=self._open_saved_manager,
        )
        saved_btn.pack(side="left", padx=(4, 0))
        follow_btn = ctk.CTkButton(
            btn_row, text="⇄", height=30, width=38, corner_radius=7,
            fg_color=BG_CONTROL, hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(size=16), command=self._open_follower_manager,
        )
        follow_btn.pack(side="left", padx=(4, 0))
        watch_btn = ctk.CTkButton(btn_row, text="◎", height=30, width=38, corner_radius=7,
                      fg_color=BG_CONTROL, hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY,
                      font=ctk.CTkFont(size=16), command=self._open_story_watch)
        watch_btn.pack(side="left", padx=(4, 0))
        ctk.CTkLabel(tab, text="Session", text_color=TEXT_MUTED,
                     font=ctk.CTkFont(size=13)).grid(row=7, column=0, sticky="w", pady=5)
        self.saved_session_var = ctk.StringVar(value="")
        session_row = ctk.CTkFrame(tab, fg_color="transparent")
        session_row.grid(row=7, column=1, sticky="ew", pady=5)
        session_row.grid_columnconfigure(0, weight=1)
        self.saved_session_menu = ctk.CTkOptionMenu(
            session_row, variable=self.saved_session_var, values=["No saved sessions"],
            command=self._choose_saved_session, fg_color=BG_SURFACE,
            button_color=BG_CONTROL, button_hover_color=BG_CONTROL_HOVER,
            height=28, font=ctk.CTkFont(size=12),
        )
        self.saved_session_menu.configure(width=228)
        self.saved_session_menu.grid(row=0, column=0, sticky="ew", padx=(0, 5))
        self.session_check_btn = ctk.CTkButton(
            session_row, text="↻", width=34, height=28, corner_radius=7,
            fg_color=BG_CONTROL, hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(size=17), command=self._check_selected_session,
        )
        self.session_check_btn.grid(row=0, column=1, padx=(0, 5))
        self.remove_session_btn = ctk.CTkButton(
            session_row, text="🗑", width=38, height=28, corner_radius=7,
            fg_color=DANGER_RED, hover_color=DANGER_RED_HOVER, text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(size=16), command=self._remove_saved_session,
        )
        self.remove_session_btn.grid(row=0, column=2)

        self.sessions_lbl = ctk.CTkLabel(
            tab,
            text="",
            text_color=TEXT_MUTED,
            font=ctk.CTkFont(size=11),
            anchor="w",
        )
        self.sessions_lbl.grid(row=8, column=0, columnspan=2, sticky="w", pady=(4, 0))

        self._select_auth_mode(self.login_mode_var.get())
        self._refresh_sessions_summary()
        return tab

    # ------------------------------------------------------------------
    # State & Actions
    # ------------------------------------------------------------------
    def _select_tab(self, key: str) -> None:
        self._active_tab = key
        self._resize_shell()
        for name, frame in self._tabs.items():
            if name == key:
                frame.grid(row=0, column=0, sticky="nsew")
            else:
                frame.grid_forget()
        for name, btn in self._tab_buttons.items():
            if name == key:
                btn.configure(fg_color=BG_ACTIVE_TAB, text_color=TEXT_PRIMARY)
            else:
                btn.configure(fg_color="transparent", text_color=TEXT_MUTED)
        if key == "account":
            self._refresh_sessions_summary()

    def _resize_shell(self) -> None:
        height = self._expanded_height if self._log_visible else self._compact_height
        if getattr(self, "_active_tab", "") == "account":
            height += 65
        height = min(height, max(520, self.winfo_screenheight() - 40))
        x = min(max(0, self.winfo_x()), max(0, self.winfo_screenwidth() - self._base_width))
        y = min(max(0, self.winfo_y()), max(0, self.winfo_screenheight() - height))
        self.geometry(f"{self._base_width}x{height}+{x}+{y}")

    def _select_content_mode(self, mode: str) -> None:
        self._content_mode = mode
        if self._selected_codes is not None and mode != self._selection_kind:
            self._clear_selection()
        for key, btn in self._mode_buttons.items():
            if key == mode:
                btn.configure(fg_color=BG_ACTIVE_TAB, text_color=TEXT_PRIMARY)
            else:
                btn.configure(fg_color="transparent", text_color=TEXT_MUTED)

    def _clear_selection(self) -> None:
        self._selected_codes = None
        self._selection_kind = "posts"
        self._selection_targets = []
        self._selection_settings = ("", "")
        if hasattr(self, "picker_btn"):
            self.picker_btn.configure(text="View / select photos")

    def _open_photo_picker(self) -> None:
        if self.runner.is_running:
            self._set_status("#f59e0b", "Wait for the current download to finish")
            return
        targets = parse_targets(self.target_entry.get())
        if not preview_profiles(targets):
            self._set_status("#ef4444", "Photo selection requires profile names or URLs")
            return
        count = self.count_entry.get().strip()
        if count and (not count.isdigit() or int(count) < 1):
            self._set_status("#ef4444", "Max count must be a positive integer.")
            return
        mode = self.login_mode_var.get()
        if mode == "session" and not self.username_var.get().strip():
            self._set_status("#ef4444", "Enter the username of a saved session first")
            return
        from app.picker import PhotoPicker
        if getattr(sys, "frozen", False):
            command = [sys.executable, "--preview-worker"]
        else:
            command = [sys.executable, str(Path(__file__).resolve().parent.parent / "main.py"), "--preview-worker"]
        from app.preview import MEDIA_KINDS
        kind = self._selection_kind if self._selected_codes is not None else (
            self._content_mode if self._content_mode in MEDIA_KINDS else "posts"
        )
        request = dict(targets=targets, count=count, login_mode=mode, kind=kind,
                       username=self.username_var.get().strip(), browser_name=self.browser_var.get(),
                       post_filter=self.post_filter_entry.get().strip())
        settings = (count, request["post_filter"])
        def selected(kind: str, codes: list[str]) -> None:
            self._select_content_mode(kind)
            if not codes:
                self._clear_selection()
                self._set_status(ACCENT, f"Downloading all {kind}")
                return
            self._selected_codes = codes
            self._selection_kind = kind
            self._selection_targets = targets
            self._selection_settings = settings
            self.picker_btn.configure(text=f"{len(codes)} selected")
            self._set_status(ACCENT, f"{len(codes)} {kind} selected")
        initial = self._selected_codes if self._selection_targets == targets and self._selection_kind == kind else []
        PhotoPicker(self, command, request, initial or [], selected)

    def _open_story_watch(self) -> None:
        from app.story_watch_ui import StoryWatchWindow
        if self.story_watch.window and self.story_watch.window.winfo_exists():
            self.story_watch.window.lift()
        else:
            StoryWatchWindow(self, self.story_watch)

    def _open_follower_manager(self) -> None:
        if not list_saved_sessions():
            self._set_status("#f59e0b", "Save an Instagram session under Account first")
            return
        from app.follower_ui import FollowerManager
        command = ([sys.executable, "--saved-worker"] if getattr(sys, "frozen", False) else
                   [sys.executable, str(Path(__file__).resolve().parent.parent / "main.py"), "--saved-worker"])
        FollowerManager(self, command, self.username_var.get().strip())

    def _open_saved_manager(self) -> None:
        if self.runner.is_running:
            self._set_status("#f59e0b", "Wait for the current download to finish")
            return
        mode = self.login_mode_var.get()
        if mode == "none" or (mode == "session" and not self.username_var.get().strip()):
            session = matching_saved_session(self.username_var.get(), list_saved_sessions())
            if not session:
                self._select_tab("account")
                self._set_status("#f59e0b", "Choose a saved session or sign in under Account")
                return
            self._choose_saved_session(session)
            mode = "session"
        from app.saved_ui import SavedManager
        if getattr(sys, "frozen", False):
            command = [sys.executable, "--saved-worker"]
        else:
            command = [sys.executable, str(Path(__file__).resolve().parent.parent / "main.py"), "--saved-worker"]
        request = dict(login_mode=mode, username=self.username_var.get().strip(),
                       browser_name=self.browser_var.get(),
                       settings=dict(pictures=self.var_pictures.get(), videos=self.var_videos.get(),
                                     thumbnails=self.var_thumbnails.get(), metadata=self.var_metadata_json.get(),
                                     pretty_json=self.var_no_compress_json.get(), captions=self.var_captions.get()))
        SavedManager(self, command, request, self.output_dir_var.get().strip() or default_download_dir())

    def _select_auth_mode(self, mode: str) -> None:
        self.login_mode_var.set(mode)
        for key, btn in self._auth_buttons.items():
            if key == mode:
                btn.configure(fg_color=BG_ACTIVE_TAB, text_color=TEXT_PRIMARY)
            else:
                btn.configure(fg_color="transparent", text_color=TEXT_MUTED)
        if hasattr(self, "login_action_btn"):
            if mode == "browser":
                self.login_action_btn.configure(text="Import cookies")
            else:
                self.login_action_btn.configure(text="Login Session")
        if hasattr(self, "anon_btn"):
            self.anon_btn.configure(fg_color=BG_ACTIVE_TAB if mode == "none" else BG_SURFACE)
        self._refresh_top_session_menu()
        if hasattr(self, "status_lbl"):
            self.story_tray.schedule_refresh()

    def _use_anon_mode(self) -> None:
        self._select_auth_mode("none")
        self._save_config()
        self._set_status(ACCENT, "Anon mode: public profiles download without a saved session")

    def _open_account_guide(self) -> None:
        current = getattr(self, "_account_guide", None)
        if current is not None:
            try:
                if current.winfo_exists():
                    current.deiconify()
                    current.lift()
                    current.focus_force()
                    return
            except Exception:
                self._account_guide = None
        from app.auth_guide import AccountGuide
        self._account_guide = AccountGuide(self)

    def _show_browser_hint(self) -> None:
        messagebox.showinfo(
            "Browser sign-in hint",
            "Recommended: use Browser mode. Choose the browser where you use Instagram, "
            "click Open IG, and sign in there. Return to this app and click Import cookies "
            "to load that browser session.",
            parent=self,
        )

    def _save_cookie_session(self) -> None:
        raw = self.sessionid_entry.get().strip()
        if not raw:
            self._set_status("#ef4444", "Paste a sessionid cookie first")
            return
        self._set_status(ACCENT, "Validating sessionid cookie...")

        def _worker() -> None:
            try:
                user = import_session_by_cookie(raw)
            except Exception as exc:
                self.after(0, self._set_status, "#ef4444", str(exc))
                return

            def _ok() -> None:
                self.sessionid_entry.delete(0, "end")
                self.username_var.set(user)
                self._select_auth_mode("session")
                self._save_config()
                self._refresh_sessions_summary()
                self._set_status("#22c55e", f"Saved session for @{user}")

            self.after(0, _ok)

        threading.Thread(target=_worker, daemon=True).start()

    def _refresh_sessions_summary(self) -> None:
        sessions = list_saved_sessions()
        current = matching_saved_session(self.username_var.get(), sessions)
        self.saved_session_menu.configure(values=sessions or ["No saved sessions"],
                                          state="normal" if sessions else "disabled")
        self.saved_session_var.set(current or ("Choose saved session" if sessions else "No saved sessions"))
        if sessions:
            self.sessions_lbl.configure(text=f"Saved sessions: {', '.join('@' + s for s in sessions)}")
        else:
            self.sessions_lbl.configure(text=f"No saved sessions in {instaloader_data_dir()}")
        self._refresh_top_session_menu()

    def _refresh_top_session_menu(self) -> None:
        if not hasattr(self, "top_session_menu"):
            return
        self._top_auth_choices = {"Anon": ("none", ""), "Browser": ("browser", "")}
        labels = ["Anon", "Browser"]
        for session in list_saved_sessions():
            label = f"@{session}"
            self._top_auth_choices[label] = ("session", session)
            labels.append(label)
        self.top_session_menu.configure(values=labels)
        mode = self.login_mode_var.get()
        if mode == "session":
            session = matching_saved_session(self.username_var.get(), list_saved_sessions())
            label = f"@{session}" if session else "Anon"
        else:
            label = "Browser" if mode == "browser" else "Anon"
        self.top_session_var.set(label)

    def _choose_top_auth(self, label: str) -> None:
        mode, username = self._top_auth_choices.get(label, ("none", ""))
        if username:
            self.username_var.set(username)
            if hasattr(self, "saved_session_var"):
                self.saved_session_var.set(username)
        self._select_auth_mode(mode)
        self._save_config()
        if mode == "none":
            self._set_status(ACCENT, "Anon mode: downloads public profiles without a saved session")
        elif mode == "session":
            self._set_status(ACCENT, f"Switched to saved session @{username}")
        else:
            self._set_status(ACCENT, f"Switched to {self.browser_var.get().strip()} browser mode")

    def _choose_saved_session(self, username: str) -> None:
        if username not in list_saved_sessions():
            return
        self.username_var.set(username)
        self.saved_session_var.set(username)
        self._select_auth_mode("session")
        self._save_config()
        self._set_status(ACCENT, f"Switched to saved session @{username}")

    def _check_selected_session(self) -> None:
        sessions = list_saved_sessions()
        username = (matching_saved_session(self.saved_session_var.get(), sessions)
                    or matching_saved_session(self.username_var.get(), sessions))
        if not username:
            self._set_status("#f59e0b", "Choose a saved session to check")
            return

        self.session_check_btn.configure(text="Checking...", state="disabled")
        self._set_status(ACCENT, f"Checking saved session @{username}...")

        def _worker() -> None:
            try:
                import instaloader

                with instaloader.Instaloader(quiet=True) as loader:
                    loader.load_session_from_file(username)
                    actual = loader.test_login()
                if not actual:
                    result = ("logged_out", "")
                elif actual.casefold() != username.casefold():
                    result = ("mismatch", actual)
                else:
                    result = ("active", actual)
            except Exception as exc:
                text = str(exc)
                if "user_has_logged_out" in text.casefold() or "redirected to login page" in text.casefold():
                    result = ("logged_out", text)
                else:
                    result = ("unknown", text)
            self.after(0, self._finish_session_check, username, result)

        threading.Thread(target=_worker, daemon=True).start()

    def _finish_session_check(self, username: str, result: tuple[str, str]) -> None:
        if self.winfo_exists():
            self.session_check_btn.configure(text="Refresh", state="normal")
        state, detail = result
        if state == "active":
            self._set_status("#22c55e", f"Session active: @{detail}")
        elif state == "logged_out":
            self._set_status("#f59e0b", f"Session @{username} is logged out or expired. It remains in your list.")
        elif state == "mismatch":
            self._set_status("#ef4444", f"Session file is for @{detail}, not @{username}")
        else:
            self._set_status("#ef4444", f"Could not verify @{username}: {detail}")

    def _remove_saved_session(self) -> None:
        sessions = list_saved_sessions()
        username = (matching_saved_session(self.saved_session_var.get(), sessions)
                    or matching_saved_session(self.username_var.get(), sessions))
        if not username:
            self._set_status("#f59e0b", "Choose a saved account to remove")
            return
        confirmed = messagebox.askyesno(
            "Remove saved account",
            f"Remove @{username} from this app? This deletes its local saved session only; "
            "it does not delete the Instagram account.",
            parent=self,
        )
        if not confirmed:
            return
        session_path = instaloader_data_dir() / f"session-{username}"
        try:
            session_path.unlink()
        except FileNotFoundError:
            self._refresh_sessions_summary()
            self._set_status("#f59e0b", f"Saved session for @{username} was already removed")
            return
        except OSError as exc:
            self._set_status("#ef4444", f"Could not remove @{username}: {exc}")
            return
        if self.login_mode_var.get() == "session" and self.username_var.get().casefold() == username.casefold():
            self.username_var.set("")
            self._select_auth_mode("none")
        self._refresh_sessions_summary()
        self._save_config()
        self._set_status("#22c55e", f"Removed @{username}'s saved session from this app")

    def _paste_target(self) -> None:
        try:
            text = self.clipboard_get().strip()
        except Exception:
            return
        if text:
            self._set_target(text)

    def _submit_target(self, _event=None):
        if not self.runner.is_running:
            self._start_download()
        return "break"

    def _set_target(self, text: str) -> None:
        self.target_entry.delete(0, "end")
        self.target_entry.insert(0, text)

    def _browse_output_dir(self) -> None:
        chosen = filedialog.askdirectory(initialdir=self.output_dir_var.get() or str(Path.home()))
        if chosen:
            self.output_dir_var.set(chosen)
            self.folder_preview.configure(text=self._short_path(chosen))

    def _open_in_explorer(self, path_str: str) -> None:
        target = Path(path_str)
        target.mkdir(parents=True, exist_ok=True)
        os.startfile(str(target))

    def _open_selected_browser(self) -> None:
        self._launch_selected_browser("https://www.instagram.com/accounts/login/")

    def _view_profile(self) -> None:
        targets = parse_targets(self.target_entry.get())
        if not targets:
            self._set_status("#f59e0b", "Enter a profile username or Instagram profile URL first")
            return
        target = targets[0].lstrip("@").strip()
        if not preview_profiles([target]):
            self._set_status("#f59e0b", "View profile works with a profile username or profile URL")
            return
        if self.runner.is_running:
            self._set_status("#f59e0b", "Wait for the current download to finish")
            return
        mode = self.login_mode_var.get()
        if mode == "session" and not self.username_var.get().strip():
            self._set_status("#ef4444", "Choose a saved session first or switch to Anon")
            return
        if getattr(sys, "frozen", False):
            command = [sys.executable, "--preview-worker"]
        else:
            command = [sys.executable, str(Path(__file__).resolve().parent.parent / "main.py"), "--preview-worker"]
        request = dict(
            targets=[target], login_mode=mode, username=self.username_var.get().strip(),
            browser_name=self.browser_var.get(), output_dir=self.output_dir_var.get().strip(),
        )
        from app.profile_viewer import ProfileViewer

        ProfileViewer(self, command, request)

    def _launch_selected_browser(self, url: str) -> None:
        browser = self.browser_var.get().strip().casefold()
        executable_names = {
            "firefox": ("firefox.exe", "firefox"),
            "chrome": ("chrome.exe", "chrome"),
            "edge": ("msedge.exe", "msedge"),
            "brave": ("brave.exe", "brave"),
            "opera": ("launcher.exe", "opera.exe", "opera"),
        }
        names = executable_names.get(browser)
        if not names:
            messagebox.showerror("Browser unavailable", f"Unknown browser: {browser}", parent=self)
            return

        executable = next((shutil.which(name) for name in names if shutil.which(name)), None)
        if executable is None:
            try:
                import winreg

                for name in names:
                    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                        key_path = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{name}"
                        try:
                            with winreg.OpenKey(hive, key_path) as key:
                                registered = winreg.QueryValue(key, None).strip('"')
                            if Path(registered).is_file():
                                executable = registered
                                break
                        except OSError:
                            continue
                    if executable:
                        break
            except ImportError:
                pass

        if executable is None:
            local = Path(os.environ.get("LOCALAPPDATA", ""))
            program_files = [Path(os.environ.get(key, "")) for key in ("ProgramFiles", "ProgramFiles(x86)")]
            install_paths = {
                "firefox": [root / "Mozilla Firefox" / "firefox.exe" for root in program_files]
                           + [local / "Mozilla Firefox" / "firefox.exe"],
                "chrome": [root / "Google" / "Chrome" / "Application" / "chrome.exe" for root in program_files]
                          + [local / "Google" / "Chrome" / "Application" / "chrome.exe"],
                "edge": [root / "Microsoft" / "Edge" / "Application" / "msedge.exe" for root in program_files],
                "brave": [root / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe"
                          for root in program_files]
                         + [local / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe"],
                "opera": [local / "Programs" / "Opera" / "launcher.exe"]
                         + [root / "Opera" / "launcher.exe" for root in program_files],
            }
            executable = next((str(path) for path in install_paths[browser] if path.is_file()), None)

        if executable is None:
            messagebox.showerror(
                "Browser not found", f"Could not find {browser.title()} on this computer.", parent=self,
            )
            return
        try:
            subprocess.Popen([executable, url], close_fds=True)
        except OSError as exc:
            messagebox.showerror("Could not open browser", str(exc), parent=self)

    def _short_path(self, path_str: str) -> str:
        p = Path(path_str)
        return p.name if len(path_str) > 24 and p.name else path_str

    def _toggle_log(self) -> None:
        self._log_visible = not self._log_visible
        if self._log_visible:
            self.log_frame.grid(row=2, column=0, sticky="ew", pady=(8, 0))
            self.log_toggle_btn.configure(text="▥")
            self._resize_shell()
        else:
            self.log_frame.grid_forget()
            self.log_toggle_btn.configure(text="▤")
            self._resize_shell()

    def _collect_options(self) -> DownloadOptions:
        mode = self._content_mode
        stories = mode in {"stories", "all"}
        reels = mode in {"reels", "all"}
        exclusive = mode in {"highlights", "profile"} or self._selected_codes is not None
        highlights = mode == "highlights" or (not exclusive and (self.var_highlights.get() or mode == "all"))
        tagged = not exclusive and (self.var_tagged.get() or mode == "all")
        download_posts = mode in {"posts", "all"}
        targets = parse_targets(self.target_entry.get())
        if self._selected_codes is not None and targets != self._selection_targets:
            raise ValueError("Targets changed. Select photos again or choose another mode.")
        if self._selected_codes is not None and self._selection_settings != (
            self.count_entry.get().strip(), self.post_filter_entry.get().strip()
        ):
            raise ValueError("Limit or filter changed. Select photos again or choose another mode.")
        if highlights and self.login_mode_var.get() == "none":
            raise ValueError("Highlights require a saved session or browser login.")
        if highlights and self.login_mode_var.get() == "session" and not self.username_var.get().strip():
            raise ValueError("Enter your saved session username for highlights.")
        if stories and self.login_mode_var.get() == "none":
            raise ValueError("Stories require a saved session or browser login.")

        return DownloadOptions(
            targets=targets,
            output_dir=self.output_dir_var.get().strip() or default_download_dir(),
            download_pictures=True if self._selected_codes is not None else self.var_pictures.get(),
            download_videos=True if self._selected_codes is not None else self.var_videos.get(),
            download_video_thumbnails=self.var_thumbnails.get(),
            download_posts=download_posts,
            download_profile_pic=mode == "profile" or (not exclusive and self.var_profile_pic.get()),
            stories=stories,
            highlights=highlights,
            tagged=tagged,
            reels=reels,
            igtv=not exclusive and self.var_igtv.get(),
            captions=self.var_captions.get(),
            metadata_json=self.var_metadata_json.get(),
            no_compress_json=self.var_no_compress_json.get(),
            geotags=self.var_geotags.get(),
            comments=self.var_comments.get(),
            fast_update=self.var_fast_update.get() and self._selected_codes is None,
            latest_stamps=self.var_latest_stamps.get() and self._selected_codes is None,
            sanitize_paths=self.var_sanitize_paths.get(),
            count=(self.count_entry.get().strip() or "30") if self._selected_codes is not None else self.count_entry.get(),
            post_filter=self.post_filter_entry.get(),
            filename_pattern=self.filename_entry.get(),
            login_mode=self.login_mode_var.get(),
            username=self.username_var.get(),
            password=self.password_entry.get(),
            browser_name=self.browser_var.get(),
            selected_shortcodes=self._selected_codes,
            selection_kind=self._selection_kind,
        )

    def _on_primary_action(self) -> None:
        if self.runner.is_running:
            self.runner.stop()
            self._append_log("[Stopping...]")
            return
        self._start_download()

    def _start_download(self) -> None:
        try:
            options = self._collect_options()
            cmd = build_command(options)
        except ValueError as exc:
            self._set_status("#ef4444", str(exc))
            return

        self._save_config()
        if not self._log_visible:
            self._toggle_log()
        self._append_log(f"$ {format_command_preview(cmd)}")
        self._set_running_state(True, f"Downloading {', '.join(options.targets)}...")

        self.runner.start(
            cmd=cmd,
            cwd=options.output_dir,
            on_output=lambda line: self.after(0, self._append_log, line),
            on_finish=lambda rc, stopped: self.after(0, self._on_task_finished, rc, stopped),
            on_progress=lambda current, total: self.after(0, self._update_progress, current, total),
        )

    def _test_login_session(self) -> None:
        if self.runner.is_running:
            return
        mode = self.login_mode_var.get()
        if mode == "none":
            self._set_status("#f59e0b", "Select Session or Browser mode first")
            return

        py_exe = sys.executable
        base = [py_exe, "--instaloader-worker"] if getattr(sys, "frozen", False) else [py_exe, "-m", "instaloader"]
        if mode == "session":
            user = self.username_var.get().strip()
            if not user:
                self._set_status("#ef4444", "Enter your Instagram username")
                return
            base.extend(["--login", user])
            if self.password_entry.get():
                base.extend(["--password", self.password_entry.get()])
        else:
            base.extend(["--load-cookies", self.browser_var.get().strip()])

        self._save_config()
        if not self._log_visible:
            self._toggle_log()
        self._append_log(f"$ {format_command_preview(base)}")
        self._set_running_state(True, "Signing in...")

        self.runner.start(
            cmd=base,
            cwd=self.output_dir_var.get().strip() or default_download_dir(),
            on_output=lambda line: self.after(0, self._append_log, line),
            on_finish=lambda rc, stopped: self.after(0, self._on_task_finished, rc, stopped),
        )

    def _copy_command(self) -> None:
        try:
            cmd = build_command(self._collect_options())
        except ValueError as exc:
            self._set_status("#ef4444", str(exc))
            return
        preview = format_command_preview(cmd)
        self.clipboard_clear()
        self.clipboard_append(preview)
        self._set_status(ACCENT, "CLI command copied to clipboard")

    def _send_stdin(self) -> None:
        text = self.stdin_entry.get()
        if not text:
            return
        if self.runner.send_input(text):
            self._append_log("> [sent input]")
            self.stdin_entry.delete(0, "end")

    def _set_running_state(self, running: bool, status_text: str = "") -> None:
        if running:
            self._progress_known = False
            self.progress_bar.configure(mode="indeterminate")
            self.progress_bar.start()
            self.action_btn.configure(
                text="Stop Download", fg_color=DANGER_RED, hover_color=DANGER_RED_HOVER,
                text_color="#ffffff",
            )
            self._set_status(ACCENT, status_text or "Running...")
        else:
            self.progress_bar.stop()
            self.progress_bar.configure(mode="determinate")
            self.action_btn.configure(
                text="Start Download", fg_color=ACCENT, hover_color=ACCENT_HOVER,
                text_color=ACCENT_TEXT,
            )

    def _update_progress(self, current: int, total: int) -> None:
        if not self._progress_known:
            self.progress_bar.stop()
            self.progress_bar.configure(mode="determinate")
            self._progress_known = True
        self.progress_bar.set(min(current / total, 1))
        self._set_status(ACCENT, f"Processing item {current} of {total}")

    def _on_task_finished(self, return_code: int, stopped: bool) -> None:
        self._set_running_state(False)
        self._refresh_sessions_summary()
        if return_code == 0:
            self.story_tray.schedule_refresh()
        if stopped:
            self.progress_bar.set(0)
            self._set_status("#f59e0b", "Stopped by user")
        elif return_code == 0:
            self.progress_bar.set(1)
            self._set_status("#22c55e", "Completed successfully")
        else:
            self.progress_bar.set(0)
            self._set_status("#ef4444", f"Finished with exit code {return_code}")

    def _set_status(self, color: str | tuple[str, str], text: str) -> None:
        self.status_dot.configure(text_color=color)
        self.header_dot.configure(text_color=color)
        self.status_lbl.configure(text=text)

    def _append_log(self, text: str) -> None:
        self.log_box.configure(state="normal")
        self.log_box.insert("end", text + "\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _save_config(self) -> None:
        self.config_data.appearance_mode = self.appearance_mode
        self.config_data.output_dir = self.output_dir_var.get().strip() or default_download_dir()
        self.config_data.login_mode = self.login_mode_var.get()
        self.config_data.username = self.username_var.get().strip()
        self.config_data.browser_name = self.browser_var.get()
        self.config_data.sanitize_paths = self.var_sanitize_paths.get()
        self.config_data.no_compress_json = self.var_no_compress_json.get()
        self.config_data.fast_update = self.var_fast_update.get()
        self.config_data.save()

    def _on_close(self) -> None:
        if self.runner.is_running:
            if not messagebox.askyesno("Running", "A download is running. Stop it and exit?"):
                return
            self.runner.stop()
        self._save_config()
        self.story_watch.close()
        self.story_tray.close()
        self.destroy()
