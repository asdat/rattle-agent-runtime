"""Read only the synthetic identities mounted inside the temporary API pod."""

import json
import os
import sys
from pathlib import Path
from urllib.request import Request, urlopen

mode = sys.argv[1]
role = "auditor" if mode == "inspect" else "agent"
users = json.loads(Path(os.environ["RATTLE_IDENTITIES_FILE"]).read_text())
token = next(user["token"] for user in users if user["role"] == role)
name = "daily-reports-v1"
path = "/v1/status" if mode == "inspect" else f"/v1/{name}/admit"
req = Request(
    "http://127.0.0.1:8793" + path,
    data=None if mode == "inspect" else b'{"ticket":"2"}',
    headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
)
with urlopen(req, timeout=10) as response:
    result = json.load(response)
if mode == "inspect":
    row = next(w for w in result["workflows"] if w["name"] == name)
    assert row["phase"] == "pending" and row["spent"] == "25"
    assert row["totals"] == {"grant": 1, "deny": 1} and row["cursor"] == 2
else:
    assert result["allowed"] is (mode == "admit")
