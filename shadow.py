"""Read-only observation of mirrored SQLite gateway tickets."""

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path
from queue import Full, Queue
from threading import Lock, Thread

from config_io import unique, upstream
from gateway import dry_run
from server import parse_ticket


def observe(path, command, ticket, caller, tick):
    """Report an advisory verdict without returning route data or balances."""
    try:
        ticket_id = parse_ticket(ticket)
        caller_id = parse_ticket(caller)
    except ValueError:
        return {"verdict": "invalid"}
    try:
        preview = dry_run(path, ticket_id, caller_id, tick, command)
    except Exception:
        # A failed observation is neither an allowance nor a policy denial.
        # Database, process and configuration errors can include sensitive data.
        return {"verdict": "unavailable"}
    return {
        "verdict": "would_allow" if preview["would_allow"] else "would_deny",
        "blocked": preview["blocked"],
    }


class Observer:
    """One reader. Producers never wait for the ledger, driver or report sink."""

    def __init__(self, path, command, report, capacity=128):
        if type(capacity) is not int or capacity < 1:
            raise ValueError("capacity must be positive")
        self._path = path
        self._command = list(command)
        self._report = report
        self._queue = Queue(maxsize=capacity)
        self._lock = Lock()
        self._closed = False
        self._counts = Counter()
        self._thread = Thread(target=self._run, daemon=True)
        self._thread.start()

    def submit(self, ticket, caller):
        """Return enqueue status only. Discard excess samples under load."""
        with self._lock:
            if self._closed:
                raise RuntimeError("observer closed")
            try:
                parse_ticket(ticket)
                parse_ticket(caller)
            except ValueError:
                self._counts["invalid"] += 1
                return False
            try:
                self._queue.put_nowait((ticket, caller, int(time.time())))
            except Full:
                self._counts["dropped"] += 1
                return False
            return True

    def _run(self):
        while (item := self._queue.get()) is not None:
            result = observe(self._path, self._command, *item)
            with self._lock:
                self._counts[result["verdict"]] += 1
            try:
                self._report(result)
            except Exception:
                with self._lock:
                    self._counts["report_errors"] += 1

    def counts(self):
        with self._lock:
            return dict(self._counts)

    def close(self):
        """Drain in submission order. Call from the host at shutdown."""
        with self._lock:
            stopping = not self._closed
            self._closed = True
        if stopping:
            self._queue.put(None)
        self._thread.join()


def stream(source, output, path, command):
    """One bounded JSON record per line, including errors, in FIFO order."""
    counts = Counter()
    while line := source.readline(1025):
        try:
            if len(line) > 1024:
                while line and not line.endswith(b"\n"):
                    line = source.readline(1025)
                raise ValueError("long line")
            event = json.loads(line.decode("utf-8"), object_pairs_hook=unique)
            if type(event) is not dict or set(event) != {"ticket", "caller"}:
                raise ValueError("wrong fields")
        except (ValueError, RecursionError):
            result = {"verdict": "invalid"}
        else:
            result = observe(path, command, event["ticket"], event["caller"], int(time.time()))
        counts[result["verdict"]] += 1
        print(json.dumps(result), file=output, flush=True)
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--upstream", type=Path)
    parser.add_argument("--profile")
    args = parser.parse_args()
    if args.profile and not args.upstream:
        parser.error("--profile requires --upstream")
    binding = (
        upstream(args.upstream, args.profile)
        if args.upstream
        else [sys.executable, str(Path(__file__).resolve().parent / "examples/upstream.py")]
    )
    totals = stream(sys.stdin.buffer, sys.stdout, args.db, binding)
    print(json.dumps(totals), file=sys.stderr)
    sys.exit(1 if totals["invalid"] or totals["unavailable"] else 0)
