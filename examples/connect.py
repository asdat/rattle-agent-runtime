"""Generate client entries without changing the user's existing configuration."""
import json
from pathlib import Path
import shlex
import sys
import tomllib

root=Path(__file__).resolve().parents[1]
out=root/'build/clients'
out.mkdir(parents=True,exist_ok=True)
args=[str(root/'gateway.py'),'--db',str(root/'local/proxy.db'),'serve','10']
entry={'command':sys.executable,'args':args}
value=json.dumps({'mcpServers':{'rattle-firewall':entry}},indent=2,ensure_ascii=False)+'\n'
for filename in ('cursor.json','.mcp.json'):
    (out/filename).write_text(value)
toml='[mcp_servers.rattle-firewall]\n'+''.join(k+' = '+json.dumps(v,ensure_ascii=False)+'\n' for k,v in entry.items())
assert tomllib.loads(toml)['mcp_servers']['rattle-firewall']==entry
(out/'codex.toml').write_text(toml)
print('Merge only into trusted workspace settings. Client entries are in',out)
for cli in ('claude','codex'):
    print(shlex.join([cli,'mcp','add','rattle-firewall','--',sys.executable,*args]))
