# Shadow mode for a local MCP gateway

Mirror **ticket attempts** from a trusted host to a read-only observer. Keep the existing authorization and dispatch path in place. The observer never forwards a tool call, records approval, reserves credits or settles a ticket. It runs the same Rattle rules as the SQLite gateway's `dry-run` against a fresh snapshot for each sample.

## Try two tickets

From a source checkout with the native rules built (`python3 build.py`), use a disposable SQLite gateway. Only the initialization step creates a ledger.

```sh
work=$(mktemp -d)
python3 gateway.py --db "$work/pilot.db" init examples/firewall.json
printf '%s\n' '{"ticket":"1","caller":"10"}' '{"ticket":"2","caller":"10"}' \
  | python3 shadow.py --db "$work/pilot.db"
```

Standard output contains one verdict per input line, in order.

```jsonl
{"verdict": "would_deny", "blocked": ["firewall"]}
{"verdict": "would_allow", "blocked": []}
```

A ticket and caller must each be a positive decimal uint64 string with no leading zeroes. The UTF-8 input limit is 1,024 bytes per line including the newline. Extra keys, duplicate keys and malformed input yield `invalid`. Unknown tickets, a mismatched upstream, a missing ledger or rule driver failure yield `unavailable`. Neither is a policy verdict. At EOF stderr receives counts, and the process exits 1 if any samples were invalid or unavailable. Use the same `--upstream` and optional `--profile` as gateway initialization. The binding is checked without starting the upstream.

## Mirror traffic without waiting for the decision

Use the Python observer in a trusted process with a fixed ledger and upstream command. The sample below uses the example gateway's default binding. Derive caller identity from the authenticated host and ticket from the exact operator binding. Never trust a model to describe its own privileges or map arbitrary payloads to a cheaper ticket.

```python
import sys
from pathlib import Path
from shadow import Observer

command = [sys.executable, str(Path("examples/upstream.py").resolve())]
observer = Observer("local/proxy.db", command, report=print, capacity=128)
try:
    # Inside the host's attempt hook. Do not branch on this return value.
    observer.submit(ticket="2", caller="10")
    # Continue with the host's existing checks and dispatch.
finally:
    # Once at service shutdown, outside the hook.
    observer.close()
    print(observer.counts())
```

One background thread processes samples in order. `submit` returns whether the sample was queued. Invalid identifiers and queue overflow increment `invalid` and `dropped` respectively without invoking the sink. Sink exceptions increment `report_errors` without interrupting subsequent observations. Use a time-bounded sink. Shutdown waits for queued work and sink callbacks. Keep both reports and the database private.

## Interpret with care

- A queued sample uses the submission time for expiry checks and the database state at evaluation. Concurrent updates can change the verdict. The CLI uses the time each line is processed.
- Repeating a ticket against an unchanged ledger may return `would_allow` every time. Shadow mode cannot predict cumulative spending, guarantee execution, or measure actual savings. It does not check the audit append or replace ledger verification.
- This is a local SQLite admission preview. PostgreSQL team pause, worker receipts and arbitrary MCP payload inspection are outside its scope. The observer and its queue have no separate formal proof.

Run `python3 -m unittest tests.test_shadow -v` for the read-only, state refresh, error handling and queue pressure tests.
