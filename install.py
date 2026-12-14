"""Install project-local files after preview. Python 3.9+, standard library."""
import argparse
import os
import tempfile
from pathlib import Path

SOURCE = Path(__file__).resolve().parent
ENTRIES = {"agents": "AGENTS.md", "claude": "CLAUDE.md", "gemini": "GEMINI.md",
           "copilot": ".github/copilot-instructions.md"}
KIT = ("CARD.md", "FLOW.md", "PROJECT.md", "LOOPS.md", "run.py", "CLI.md",
       ".gitignore", "LICENSE")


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
            if name == "PROJECT.md" and "# 项目约定" in p.read_text(encoding="utf-8"):
                print("KEEP", p.relative_to(root))
            else:
                raise ValueError(f"conflict; compare and merge manually: {p}")

    block = (SOURCE / "ENTRY.md").read_text(encoding="utf-8").strip()
    for name in sorted(names):
        p = checked(root, name)
        prev = p.read_bytes() if p.exists() else None
        raw = prev or b""
        content = raw.decode("utf-8").replace("\r\n", "\n")
        if "<!-- agent-maintainer:" in content:
            if block not in content or content.count("<!-- agent-maintainer:") != 2:
                raise ValueError(f"modified or duplicate markers: {name}")
            continue
        nl = "\r\n" if b"\r\n" in raw else "\n"
        more = (nl * 2 if raw else "") + block.replace("\n", nl) + nl
        changes.append((p, prev, raw + more.encode()))
    return changes


def install(root, entries, apply):
    changes = plan(root, entries)
    for p, prev, data in changes:
        print("ADD" if prev is None else "APPEND", p.relative_to(root))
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
