from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.organization import _patterns, media_patterns, safe_folder_name


def test_media_patterns_format_owner_date_and_type() -> None:
    item = SimpleNamespace(owner_username="alice", date_utc=datetime(2025, 3, 4, 12, 30, 5))
    for kind, folder, label in (
        ("post", "Posts", "post"),
        ("story", "Stories", "story"),
        ("highlight", "Highlights", "highlight"),
        ("profile-pic", "Profile Pictures", "profile-pic"),
        ("reel", "Reels", "reel"),
    ):
        directory, filename = media_patterns(kind)
        assert directory.format(**vars(item)) == f"alice/{folder}"
        assert filename.format(**vars(item)) == f"alice-2025-03-04_12-30-05-{label}"


def test_patterns_restore_even_after_error() -> None:
    loader = SimpleNamespace(dirname_pattern="old", filename_pattern="old-file", title_pattern="old-title")
    with pytest.raises(RuntimeError):
        with _patterns(loader, "highlight", "{shortcode}"):
            assert loader.dirname_pattern == "{owner_username}/Highlights"
            assert loader.filename_pattern == "{shortcode}"
            raise RuntimeError()
    assert vars(loader) == dict(dirname_pattern="old", filename_pattern="old-file", title_pattern="old-title")


def test_folder_names_are_safe_and_preserve_braces() -> None:
    assert safe_folder_name("CON") == "_CON"
    assert safe_folder_name("A/B: C") == "A_B_ C"
    assert safe_folder_name("..") == "Untitled Highlight"
    loader = SimpleNamespace(dirname_pattern="", filename_pattern="", title_pattern="")
    with _patterns(loader, "highlight", "", "Summer {2026}"):
        assert loader.dirname_pattern.format(owner_username="alice") == "alice/Highlights/Summer {2026}"


def test_instaloader_routing_distinguishes_highlights(monkeypatch) -> None:
    from instaloader import Instaloader
    from instaloader.structures import TitlePic
    from app.organization import install_media_organization

    # Register originals with monkeypatch so the worker hooks do not affect other tests.
    for name in ("download_highlights", "download_reels", "download_igtv", "download_tagged",
                 "download_post", "download_storyitem", "download_title_pic"):
        monkeypatch.setattr(Instaloader, name, getattr(Instaloader, name))
    monkeypatch.setattr(Instaloader, "_gplus_organized", False, raising=False)
    monkeypatch.setattr(TitlePic, "__init__", TitlePic.__init__)
    monkeypatch.setattr(Instaloader, "download_storyitem",
                        lambda self, item, target: self.dirname_pattern)
    monkeypatch.setattr(Instaloader, "download_post", lambda self, post, target: self.dirname_pattern)
    monkeypatch.setattr(Instaloader, "download_highlights",
                        lambda self: self.download_storyitem(None, Path("alice") / "Summer"))
    install_media_organization()
    loader = Instaloader.__new__(Instaloader)
    loader.dirname_pattern, loader.filename_pattern, loader.title_pattern = "base", "file", "title"
    assert loader.download_storyitem(None, None) == "{owner_username}/Stories"
    assert loader.download_highlights() == "{owner_username}/Highlights/Summer"
    post = SimpleNamespace(date_utc=datetime(2025, 3, 4, 12, 30, 5))
    assert loader.download_post(post, "alice") == "{owner_username}/Posts/2025-03-04_12-30-05"
    assert loader.dirname_pattern == "base"
