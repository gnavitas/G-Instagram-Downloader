"""Authenticated story-tray, preview and download worker."""

from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path

from app.story_state import mark_stories, story_flags, story_ring

TRAY_EVENT = "GPLUS_TRAY "


def tray_reels(context):
    data = context.get_iphone_json("api/v1/feed/reels_tray/", {})
    if not isinstance(data.get("tray"), list):
        raise ValueError("Instagram did not return the story tray.")
    reels = list(data["tray"])
    remaining = [str(value) for value in data.get("remaining_reel_ids_to_fetch") or [] if str(value).isdigit()]
    for start in range(0, len(remaining), 50):
        ids = remaining[start:start + 50]
        extra = context.get_iphone_json("api/v1/feed/reels_media/", {"reel_ids": ",".join(ids)}).get("reels") or {}
        reels.extend(extra[uid] for uid in ids if uid in extra)
    seen = set()
    for reel in reels:
        user = reel.get("user") or {}
        uid = str(user.get("pk") or user.get("id") or reel.get("id") or "")
        if uid.isdigit() and uid not in seen and user.get("username"):
            seen.add(uid)
            yield uid, user, reel


def save_preview(context, url, path, size):
    from PIL import Image
    if not url:
        return ""
    try:
        with context.get_raw(url) as response:
            with Image.open(BytesIO(response.content)) as image:
                image.thumbnail(size)
                image.convert("RGB").save(path, "PNG")
        return str(path)
    except Exception:
        return ""


def run_story_tray_worker():
    def emit(kind, **values):
        print(TRAY_EVENT + json.dumps(dict(type=kind, **values)), flush=True)

    try:
        import instaloader
        from app.highlights import install_highlight_support
        from app.organization import install_media_organization

        request = json.loads(sys.stdin.readline())
        action = request["action"]
        if action not in ("tray", "preview", "download"):
            raise ValueError("Unknown story action.")
        install_highlight_support()
        install_media_organization()
        with instaloader.Instaloader(quiet=True, sanitize_paths=True) as loader:
            if request.get("login_mode") == "session":
                loader.load_session_from_file(request["username"])
            elif request.get("login_mode") == "browser":
                from instaloader.__main__ import import_session
                import_session(request["browser_name"], loader, None)
            else:
                raise ValueError("Sign in under Account to see stories.")
            account = loader.context.username
            if not loader.context.is_logged_in or not account:
                raise ValueError("Your Instagram session has expired.")
            if request.get("expected_account") and account.casefold() != request["expected_account"].casefold():
                raise ValueError("The Instagram account changed. Refresh the story tray.")
            emit("account", username=account)
            folder = Path(request["folder"])
            if action == "tray":
                viewed, downloaded = story_flags(account)
                reels = list(tray_reels(loader.context))
                with ThreadPoolExecutor(max_workers=4) as pool:
                    pictures = pool.map(lambda entry: save_preview(
                        loader.context, entry[1].get("profile_pic_url"),
                        folder / f"avatar-{entry[0]}.png", (96, 96)), reels)
                    for (uid, user, reel), picture in zip(reels, pictures):
                        ids = [str(value).split("_", 1)[0] for value in reel.get("media_ids") or []]
                        state = story_ring(ids, reel.get("seen") or 0, reel.get("latest_reel_media") or 0,
                                           viewed, downloaded)
                        emit("story", user_id=uid, username=user["username"], ids=ids, state=state, picture=picture)
                emit("done")
                return 0

            uid = str(request["user_id"])
            if not uid.isdigit():
                raise ValueError("Invalid story account.")
            wanted = {str(value) for value in request.get("ids", [])}
            found = set()
            for story in loader.get_stories(userids=[int(uid)]):
                for item in story.get_items():
                    media_id = str(item.mediaid)
                    if action == "preview":
                        picture = save_preview(loader.context, item.url, folder / f"story-{media_id}.png", (680, 680))
                        emit("item", id=media_id, picture=picture, video=item.is_video, username=item.owner_username)
                    elif not wanted or media_id in wanted:
                        loader.download_storyitem(item, target=item.owner_username)
                        mark_stories(account, [media_id], "downloaded")
                        found.add(media_id)
                        emit("downloaded", id=media_id)
            if action == "download" and wanted - found:
                raise ValueError("Some selected stories have expired or are unavailable.")
            emit("done", count=len(found))
            return 0
    except Exception as exc:
        emit("error", text=str(exc))
        return 1
