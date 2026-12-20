"""Repeat the audited load profiles on one disposable database for at least ten minutes."""

import json
import os
import sys
import time
from uuid import uuid4

from tests.load_drill import report


def run(dsn):
    start = time.monotonic()
    samples = []
    while time.monotonic() - start < 600 or len(samples) < 3:
        sample = report(dsn, "soak" + uuid4().hex)
        samples.append(sample)
        print(f"Finished batch {len(samples)}", file=sys.stderr, flush=True)
    return {
        "elapsed_seconds": round(time.monotonic() - start, 2),
        "admissions": sum(x["burst"]["calls"] for x in samples),
        "mixed_grants": sum(x["mixed"]["grants"] for x in samples),
        "misses": [
            [i, key]
            for i, sample in enumerate(samples, 1)
            for key, target in sample["reference_targets"].items()
            if not target["met"]
        ],
        "samples": samples,
    }


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    print(json.dumps(run(os.environ["RATTLE_TEST_DATABASE_URL"])))
