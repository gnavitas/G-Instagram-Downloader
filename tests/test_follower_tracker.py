import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app import follower_tracker as tracker


def test_snapshot_baseline_and_unfollow_detection(tmp_path, monkeypatch):
    path = tmp_path / "account.json"
    monkeypatch.setattr(tracker, "snapshot_path", lambda _: path)
    alice = {"id": "1", "username": "alice"}
    bob = {"id": "2", "username": "bob"}
    events, baseline = tracker.update_snapshot("account", {"1": alice, "2": bob})
    assert baseline and not events
    events, baseline = tracker.update_snapshot("account", {"1": alice})
    assert not baseline and events[0]["username"] == "bob"
    assert "detected" in events[0]
    events, _ = tracker.update_snapshot("account", {"1": alice, "2": bob})
    assert not events
    assert len(json.loads(path.read_text())["followers"]) == 2


def test_follower_pagination_and_incomplete_list():
    pages = iter([{"user": {"follower_count": 2}},
                  {"users": [{"pk": "1", "username": "one"}], "next_max_id": "next"},
                  {"users": [{"pk": "2", "username": "two"}]}])
    context = SimpleNamespace(user_id="123", get_iphone_json=lambda *args: next(pages))
    assert set(tracker.follower_list(context, Mock())) == {"1", "2"}
    pages = iter([{"user": {"follower_count": 2}}, {"users": [{"pk": "1", "username": "one"}]}])
    with pytest.raises(ValueError, match="Snapshot was not updated"):
        tracker.follower_list(context, Mock())


def test_unfollow_does_not_cancel_pending_requests(monkeypatch):
    from app import highlights
    post = Mock()
    monkeypatch.setattr(highlights, "mobile_post_json", post)
    context = SimpleNamespace(user_id="123", get_iphone_json=lambda *args: {"outgoing_request": True})
    emit = Mock()
    tracker.change_relationships(context, ["456"], "unfollow", emit)
    post.assert_not_called()
    emit.assert_any_call("done", count=0, failures=1)


def test_move_only_unfollows_after_destination_follows(monkeypatch):
    source = SimpleNamespace(user_id="10", get_iphone_json=lambda *args: {"following": True})
    destination = SimpleNamespace(user_id="20")
    calls = []
    def change(context, uid, action, allow_existing=False):
        calls.append((context.user_id, uid, action))
        return "requested" if uid == "2" else "following" if action == "follow" else "unfollowed"
    monkeypatch.setattr(tracker, "change_relationship", change)
    emit = Mock()
    tracker.move_relationships(source, destination, ["1", "2"], emit)
    assert calls == [("20", "1", "follow"), ("10", "1", "unfollow"), ("20", "2", "follow")]
    emit.assert_any_call("done", count=1, pending=1, failures=0)


def test_move_does_not_unfollow_when_destination_fails(monkeypatch):
    source = SimpleNamespace(user_id="10", get_iphone_json=lambda *args: {"following": True})
    destination = SimpleNamespace(user_id="20")
    change = Mock(side_effect=ValueError("blocked"))
    monkeypatch.setattr(tracker, "change_relationship", change)
    emit = Mock()
    tracker.move_relationships(source, destination, ["1"], emit)
    change.assert_called_once_with(destination, "1", "follow", allow_existing=True)
    emit.assert_any_call("done", count=0, pending=0, failures=1)


def test_current_followers_marks_mutuals(monkeypatch):
    def listing(context, emit, following=False):
        if following:
            return {"2": {"id": "2", "username": "two"}}
        return {"1": {"id": "1", "username": "one"}, "2": {"id": "2", "username": "two"}}
    monkeypatch.setattr(tracker, "follower_list", listing)
    users = tracker.current_followers(object(), Mock())
    assert [(user["id"], user["is_following"]) for user in users] == [("1", False), ("2", True)]


def test_profile_pictures_are_cached_as_small_images(tmp_path):
    from io import BytesIO
    from PIL import Image
    from contextlib import nullcontext
    buffer = BytesIO()
    Image.new("RGB", (80, 60), "red").save(buffer, "PNG")
    context = SimpleNamespace(get_raw=Mock(return_value=nullcontext(SimpleNamespace(content=buffer.getvalue()))))
    emit = Mock()
    users = [{"id": "123", "picture_url": "https://example.test/avatar"}]
    tracker.load_profile_pictures(context, users, tmp_path, emit)
    with Image.open(tmp_path / "avatar-123.png") as image:
        assert image.size == (40, 40)
    tracker.load_profile_pictures(context, users, tmp_path, emit)
    context.get_raw.assert_called_once()
    emit.assert_any_call("avatar", id="123", path=str(tmp_path / "avatar-123.png"))
