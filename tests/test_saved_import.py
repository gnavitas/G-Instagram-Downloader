import csv
import json
from types import SimpleNamespace

from app.saved_export import export_saved
from app.saved_import import post_code, read_import, import_saved


def test_import_json_csv_and_reject_external_links(tmp_path):
    assert post_code("https://www.instagram.com/reel/Ab_cd123/") == "Ab_cd123"
    assert not post_code("https://instagram.com.evil.test/p/Ab_cd123/")
    path = tmp_path / "saved.json"
    path.write_text(json.dumps([{"link": "https://www.instagram.com/p/Ab_cd123/"},
                                {"code": "Ab_cd123"}, {"link": "https://example.com"}]), encoding="utf-8")
    records, skipped = read_import(path)
    assert [r["code"] for r in records] == ["Ab_cd123"] and skipped == 1
    path = tmp_path / "saved.csv"
    path.write_text("Link,Username\nhttps://instagram.com/p/Ab_cd123/,alice\n", encoding="utf-8-sig")
    assert read_import(path)[0][0]["owner"] == "alice"


def test_csv_export_round_trip(tmp_path):
    row = dict(id="123", code="Ab_cd123", link="https://www.instagram.com/p/Ab_cd123/",
               date_uploaded=None, date_saved=None, name="=formula", username="alice",
               title="", image_url="", video=False)
    path = tmp_path / "export.csv"
    assert export_saved([row], path, "csv", lambda url: None) == (1, 0)
    with path.open(encoding="utf-8-sig", newline="") as file:
        assert next(csv.DictReader(file))["name"] == "'=formula"
    assert read_import(path)[0][0]["code"] == "Ab_cd123"


def test_import_reports_only_verified_saves(monkeypatch):
    import app.saved
    import app.saved_import as module
    monkeypatch.setattr(module, "mobile_post_json", lambda *args: {"status": "ok"})
    monkeypatch.setattr(app.saved, "iter_saved", lambda loader: iter([SimpleNamespace(shortcode="Ab_cd123")]))
    loader = SimpleNamespace(context=SimpleNamespace(username="alice"), test_login=lambda: "alice")
    events = []
    assert import_saved(loader, ["Ab_cd123", "Other123"], lambda k, **v: events.append((k, v))) == 1
    assert events[-1] == ("done", dict(action="import", count=1, failures=1))
