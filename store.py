"""One immutable manifest and one ordered workflow per SQLite file."""

import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from engine import MAX, POLICY, REQUEST, STATE, admit, finish


def validate(record, fields):
    if type(record) is not dict or set(record) != set(fields):
        raise ValueError("wrong fields")
    if not all(type(v) is int and 0 <= v <= MAX for v in record.values()):
        raise ValueError("expected unsigned 64-bit integers")


def init(path, manifest, proxy=None):
    validate(manifest["policy"], POLICY)
    state = dict.fromkeys(STATE, 0)
    state.update(personal=manifest["personal"], shared=manifest["shared"])
    validate(state, STATE)
    rows = []
    for req in manifest["requests"]:
        validate(req, REQUEST)
        if not req["ticket"]:
            raise ValueError("zero ticket")
        rows.append((str(req["ticket"]), json.dumps(req)))
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE workflow(policy TEXT, state TEXT)")
        db.execute("CREATE TABLE requests(ticket TEXT PRIMARY KEY, payload TEXT)")
        db.execute(
            "INSERT INTO workflow VALUES (?,?)",
            (json.dumps(manifest["policy"]), json.dumps(state)),
        )
        db.executemany("INSERT INTO requests VALUES (?,?)", rows)

        if proxy is not None:
            routes, command = proxy
            db.execute(
                "CREATE TABLE proxy(routes TEXT, command TEXT,initial TEXT,cursor INTEGER)"
            )
            db.execute(
                "INSERT INTO proxy VALUES(?,?,?,0)",
                (json.dumps(routes), json.dumps(command), json.dumps(state)),
            )
            db.execute(
                "CREATE TABLE events(seq INTEGER PRIMARY KEY,kind TEXT,ticket TEXT,detail TEXT,state TEXT)"
            )


@contextmanager
def transaction(path, *, gateway=False):
    with (
        closing(
            sqlite3.connect(
                Path(path).resolve().as_uri() + "?mode=rw", uri=True, timeout=10
            )
        ) as db,
        db,
    ):
        db.execute("BEGIN IMMEDIATE")
        protected = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='proxy'"
        ).fetchone()
        if bool(protected) != gateway:
            raise ValueError("wrong workflow type")
        policy, state = map(json.loads, db.execute("SELECT * FROM workflow").fetchone())
        validate(state, STATE)
        validate(policy, POLICY)
        yield db, policy, state
        validate(state, STATE)
        db.execute("UPDATE workflow SET state=?", (json.dumps(state),))


def request(path, ticket):
    validate({"ticket": ticket}, ["ticket"])
    with transaction(path) as (db, policy, state):
        row = db.execute(
            "SELECT payload FROM requests WHERE ticket=?", (str(ticket),)
        ).fetchone()
        if not row:
            return dict(ticket=str(ticket), allowed=False, blocked=["unknown"])
        req = json.loads(row[0])
        validate(req, REQUEST)
        if req["ticket"] != ticket:
            raise ValueError("ticket mismatch")
        ok, updated, gates = admit(state, policy, req)
        state.update(updated)
        return dict(
            ticket=str(ticket),
            allowed=bool(ok),
            blocked=[k for k, v in gates.items() if not v[-1]],
        )


def settle(path, ticket, success):
    validate({"ticket": ticket}, ["ticket"])
    if type(success) is not bool:
        raise ValueError("expected outcome")
    with transaction(path) as (_, policy, state):
        active, updated = finish(state, ticket, success)
        if not active:
            raise ValueError("no matching pending ticket")
        state.update(updated)
        return state


def recover(path):
    with transaction(path) as (_, policy, state):
        if state["pending"] or state["failures"] < policy["threshold"]:
            raise ValueError("recovery requires an open idle breaker")
        state["failures"] = 0
        return state
