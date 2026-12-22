"""Generate the static lab from the exact contract-erased rules."""

import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import FIELDS, GATES

root = Path(__file__).resolve().parents[1]
site = root / "build/site"
site.mkdir(exist_ok=True, parents=True)
driver = []
for name, keys in FIELDS.items():
    args = ", ".join(f"x{i}:u64" for i in range(len(keys)))
    call = ", ".join(f"x{i}" for i in range(len(keys)))
    driver.append(f'mod {name} {{ include!("{name}.rs"); }}')
    driver.append(
        f'#[unsafe(no_mangle)] pub extern "C" fn rule_{name}({args})->u64 {{ {name}::step({call}).{5 if name == "quota" else 1} }}'
    )
(root / "build/site.rs").write_text("\n".join(driver))
subprocess.run(
    [
        "rustc",
        "--edition",
        "2024",
        "--target",
        "wasm32-unknown-unknown",
        "--crate-type=cdylib",
        "-C",
        "opt-level=s",
        "-C",
        "overflow-checks=yes",
        "-C",
        "strip=symbols",
        "site.rs",
        "-o",
        "site/rules.wasm",
    ],
    cwd=root / "build",
    check=True,
)
html = (root / "web/index.html").read_text()
start = html.index("  const response=await fetch")
end = html.index("  if(mine!==version)", start)
html = (
    html[:start]
    + """  const wasm=await ready
  const env={...data.state,...data.policy,...data.request,id:data.request.ticket,
    owner:3,delegated:2,expires:1000,until:900,tick:100,threshold:5,sender:10,receiver:20,peer:20,channel:7,route:7}
  const run=(key,obj)=>wasm['rule_'+key](...fields[key].map(k=>BigInt(obj[k])))===1n
  const gates=Object.fromEntries(base.map(k=>[k,run(k,{...env,threshold:data.policy.threshold})]))
  const joint=wasm.rule_decision(...base.map(k=>BigInt(gates[k])))===1n
  for(const name of ['delegation','escalation','multiagent'])gates[name]=run(name,env)
  const allowed=joint&&Object.values(gates).every(Boolean)
  const cost=allowed?env.cost:0
  const after={personal:Math.max(0,100-cost),shared:50-Math.max(0,cost-100)}
"""
    + html[end:]
)
html = html.replace(
    "let version=0",
    """const ready=fetch('rules.wasm').then(r=>r.arrayBuffer()).then(b=>WebAssembly.instantiate(b)).then(r=>r.instance.exports)
const fields="""
    + json.dumps(FIELDS)
    + """
const base="""
    + json.dumps(GATES)
    + """
Object.assign(names,{delegation:"Delegation",escalation:"Escalation",multiagent:"Multi-Agent"})
let version=0""",
)
html = (
    html.replace("LOCAL SIMULATOR", "WASM PLAYGROUND")
    .replace("nine rules", "twelve rules")
    .replace(
        "Every simulation starts fresh and leaves stored tickets untouched.",
        "All checks run in your browser. Try a risk of 5 without an approval.",
    )
    .replace(
        '<button type="reset">',
        """<label>Right · delegated 2<input name="requested" type="number" value="1"></label>
<label>Caller · expected 10<input name="caller" type="number" value="10"></label>
<label>Risk · review at 5<input name="risk" type="number" value="1"></label>
<label>Operator approval<select name="approval"><option value="0">None</option><option value="2">Ticket #2</option><option value="1">Wrong ticket</option></select></label>
<button type="reset">""",
    )
)
html = html.replace(
    "Rattle Agent Runtime · Apache 2.0",
    "WebAssembly demo · Illustrative balances · Apache 2.0",
)
(site / "index.html").write_text(html.replace("WASM PLAYGROUND",'<a href="./firewall.html">Firewall</a> · <a href="./guide.html">Guide ↗</a>'))

(site / "guide.html").write_bytes((root / "web/guide.html").read_bytes())

for asset in ("firewall.html", "team-guide.html", "team-preview.png"):
    (site / asset).write_bytes((root / "web" / asset).read_bytes())
