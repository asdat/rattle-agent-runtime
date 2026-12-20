"""Generate a private, local Compose configuration without displaying credentials."""

import json
import os
import secrets
from pathlib import Path

os.umask(0o077)
folder = Path("local/pilot")
folder.mkdir(exist_ok=True, parents=True)
if folder.is_symlink() or folder.stat().st_mode & 0o077:
    raise SystemExit("Require a private local/pilot directory")
if os.getuid() == 0:
    raise SystemExit("Run as the non-root owner of this checkout")
users = [
    dict(role=r, caller=str(i), token=secrets.token_urlsafe(32))
    for i, r in enumerate(["agent", "operator", "auditor"], 10)
]
names = [folder / "identities.json", folder / "compose.env"]
if any(p.exists() for p in names):
    raise SystemExit("Configuration already exists. Keep existing keys.")
with names[0].open("x") as f:
    json.dump(users, f, indent=2)
with names[1].open("x") as f:
    f.write(
        f"PILOT_UID={os.getuid()}\nPILOT_GID={os.getgid()}\nDB_ADMIN={secrets.token_hex(32)}\nDB_APP={secrets.token_hex(32)}\n"
    )
print("Created private local/pilot files. Keep them out of source control.")
