"""Form fields for Instagram's saved-media actions."""

import json
import uuid


def verified_session_username(loader):
    """Prefer the authenticated mobile identity endpoint used by Saved."""
    get_mobile = getattr(loader.context, "get_iphone_json", None)
    if get_mobile:
        try:
            data = get_mobile("api/v1/accounts/current_user/", {"edit": "true"})
            username = (data.get("user") or {}).get("username")
            if username:
                return username
        except Exception:
            pass
    return loader.test_login()


def saved_action_data(context):
    device_id = getattr(context, "_gplus_action_uuid", None)
    if not device_id:
        device_id = str(uuid.uuid4())
        context._gplus_action_uuid = device_id
    data = {"module_name": "feed_timeline", "radio_type": "wifi-none", "_uuid": device_id}
    user_id = getattr(context, "user_id", None)
    if user_id:
        data["_uid"] = str(user_id)
    session = getattr(context, "_session", None)
    if session is not None:
        csrf = session.cookies.get_dict().get("csrftoken")
        if csrf:
            data["_csrftoken"] = csrf
    return data


def saved_action_body(context, **fields):
    """Encode the mobile action form as Instagram's signed_body field."""
    data = saved_action_data(context)
    data.update(fields)
    return {"signed_body": "SIGNATURE." + json.dumps(data, separators=(",", ":"))}
