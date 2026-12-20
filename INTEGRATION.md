# Integration guide

## Define a workflow

Copy [the demo manifest](examples/demo.json) and initialize a private database. Use unsigned 64-bit integers. Each approved action must map to a unique positive ticket within this file. Keep the mapping immutable. Agents must never write manifests, database files or process configuration.

- **Policy** sets maximum attempts per stage (including the first), consecutive failure threshold, recipient ID and clearance (0–3), resource ID and byte capacity, stage count, permitted region and shared draw ceiling.
- **Request** binds the destination and secret category, target and half-open byte range, stage, three vote slots, data label (0 public, 1 internal, 2 restricted), remote flag (1 external), region and positive cost. A vote counts when its value is the ticket ID. Use zero for abstention. The trusted host authenticates the three distinct voters and determines labels. Derive remote status and region from the actual destination.
- **State** starts with private and shared balances and zero counters. IDs can skip forward. Older IDs become permanently unavailable after a higher grant. A denied ticket can be tried again while still fresh. Every admitted attempt consumes quota even on failure. Only success advances the stage and clears attempts. A failure increments the breaker count. After checking service health an operator can use `python server.py recover` to clear an open breaker. Recovery preserves attempts, balances and ticket history.

The Sandbox rule checks a resource interval. It provides no process isolation. Secret Guard and Data Firewall check metadata. They do not inspect payload bytes. Consensus is a two-of-three rule over trusted slots. It runs no distributed agreement protocol.

## Local HTTP

The following examples assume an initialized database and a Python virtual environment with [dependencies](requirements.txt) installed. Issue commands from the project root.

```sh
export RATTLE_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
python server.py serve
```

Keep the token within the trusted host. In a client with the same environment use one of the following options. Each successful request consumes a ticket. Use separate fresh demo databases when comparing clients.

```sh
curl -sS -H "Authorization: Bearer $RATTLE_TOKEN" -H 'Content-Type: application/json' \
  --data '{"ticket":"2"}' http://127.0.0.1:8787/v1/admit
```

A grant returns `{"ticket":"2","allowed":true,"blocked":[]}`. Policy denials return HTTP 200 with allowed false. Malformed input returns 400, invalid authentication 401 and database errors 503. Ticket IDs are canonical decimal strings across transports to avoid JavaScript rounding. Treat every error, timeout or lost response as missing authority. Do not retry blindly.

### Python and framework tools

```python
import os
from sdk.client import Client, openai_tool, langchain_tool

client = Client(os.environ["RATTLE_TOKEN"])
print(client.admit("2"))
# Register one tool with your agent framework.
agents_tool = openai_tool(client)
chain_tool = langchain_tool(client)
```

The [tests](tests/test_runtime.py) invoke both tools locally without a model key.

### TypeScript

```ts
import { Client } from './sdk/client'
const api = new Client(process.env.RATTLE_TOKEN!)
const decision = await api.admit("2")
```

Use Node 22 or a compatible server-side fetch implementation. Never embed credentials in browser code.

### MCP over stdio

Configure your trusted MCP host with absolute paths. The transport exposes only `admit_ticket` with a string argument named `ticket`.

```json
{
  "mcpServers": {
    "rattle": {
      "command": "/absolute/runtime/.venv/bin/python",
      "args": ["/absolute/runtime/server.py", "--db", "/absolute/runtime/local/workflow.db", "mcp"]
    }
  }
}
```

## Enforce the result

Treat each workflow as a single trust domain. A client with access can spend any eligible ticket in that workflow. The agent should have no direct route to the downstream tool. Only a trusted dispatcher should act on a fresh successful response, using the exact payload mapped to the ticket. Never accept a model's claim that it received permission.

Granting a ticket leaves one operation pending. After the provider responds, an operator calls `python server.py finish 2 success` or `python server.py finish 2 failure`. If a process crashes, inspect `status` and reconcile the pending ID with the provider. There is no automatic expiration or refund. Preserve the authoritative database across restarts. Restoring stale backups can re-enable spent tickets.

The built-in services bind to loopback. Keep them behind a trusted local boundary. Use an authenticated production gateway, external audit logs, provider-side idempotency and appropriate isolation before deploying in a shared environment.
