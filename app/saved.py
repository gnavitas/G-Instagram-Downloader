"""Manage the logged-in account's saved posts in an isolated worker."""

from __future__ import annotations

import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

from app.highlights import mobile_post_json

SAVED_EVENT = "GPLUS_SAVED "


def saved_page(loader, cursor: str = ""):
    from instaloader import Post
    params = {"max_id": cursor} if cursor else {}
    data = loader.context.get_iphone_json("api/v1/feed/saved/posts/", params)
    items = data.get("items")
    if not isinstance(items, list):
        raise ValueError("Instagram did not return saved posts. Check your login.")
    posts = [Post.from_iphone_struct(loader.context, item["media"]) for item in items if item.get("media")]
    cursor = data.get("next_max_id") if data.get("more_available") else ""
    return posts, cursor or ""


def saved_pages(loader, cursor=""):
    seen_cursors = set()
    seen_ids = set()
    while True:
        if cursor in seen_cursors:
            raise ValueError("Instagram repeated a saved-post page. Try loading again later.")
        seen_cursors.add(cursor)
        posts, next_cursor = saved_page(loader, cursor)
        unique = []
        for post in posts:
            if post.mediaid not in seen_ids:
                seen_ids.add(post.mediaid)
                unique.append(post)
        yield unique, next_cursor
        if not next_cursor:
            break
        cursor = next_cursor


def iter_saved(loader):
    for posts, _ in saved_pages(loader):
        yield from posts


def saved_record(post):
    """Read fields from the feed response without fetching profile metadata."""
    media = post._node.get("iphone_struct", {})
    user = media.get("user") or {}
    candidates = (media.get("image_versions2") or {}).get("candidates") or []
    small = [item for item in candidates if item.get("url") and item.get("width", 0) >= 160]
    preview = min(small, key=lambda item: item.get("width", 0)) if small else (candidates[0] if candidates else {})
    timestamp = media.get("taken_at")
    date = datetime.fromtimestamp(timestamp, timezone.utc).isoformat() if timestamp else None
    return dict(id=str(post.mediaid), code=post.shortcode, username=user.get("username") or post.owner_username,
                name=user.get("full_name") or "", date_uploaded=date, date_saved=None,
                title=media.get("title") or "", link=f"https://www.instagram.com/p/{post.shortcode}/",
                image_url=candidates[0].get("url", "") if candidates else "",
                preview_url=preview.get("url", ""), video=post.is_video)


def thumbnail_bytes(context, url):
    from PIL import Image
    if not url:
        return None
    try:
        with context.get_raw(url) as response:
            with Image.open(BytesIO(response.content)) as image:
                image.thumbnail((160, 120))
                buffer = BytesIO()
                image.convert("RGB").save(buffer, "PNG")
                return buffer.getvalue()
    except Exception:
        return None


def selection_ids(values) -> set[str]:
    ids = {str(value) for value in values}
    if any(not re.fullmatch(r"[0-9]+", value) for value in ids):
        raise ValueError("Invalid saved media ID.")
    return ids


def run_saved_worker() -> int:
    def emit(kind, **values):
        print(SAVED_EVENT + json.dumps(dict(type=kind, **values)), flush=True)

    try:
        import instaloader
        from PIL import Image
        from app.organization import install_media_organization

        request = json.loads(sys.stdin.readline())
        action = request["action"]
        if action not in ("list", "download", "remove", "export", "transfer", "import", "preview", "follow",
                          "followers", "current-followers", "following", "relationships", "move-following"):
            raise ValueError("Unknown saved-post action.")
        selected = selection_ids(request.get("ids", []))
        excluded = selection_ids(request.get("excluded", []))
        all_items = bool(request.get("all"))
        if action in ("download", "remove") and not all_items and not selected:
            raise ValueError("Select at least one saved post.")
        settings = request.get("settings", {})
        with instaloader.Instaloader(
            quiet=True, download_pictures=settings.get("pictures", True),
            download_videos=settings.get("videos", True),
            download_video_thumbnails=settings.get("thumbnails", True),
            save_metadata=settings.get("metadata", True),
            compress_json=not settings.get("pretty_json", False),
            post_metadata_txt_pattern="{caption}" if settings.get("captions", True) else "",
            sanitize_paths=True,
        ) as loader:
            if request.get("login_mode") == "session":
                loader.load_session_from_file(request["username"])
            elif request.get("login_mode") == "browser":
                from instaloader.__main__ import import_session
                import_session(request["browser_name"], loader, None)
            else:
                raise ValueError("Sign in under Account to manage your saved posts.")
            if not loader.context.is_logged_in:
                raise ValueError("Your Instagram session has expired.")
            if request.get("expected_account") and request["expected_account"] != loader.context.username:
                raise ValueError("The Instagram account changed. Reopen Saved to continue.")
            emit("account", username=loader.context.username)
            if action in ("followers", "current-followers", "following", "relationships", "move-following"):
                from app.saved_actions import verified_session_username
                actual = verified_session_username(loader)
                if not actual or actual.casefold() != str(request.get("expected_account", "")).casefold():
                    raise ValueError("Could not verify the selected account.")
                from app.follower_tracker import (change_relationships, current_followers, follower_list,
                                                  load_profile_pictures, move_relationships, update_snapshot)
                if action == "relationships":
                    change_relationships(loader.context, request.get("ids", []), request.get("relationship_action"), emit)
                elif action == "move-following":
                    from app.config import list_saved_sessions
                    target = str(request.get("destination", "")).casefold()
                    sessions = {name.casefold(): name for name in list_saved_sessions()}
                    if target not in sessions or target == actual.casefold():
                        raise ValueError("Choose a different saved destination account.")
                    with instaloader.Instaloader(quiet=True) as destination:
                        destination.load_session_from_file(sessions[target])
                        verified = verified_session_username(destination)
                        if not verified or verified.casefold() != target:
                            raise ValueError("Destination session could not be verified.")
                        move_relationships(loader.context, destination.context, request.get("ids", []), emit)
                elif action == "current-followers":
                    current = current_followers(loader.context, emit)
                    for user in current:
                        emit("current-follower", **{k: v for k, v in user.items() if k != "picture_url"})
                    summary = dict(count=len(current), mutuals=sum(user["is_following"] for user in current))
                elif action == "following":
                    current = follower_list(loader.context, emit, following=True)
                    for user in current.values():
                        emit("following-user", **{k: v for k, v in user.items() if k != "picture_url"})
                    current = list(current.values())
                    summary = dict(count=len(current))
                else:
                    current = follower_list(loader.context, emit)
                    events, baseline = update_snapshot(actual, current)
                    for user in events:
                        emit("unfollower", **{k: v for k, v in user.items() if k != "picture_url"})
                    count = len(current)
                    current = events
                    summary = dict(count=count, unfollowers=len(events), baseline=baseline)
                if action in ("followers", "current-followers", "following"):
                    emit("listing-ready", **summary)
                    load_profile_pictures(loader.context, current, request["folder"], emit)
                    emit("done", **summary)
                return 0
            if action == "import":
                from app.saved_import import import_saved
                return import_saved(loader, request.get("codes", []), emit)
            if action == "preview":
                from app.saved_media_preview import preview_saved
                preview_saved(loader.context, request, emit)
                return 0
            if action == "follow":
                from app.saved_media_preview import follow_with_saved_account
                follow_with_saved_account(loader.context, request, emit)
                return 0
            if action == "transfer":
                from app.saved_transfer import transfer_saved
                return transfer_saved(loader, request.get("assignments", []),
                                      bool(request.get("remove_original")), emit)
            if action == "list":
                folder = Path(request["folder"])
                pause_file = folder / "pause-list"
                with ThreadPoolExecutor(max_workers=4) as pool:
                    for posts, cursor in saved_pages(loader, request.get("cursor", "")):
                        if pause_file.exists():
                            return 0
                        records = [saved_record(post) for post in posts]
                        images = pool.map(lambda record: thumbnail_bytes(loader.context, record["preview_url"]), records)
                        for record, image in zip(records, images):
                            thumbnail = ""
                            if image:
                                path = folder / f"{record['id']}.png"
                                path.write_bytes(image)
                                thumbnail = str(path)
                            emit("item", id=record["id"], code=record["code"], owner=record["username"],
                                 name=record["name"], date=record["date_uploaded"], link=record["link"],
                                 thumbnail=thumbnail, video=record["video"])
                        emit("page", cursor=cursor)
                        if pause_file.exists():
                            return 0
                return 0

            if action == "export":
                from app.saved_export import export_saved
                def records():
                    for post in iter_saved(loader):
                        yield saved_record(post)
                count, missing = export_saved(
                    records(), Path(request["destination"]), request["format"],
                    lambda url: thumbnail_bytes(loader.context, url),
                    lambda count: emit("progress", current=count, total=0),
                )
                emit("done", action=action, count=count, failures=missing, path=request["destination"])
                return 0

            if action == "remove":
                # Finish pagination before changing the collection.
                ids = ([str(post.mediaid) for post in iter_saved(loader)
                        if str(post.mediaid) not in excluded] if all_items else sorted(selected))
                total = len(ids)
                failures = 0
                for index, media_id in enumerate(ids, 1):
                    try:
                        from app.saved_actions import saved_action_body
                        response = mobile_post_json(loader.context, f"api/v1/media/{media_id}/unsave/",
                                                    saved_action_body(loader.context))
                        if response.get("status") != "ok":
                            raise ValueError("Instagram did not confirm removal.")
                        emit("removed", id=media_id)
                    except Exception as exc:
                        failures += 1
                        emit("warning", text=f"Could not remove {media_id}: {exc}")
                    emit("progress", current=index, total=total)
                emit("done", action=action, count=total - failures, failures=failures)
                return int(failures > 0)

            install_media_organization()
            loader._gplus_section = "saved"
            count = failures = 0
            remaining = set(selected)
            for post in iter_saved(loader):
                media_id = str(post.mediaid)
                if (all_items and media_id in excluded) or (not all_items and media_id not in remaining):
                    continue
                try:
                    loader.download_post(post, target=":saved")
                    count += 1
                except Exception as exc:
                    failures += 1
                    emit("warning", text=f"Could not download {media_id}: {exc}")
                remaining.discard(media_id)
                emit("progress", current=count + failures, total=0 if all_items else len(selected))
                if not all_items and not remaining:
                    break
            failures += len(remaining) if not all_items else 0
            emit("done", action=action, count=count, failures=failures)
            return int(failures > 0)
    except Exception as exc:
        emit("error", text=str(exc))
        return 1

