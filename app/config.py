"""Configuration management and session discovery for Instaloader Desktop."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path


def default_download_dir() -> str:
    """Return the default folder where Instagram downloads are stored."""
    downloads = Path.home() / "Downloads" / "Instaloader_Media"
    return str(downloads)


def default_config_path() -> Path:
    """Return the path to the persistent app configuration file."""
    return Path.home() / ".instaloader_desktop" / "config.json"


def instaloader_data_dir() -> Path:
    """Return Instaloader's local data directory (sessions, latest-stamps)."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "Instaloader"
    return Path.home() / ".config" / "instaloader"


def list_saved_sessions(data_dir: Path | None = None) -> list[str]:
    """Return usernames for any saved `session-<user>` files."""
    target_dir = data_dir or instaloader_data_dir()
    if not target_dir.exists():
        return []
    sessions: list[str] = []
    for entry in sorted(target_dir.iterdir()):
        if entry.is_file() and entry.name.startswith("session-"):
            username = entry.name[len("session-") :]
            if username:
                sessions.append(username)
    return sessions


def matching_saved_session(username: str, sessions: list[str]) -> str:
    """Resolve an explicitly named session, or the sole available session."""
    name = username.strip().casefold()
    for session in sessions:
        if session.casefold() == name:
            return session
    if not name and len(sessions) == 1:
        return sessions[0]
    return ""


@dataclass
class AppConfig:
    """Persistent user preferences for the desktop application."""

    output_dir: str = ""
    appearance_mode: str = "Dark"
    ui_scaling: str = "100%"
    login_mode: str = "none"  # "none", "session", "browser"
    username: str = ""
    browser_name: str = "chrome"
    sanitize_paths: bool = True
    no_compress_json: bool = False
    fast_update: bool = False

    def __post_init__(self) -> None:
        if not self.output_dir:
            self.output_dir = default_download_dir()

    @classmethod
    def load(cls, path: Path | None = None) -> "AppConfig":
        """Load configuration from disk, falling back to defaults on error."""
        cfg_path = path or default_config_path()
        if not cfg_path.exists():
            return cls()
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return cls()

        defaults = cls()
        valid_fields = {k: v for k, v in raw.items() if hasattr(defaults, k)}
        return cls(**valid_fields)

    def save(self, path: Path | None = None) -> Path:
        """Persist configuration to disk as formatted JSON."""
        cfg_path = path or default_config_path()
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        cfg_path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        return cfg_path
