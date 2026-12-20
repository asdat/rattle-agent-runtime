"""Build the contract-erased Rust subset and a fixed-width local driver."""

import re
import subprocess
from pathlib import Path

from engine import FIELDS

root = Path(__file__).resolve().parent
build = root / "build"
build.mkdir(exist_ok=True)
driver = []
arms = []
for name, fields in FIELDS.items():
    text = (root / name / "src/lib.rt").read_text()
    code = re.sub(r"^(?:#\[total\]|    ensures .*\})\n", "", text, flags=re.MULTILINE)
    path = build / (name + ".rs")
    path.write_text(code)
    subprocess.run(
        [
            "rustc",
            "--edition",
            "2024",
            "--crate-type",
            "lib",
            "-C",
            "overflow-checks=yes",
            "--emit",
            "mir",
            name + ".rs",
            "-o",
            name + ".mir",
        ],
        cwd=build,
        check=True,
    )
    driver.append(f'mod {name} {{ include!("{name}.rs"); }}')
    args = ", ".join(f"v[{i}]" for i in range(len(fields)))
    arms.append(
        f'  "{name}" if v.len()=={len(fields)} => println!("{{:?}}", {name}::step({args})),'
    )
driver += [
    """fn main() {
    for row in std::io::stdin().lines() {
        let line = row.unwrap();
        let mut items = line.split_whitespace();
        let name = items.next().unwrap();
        let v: Vec<u64> = items.map(|s| s.parse().unwrap()).collect();
        match name {""",
    *arms,
    '  _ => panic!("invalid input"),',
    "} } }",
]
(build / "driver.rs").write_text("\n".join(driver))
subprocess.run(
    [
        "rustc",
        "--edition",
        "2024",
        "-C",
        "overflow-checks=yes",
        "driver.rs",
        "-o",
        "rules",
    ],
    cwd=build,
    check=True,
)
