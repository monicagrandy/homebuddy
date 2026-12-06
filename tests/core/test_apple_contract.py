"""The Apple client's decoder fixture must match real collaboration responses."""
import json
import os
from pathlib import Path

FIXTURE = Path(__file__).resolve().parents[2] / "apple/Tests/Fixtures/core.json"


def test_apple_decoder_fixture_matches_api(core):
    profile = core.get("/v1/auth/me").json()
    home = core.post("/v1/households", json={"name": "Our home"}).json()
    hid = home["id"]
    invitation = core.post(f"/v1/households/{hid}/invitations", json={"email": "member@example.com"}).json()
    core.as_user("member")
    assert core.post("/v1/invitations/accept", json={"token": invitation["token"]}).status_code == 200
    core.as_user("owner")
    shared_list = core.post(f"/v1/households/{hid}/lists", json={"name": "Shopping"}).json()
    path = f"/v1/households/{hid}/lists/{shared_list['id']}/items"
    todo = core.post(path, json={"title": "Buy paint", "assignee_user_id": core.users["member"], "due_date": "2026-12-12"}).json()
    core.as_user("member")
    todo = core.patch(f"{path}/{todo['id']}", json={"version": 1, "completed": True}).json()
    core.as_user("owner")
    snapshot = dict(profile=profile, households=core.get("/v1/households").json(),
                    members=core.get(f"/v1/households/{hid}/members").json(),
                    list=shared_list, todo=todo, invitation=invitation)

    def normalize(value):
        if isinstance(value, dict):
            return {key: ("fixture-invitation-token" if key == "token" else
                          "2026-12-05T20:00:00Z" if key.endswith("_at") and val is not None else normalize(val))
                    for key, val in value.items()}
        if isinstance(value, list):
            return [normalize(item) for item in value]
        return value

    rendered = json.dumps(normalize(snapshot), indent=2, sort_keys=True) + "\n"
    if os.getenv("UPDATE_APPLE_FIXTURES") == "1":
        FIXTURE.write_text(rendered)
    assert FIXTURE.read_text() == rendered, "Regenerate with UPDATE_APPLE_FIXTURES=1 pytest tests/core/test_apple_contract.py"
