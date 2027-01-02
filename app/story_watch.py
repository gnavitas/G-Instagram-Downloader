"""Local per-account story watchlists."""

import json
import re

from app.config import default_config_path


def watch_path():
    return default_config_path().parent / "story-watch.json"


def parse_users(text):
    users = []
    for token in re.split(r"[\s,]+", text.strip()):
        name = token.lstrip("@")
        if name and re.fullmatch(r"[A-Za-z0-9._]{1,30}", name) and name.casefold() not in {
            user.casefold() for user in users
        }:
            users.append(name)
    return users


def load_watchlists():
    path = watch_path()
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def save_watchlists(data):
    path = watch_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2), encoding="utf-8")
    temporary.replace(path)
