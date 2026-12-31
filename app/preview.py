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


def run_preview_worker() -> int:
    """Read one request from stdin and emit thumbnail events as JSON lines."""
    def emit(event: dict) -> None:
        print(EVENT_PREFIX + json.dumps(event), flush=True)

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
                loader.load_session_from_file(request["username"])
            elif mode == "browser":
                from instaloader.__main__ import import_session
                import_session(request["browser_name"], loader, None)
            if kind in ("highlights", "stories") and not loader.context.is_logged_in:
                raise ValueError("Stories and highlights require a saved session or browser login.")
            seen: set[str] = set()
            for target in targets:
                emit({"type": "status", "text": f"Loading @{target}..."})
                profile = instaloader.Profile.from_username(loader.context, target)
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
        emit({"type": "done", "kind": kind})
        return 0
    except Exception as exc:
        emit({"type": "error", "text": str(exc)})
        return 1
