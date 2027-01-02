"""Organize Instaloader media by owner and download type."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path
import re


DATE_FORMAT = "%Y-%m-%d_%H-%M-%S"
MEDIA_TYPES = {
    "post": ("Posts", "post"),
    "story": ("Stories", "story"),
    "highlight": ("Highlights", "highlight"),
    "highlight-cover": ("Highlights", "highlight-cover"),
    "profile-pic": ("Profile Pictures", "profile-pic"),
    "reel": ("Reels", "reel"),
    "igtv": ("IGTV", "igtv"),
    "tagged": ("Tagged", "tagged"),
    "saved": ("Saved", "saved"),
}


def media_patterns(kind: str, custom_filename: str = "") -> tuple[str, str]:
    folder, label = MEDIA_TYPES[kind]
    return ("{owner_username}/" + folder,
            custom_filename or "{owner_username}-{date_utc:" + DATE_FORMAT + "}-" + label)


def safe_folder_name(name: str, fallback: str = "Untitled Highlight") -> str:
    """Keep Instagram titles safe as a single Windows directory name."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(name)).strip().rstrip(". ")
    if not name or name in (".", ".."):
        return fallback
    if re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", name):
        name = "_" + name
    return name


@contextmanager
def _patterns(loader, kind: str, custom_filename: str, subfolder: str = ""):
    previous = loader.dirname_pattern, loader.filename_pattern, loader.title_pattern
    directory, filename = media_patterns(kind, custom_filename)
    if subfolder:
        # Instaloader formats directory patterns, so escape braces in titles.
        directory += "/" + safe_folder_name(subfolder).replace("{", "{{").replace("}", "}}")
    loader.dirname_pattern = directory
    loader.filename_pattern = filename
    loader.title_pattern = filename
    try:
        yield
    finally:
        loader.dirname_pattern, loader.filename_pattern, loader.title_pattern = previous


def install_media_organization(custom_filename: str = "") -> None:
    """Install routing in the isolated CLI worker before Instaloader runs."""
    from instaloader import Instaloader
    from instaloader.structures import TitlePic

    if getattr(Instaloader, "_gplus_organized", False):
        return
    Instaloader._gplus_organized = True

    # Some CDN responses omit Last-Modified. Use the download time in that case.
    title_init = TitlePic.__init__

    @wraps(title_init)
    def initialize_title(self, profile, target, typename, filename, date_utc):
        title_init(self, profile, target, typename, filename,
                   date_utc or datetime.now(timezone.utc))

    TitlePic.__init__ = initialize_title

    def mark_section(method_name: str, kind: str) -> None:
        original = getattr(Instaloader, method_name)

        @wraps(original)
        def section(self, *args, **kwargs):
            previous = getattr(self, "_gplus_section", None)
            self._gplus_section = kind
            try:
                return original(self, *args, **kwargs)
            finally:
                self._gplus_section = previous

        setattr(Instaloader, method_name, section)

    for method, kind in (("download_highlights", "highlight"), ("download_reels", "reel"),
                         ("download_igtv", "igtv"), ("download_tagged", "tagged")):
        mark_section(method, kind)

    post_download = Instaloader.download_post
    story_download = Instaloader.download_storyitem
    title_download = Instaloader.download_title_pic

    @wraps(post_download)
    def download_post(self, post, target):
        kind = getattr(self, "_gplus_section", None) or "post"
        folder = post.date_utc.strftime(DATE_FORMAT) if kind in ("post", "saved") else ""
        with _patterns(self, kind, custom_filename, folder):
            return post_download(self, post, target)

    @wraps(story_download)
    def download_storyitem(self, item, target):
        kind = "highlight" if getattr(self, "_gplus_section", None) == "highlight" else "story"
        folder = Path(target).name if kind == "highlight" and target else "Untitled Highlight" if kind == "highlight" else ""
        with _patterns(self, kind, custom_filename, folder):
            downloaded = story_download(self, item, target)
        context = getattr(self, "context", None)
        if kind == "story" and downloaded and item is not None and getattr(context, "username", None):
            from app.story_state import mark_stories
            try:
                mark_stories(context.username, [item.mediaid], "downloaded")
            except (OSError, ValueError):
                pass
        return downloaded

    @wraps(title_download)
    def download_title_pic(self, url, target, name_suffix, owner_profile):
        kind = "highlight-cover" if name_suffix == "cover" else "profile-pic"
        folder = Path(target).name if kind == "highlight-cover" and target else ""
        # Title pictures have different fields from posts, so keep their standard format.
        with _patterns(self, kind, "", folder):
            return title_download(self, url, target, name_suffix, owner_profile)

    Instaloader.download_post = download_post
    Instaloader.download_storyitem = download_storyitem
    Instaloader.download_title_pic = download_title_pic


def install_reel_limit(limit: int) -> None:
    """Avoid scanning an entire reels feed after selecting from a preview."""
    from instaloader import Instaloader

    original = Instaloader.posts_download_loop

    @wraps(original)
    def limited(self, *args, **kwargs):
        if getattr(self, "_gplus_section", None) == "reel":
            kwargs["max_count"] = limit
        return original(self, *args, **kwargs)

    Instaloader.posts_download_loop = limited
