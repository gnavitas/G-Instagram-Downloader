"""Isolated Instagram thumbnail discovery for the media picker."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

EVENT_PREFIX = "GPLUS_PREVIEW "
MEDIA_KINDS = ("posts", "highlights", "stories", "reels")


def preview_profiles(targets: list[str]) -> bool:
    return bool(targets) and all(re.fullmatch(r"[A-Za-z0-9._]+", t) for t in targets)


def friendly_preview_error(text: str) -> str:
    normalized = str(text or "").casefold()
    if "302 found" in normalized and "accounts/login" in normalized:
        return ("Instagram redirected to its login page (HTTP 302), so it did not accept the selected session. "
                "In Account, select this session and click Login Session to verify it; refresh or re-import "
                "the session if verification fails.")
    if "redirected to login page" in normalized:
        return ("Instagram redirected to its login page, so it did not accept the selected session. "
                "Verify or refresh the session in Account, then try again.")
    if "401 unauthorized" in normalized or "please wait a few minutes" in normalized:
        return "Instagram temporarily rate-limited this request. Wait a few minutes before trying again."
    return str(text or "Unknown error")


def iter_preview_items(loader, profile, kind: str, limit: int):
    from itertools import islice

    if kind == "posts":
        yield from ((item, "") for item in islice(profile.get_posts(), limit))
    elif kind == "reels":
        yield from ((item, "") for item in islice(profile.get_reels(), limit))
    elif kind == "stories":
        items = (item for story in loader.get_stories([profile.userid]) for item in story.get_items())
        yield from ((item, "") for item in islice(items, limit))
    elif kind == "highlights":
        items = ((item, highlight.title) for highlight in loader.get_highlights(profile)
                 for item in highlight.get_items())
        yield from islice(items, limit)
    else:
        raise ValueError("Unknown media category.")


def find_media_item(loader, profile, kind: str, code: str, group: str = ""):
    """Resolve a visible media item and its containing post/highlight."""
    import instaloader

    if kind in ("posts", "reels"):
        return instaloader.Post.from_shortcode(loader.context, code), None
    if kind == "stories":
        for story in loader.get_stories([profile.userid]):
            for item in story.get_items():
                if item.shortcode == code or str(item.mediaid) == code:
                    return item, None
        raise ValueError("This story is no longer available.")
    if kind == "highlights":
        for highlight in loader.get_highlights(profile):
            if group and highlight.title != group:
                continue
            for item in highlight.get_items():
                if item.shortcode == code or str(item.mediaid) == code:
                    return item, highlight
        raise ValueError("This highlight item is no longer available.")
    raise ValueError("Unknown media category.")


def post_parts(post):
    """Return image thumbnail URLs and video stream URLs for a post or carousel."""
    if post.typename == "GraphSidecar":
        nodes = list(post.get_sidecar_nodes())
        return [(node.display_url, bool(node.is_video), node.video_url or "") for node in nodes]
    return [(post.url, bool(post.is_video), post.video_url or "")]


def run_media_detail(loader, profile, request, folder, emit):
    from io import BytesIO
    from PIL import Image

    kind = request["kind"]
    item, highlight = find_media_item(loader, profile, kind, request["code"], request.get("group", ""))
    if kind in ("posts", "reels"):
        parts = post_parts(item)
    else:
        parts = [(item.url, bool(item.is_video), item.video_url or "")]
    for index, (picture_url, is_video, stream_url) in enumerate(parts):
        picture = ""
        try:
            with loader.context.get_raw(picture_url) as response:
                with Image.open(BytesIO(response.content)) as source:
                    source.thumbnail((1000, 1000))
                    path = folder / f"detail-{request['code']}-{index}.jpg"
                    source.convert("RGB").save(path, "JPEG", quality=92)
                    picture = str(path)
        except Exception:
            pass
        emit({"type": "media-part", "index": index, "total": len(parts), "picture": picture,
              "video": is_video, "stream_url": stream_url, "group": highlight.title if highlight else ""})
    emit({"type": "done", "count": len(parts)})


def run_media_download(loader, profile, request, emit):
    import os
    from pathlib import Path
    from urllib.parse import urlparse

    from app.organization import install_media_organization, safe_folder_name

    kind = request["kind"]
    item, highlight = find_media_item(loader, profile, kind, request["code"], request.get("group", ""))
    output = Path(request.get("output_dir") or request["folder"]).expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    os.chdir(output)
    install_media_organization()
    scope = request.get("scope", "item")

    if scope == "whole":
        if kind in ("posts", "reels"):
            if kind == "reels":
                loader._gplus_section = "reel"
            loader.download_post(item, target=profile.username)
        elif kind == "highlights":
            loader._gplus_section = "highlight"
            for story_item in highlight.get_items():
                loader.download_storyitem(story_item, target=highlight.title)
        elif kind == "stories":
            for story in loader.get_stories([profile.userid]):
                for story_item in story.get_items():
                    loader.download_storyitem(story_item, target=profile.username)
        emit("download-result", text=f"Downloaded whole {kind[:-1] if kind.endswith('s') else kind}.")
        return

    if kind in ("stories", "highlights"):
        if kind == "highlights":
            loader._gplus_section = "highlight"
            loader.download_storyitem(item, target=highlight.title)
        else:
            loader.download_storyitem(item, target=profile.username)
        emit("download-result", text=f"Downloaded {kind[:-1]} item.")
        return

    parts = post_parts(item)
    index = int(request.get("index", 0))
    if index < 0 or index >= len(parts):
        raise ValueError("The selected media item is no longer available.")
    picture_url, is_video, stream_url = parts[index]
    url = stream_url if is_video else picture_url
    if not url:
        raise ValueError("The selected media has no downloadable URL.")
    section = "Reels" if kind == "reels" else "Posts"
    user_folder = safe_folder_name(profile.username)
    directory = output / user_folder / section
    directory.mkdir(parents=True, exist_ok=True)
    stamp = item.date_utc.strftime("%Y-%m-%d_%H-%M-%S")
    suffix = Path(urlparse(url).path).suffix or (".mp4" if is_video else ".jpg")
    filename = f"{profile.username}-{stamp}-{kind[:-1]}-{item.shortcode}-item{index + 1}{suffix}"
    with loader.context.get_raw(url) as response:
        (directory / filename).write_bytes(response.content)
    emit("download-result", text=f"Downloaded item to {section}.")


def run_preview_worker() -> int:
    """Read one request from stdin and emit thumbnail events as JSON lines."""
    def emit(event: dict) -> None:
        try:
            print(EVENT_PREFIX + json.dumps(event), flush=True)
        except OSError:
            # The UI may close while Instagram is still responding.
            pass

    request = {}
    try:
        import instaloader
        from PIL import Image
        from io import BytesIO
        from app.highlights import install_highlight_support

        install_highlight_support()

        request = json.loads(sys.stdin.readline())
        targets = request["targets"]
        if not preview_profiles(targets):
            raise ValueError("Photo selection requires profile names or profile URLs.")
        limit = int(request.get("count") or 30)
        kind = request.get("kind", "posts")
        if kind not in MEDIA_KINDS:
            raise ValueError("Unknown media category.")
        if limit < 1:
            raise ValueError("The post limit must be positive.")
        folder = Path(request["folder"])
        post_filter = None
        if request.get("post_filter"):
            from instaloader.__main__ import filterstr_to_filterfunc
            post_filter = filterstr_to_filterfunc(request["post_filter"], instaloader.Post)
        with instaloader.Instaloader(quiet=True) as loader:
            mode = request.get("login_mode", "none")
            if mode == "session":
                selected_user = request["username"].strip()
                loader.load_session_from_file(selected_user)
                action = request.get("action", "list")
                if action not in ("media-detail", "media-download"):
                    actual_user = loader.test_login()
                    if not actual_user:
                        raise ValueError(f"Saved session @{selected_user} was not accepted by Instagram. Verify or re-import it.")
                    if actual_user.casefold() != selected_user.casefold():
                        raise ValueError(f"Selected session is for @{actual_user}, not @{selected_user}.")
                    emit({"type": "status", "text": f"Session verified: @{actual_user}. Loading profile..."})
            elif mode == "browser":
                from instaloader.__main__ import import_session
                import_session(request["browser_name"], loader, None)
            if kind in ("highlights", "stories") and not loader.context.is_logged_in:
                raise ValueError("Stories and highlights require a saved session or browser login.")
            if kind in ("highlights", "stories"):
                # Use Instaloader's GraphQL story metadata instead of the iPhone
                # reels endpoint, which Instagram may reject with HTTP 400.
                loader.context.iphone_support = False
            seen: set[str] = set()
            for target in targets:
                emit({"type": "status", "text": f"Loading @{target}..."})
                action = request.get("action", "list")
                if action == "media-detail":
                    profile = None if kind in ("posts", "reels") else instaloader.Profile.from_username(loader.context, target)
                    run_media_detail(loader, profile, request, folder, emit)
                    return 0
                profile = instaloader.Profile.from_username(loader.context, target)
                if action == "media-download":
                    run_media_download(loader, profile, request, emit)
                    return 0
                if request.get("profile_only"):
                    emit({
                        "type": "profile",
                        "username": profile.username,
                        "full_name": profile.full_name,
                        "biography": profile.biography,
                        "followers": profile.followers,
                        "followees": profile.followees,
                        "posts": profile.mediacount,
                        "is_private": profile.is_private,
                        "is_verified": profile.is_verified,
                    })
                    try:
                        avatar_path = folder / f"{profile.username}-profile.jpg"
                        with loader.context.get_raw(profile.profile_pic_url) as response:
                            avatar_path.write_bytes(response.content)
                        emit({"type": "profile-avatar", "avatar": str(avatar_path)})
                    except Exception:
                        pass
                    continue
                for post, group in iter_preview_items(loader, profile, kind, limit):
                    if post.shortcode in seen or (post_filter and kind in ("posts", "reels") and not post_filter(post)):
                        continue
                    seen.add(post.shortcode)
                    path = folder / f"{post.shortcode}.jpg"
                    thumbnail = ""
                    try:
                        url = next(post.get_sidecar_nodes()).display_url if post.typename == "GraphSidecar" else post.url
                        with loader.context.get_raw(url) as response:
                            with Image.open(BytesIO(response.content)) as image:
                                image.thumbnail((160, 120))
                                image.convert("RGB").save(path, "JPEG")
                        thumbnail = str(path)
                    except Exception:
                        # Keep the post selectable even if its thumbnail fails.
                        pass
                    emit({"type": "item", "code": post.shortcode, "profile": target,
                          "thumbnail": thumbnail, "carousel": post.typename == "GraphSidecar",
                          "video": post.is_video, "group": group})
        emit({"type": "done", "kind": kind, "count": len(seen)})
        return 0
    except Exception as exc:
        message = str(exc)
        logged_out = "user_has_logged_out" in message.casefold()
        account = request.get("username", "")
        emit({"type": "error", "text": message, "logged_out": logged_out,
              "account": account})
        return 1
