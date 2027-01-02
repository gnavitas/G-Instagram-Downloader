"""Compare complete follower lists stored locally for each signed-in account."""

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from app.config import default_config_path


def snapshot_path(account):
    if not re.fullmatch(r"[A-Za-z0-9._]+", account):
        raise ValueError("Invalid account name.")
    return default_config_path().parent / "followers" / (account.casefold() + ".json")


def follower_list(context, emit, following=False):
    uid = str(context.user_id or "")
    if not uid.isdigit():
        raise ValueError("Could not identify the signed-in account.")
    profile = context.get_iphone_json(f"api/v1/users/{uid}/info/", {}).get("user") or {}
    expected = profile.get("following_count" if following else "follower_count")
    relation = "following" if following else "followers"
    if not isinstance(expected, int):
        raise ValueError(f"Could not verify the {relation} count. Snapshot was not updated.")
    users, cursors = {}, set()
    cursor = ""
    rank = str(uuid4())
    while True:
        if cursor in cursors:
            raise ValueError("Instagram repeated a follower page. Try again later.")
        cursors.add(cursor)
        params = dict(count=200, rank_token=rank, search_surface="follow_list_page",
                      query="", enable_groups="true")
        if cursor:
            params["max_id"] = cursor
        page = context.get_iphone_json(f"api/v1/friendships/{uid}/{relation}/", params)
        if not isinstance(page.get("users"), list):
            raise ValueError("Instagram did not return a follower list.")
        for user in page["users"]:
            key = str(user.get("pk") or user.get("id") or "")
            if not key.isdigit() or not user.get("username"):
                raise ValueError("Instagram returned an incomplete follower entry.")
            users[key] = dict(id=key, username=user["username"])
            if user.get("profile_pic_url"):
                users[key]["picture_url"] = user["profile_pic_url"]
        emit("progress", count=len(users))
        cursor = page.get("next_max_id") or ""
        if not cursor:
            if page.get("more_available"):
                raise ValueError("Instagram returned an incomplete follower list.")
            break
    if isinstance(expected, int) and len(users) < expected:
        raise ValueError(f"Instagram returned {len(users)} of {expected} {relation}. Snapshot was not updated.")
    return users


def update_snapshot(account, current):
    path = snapshot_path(account)
    previous = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    now = datetime.now(timezone.utc).isoformat()
    events = dict(previous.get("unfollowed", {})) if previous else {}
    if previous:
        for key, user in previous["followers"].items():
            if key not in current:
                events.setdefault(key, dict(user, detected=now))
    for key in current:
        events.pop(key, None)
    def without_urls(users):
        return {key: {field: value for field, value in user.items() if field != "picture_url"}
                for key, user in users.items()}
    data = dict(followers=without_urls(current), unfollowed=without_urls(events), checked=now)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2), encoding="utf-8")
    temporary.replace(path)
    return list(events.values()), previous is None


def current_followers(context, emit):
    followers = follower_list(context, emit)
    following = follower_list(context, emit, following=True)
    return [dict(user, is_following=uid in following) for uid, user in followers.items()]


def load_profile_pictures(context, users, folder, emit):
    from concurrent.futures import ThreadPoolExecutor, as_completed
    from io import BytesIO
    from PIL import Image, ImageOps

    folder = Path(folder)

    def download(user):
        uid = str(user.get("id", ""))
        if not uid.isdigit():
            return None
        path = folder / f"avatar-{uid}.png"
        if path.is_file():
            return uid, str(path)
        try:
            url = user.get("picture_url")
            def save_picture(picture_url):
                with context.get_raw(picture_url) as response:
                    with Image.open(BytesIO(response.content)) as image:
                        ImageOps.fit(image.convert("RGB"), (40, 40)).save(path, "PNG")
            if url:
                try:
                    save_picture(url)
                    return uid, str(path)
                except Exception:
                    pass
            profile = context.get_iphone_json(f"api/v1/users/{uid}/info/", {}).get("user") or {}
            url = profile.get("profile_pic_url")
            if not url:
                return None
            save_picture(url)
            return uid, str(path)
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [pool.submit(download, user) for user in users]
        for index, future in enumerate(as_completed(futures), 1):
            if (folder / "stop-avatars").exists():
                for pending in futures:
                    pending.cancel()
                break
            result = future.result()
            if result:
                emit("avatar", id=result[0], path=result[1])
            if index % 20 == 0 or index == len(futures):
                emit("avatar-progress", count=index, total=len(futures))


def change_relationship(context, uid, action, allow_existing=False):
    from app.highlights import mobile_post_json
    from app.saved_actions import saved_action_body

    uid = str(uid)
    if action not in ("follow", "unfollow") or not uid.isdigit():
        raise ValueError("Invalid relationship action.")
    if uid == str(context.user_id):
        raise ValueError("Cannot change your own relationship.")
    status = context.get_iphone_json(f"api/v1/friendships/show/{uid}/", {})
    if action == "unfollow" and not status.get("following"):
        raise ValueError("This account is not following the user.")
    if action == "follow" and status.get("following") and allow_existing:
        return "following"
    if action == "follow" and status.get("outgoing_request") and allow_existing:
        return "requested"
    if action == "follow" and (status.get("following") or status.get("outgoing_request")):
        raise ValueError("Already following or requested.")
    endpoint = "create" if action == "follow" else "destroy"
    body = saved_action_body(context, user_id=uid, container_module="profile")
    result = mobile_post_json(context, f"api/v1/friendships/{endpoint}/{uid}/", body)
    relationship = result.get("friendship_status") or {}
    if result.get("status") != "ok":
        raise ValueError("Instagram did not confirm the change.")
    if action == "unfollow" and relationship.get("following") is False:
        return "unfollowed"
    if action == "follow":
        if relationship.get("following") is True:
            return "following"
        if relationship.get("outgoing_request") is True:
            return "requested"
    raise ValueError("Instagram did not confirm the change.")


def change_relationships(context, ids, action, emit):
    if action not in ("follow", "unfollow") or not ids or any(not str(uid).isdigit() for uid in ids):
        raise ValueError("Invalid relationship action.")
    successes = 0
    for index, uid in enumerate(dict.fromkeys(map(str, ids)), 1):
        try:
            change_relationship(context, uid, action)
            successes += 1
            emit("relationship-changed", id=uid, action=action)
        except Exception as exc:
            emit("warning", text=f"{uid}: {exc}")
        emit("progress", count=index)
    emit("done", count=successes, failures=len(set(map(str, ids))) - successes)


def move_relationships(source, destination, ids, emit):
    if not ids or any(not str(uid).isdigit() for uid in ids):
        raise ValueError("Invalid selection.")
    if str(source.user_id) == str(destination.user_id):
        raise ValueError("Choose a different destination account.")
    moved = pending = 0
    unique = list(dict.fromkeys(map(str, ids)))
    for index, uid in enumerate(unique, 1):
        try:
            status = source.get_iphone_json(f"api/v1/friendships/show/{uid}/", {})
            if not status.get("following"):
                raise ValueError("Source account is no longer following this user.")
            state = change_relationship(destination, uid, "follow", allow_existing=True)
            if state == "requested":
                pending += 1
                emit("warning", text=f"{uid}: Follow request pending. Source remains following.")
            else:
                change_relationship(source, uid, "unfollow")
                moved += 1
                emit("relationship-changed", id=uid, action="unfollow")
        except Exception as exc:
            emit("warning", text=f"{uid}: {exc}")
        emit("progress", count=index)
    emit("done", count=moved, pending=pending, failures=len(unique) - moved - pending)
