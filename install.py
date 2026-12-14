"""Install project-local files after preview. Python 3.9+, standard library."""
import argparse
import hashlib
import os
import tempfile
from pathlib import Path

SOURCE = Path(__file__).resolve().parent
ENTRIES = {"agents": "AGENTS.md", "claude": "CLAUDE.md", "gemini": "GEMINI.md",
           "copilot": ".github/copilot-instructions.md"}
KIT = ("CARD.md", "FLOW.md", "PROJECT.md", "LOOPS.md", "run.py", "CLI.md",
       ".gitignore", "LICENSE", "loop.py", "chat.py", "RUNTIME.md",
       "desk.py", "channels.py", "coordination.py", "DESK.md",
       "forge.py", "ship.py", "keeper.py", "DELIVERY.md")


# Only upgrade known, untouched releases.
PREVIOUS = {
    "RUNTIME.md": "a4b28c3535ecc91a5b1b9bcc982293fc657f75fe44ac8c302eb73e70333ad6a6",
    "loop.py": "83e60e7514fed6095c6ec0b89cf151db3799057f741e5f922da33b4724ab7910",
    "FLOW.md": "0b4c56fb2232c99dfe104035ed693db6bd377a2f16355eaa75e456d8a7d268d4",
    "CLI.md": "9ffb34d7ef4ec86a1cdbaf7c7d0325210070812b7805e8451b302d7d97770e3f",
    "LOOPS.md": "b8655ffb130920fd4df12f2c66cbed4d6736b90db819e985bac65155022adc8c",
    "CARD.md": "e0e70d4f1fc4ec087feea03d72842197c2360f58de8ece89ec44bcc23fc86a8d",
    "PROJECT.md": "6023d99e24039e0bcd4eb37501e1200f54abc4bab1864d11d31cb1db71a8a0b7",
    "run.py": "8711950998cd21888ea1c84b229880f92170231ca52be82921a7e8428d6f470e",
    "ENTRY.md": "b8ddcfd7e9e9a7fd2d0408b6096330f4bec97625619e3ac815f9538e406e9fdd",
}


REVISION_2F6BD13 = {
    "LOOPS.md": "eff056f9eef4fb80d77b2e5cddd4d4159e5cc80b821e65e30a2b560a136a7caa",
    "FLOW.md": "29f5737301d21d117d0a568a8385ea4c86586d73494156521238f58169a672b6",
    "RUNTIME.md": "b676c90408b28f3121133c415d17746bceb10e06b0192803765707627901ca79",
    "desk.py": "ccd46b461f7bb233b72cb51b628b34b5b9cb153bda28beda34334e70a27b2612",
    "coordination.py": "7b4f248ff31e31c9c023955e513a4a9726b364cba6fe43f25018d0cb92e3f9a8",
    "loop.py": "c88f14850a8c572b33041c64aa0b91d56611371fbb75fc274970636ff9d2c8f9",
    "DESK.md": "9a25f6d85a27a9d8c3bdb1139f0be2eb1d12e3a0ff3854882a31472c318f26d0",
}


def original(data, name):
    digest = hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()
    return digest in (PREVIOUS.get(name), REVISION_2F6BD13.get(name))


def checked(root, name):
    p = root
    for part in Path(name).parts:
        p = p / part
        if p.is_symlink():
            raise ValueError(f"symlink refused: {p}")
        if p.exists() and p != root / name and not p.is_dir():
            raise ValueError(f"invalid parent: {p}")
    if p.exists() and not p.is_file():
        raise ValueError(f"not a regular file: {p}")
    return p


def plan(root, entries):
    if not root.is_dir() or root == SOURCE or SOURCE in root.parents or root in SOURCE.parents:
        raise ValueError("use an existing, separate project directory")
    names = set()
    for mode in entries:
        if mode == "auto":
            names.add("AGENTS.md")
            names.update(n for n in ENTRIES.values() if (root / n).exists())
        elif mode == "all":
            names.update(ENTRIES.values())
        elif mode != "manual":
            names.add(ENTRIES[mode])

    changes = []
    for name in KIT:
        p = checked(root, ".maintainer/" + name)
        data = (SOURCE / name if name == "LICENSE" else SOURCE / "kit" / name).read_bytes()
        if not p.exists():
            changes.append((p, None, data))
        elif p.read_bytes() != data:
            if original(p.read_bytes(), name):
                changes.append((p, p.read_bytes(), data))
            elif name == "PROJECT.md" and p.stat().st_size > 0:
                print("KEEP", p.relative_to(root))
            else:
                raise ValueError(f"conflict; compare and merge manually: {p}")

    block = (SOURCE / "ENTRY.md").read_text(encoding="utf-8").strip()
    for name in sorted(names):
        p = checked(root, name)
        prev = p.read_bytes() if p.exists() else None
        raw = prev or b""
        content = raw.decode("utf-8").replace("\r\n", "\n")
        nl = "\r\n" if b"\r\n" in raw else "\n"
        if "<!-- agent-maintainer:" in content:
            start, end = block.splitlines()[0], block.splitlines()[-1]
            if content.count("<!-- agent-maintainer:") == 2 and start in content and end in content:
                first = raw.index(start.encode())
                last = raw.index(end.encode()) + len(end)
                if original(raw[first:last] + b"\n", "ENTRY.md"):
                    replacement = block.replace("\n", nl).encode()
                    changes.append((p, raw, raw[:first] + replacement + raw[last:]))
                    continue
            if block not in content or content.count("<!-- agent-maintainer:") != 2:
                raise ValueError(f"modified or duplicate markers: {name}")
            continue
        more = (nl * 2 if raw else "") + block.replace("\n", nl) + nl
        changes.append((p, prev, raw + more.encode()))
    return changes


def install(root, entries, apply):
    changes = plan(root, entries)
    for p, prev, data in changes:
        print("ADD" if prev is None else ("APPEND" if data.startswith(prev) else "UPDATE"),
              p.relative_to(root))
        if not apply:
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        checked(root, p.relative_to(root))
        if prev is None:
            with p.open("xb") as f:
                f.write(data)
        else:
            with tempfile.NamedTemporaryFile(dir=p.parent, delete=False) as f:
                tmp = Path(f.name)
                f.write(data)
            try:
                tmp.chmod(p.stat().st_mode & 0o777)
                if p.is_symlink() or p.read_bytes() != prev:
                    raise ValueError(f"changed during installation: {p}")
                os.replace(tmp, p)
            finally:
                tmp.unlink(missing_ok=True)
    print("APPLIED" if apply else "PREVIEW", len(changes))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--entry", choices=[*ENTRIES, "auto", "manual", "all"], action="append")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        install(args.project.resolve(), args.entry or ["auto"], args.apply)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
