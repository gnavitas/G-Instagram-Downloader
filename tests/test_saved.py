import io
import json
from types import SimpleNamespace

import pytest

from app import saved


def test_selection_ids_validate() -> None:
    assert saved.selection_ids([123, "456", "123"]) == {"123", "456"}
    with pytest.raises(ValueError):
        saved.selection_ids(["../bad"])


def test_remove_all_collects_ids_before_mutation(monkeypatch, capsys) -> None:
    import instaloader

    class Loader:
        def __init__(self, **kwargs):
            self.context = SimpleNamespace(is_logged_in=True, username="alice")
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def load_session_from_file(self, username):
            pass

    steps = []
    def posts(loader):
        for media_id in (11, 22, 33):
            steps.append(("read", media_id))
            yield SimpleNamespace(mediaid=media_id)
    def unsave(context, path, data):
        steps.append(("remove", path))
        return {"status": "ok"}
    monkeypatch.setattr(instaloader, "Instaloader", Loader)
    monkeypatch.setattr(saved, "iter_saved", posts)
    monkeypatch.setattr(saved, "mobile_post_json", unsave)
    monkeypatch.setattr(saved.sys, "stdin", io.StringIO(json.dumps(dict(
        action="remove", login_mode="session", username="alice", expected_account="alice",
        all=True, excluded=["22"],
    ))))
    assert saved.run_saved_worker() == 0
    assert steps[:3] == [("read", 11), ("read", 22), ("read", 33)]
    assert steps[3:] == [("remove", "api/v1/media/11/unsave/"), ("remove", "api/v1/media/33/unsave/")]
    assert '"count": 2' in capsys.readouterr().out


def test_account_change_blocks_removal(monkeypatch, capsys) -> None:
    import instaloader
    class Loader:
        def __init__(self, **kwargs):
            self.context = SimpleNamespace(is_logged_in=True, username="other")
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def load_session_from_file(self, username):
            pass
    monkeypatch.setattr(instaloader, "Instaloader", Loader)
    monkeypatch.setattr(saved, "mobile_post_json", lambda *args: pytest.fail("Unexpected removal"))
    monkeypatch.setattr(saved.sys, "stdin", io.StringIO(json.dumps(dict(
        action="remove", login_mode="session", username="other", expected_account="alice", ids=["11"],
    ))))
    assert saved.run_saved_worker() == 1
    assert "account changed" in capsys.readouterr().out


def test_remove_reports_only_confirmed_ids(monkeypatch, capsys) -> None:
    import instaloader

    class Loader:
        def __init__(self, **kwargs):
            self.context = SimpleNamespace(is_logged_in=True, username="alice")
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def load_session_from_file(self, username):
            pass

    def unsave(context, path, data):
        if "/22/" in path:
            raise ValueError("failed")
        return {"status": "ok"}

    monkeypatch.setattr(instaloader, "Instaloader", Loader)
    monkeypatch.setattr(saved, "mobile_post_json", unsave)
    monkeypatch.setattr(saved.sys, "stdin", io.StringIO(json.dumps(dict(
        action="remove", login_mode="session", username="alice", ids=["11", "22"],
    ))))
    assert saved.run_saved_worker() == 1
    events = [json.loads(line[len(saved.SAVED_EVENT):]) for line in capsys.readouterr().out.splitlines()
              if line.startswith(saved.SAVED_EVENT)]
    assert [event["id"] for event in events if event["type"] == "removed"] == ["11"]
