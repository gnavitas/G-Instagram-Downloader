"""Fetch authenticated previews for a saved post or its carousel."""

from io import BytesIO
from pathlib import Path


def follow_post_owner(context, request, emit, destination_context=None):
    from app.highlights import mobile_post_json
    from app.saved import selection_ids
    from app.saved_actions import saved_action_body

    media_id = next(iter(selection_ids([request["id"]])))
    data = context.get_iphone_json(f"api/v1/media/{media_id}/info/", {})
    items = data.get("items") or []
    user = (items[0].get("user") or {}) if items else {}
    user_id = user.get("pk") or user.get("id")
    username = user.get("username") or ""
    if not user_id or not username or not str(user_id).isdigit():
        raise ValueError("Could not identify the post owner.")
    if username.casefold() != str(request.get("owner", "")).casefold():
        raise ValueError("The post owner changed. Reopen the preview to follow.")
    actor = destination_context if destination_context is not None else context
    if username.casefold() == (actor.username or "").casefold():
        raise ValueError("You cannot follow the signed-in account.")
    body = saved_action_body(actor, user_id=str(user_id), container_module="profile",
                             include_follow_friction_check="1")
    result = mobile_post_json(actor, f"api/v1/friendships/create/{user_id}/", body)
    if result.get("status") != "ok":
        raise ValueError("Instagram did not confirm the follow.")
    friendship = result.get("friendship_status") or {}
    state = "requested" if friendship.get("outgoing_request") else "following" if friendship.get("following") else "sent"
    emit("follow-result", username=username, state=state)


def follow_with_saved_account(source, request, emit):
    import instaloader
    from app.config import list_saved_sessions
    from app.saved_actions import verified_session_username

    target = str(request.get("follow_account", "")).casefold()
    sessions = {name.casefold(): name for name in list_saved_sessions()}
    if target not in sessions:
        raise ValueError("Choose a saved destination account to follow from.")
    with instaloader.Instaloader(quiet=True) as destination:
        destination.load_session_from_file(sessions[target])
        actual = verified_session_username(destination)
        if not actual or actual.casefold() != target:
            raise ValueError("Destination session could not be verified.")
        follow_post_owner(source, request, emit, destination.context)


def preview_saved(context, request, emit):
    from PIL import Image
    from app.saved import selection_ids

    media_id = next(iter(selection_ids([request["id"]])))
    data = context.get_iphone_json(f"api/v1/media/{media_id}/info/", {})
    items = data.get("items") or []
    if not items:
        raise ValueError("This post is unavailable to the signed-in account.")
    media = items[0]
    slides = media.get("carousel_media") or [media]
    folder = Path(request["folder"])
    for index, slide in enumerate(slides):
        candidates = (slide.get("image_versions2") or {}).get("candidates") or []
        versions = slide.get("video_versions") or []
        stream_url = versions[0].get("url", "") if versions else ""
        emit("preview-item", index=index, picture="", video=slide.get("media_type") == 2,
             stream_url=stream_url)
        picture = ""
        if candidates and candidates[0].get("url"):
            try:
                with context.get_raw(candidates[0]["url"]) as response:
                    with Image.open(BytesIO(response.content)) as image:
                        image.thumbnail((720, 720))
                        path = folder / f"preview-{media_id}-{index}.png"
                        image.convert("RGB").save(path, "PNG")
                        picture = str(path)
            except Exception:
                pass
        if picture:
            emit("preview-picture", index=index, picture=picture)
    emit("done", action="preview", count=len(slides), failures=0)
