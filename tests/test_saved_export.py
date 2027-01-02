import json
from types import SimpleNamespace

import pytest
from PIL import Image
from io import BytesIO

from app import saved
from app.saved_export import export_saved


def test_saved_pages_deduplicate_and_follow_cursor(monkeypatch):
    pages = {"": ([1, 2], "a"), "a": ([2, 3], "")}
    monkeypatch.setattr(saved, "saved_page", lambda loader, cursor: (
        [SimpleNamespace(mediaid=n) for n in pages[cursor][0]], pages[cursor][1]))
    assert [p.mediaid for p in saved.iter_saved(None)] == [1, 2, 3]


def test_repeated_cursor_is_reported(monkeypatch):
    monkeypatch.setattr(saved, "saved_page", lambda loader, cursor: ([], "same"))
    with pytest.raises(ValueError, match="repeated"):
        list(saved.iter_saved(None))


def test_exports_include_images_and_links(tmp_path):
    from openpyxl import load_workbook
    buffer = BytesIO()
    Image.new("RGB", (80, 60)).save(buffer, "PNG")
    row = dict(id="123", code="abc", link="https://www.instagram.com/p/abc/",
               date_uploaded="2026-01-01T00:00:00+00:00", date_saved=None,
               name="=test", username="alice", title="", image_url="https://example.com/image", video=False)
    fetch = lambda url: buffer.getvalue()
    path = tmp_path / "saved.json"
    assert export_saved([row], path, "json", fetch) == (1, 0)
    result = json.loads(path.read_text(encoding="utf-8"))[0]
    assert (tmp_path / result["image"]).is_file()
    assert result["link"] == row["link"]
    path = tmp_path / "saved.xlsx"
    assert export_saved([row], path, "xlsx", fetch) == (1, 0)
    sheet = load_workbook(path).active
    assert sheet["B2"].hyperlink.target == row["link"]
    assert sheet["E2"].value == "=test" and sheet["E2"].data_type == "s"
    assert len(sheet._images) == 1
