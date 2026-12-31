from app.range_selection import range_ids


def test_range_selection_is_inclusive_and_bidirectional():
    ids = ["a", "b", "c", "d", "e", "f"]
    assert range_ids(ids, "a", "e") == ids[:5]
    assert range_ids(ids, "e", "b") == ids[1:5]
    assert range_ids(ids, None, "c") == ["c"]
    assert range_ids(ids, "a", "missing") == []
