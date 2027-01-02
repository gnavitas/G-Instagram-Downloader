"""Instaloader CLI command builder, target parser, and subprocess runner."""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse


SHORTCODE_URL_RE = re.compile(r"^/(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)")
PROGRESS_RE = re.compile(r"\[\s*(\d+)\s*/\s*(\d+)\]$")
TAG_URL_RE = re.compile(r"^/explore/tags/([^/]+)")
PROFILE_URL_RE = re.compile(r"^/([A-Za-z0-9._]+)(?:/.*)?$")
RESERVED_ROOT_PATHS = {
    "explore",
    "accounts",
    "direct",
    "stories",
    "reels",
    "reel",
    "p",
    "tv",
    "about",
    "legal",
}


def normalize_target(raw: str) -> str:
    """Convert an Instagram URL or raw target string into an Instaloader target."""
    token = raw.strip()
    if not token:
        return ""

    if token.startswith(("http://", "https://")) or "instagram.com/" in token:
        url = token if token.startswith(("http://", "https://")) else f"https://{token}"
        parsed = urlparse(url)
        path = parsed.path or "/"

        if match := SHORTCODE_URL_RE.match(path):
            return f"-{match.group(1)}"
        if match := TAG_URL_RE.match(path):
            return f"#{match.group(1)}"
        if path.startswith("/stories/"):
            parts = [p for p in path.split("/") if p]
            if len(parts) >= 2:
                return parts[1]
        if match := PROFILE_URL_RE.match(path):
            candidate = match.group(1)
            if candidate.lower() not in RESERVED_ROOT_PATHS:
                return candidate

    return token


def parse_targets(raw_text: str) -> list[str]:
    """Split user input on whitespace/commas and normalize each target."""
    if not raw_text.strip():
        return []
    tokens = re.split(r"[\s,]+", raw_text.strip())
    targets: list[str] = []
    for token in tokens:
        normalized = normalize_target(token)
        if normalized and normalized not in targets:
            targets.append(normalized)
    return targets


@dataclass
class DownloadOptions:
    """All options supported by the Instaloader Desktop UI."""

    targets: list[str] = field(default_factory=list)
    output_dir: str = ""

    # Media types
    download_pictures: bool = True
    download_videos: bool = True
    download_video_thumbnails: bool = True
    download_posts: bool = True
    download_profile_pic: bool = True
    stories: bool = False
    highlights: bool = False
    tagged: bool = False
    reels: bool = False
    igtv: bool = False

    # Metadata
    captions: bool = True
    metadata_json: bool = True
    no_compress_json: bool = False
    geotags: bool = False
    comments: bool = False

    # Update & filtering
    fast_update: bool = False
    latest_stamps: bool = False
    sanitize_paths: bool = True
    count: str = ""
    post_filter: str = ""
    dirname_pattern: str = ""
    filename_pattern: str = ""

    # Authentication
    login_mode: str = "none"  # "none", "session", "browser"
    username: str = ""
    password: str = ""
    browser_name: str = "chrome"
    selected_shortcodes: list[str] | None = None
    selection_kind: str = "posts"


def build_command(
    options: DownloadOptions,
    python_executable: str | None = None,
) -> list[str]:
    """Build the `python -m instaloader ...` argument list."""
    if not options.targets:
        raise ValueError("At least one target (profile, URL, #hashtag, etc.) is required.")

    py_exe = python_executable or sys.executable
    if python_executable is None:
        if getattr(sys, "frozen", False):
            cmd: list[str] = [py_exe, "--instaloader-worker"]
        else:
            entrypoint = Path(__file__).resolve().parent.parent / "main.py"
            cmd = [py_exe, str(entrypoint), "--instaloader-worker"]
        if not options.dirname_pattern.strip():
            cmd.append("--gplus-organize")
    else:
        cmd = [py_exe, "-m", "instaloader"]

    if not options.download_pictures:
        cmd.append("--no-pictures")
    if not options.download_videos:
        cmd.append("--no-videos")
    if not options.download_video_thumbnails and options.download_pictures:
        cmd.append("--no-video-thumbnails")
    if not options.download_posts:
        cmd.append("--no-posts")
    if not options.download_profile_pic:
        cmd.append("--no-profile-pic")

    if options.stories:
        cmd.append("--stories")
    if options.highlights:
        cmd.append("--highlights")
    if options.tagged:
        cmd.append("--tagged")
    if options.reels:
        cmd.append("--reels")
    if options.igtv:
        cmd.append("--igtv")

    if not options.captions:
        cmd.append("--no-captions")
    if not options.metadata_json:
        cmd.append("--no-metadata-json")
    elif options.no_compress_json:
        cmd.append("--no-compress-json")
    if options.geotags:
        cmd.append("--geotags")
    if options.comments:
        cmd.append("--comments")

    if options.fast_update and options.download_pictures:
        cmd.append("--fast-update")
    if options.latest_stamps:
        cmd.append("--latest-stamps")
    if options.sanitize_paths:
        cmd.append("--sanitize-paths")

    count_str = options.count.strip()
    if count_str:
        if not count_str.isdigit() or int(count_str) <= 0:
            raise ValueError("Max count must be a positive integer.")
        cmd.extend(["--count", count_str])

    post_filter = options.post_filter.strip()
    if options.selected_shortcodes is not None:
        if not options.selected_shortcodes:
            raise ValueError("Select at least one post to download.")
        if any(not re.fullmatch(r"[A-Za-z0-9_-]+", code) for code in options.selected_shortcodes):
            raise ValueError("Invalid selected post shortcode.")
        if options.selection_kind not in ("posts", "reels", "stories", "highlights"):
            raise ValueError("Unknown selection category.")
        selection = f"shortcode in {options.selected_shortcodes!r}"
        if options.selection_kind in ("stories", "highlights"):
            cmd.extend(["--storyitem-filter", selection])
            if options.selection_kind == "highlights" and python_executable is None:
                cmd.append("--gplus-skip-covers")
        else:
            post_filter = f"({post_filter}) and ({selection})" if post_filter else selection
        if options.selection_kind == "reels" and python_executable is None:
            cmd.extend(["--gplus-reel-limit", count_str or "30"])
    if post_filter:
        cmd.extend(["--post-filter", post_filter])
    if options.dirname_pattern.strip():
        cmd.extend(["--dirname-pattern", options.dirname_pattern.strip()])
    if options.filename_pattern.strip():
        cmd.extend(["--filename-pattern", options.filename_pattern.strip()])

    if options.login_mode == "session" and options.username.strip():
        cmd.extend(["--login", options.username.strip()])
        if options.password:
            cmd.extend(["--password", options.password])
    elif options.login_mode == "browser" and options.browser_name.strip():
        cmd.extend(["--load-cookies", options.browser_name.strip()])

    # Use `--` before targets whenever any target starts with `-` (e.g. `-SHORTCODE`)
    if any(t.startswith("-") for t in options.targets):
        cmd.append("--")
    cmd.extend(options.targets)
    return cmd


def format_command_preview(cmd: list[str]) -> str:
    """Return a shell-safe command preview with any password masked."""
    masked: list[str] = []
    hide_next = False
    for part in cmd:
        if hide_next:
            masked.append("********")
            hide_next = False
            continue
        if part == "--password":
            masked.append(part)
            hide_next = True
            continue
        masked.append(part)
    return subprocess.list2cmdline(masked) if os.name == "nt" else shlex.join(masked)


class InstaloaderRunner:
    """Runs an Instaloader CLI process asynchronously and streams output."""

    def __init__(self) -> None:
        self._process: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()
        self._stop_requested = False

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._process is not None and self._process.poll() is None

    def start(
        self,
        cmd: list[str],
        cwd: str | Path,
        on_output: Callable[[str], None],
        on_finish: Callable[[int, bool], None],
        on_progress: Callable[[int, int], None] | None = None,
    ) -> None:
        """Start the subprocess in a daemon thread."""
        if self.is_running:
            raise RuntimeError("A download or login task is already running.")

        work_dir = Path(cwd)
        work_dir.mkdir(parents=True, exist_ok=True)
        self._stop_requested = False

        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"

        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen(
            cmd,
            cwd=str(work_dir),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=env,
            creationflags=creationflags,
        )
        with self._lock:
            self._process = proc

        def _reader() -> None:
            return_code = -1
            try:
                if proc.stdout is not None:
                    # Instaloader writes counters without a newline before each download.
                    line = ""
                    while char := proc.stdout.read(1):
                        if char == "]" and on_progress:
                            match = PROGRESS_RE.search(line[-40:] + char)
                            if match and int(match[2]) > 0:
                                on_progress(int(match[1]), int(match[2]))
                        if char in "\r\n":
                            if line:
                                on_output(line)
                            line = ""
                        else:
                            line += char
                    if line:
                        on_output(line)
                return_code = proc.wait()
            finally:
                stopped = self._stop_requested
                with self._lock:
                    self._process = None
                on_finish(return_code, stopped)

        thread = threading.Thread(target=_reader, daemon=True)
        thread.start()


    def send_input(self, text: str) -> bool:
        """Send a line of input (e.g., 2FA code) to the running process."""
        with self._lock:
            proc = self._process
        if proc is None or proc.poll() is not None or proc.stdin is None:
            return False
        try:
            proc.stdin.write(text + "\n")
            proc.stdin.flush()
            return True
        except OSError:
            return False

    def stop(self) -> bool:
        """Terminate the currently running process, if any."""
        with self._lock:
            proc = self._process
            if proc is None or proc.poll() is not None:
                return False
            self._stop_requested = True
            try:
                proc.terminate()
                return True
            except OSError:
                return False


def import_session_by_cookie(sessionid: str) -> str:
    """Validate an Instagram sessionid cookie and save an Instaloader session file."""
    cleaned = sessionid.strip()
    if not cleaned:
        raise ValueError("Paste a non-empty Instagram sessionid cookie.")
    import instaloader

    loader = instaloader.Instaloader()
    loader.context._session.cookies.set("sessionid", cleaned, domain=".instagram.com")
    username = loader.test_login()
    if not username:
        raise RuntimeError("Invalid or expired sessionid cookie.")
    loader.context.username = username
    loader.save_session_to_file()
    return username
