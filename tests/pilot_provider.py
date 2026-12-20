"""Loopback-only stock reservation service for the synthetic recovery drill."""

import json
import os
import sqlite3
import sys
from contextlib import closing

import uvicorn
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError


def serve(dbfile, fd, fault):
    app = MCPServer("Disposable warehouse")
    with closing(sqlite3.connect(dbfile)) as db, db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS bookings (id TEXT PRIMARY KEY, quantity INTEGER NOT NULL)"
        )
        db.execute("CREATE TABLE IF NOT EXISTS attempts (id TEXT NOT NULL)")

    @app.tool()
    def reserve(key: str, quantity: int) -> str:
        if fault == "before":
            os._exit(71)  # Lose the HTTP connection before committing.
        if not 1 <= quantity <= 100:
            raise ToolError("Invalid quantity")
        with closing(sqlite3.connect(dbfile)) as db, db:
            db.execute("INSERT INTO attempts VALUES (?)", (key,))
            row = db.execute(
                "SELECT quantity FROM bookings WHERE id=?", (key,)
            ).fetchone()
            if row:
                if row[0] != quantity:
                    raise ToolError("Key already bound to another quantity")
            else:
                used = db.execute(
                    "SELECT coalesce(sum(quantity),0) FROM bookings"
                ).fetchone()[0]
                if used + quantity > 100:
                    raise ToolError("Insufficient stock")
                db.execute("INSERT INTO bookings VALUES (?,?)", (key, quantity))
        if fault == "after":
            os._exit(72)  # Acknowledgment never crosses the socket.
        return key

    @app.tool()
    def lookup(key: str) -> str:
        with closing(sqlite3.connect(dbfile)) as db:
            row = db.execute(
                "SELECT quantity FROM bookings WHERE id=?", (key,)
            ).fetchone()
        return json.dumps(
            {"key": key, "quantity": row[0], "status": "reserved"}
            if row
            else {"status": "unknown"}
        )

    uvicorn.run(
        app.streamable_http_app(stateless_http=True, json_response=True),
        fd=int(fd),
        log_level="error",
        access_log=False,
    )


if __name__ == "__main__":
    serve(*sys.argv[1:])
