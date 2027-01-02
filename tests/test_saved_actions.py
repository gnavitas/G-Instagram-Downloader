import json
from types import SimpleNamespace

from app.saved_actions import saved_action_body, verified_session_username


def test_saved_action_uses_mobile_form():
    context = SimpleNamespace(user_id="123")
    body = saved_action_body(context)
    assert body["signed_body"].startswith("SIGNATURE.")
    fields = json.loads(body["signed_body"].split(".", 1)[1])
    assert fields["module_name"] == "feed_timeline"
    assert fields["_uid"] == "123"
    assert fields["_uuid"] == json.loads(saved_action_body(context)["signed_body"].split(".", 1)[1])["_uuid"]


def test_session_verification_prefers_mobile_identity():
    context = SimpleNamespace(get_iphone_json=lambda *args: {"user": {"username": "destination"}})
    loader = SimpleNamespace(context=context, test_login=lambda: None)
    assert verified_session_username(loader) == "destination"
