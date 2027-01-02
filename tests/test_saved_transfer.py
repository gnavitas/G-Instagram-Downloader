from types import SimpleNamespace

import pytest

from app import saved, saved_transfer


def test_transfer_removes_only_verified_destination_saves(monkeypatch):
    import instaloader

    class Loader:
        def __init__(self, **kwargs):
            self.context = SimpleNamespace(username="")
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def load_session_from_file(self, name):
            self.context.username = name
        def test_login(self):
            return self.context.username

    source = Loader()
    source.context.username = "original"
    monkeypatch.setattr(instaloader, "Instaloader", Loader)
    monkeypatch.setattr(saved_transfer, "list_saved_sessions", lambda: ["original", "one", "two"])
    def posts(loader):
        ids = {"original": [11, 22, 33], "one": [11], "two": []}[loader.context.username]
        return iter(SimpleNamespace(mediaid=mid) for mid in ids)
    monkeypatch.setattr(saved, "iter_saved", posts)
    calls = []
    def request(context, path, data):
        calls.append((context.username, path))
        return {"status": "ok"}
    monkeypatch.setattr(saved_transfer, "mobile_post_json", request)
    events = []
    rc = saved_transfer.transfer_saved(source, [
        {"id": "11", "target": "one"}, {"id": "22", "target": "one"}, {"id": "33", "target": "two"},
    ], True, lambda kind, **data: events.append((kind, data)))
    assert rc == 1
    assert [call for call in calls if "unsave" in call[1]] == [
        ("original", "api/v1/media/11/unsave/")]
    assert events[-1] == ("done", dict(action="transfer", count=1, removed=1, failures=2))


def test_transfer_rejects_original_account(monkeypatch):
    source = SimpleNamespace(context=SimpleNamespace(username="original"), test_login=lambda: "original")
    monkeypatch.setattr(saved_transfer, "list_saved_sessions", lambda: ["original"])
    with pytest.raises(ValueError, match="different saved account"):
        saved_transfer.transfer_saved(source, [{"id": "11", "target": "original"}], True, lambda *a, **k: None)
