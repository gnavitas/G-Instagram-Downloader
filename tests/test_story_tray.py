from types import SimpleNamespace

from app.story_state import mark_stories, story_flags, story_ring
from app.story_tray import tray_reels


def test_story_ring_priorities():
    assert story_ring(["10", "20"], 0, 100, set(), set()) == "new"
    assert story_ring(["10", "20"], 100, 100, set(), set()) == "viewed"
    assert story_ring(["10", "20"], 0, 100, {"10", "20"}, set()) == "viewed"
    assert story_ring(["10", "20"], 100, 100, set(), {"20"}) == "downloaded"


def test_local_story_flags_are_account_scoped(tmp_path, monkeypatch):
    monkeypatch.setattr("app.story_state.Path.home", lambda: tmp_path)
    mark_stories("Alice", ["123_45"], "viewed")
    mark_stories("Alice", ["123"], "downloaded")
    assert story_flags("alice") == ({"123"}, {"123"})
    assert story_flags("other") == (set(), set())


def test_tray_includes_remaining_and_deduplicates():
    first = dict(id="1", user=dict(pk="1", username="first"))
    second = dict(id="2", user=dict(pk="2", username="second"))
    class Context:
        def get_iphone_json(self, path, params):
            if path.endswith("reels_tray/"):
                return dict(tray=[first], remaining_reel_ids_to_fetch=["2", "1"])
            return dict(reels={"1": first, "2": second})
    assert [uid for uid, _, _ in tray_reels(Context())] == ["1", "2"]
