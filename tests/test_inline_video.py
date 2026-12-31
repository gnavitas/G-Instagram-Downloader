from types import SimpleNamespace

import pytest

from app import inline_video


def test_stream_uses_location_and_releases_media(monkeypatch):
    calls = []
    media = SimpleNamespace(add_option=lambda option: calls.append(("option", option)),
                            release=lambda: calls.append(("release",)))
    player = SimpleNamespace(set_hwnd=lambda hwnd: calls.append(("hwnd", hwnd)),
                             set_media=lambda m: calls.append(("media", m)), play=lambda: 0,
                             stop=lambda: calls.append(("stop",)), release=lambda: None)
    instance = SimpleNamespace(media_player_new=lambda: player,
                               media_new_location=lambda url: calls.append(("url", url)) or media,
                               release=lambda: None)
    monkeypatch.setattr(inline_video, "load_vlc", lambda: SimpleNamespace(Instance=lambda *a: instance))
    stream = inline_video.StreamPlayer(123)
    with pytest.raises(ValueError):
        stream.play("file:///video.mp4")
    stream.play("https://cdn.example/video.mp4")
    stream.close()
    assert ("hwnd", 123) in calls
    assert ("url", "https://cdn.example/video.mp4") in calls
    assert ("release",) in calls
