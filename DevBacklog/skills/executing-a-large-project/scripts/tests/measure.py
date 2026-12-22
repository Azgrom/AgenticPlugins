"""Optional disk benchmark. Generate disposable v4 trees with real sealed v3 step aliases."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile

from support import HERE, core, legacy, put
from core.convert import project
from core.model import creation
from core.storage import encode


def prepare(parent, waves, steps):
    source = legacy(parent / "old", "backlog", True)
    path = source / "tasks/A-01.md"
    header = path.read_text().partition("## Steps")[0]
    put(source, "tasks/A-01.md", header + "## Steps\n" +
        "".join(f"- [x] A-01.{n} SEALED_HISTORY\n" for n in range(1, steps + 1)) + "## Record\nVerified\n")
    # Use the planner's projection rather than timing migration or user-facing commands.
    records = project(source, core.inventory(source))
    for n in range(waves - 1):
        name = "active" if n == 0 else f"later-{n}"
        task = name + "/check"
        records.update(creation(core.wave(name, "Check"), core.task(task, "Verify inputs",
            baseline="none" if n == 0 else "stub", checks=["validate"]),
            [core.step(task + "/read", "Read current inputs")]))
    root = parent / "ledger"
    for name, data in records.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    del records
    report = core.validate(root)
    assert report["waves"] == waves and len(report["archive"]) == 1
    return root


def profile(root):
    def run(command, *args):
        p = subprocess.run([sys.executable, "-B", HERE / "execute.py", command, "--session", "one",
                            "--ledger", root, *args], capture_output=True)
        assert p.returncode == 0, p.stderr
        assert b"SEALED_HISTORY" not in p.stdout
        return json.loads(p.stdout), len(p.stdout)

    brief, full = run("resume")
    delta, small = run("resume", "--since", brief["context_id"])
    selected, choice = run("next")
    assert delta["unchanged"] and selected["step"] == brief["step"] == "active/check/read"
    assert full <= 3072 and small <= 512 and choice <= 512
    return {"resume": full, "delta": small, "next": choice, "calls_each": 1,
            "repeated_delta_fields": sum(len(encode({key: value})) for key, value in delta.items()
                                         if brief.get(key) == value)}


if __name__ == "__main__":
    samples = []
    for count, archived in ((10, 100), (1000, 100000)):
        with tempfile.TemporaryDirectory() as scratch:
            sample = profile(prepare(Path(scratch), count, archived))
            print(json.dumps(dict(sample, waves=count, archived=archived)), flush=True)
            samples.append(sample)
    assert samples[0] == samples[1]
