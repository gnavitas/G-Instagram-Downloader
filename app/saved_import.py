"""Read local bookmark files and save selected Instagram links."""

import csv
import json
import re
from pathlib import Path
from urllib.parse import urlparse

from app.highlights import mobile_post_json
from app.saved_actions import saved_action_body

CODE = re.compile(r"[A-Za-z0-9_-]{1,11}")


def post_code(value):
    if not isinstance(value, str):
        return ""
    value = value.strip()
    if CODE.fullmatch(value):
        return value
    try:
        url = urlparse(value)
        parts = url.path.strip("/").split("/")
        if (url.scheme in ("https", "http") and url.hostname in ("instagram.com", "www.instagram.com", "m.instagram.com")
                and len(parts) >= 2 and parts[0] in ("p", "reel", "reels", "tv") and CODE.fullmatch(parts[1])):
            return parts[1]
    except ValueError:
        pass
    return ""


def read_import(path: Path):
    if path.stat().st_size > 50 * 1024 * 1024:
        raise ValueError("Import files must be under 50 MB.")
    with path.open(encoding="utf-8-sig", newline="") as file:
        if path.suffix.lower() == ".json":
            data = json.load(file)
            if isinstance(data, dict):
                data = data.get("posts", data.get("saved", [data]))
            if not isinstance(data, list):
                raise ValueError("JSON must contain a list of posts.")
        elif path.suffix.lower() == ".csv":
            data = list(csv.DictReader(file))
        else:
            raise ValueError("Choose a JSON or CSV file.")
    result, seen, skipped = [], set(), 0
    for item in data:
        if isinstance(item, dict):
            fields = {str(k).strip().lower(): v for k, v in item.items()}
            code = next((code for key in ("link", "url", "permalink", "code", "shortcode")
                         if (code := post_code(fields.get(key)))), "")
            owner = str(fields.get("username") or fields.get("name") or "")
        else:
            code, owner = post_code(item), ""
        if not code:
            skipped += 1
        elif code not in seen:
            seen.add(code)
            result.append(dict(code=code, owner=owner, link=f"https://www.instagram.com/p/{code}/"))
    return result, skipped


def import_saved(loader, codes, emit):
    from instaloader import Post
    from app.saved import iter_saved

    actual = loader.test_login()
    if not actual or actual.casefold() != (loader.context.username or "").casefold():
        raise ValueError("Could not verify the signed-in account.")
    if not codes or any(not isinstance(code, str) or not CODE.fullmatch(code) for code in codes):
        raise ValueError("Invalid Instagram post codes.")
    codes = list(dict.fromkeys(codes))
    attempted = set()
    for index, code in enumerate(codes, 1):
        try:
            media_id = Post.shortcode_to_mediaid(code)
            response = mobile_post_json(loader.context, f"api/v1/media/{media_id}/save/",
                                        saved_action_body(loader.context))
            if response.get("status") != "ok":
                raise ValueError("Instagram did not confirm the save.")
            attempted.add(code)
        except Exception as exc:
            emit("warning", text=f"Could not save {code}: {exc}")
        emit("progress", current=index, total=len(codes))
    found = set()
    if attempted:
        for post in iter_saved(loader):
            if post.shortcode in attempted:
                found.add(post.shortcode)
            if found == attempted:
                break
    emit("done", action="import", count=len(found), failures=len(codes) - len(found))
    return int(len(found) != len(codes))

