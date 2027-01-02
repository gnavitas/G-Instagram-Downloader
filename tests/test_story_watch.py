from app import story_watch


def test_watchlists_are_separate_and_persistent(tmp_path, monkeypatch):
    monkeypatch.setattr(story_watch, "watch_path", lambda: tmp_path / "watch.json")
    lists = {
        "user1": {"users": story_watch.parse_users("gg1\ngg2\ngg3\n@GG1"), "enabled": True},
        "user2": {"users": ["aa1", "aa4"], "enabled": True},
        "anon": {"users": ["ss5"], "enabled": False},
    }
    story_watch.save_watchlists(lists)
    assert story_watch.load_watchlists() == lists
    assert lists["user1"]["users"] == ["gg1", "gg2", "gg3"]
