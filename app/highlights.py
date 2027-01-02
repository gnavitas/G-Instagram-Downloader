"""Read highlights through Instaloader's authenticated mobile JSON client."""

from __future__ import annotations


def mobile_post_json(context, path: str, data: dict) -> dict:
    """Use Instaloader's mobile authentication and rate handling for a POST."""
    original = context.get_json
    had_override = "get_json" in vars(context)
    def post_json(*args, **kwargs):
        kwargs["use_post"] = True
        return original(*args, **kwargs)
    context.get_json = post_json
    try:
        return context.get_iphone_json(path, data)
    finally:
        if had_override:
            context.get_json = original
        else:
            del context.get_json


def story_node_from_mobile(item: dict) -> dict:
    """Convert a mobile media item to the fields expected by StoryItem."""
    candidates = item.get("image_versions2", {}).get("candidates", [])
    if not candidates or not candidates[0].get("url"):
        raise ValueError("Highlight item has no image URL.")
    video = item.get("media_type") == 2
    node = {
        "id": str(item["pk"]),
        "__typename": "GraphStoryVideo" if video else "GraphStoryImage",
        "display_resources": [{"src": c["url"]} for c in candidates if c.get("url")],
        "taken_at_timestamp": item["taken_at"],
        "expiring_at_timestamp": item.get("expiring_at", 0),
        "is_video": video,
        "iphone_struct": item,
    }
    if video:
        node["video_resources"] = [
            {"src": v["url"], "config_width": v.get("width", 0), "config_height": v.get("height", 0)}
            for v in item.get("video_versions", []) if v.get("url")
        ]
    return node


def install_highlight_support() -> None:
    from instaloader import Instaloader, Post, Profile, Story
    from instaloader.exceptions import BadResponseException, LoginRequiredException
    from instaloader.structures import Highlight

    if getattr(Instaloader, "_gplus_highlights", False):
        return
    Instaloader._gplus_highlights = True

    def get_highlights(self, user):
        if not self.context.is_logged_in:
            raise LoginRequiredException("Highlights require an Instagram login.")
        userid = user if isinstance(user, int) else user.userid
        profile = user if isinstance(user, Profile) else None
        data = self.context.get_iphone_json(
            path=f"api/v1/highlights/{userid}/highlights_tray/", params={}
        )
        if not isinstance(data.get("tray"), list):
            raise BadResponseException("Instagram did not return a highlights tray. Check your login and access.")
        for entry in data["tray"]:
            cover = entry.get("cover_media") or {}
            url = (cover.get("cropped_image_version") or {}).get("url") or cover.get("thumbnail_src", "")
            node = {
                "id": str(entry["id"]).removeprefix("highlight:"),
                "title": entry.get("title", ""),
                "cover_media": {"thumbnail_src": url},
                "cover_media_cropped_thumbnail": {"url": url},
                "owner": {"id": str(userid), "username": (entry.get("user") or {}).get("username", "")},
            }
            yield Highlight(self.context, node, profile)

    def fetch_items(self):
        if self._items is not None:
            return
        key = f"highlight:{self.unique_id}"
        data = self._context.get_iphone_json(
            path=f"api/v1/feed/reels_media/?reel_ids={key}", params={}
        )
        reel = (data.get("reels") or {}).get(key)
        if not isinstance(reel, dict) or not isinstance(reel.get("items"), list):
            raise BadResponseException("Instagram did not return highlight items. Check your login and access.")
        self._iphone_struct_ = reel
        self._items = [story_node_from_mobile(item) for item in reel["items"]]

    Instaloader.get_highlights = get_highlights
    Highlight._fetch_items = fetch_items

    original_cover = Instaloader.download_highlight_cover

    def download_cover(self, highlight, target):
        from instaloader.exceptions import InstaloaderException
        if not highlight.cover_url:
            return
        try:
            return original_cover(self, highlight, target)
        except InstaloaderException as exc:
            self.context.error(f"Could not download highlight cover: {exc}", repeat_at_end=False)

    Instaloader.download_highlight_cover = download_cover

    original_stories = Instaloader.get_stories

    def get_stories(self, userids=None):
        if not userids:
            yield from original_stories(self, userids)
            return
        if not self.context.is_logged_in:
            raise LoginRequiredException("Stories require an Instagram login.")
        ids = [str(u if isinstance(u, int) else u.userid) for u in userids]
        for start in range(0, len(ids), 50):
            chunk = ids[start:start + 50]
            data = self.context.get_iphone_json(
                path="api/v1/feed/reels_media/", params={"reel_ids": ",".join(chunk)}
            )
            reels = data.get("reels")
            if not isinstance(reels, dict):
                raise BadResponseException("Instagram did not return stories. Check your login and access.")
            for uid in chunk:
                reel = reels.get(uid)
                if not reel:
                    continue
                user = reel.get("user") or {}
                node = dict(reel, user=dict(user, id=str(user.get("pk") or uid)))
                node["items"] = [story_node_from_mobile(item) for item in reel.get("items", [])]
                story = Story(self.context, node)
                story._iphone_struct_ = reel
                yield story

    Instaloader.get_stories = get_stories

    original_reels = Profile.get_reels

    def iter_reels(self):
        if not self._context.is_logged_in:
            yield from original_reels(self)
            return
        cursor = None
        seen = set()
        while True:
            params = {"target_user_id": str(self.userid), "page_size": "12", "include_feed_video": "true"}
            if cursor:
                params["max_id"] = cursor
            data = mobile_post_json(self._context, "api/v1/clips/user/", params)
            items = data.get("items")
            if not isinstance(items, list):
                raise BadResponseException("Instagram did not return reels. Check your login and access.")
            for entry in items:
                media = entry.get("media") or entry
                code = media.get("code")
                if code and code not in seen:
                    seen.add(code)
                    yield Post.from_iphone_struct(self._context, media)
            paging = data.get("paging_info") or {}
            next_cursor = paging.get("max_id") or data.get("next_max_id")
            if not next_cursor or next_cursor == cursor or paging.get("more_available") is False:
                break
            cursor = next_cursor

    class ReelIterator:
        """Provide the first-item attribute used by Instaloader's latest stamps."""
        def __init__(self, items):
            self.items = iter(items)
            self.first_item = None

        def __iter__(self):
            return self

        def __next__(self):
            item = next(self.items)
            if self.first_item is None:
                self.first_item = item
            return item

    def get_reels(self):
        return ReelIterator(iter_reels(self))

    Profile.get_reels = get_reels
