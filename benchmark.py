"""Serial wall-clock latency and throughput. No external tools or services."""

import argparse
import asyncio
import json
import math
import platform
from pathlib import Path
import resource
import statistics
import sys
import tempfile
from time import perf_counter_ns

from config_io import load
from gateway import authorize, gate, setup
from engine import STATE


def summary(samples):
    ordered = sorted(samples)
    return dict(
        count=len(samples),
        p50_ms=round(statistics.median(ordered), 3),
        p95_ms=round(ordered[math.ceil(0.95 * len(ordered)) - 1], 3),
        calls_per_second=round(1000 / statistics.mean(ordered), 2),
    )


async def measure(n, m):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    base = load("examples/policy.yaml")
    req = base["requests"][0]
    meta = base["routes"]["2"]["context"]
    initial = dict.fromkeys(STATE, 0)
    initial.update(personal=100, shared=50)
    results = {}
    with tempfile.TemporaryDirectory() as work:
        path = Path(work) / "bench.db"
        command = [sys.executable, str(Path("examples/upstream.py").resolve())]
        setup(path, base, command)
        for label in ("allow_rules", "deny_sqlite"):
            durations = []
            for i in range(n + 5):
                start = perf_counter_ns()
                if label == "allow_rules":
                    passed = gate(initial, base["policy"], req, meta, 10, 0, 1)[0]
                else:
                    passed = authorize(path, 2, 11, 1, command)[1] == ["multiagent"]
                elapsed = perf_counter_ns() - start
                if not passed:
                    raise RuntimeError("invalid workload")
                if i >= 5:
                    durations.append(elapsed / 1e6)
            results[label] = summary(durations)
        # One fresh ticket per stage. Include upstream initialization on each call.
        for mode, flags in [("mcp_roundtrip", []), ("mcp_reuse", ["--reuse"])]:
            path = Path(work) / (mode + ".db")
            manifest = load("examples/policy.yaml")
            manifest["policy"]["stages"] = m + 1
            manifest["personal"] = 25 * (m + 1)
            manifest["requests"] = [
                dict(req, ticket=i, stage=i, voter_a=i, voter_b=i)
                for i in range(1, m + 2)
            ]
            manifest["routes"] = {str(i): base["routes"]["2"] for i in range(1, m + 2)}
            setup(path, manifest, command)
            params = StdioServerParameters(
                command=sys.executable,
                args=["gateway.py", "--db", str(path), "serve", "10", *flags],
            )
            durations = []
            async with stdio_client(params) as streams:
                async with ClientSession(*streams) as client:
                    await client.initialize()
                    for ticket in range(1, m + 2):
                        start = perf_counter_ns()
                        r = await client.call_tool(
                            "dispatch_ticket", {"ticket": str(ticket)}
                        )
                        elapsed = perf_counter_ns() - start
                        if r.is_error or not json.loads(r.content[0].text)["success"]:
                            raise RuntimeError("MCP failed")
                        if ticket > 1:
                            durations.append(elapsed / 1e6)
            results[mode] = summary(durations)
    unit = 1024**2 if sys.platform == "darwin" else 1024
    return dict(
        platform=platform.system(),
        machine=platform.machine(),
        python=platform.python_version(),
        results=results,
        driver_peak_mib=round(
            resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / unit, 1
        ),
        largest_child_peak_mib=round(
            resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / unit, 1
        ),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--samples", type=int, default=200)
    p.add_argument("--calls", type=int, default=30)
    a = p.parse_args()
    if min(a.samples, a.calls) < 1:
        p.error("use positive counts")
    print(json.dumps(asyncio.run(measure(a.samples, a.calls)), indent=2))
