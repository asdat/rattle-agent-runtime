# A lost inventory reservation reply

A warehouse has 100 units. A trusted operator binds ticket 2 to a request for three units under a fresh idempotency key. The [real local gateway](../gateway.py) debits 25 synthetic credits and calls a [disposable provider](../tests/pilot_provider.py) over Streamable HTTP. We stop the provider abruptly inside the tool. Both crashes close the connection without a reply. The gateway reports an unknown outcome and prohibits retry in either case.

The harness retains the loopback listening socket so a new provider process can serve the same URL with its original SQLite database. The accepted connection dies with the first provider. A separate operator process reads the immutable request and endpoint from the gateway ledger, then asks the restarted provider for status over MCP. It never uses the provider database as its source of evidence.

| Disconnect | Provider status | Operator action | Final ledger events | Units reserved |
| --- | --- | --- | --- | ---: |
| Before the reservation transaction | Unknown | Leave pending | Grant, deny | 0 |
| After commit and before the reply | Matching key, quantity and reserved status | Record success with the provider reference | Grant, success, deny | 3 |

The last denial in each sequence is a forced replay by the test. The pending case stays blocked despite an empty provider database. The harness independently inspects committed provider writes for verification. A separate direct probe after successful settlement repeats the same key and quantity and expects the same receipt. Reusing the key with a different quantity must yield a tool error. The final count must still be one reservation.

## Run locally

From the repository root in an isolated Python 3.12 environment on macOS or Linux with Rust 1.92.0 installed, run the following.

```sh
python -m pip install mcp==2.4.0 PyYAML==6.0.5 uvicorn==0.58.0
python build.py
python -m tests.pilot
```

[GitHub Actions](../.github/workflows/pilot.yml) uploads the JSON summaries as `reservation-recovery`. The expected key conflict can appear in the provider log. Both scenarios use temporary files and loopback only. No account or model key is required.

This two-case drill checks process recovery on one host. It does not measure storage loss, partition tolerance across machines, authentication, live warehouse behavior or human operator response. The operator is scripted and has the same OS identity as the harness. Provider idempotency and authoritative reads must be evaluated separately for any production integration.
