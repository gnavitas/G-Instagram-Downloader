from types import SimpleNamespace
from unittest.mock import Mock

from app.saved_ui import SavedManager


def test_refresh_preserves_selection_and_restarts_listing(tmp_path):
    manager = SimpleNamespace(
        _refreshing=False, _transfer_busy=False, _busy=False,
        _selected={"1"}, _excluded=set(), _all=False, _resume_cursor="old",
        all_var=Mock(), _start=Mock(),
    )
    def reset():
        manager._selected.clear()
        manager._excluded.clear()
    manager._reset_gallery = reset
    SavedManager._refresh_saved(manager)
    assert manager._selected == {"1"}
    assert manager._refreshing
    assert manager._resume_cursor is None
    manager._start.assert_called_once_with("list")


def test_refresh_queues_while_listing(tmp_path):
    manager = SimpleNamespace(
        _refreshing=False, _transfer_busy=False, _busy=True, _action="list",
        _pending_action=None, _temp=SimpleNamespace(name=str(tmp_path)),
        _refresh_actions=Mock(), status=Mock(),
    )
    SavedManager._refresh_saved(manager)
    assert manager._pending_action == ("refresh", {})
    assert (tmp_path / "pause-list").exists()
