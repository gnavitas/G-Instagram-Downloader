from types import SimpleNamespace
from unittest.mock import Mock

from app.saved_transfer_ui import TransferChooser
from app.saved_preview_ui import SavedPreview


def test_remove_post_excludes_it_from_transfer_selection():
    widgets = [Mock(), Mock(), Mock()]
    chooser = SimpleNamespace(
        _row_widgets={"1": widgets},
        _rows=[("1", "account1"), ("2", "account2")],
        _checks={"1": Mock(), "2": Mock()},
        _draft_accounts={},
        _anchor="1",
        _update_summary=Mock(),
    )
    assert TransferChooser.remove_post(chooser, "1")
    assert chooser._rows == [("2", "account2")]
    assert "1" not in chooser._checks
    assert chooser._anchor is None
    for widget in widgets:
        widget.destroy.assert_called_once()
    chooser._update_summary.assert_called_once()
    assert not TransferChooser.remove_post(chooser, "1")


def test_preview_closes_after_successful_removal():
    preview = SimpleNamespace(on_remove=Mock(return_value=True), close=Mock(), on_next=Mock(), deleting=False)
    SavedPreview._remove(preview)
    preview.close.assert_called_once()
    preview.on_next.assert_called_once()


def test_next_record_follows_remaining_selection():
    chooser = SimpleNamespace(_rows=[("1", None), ("3", None)],
                              _records={"1": {"id": "1"}, "3": {"id": "3"}})
    assert TransferChooser.next_record(chooser, "1") == {"id": "3"}
    assert TransferChooser.next_record(chooser, "3") is None
    assert TransferChooser.next_record(chooser, "2") is None
    assert TransferChooser.previous_record(chooser, "3") == {"id": "1"}
    assert TransferChooser.previous_record(chooser, "1") is None


def test_previous_preserves_draft_without_assigning():
    chooser = SimpleNamespace(_accounts=["alice"], _draft_accounts={}, assigned_account=lambda _: "Unassigned")
    TransferChooser.remember_preview_account(chooser, "1", "alice")
    assert TransferChooser.preview_account(chooser, "1") == "alice"
    calls = []
    preview = SimpleNamespace(destination=SimpleNamespace(get=lambda: "alice"),
                              close=lambda: calls.append("close"),
                              on_previous=lambda account: calls.append(account), deleting=False)
    SavedPreview._previous(preview)
    assert calls == ["close", "alice"]


def test_delete_advances_only_after_confirmation():
    preview = SimpleNamespace(closed=False, deleting=True, close=Mock(), on_next=Mock(), status=Mock())
    SavedPreview._delete_finished(preview, True)
    assert not preview.deleting
    preview.close.assert_called_once()
    preview.on_next.assert_called_once()


def test_confirm_assigns_before_advancing():
    calls = []
    preview = SimpleNamespace(destination=SimpleNamespace(get=lambda: "user"),
                              accounts=["user"], on_assign=lambda account: calls.append(account) or True,
                              close=lambda: calls.append("close"), on_next=lambda: calls.append("next"), deleting=False)
    SavedPreview._assign(preview)
    assert calls == ["user", "close", "next"]


def test_select_assigned_selects_only_posts_with_destinations():
    checks = {key: Mock() for key in ("1", "2", "3")}
    chooser = SimpleNamespace(
        _rows=[("1", SimpleNamespace(get=lambda: "alice")),
               ("2", SimpleNamespace(get=lambda: "Unassigned")),
               ("3", SimpleNamespace(get=lambda: "bob"))],
        _checks=checks, _anchor="2", _update_summary=Mock(),
    )
    TransferChooser._select(chooser, "assigned")
    for key, expected in (("1", True), ("2", False), ("3", True)):
        checks[key].set.assert_called_once_with(expected)
    assert chooser._anchor is None


def test_click_preview_plays_only_available_video():
    preview = SimpleNamespace(items=[{"video": True, "stream_url": "https://example/video"},
                                     {"video": False}, {"video": True}], index=0,
                              streaming=False, _play=Mock())
    SavedPreview._click_preview(preview)
    preview._play.assert_called_once()
    for index in (1, 2):
        preview.index = index
        SavedPreview._click_preview(preview)
    preview.index = 0
    preview.streaming = True
    SavedPreview._click_preview(preview)
    preview._play.assert_called_once()


def test_copy_only_assigned_posts():
    chooser = SimpleNamespace(
        _rows=[("1", SimpleNamespace(get=lambda: "alice")),
               ("2", SimpleNamespace(get=lambda: "Unassigned"))],
        _accounts=["alice"], _remove=SimpleNamespace(get=lambda: False),
        _close=Mock(), _confirm_callback=Mock(),
    )
    TransferChooser._confirm(chooser)
    chooser._confirm_callback.assert_called_once_with([{"id": "1", "target": "alice"}], False)


def test_follow_post_owner_checks_identity(monkeypatch):
    import json
    from app import highlights
    from app.saved_media_preview import follow_post_owner
    context = SimpleNamespace(username="me", get_iphone_json=lambda *args: {
        "items": [{"user": {"pk": "123", "username": "author"}}]})
    post = Mock(return_value={"status": "ok", "friendship_status": {"outgoing_request": True}})
    monkeypatch.setattr(highlights, "mobile_post_json", post)
    emit = Mock()
    follow_post_owner(context, {"id": "456", "owner": "author"}, emit)
    assert post.call_args.args[:2] == (context, "api/v1/friendships/create/123/")
    fields = json.loads(post.call_args.args[2]["signed_body"].split(".", 1)[1])
    assert fields["user_id"] == "123"
    emit.assert_called_once_with("follow-result", username="author", state="requested")


def test_follow_uses_destination_session(monkeypatch):
    from app import highlights
    from app.saved_media_preview import follow_post_owner
    source = SimpleNamespace(username="source", get_iphone_json=lambda *args: {
        "items": [{"user": {"pk": "123", "username": "author"}}]})
    destination = SimpleNamespace(username="destination")
    post = Mock(return_value={"status": "ok", "friendship_status": {"following": True}})
    monkeypatch.setattr(highlights, "mobile_post_json", post)
    follow_post_owner(source, {"id": "456", "owner": "author"}, Mock(), destination)
    assert post.call_args.args[0] is destination
