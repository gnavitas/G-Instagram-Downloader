"""Copy Instagram bookmarks between explicitly selected saved sessions."""

from __future__ import annotations

from app.config import list_saved_sessions
from app.highlights import mobile_post_json
from app.saved_actions import saved_action_body, verified_session_username


def transfer_saved(source, assignments, remove_original, emit):
    import instaloader
    from app.saved import iter_saved, selection_ids

    source_name = verified_session_username(source)
    if not source_name or source_name.casefold() != source.context.username.casefold():
        raise ValueError("Could not verify the original account.")
    sessions = {name.casefold(): name for name in list_saved_sessions()}
    groups = {}
    seen = set()
    for entry in assignments:
        media_id = next(iter(selection_ids([entry["id"]])))
        target = str(entry["target"]).strip().casefold()
        if media_id in seen or target not in sessions or target == source_name.casefold():
            raise ValueError("Choose a different saved account for each selected post.")
        seen.add(media_id)
        groups.setdefault(sessions[target], []).append(media_id)
    if not seen:
        raise ValueError("Select at least one post to copy.")

    verified = set()
    removal_failures = 0
    for target, ids in groups.items():
        try:
            with instaloader.Instaloader(quiet=True) as destination:
                destination.load_session_from_file(target)
                actual = verified_session_username(destination)
                if not actual or actual.casefold() != target.casefold():
                    raise ValueError("Destination session could not be verified.")
                attempted = set()
                for media_id in ids:
                    try:
                        response = mobile_post_json(destination.context, f"api/v1/media/{media_id}/save/",
                                                    saved_action_body(destination.context))
                        if response.get("status") != "ok":
                            raise ValueError("Instagram did not confirm the save.")
                        attempted.add(media_id)
                    except Exception as exc:
                        emit("warning", text=f"Could not save {media_id} to @{target}: {exc}")
                # Verify the destination's Saved feed before considering any removal.
                found = set()
                if attempted:
                    for post in iter_saved(destination):
                        media_id = str(post.mediaid)
                        if media_id in attempted:
                            found.add(media_id)
                        if found == attempted:
                            break
                verified.update(found)
                if attempted - found:
                    emit("warning", text=f"Some saves to @{target} could not be verified.")
        except Exception as exc:
            # A failed verification never authorizes removal of this group's posts.
            emit("warning", text=f"Could not verify @{target}: {exc}")
        emit("progress", current=len(verified), total=len(seen))

    removed = 0
    if remove_original:
        for media_id in sorted(verified):
            try:
                response = mobile_post_json(source.context, f"api/v1/media/{media_id}/unsave/",
                                            saved_action_body(source.context))
                if response.get("status") != "ok":
                    raise ValueError("Instagram did not confirm removal.")
                removed += 1
                emit("removed", id=media_id)
            except Exception as exc:
                removal_failures += 1
                emit("warning", text=f"Could not remove original {media_id}: {exc}")
    failures = len(seen - verified) + removal_failures
    emit("done", action="transfer", count=len(verified), removed=removed, failures=failures)
    return int(failures > 0)

