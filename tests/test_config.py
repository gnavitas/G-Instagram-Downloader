"""Unit tests for AppConfig persistence and session discovery."""

from __future__ import annotations

from pathlib import Path

from app.config import AppConfig, list_saved_sessions


def test_config_save_and_load_roundtrip(tmp_path: Path) -> None:
    cfg_file = tmp_path / "config.json"
    cfg = AppConfig(
        output_dir=str(tmp_path / "media"),
        appearance_mode="Light",
        ui_scaling="110%",
        login_mode="session",
        username="tester",
        browser_name="firefox",
        sanitize_paths=False,
        no_compress_json=True,
        fast_update=True,
    )
    cfg.save(cfg_file)

    loaded = AppConfig.load(cfg_file)
    assert loaded == cfg


def test_config_load_corrupt_returns_defaults(tmp_path: Path) -> None:
    cfg_file = tmp_path / "bad.json"
    cfg_file.write_text("{not valid json", encoding="utf-8")
    loaded = AppConfig.load(cfg_file)
    assert loaded.appearance_mode == "Dark"
    assert loaded.sanitize_paths is True


def test_list_saved_sessions(tmp_path: Path) -> None:
    (tmp_path / "session-alice").write_text("x", encoding="utf-8")
    (tmp_path / "session-bob").write_text("y", encoding="utf-8")
    (tmp_path / "latest-stamps.ini").write_text("z", encoding="utf-8")
    assert list_saved_sessions(tmp_path) == ["alice", "bob"]
from app.config import matching_saved_session


def test_matching_saved_session():
    assert matching_saved_session("User", ["user"]) == "user"
    assert matching_saved_session("", ["user"]) == "user"
    assert matching_saved_session("", ["one", "two"]) == ""
    assert matching_saved_session("other", ["user"]) == ""
    assert matching_saved_session("user", []) == ""
