"""Run only on the newly created Compose fixture."""

import json
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

users = json.loads(Path("local/pilot/identities.json").read_text())


def call(path, role, body=None):
    token = next(u["token"] for u in users if u["role"] == role)
    req = Request(
        "http://127.0.0.1:8793" + path,
        headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
        },
        data=json.dumps(body).encode() if body else None,
    )
    with urlopen(req, timeout=10) as res:
        return res.read() if path == "/metrics" else json.load(res)


assert len(call("/v1/status", "operator")["workflows"]) == 2
path = "/v1/daily-reports-v1/"
assert call(path + "dry-run", "agent", {"ticket": "2"})["would_allow"]
assert call(path + "admit", "agent", {"ticket": "2"})["allowed"]
assert not call(path + "admit", "agent", {"ticket": "2"})["allowed"]
assert call(path + "unknown", "agent", {"ticket": "2"})["phase"] == "unknown"
assert b'rattle_unknown{workflow="daily-reports-v1"} 1' in call("/metrics", "auditor")
try:
    call("/metrics", "agent")
except HTTPError as exc:
    assert exc.code == 403
else:
    raise AssertionError("role mismatch")
assert (
    call(path + "success", "operator", {"ticket": "2", "cursor": 3})["phase"] == "idle"
)
print("Compose recovery, authorization and metrics passed")
assert call(path + "pause", "operator", {"ticket": "0", "cursor": 4})["kind"] == "pause"
assert b'rattle_paused{workflow="daily-reports-v1"} 1' in call("/metrics", "auditor")
assert "paused" in call(path + "admit", "agent", {"ticket": "5"})["blocked"]
assert (
    call(path + "resume", "operator", {"ticket": "0", "cursor": 6})["kind"] == "resume"
)
print("Compose manual pause and resume passed")
