"""Unit tests for target normalization and CLI command generation."""

from __future__ import annotations

import pytest

from app.runner import (
    DownloadOptions,
    build_command,
    format_command_preview,
    normalize_target,
    parse_targets,
)


def test_normalize_target_urls() -> None:
    assert normalize_target("https://www.instagram.com/p/C9xYz123/") == "-C9xYz123"
    assert normalize_target("https://www.instagram.com/reel/AbCdEf9/?igsh=123") == "-AbCdEf9"
    assert normalize_target("https://www.instagram.com/tv/TvCode1/") == "-TvCode1"
    assert normalize_target("https://www.instagram.com/nasa/") == "nasa"
    assert normalize_target("https://www.instagram.com/explore/tags/astrophotography/") == "#astrophotography"
    assert normalize_target("https://www.instagram.com/stories/natgeo/123456/") == "natgeo"


def test_parse_targets_deduplicates_and_splits() -> None:
    raw = "nasa, https://www.instagram.com/nasa/  #space\n:saved"
    assert parse_targets(raw) == ["nasa", "#space", ":saved"]


def test_build_command_shortcode_places_double_dash() -> None:
    opts = DownloadOptions(targets=["-ABC123"], sanitize_paths=True)
    cmd = build_command(opts, python_executable="python")
    assert cmd == [
        "python",
        "-m",
        "instaloader",
        "--sanitize-paths",
        "--",
        "-ABC123",
    ]


def test_build_command_flags_and_auth() -> None:
    opts = DownloadOptions(
        targets=["nasa", "#space"],
        download_pictures=True,
        download_videos=False,
        stories=True,
        highlights=True,
        captions=False,
        metadata_json=True,
        no_compress_json=True,
        fast_update=True,
        sanitize_paths=True,
        count="15",
        post_filter="likes > 100",
        login_mode="session",
        username="myuser",
        password="secret",
    )
    cmd = build_command(opts, python_executable="python")
    assert "--no-videos" in cmd
    assert "--stories" in cmd
    assert "--highlights" in cmd
    assert "--no-captions" in cmd
    assert "--no-compress-json" in cmd
    assert "--fast-update" in cmd
    assert "--count" in cmd and "15" in cmd
    assert "--post-filter" in cmd and "likes > 100" in cmd
    assert "--login" in cmd and "myuser" in cmd
    assert "--password" in cmd and "secret" in cmd
    assert cmd[-2:] == ["nasa", "#space"]

    preview = format_command_preview(cmd)
    assert "secret" not in preview
    assert "********" in preview


def test_build_command_browser_cookies() -> None:
    opts = DownloadOptions(
        targets=[":saved"],
        login_mode="browser",
        browser_name="edge",
        sanitize_paths=False,
    )
    cmd = build_command(opts, python_executable="python")
    assert cmd == [
        "python",
        "-m",
        "instaloader",
        "--load-cookies",
        "edge",
        ":saved",
    ]


def test_build_command_validation_errors() -> None:
    with pytest.raises(ValueError):
        build_command(DownloadOptions(targets=[]))

    with pytest.raises(ValueError):
        build_command(DownloadOptions(targets=["nasa"], count="-5"))


def test_selected_posts_combine_with_filter() -> None:
    opts = DownloadOptions(targets=["nasa"], selected_shortcodes=["Ab_12", "Cd-34"],
                           post_filter="likes > 10")
    cmd = build_command(opts, python_executable="python")
    assert cmd[cmd.index("--post-filter") + 1] == "(likes > 10) and (shortcode in ['Ab_12', 'Cd-34'])"
    with pytest.raises(ValueError):
        build_command(DownloadOptions(targets=["nasa"], selected_shortcodes=[]))
    with pytest.raises(ValueError):
        build_command(DownloadOptions(targets=["nasa"], selected_shortcodes=["bad'code"]))


def test_preview_profiles() -> None:
    from app.preview import preview_profiles
    assert preview_profiles(["nasa", "example.name"])
    for targets in ([], ["#space"], ["-ABC"], [":saved"]):
        assert not preview_profiles(targets)


def test_runner_streams_progress_before_newline(tmp_path) -> None:
    import sys
    import threading
    from app.runner import InstaloaderRunner

    finished = threading.Event()
    progress = []
    lines = []
    results = []
    runner = InstaloaderRunner()
    runner.start([sys.executable, "-u", "-c", "print('[ 2/ 5] file')"], tmp_path,
                 lines.append, lambda rc, stopped: (results.append((rc, stopped)), finished.set()),
                 on_progress=lambda current, total: progress.append((current, total)))
    assert finished.wait(10)
    assert progress == [(2, 5)]
    assert lines == ["[ 2/ 5] file"]
    assert results == [(0, False)]
