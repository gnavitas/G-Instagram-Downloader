from types import SimpleNamespace

import pytest

from app.highlights import install_highlight_support, story_node_from_mobile
from app.preview import iter_preview_items
from app.runner import DownloadOptions, build_command


def mobile_item():
    return {"pk": 123456, "media_type": 2, "taken_at": 1700000000,
            "image_versions2": {"candidates": [{"url": "https://example.com/thumb.jpg"}]},
            "video_versions": [{"url": "https://example.com/video.mp4", "width": 10, "height": 20}]}


def test_mobile_story_node() -> None:
    node = story_node_from_mobile(mobile_item())
    assert node["__typename"] == "GraphStoryVideo"
    assert node["display_resources"][-1]["src"].endswith("thumb.jpg")
    assert node["video_resources"][0]["src"].endswith("video.mp4")
    with pytest.raises(ValueError):
        story_node_from_mobile({"pk": 1})


def test_highlight_and_story_mobile_routes(monkeypatch) -> None:
    from instaloader import Instaloader, Profile
    from instaloader.structures import Highlight

    for name in ("get_highlights", "get_stories"):
        monkeypatch.setattr(Instaloader, name, getattr(Instaloader, name))
    monkeypatch.setattr(Instaloader, "download_highlight_cover", Instaloader.download_highlight_cover)
    monkeypatch.setattr(Profile, "get_reels", Profile.get_reels)
    monkeypatch.setattr(Instaloader, "_gplus_highlights", False, raising=False)
    monkeypatch.setattr(Highlight, "_fetch_items", Highlight._fetch_items)
    install_highlight_support()
    calls = []
    def query(path, params):
        calls.append((path, params))
        if "highlights_tray" in path:
            return {"tray": [{"id": "highlight:42", "title": "Music",
                              "cover_media": {"cropped_image_version": {"url": "https://example.com/cover.jpg"}}}]}
        key = "highlight:42" if "highlight:42" in path else "7"
        return {"reels": {key: {"user": {"pk": 7, "username": "alice"}, "items": [mobile_item()]}}}

    context = SimpleNamespace(is_logged_in=True, iphone_support=True, get_iphone_json=query)
    loader = Instaloader.__new__(Instaloader)
    loader.context = context
    profile = Profile(context, {"id": "7", "username": "alice"})
    highlight = next(loader.get_highlights(profile))
    assert highlight.title == "Music"
    assert highlight.itemcount == 1
    assert next(highlight.get_items()).mediaid == 123456
    story = next(loader.get_stories([7]))
    assert next(story.get_items()).mediaid == 123456
    assert len(calls) == 3


@pytest.mark.parametrize("kind", ["posts", "reels", "stories", "highlights"])
def test_selection_commands(kind) -> None:
    command = build_command(DownloadOptions(targets=["alice"], selected_shortcodes=["Ab_12"],
                                            selection_kind=kind))
    flag = "--storyitem-filter" if kind in ("stories", "highlights") else "--post-filter"
    assert command[command.index(flag) + 1] == "shortcode in ['Ab_12']"
    assert ("--gplus-skip-covers" in command) == (kind == "highlights")
    assert ("--gplus-reel-limit" in command) == (kind == "reels")


def test_preview_category_limits() -> None:
    profile = SimpleNamespace(get_posts=lambda: iter([1, 2, 3]), get_reels=lambda: iter([4, 5, 6]))
    assert list(iter_preview_items(None, profile, "posts", 2)) == [(1, ""), (2, "")]
    assert list(iter_preview_items(None, profile, "reels", 1)) == [(4, "")]


def test_mobile_reels_pagination(monkeypatch) -> None:
    from instaloader import Instaloader, Profile
    from instaloader.structures import Highlight
    import app.highlights as highlights
    for name in ("get_highlights", "get_stories", "download_highlight_cover"):
        monkeypatch.setattr(Instaloader, name, getattr(Instaloader, name))
    monkeypatch.setattr(Instaloader, "_gplus_highlights", False, raising=False)
    monkeypatch.setattr(Profile, "get_reels", Profile.get_reels)
    monkeypatch.setattr(Highlight, "_fetch_items", Highlight._fetch_items)
    calls = []
    def query(context, path, params):
        calls.append(params)
        code = "two" if params.get("max_id") else "one"
        return {"items": [{"media": {"pk": 123, "code": code, "media_type": 2, "taken_at": 1700000000}}],
                "paging_info": {"max_id": "next", "more_available": code == "one"}}
    monkeypatch.setattr(highlights, "mobile_post_json", query)
    highlights.install_highlight_support()
    profile = Profile(SimpleNamespace(is_logged_in=True), {"id": "7", "username": "alice"})
    reels = profile.get_reels()
    assert [post.shortcode for post in reels] == ["one", "two"]
    assert reels.first_item.shortcode == "one"
    assert calls[1]["max_id"] == "next"
