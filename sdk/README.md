# Rattle Agent Runtime SDK

Use the trusted local HTTP admission service from [Rattle Agent Runtime](https://github.com/asdat/rattle-agent-runtime). Both clients submit decimal ticket strings to loopback port 8787. A grant spends the ticket and its quota. Never retry a lost response automatically.

Python

```python
import os
from rattle_agent_runtime import Client
print(Client(os.environ["RATTLE_TOKEN"]).admit("2"))
```

Node.js

```js
const { Client } = require("rattle-agent-runtime")
new Client(process.env.RATTLE_TOKEN).admit("2").then(console.log)
```

These clients target the local REST service. Use the [MCP gateway](https://github.com/asdat/rattle-agent-runtime/blob/main/FIREWALL.md) for controlled upstream execution. The protocol adapters are outside the formal proof. Apache 2.0.
