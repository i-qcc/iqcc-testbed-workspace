"""Import a calibration node from the public qua-libs repo into this workspace.

Fetches qualibration_graphs/superconducting from github.com/qua-platform/qua-libs (sparse,
shallow git clone into a temp dir), takes one node plus every calibration_utils package it
imports (transitively), adapts the imports to this workspace and writes them flat into
calibrations/ and calibration_utils/. Existing files are never changed unless --overwrite.

Run from the workspace root:
    uv run python .claude/skills/node-import/node_import.py list [filter] [--ref REF]
    uv run python .claude/skills/node-import/node_import.py import <node> [--ref REF] [--dry-run] [--overwrite]
"""

from __future__ import annotations

import argparse
import py_compile
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

REPO_URL = "https://github.com/qua-platform/qua-libs.git"
ROOT = "qualibration_graphs/superconducting"
UTILS = "calibration_utils"
WORKSPACE = Path(__file__).resolve().parents[3]

# The only adaptations a qua-libs file needs to run here.
REWRITES = [
    ("from quam_config import Quam", "from config.quam_builder import Quam"),
    ("quam_config.instrument_limits", "calibration_utils.instrument_limits"),
    ("quam_config/populate_quam_state_", "config/quam_builder/populate_quam_state_"),
]
IMPORT_RE = re.compile(r"^\s*(?:from|import)\s+calibration_utils(?:\.(\w+)|\s+import\s+([\w, ]+))?", re.M)
GRAPH_NODE_RE = re.compile(r"""library\.nodes\[\s*["']([^"']+)["']\s*\]""")


class ImportError_(Exception):
    pass


def rewrite(text: str) -> str:
    for old, new in REWRITES:
        text = text.replace(old, new)
    return text


def read(p: Path) -> str:
    # bytes -> str keeps CRLF files (a few upstream files have them) byte-identical
    return p.read_bytes().decode()


# --------------------------------------------------------------------------- fetch


def fetch(ref: str, dest: Path) -> tuple[Path, str]:
    """Sparse, shallow clone of qua-libs at `ref`; returns (superconducting root, commit sha)."""

    def git(*args: str, cwd: Path | None = None) -> str:
        r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
        if r.returncode:
            raise ImportError_(f"git {' '.join(args[:2])} failed:\n{r.stderr.strip()}")
        return r.stdout

    git("clone", "--depth", "1", "--filter=blob:none", "--sparse", "--branch", ref, REPO_URL, str(dest))
    git("sparse-checkout", "set", f"{ROOT}/calibrations", f"{ROOT}/{UTILS}", f"{ROOT}/quam_config", cwd=dest)
    sha = git("rev-parse", "HEAD", cwd=dest).strip()
    return dest / ROOT, sha


def upstream_nodes(up: Path) -> list[Path]:
    return sorted(p for p in (up / "calibrations").rglob("*.py") if "__pycache__" not in p.parts)


def find_node(up: Path, name: str) -> Path:
    nodes = upstream_nodes(up)
    exact = [p for p in nodes if p.stem == name or p.name == name]
    if exact:
        return exact[0]
    hits = [p for p in nodes if name.lower() in p.stem.lower()]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise ImportError_(f"no upstream node matches '{name}' (try `list`)")
    raise ImportError_(f"'{name}' matches several nodes, be more specific:\n  " + "\n  ".join(p.stem for p in hits))


# --------------------------------------------------------------------------- plan


def util_imports(text: str) -> set[str]:
    tops: set[str] = set()
    for m in IMPORT_RE.finditer(text):
        if m.group(1):
            tops.add(m.group(1))
        elif m.group(2):
            tops.update(n.strip() for n in m.group(2).split(",") if n.strip())
    return tops


@dataclass
class Item:
    dest: str  # path relative to the workspace
    text: str  # rewritten upstream text
    state: str = ""  # new | same | differs


def local_module(top: str) -> bool:
    base = WORKSPACE / UTILS
    return (base / top).is_dir() or (base / f"{top}.py").exists()


def plan(up: Path, node: Path) -> tuple[list[Item], list[str], list[str]]:
    """Returns (items, kept_local_modules, errors)."""
    errors: list[str] = []
    node_text = rewrite(read(node))
    items = [Item(f"calibrations/{node.name}", node_text)]
    kept: list[str] = []
    todo = sorted(util_imports(node_text))
    seen: set[str] = set()
    while todo:
        top = todo.pop(0)
        if top in seen:
            continue
        seen.add(top)
        mod, pkg = up / UTILS / f"{top}.py", up / UTILS / top
        files = [mod] if mod.exists() else sorted(p for p in pkg.rglob("*.py") if "__pycache__" not in p.parts) if pkg.is_dir() else []
        if not files:
            if local_module(top):
                kept.append(top)  # vendored here (e.g. instrument_limits), not in upstream calibration_utils
            else:
                errors.append(f"calibration_utils.{top} is imported but exists neither upstream nor here")
            continue
        for f in files:
            text = rewrite(read(f))
            items.append(Item(f"{UTILS}/{f.relative_to(up / UTILS).as_posix()}", text))
            todo.extend(sorted(util_imports(text) - seen))
    for it in items:
        if "quam_config" in it.text:
            line = next(l.strip() for l in it.text.splitlines() if "quam_config" in l)
            errors.append(f"{it.dest} uses quam_config in a way this workspace has no equivalent for: {line}")
        p = WORKSPACE / it.dest
        it.state = "new" if not p.exists() else "same" if read(p) == it.text else "differs"
    return items, kept, errors


def git_dirty(paths: list[str]) -> list[str]:
    r = subprocess.run(["git", "status", "--porcelain", "--", *paths], cwd=WORKSPACE, capture_output=True, text=True)
    if r.returncode:
        return []  # not a git repo: nothing to compare against
    return [l[3:] for l in r.stdout.splitlines()]


def verify(items: list[Item]) -> bool:
    ok = True
    for it in items:
        if it.dest.endswith(".py"):
            try:
                py_compile.compile(str(WORKSPACE / it.dest), doraise=True)
            except py_compile.PyCompileError as e:
                print(f"SYNTAX  {it.dest}: {e.msg}")
                ok = False
    tops = sorted({it.dest.split("/")[1].removesuffix(".py") for it in items if it.dest.startswith(UTILS + "/")})
    m = re.search(r"""\bname\s*=\s*["']([^"']+)["']""", items[0].text)
    name = m.group(1) if m else Path(items[0].dest).stem
    code = (
        "import importlib, logging, sys\n"
        f"for m in {tops!r}:\n"
        "    try: importlib.import_module('calibration_utils.' + m)\n"
        "    except Exception as e: print(f'IMPORT  calibration_utils.{m}: {type(e).__name__}: {e}'); sys.exit(1)\n"
        "print('imports ok')\n"
        "try:\n"
        "    from config.quam_builder import HARDWARE, active_backend\n"
        "    print(f'active backend: {active_backend()} (hardware: {HARDWARE})')\n"
        "except Exception as e: print(f'active backend: unknown ({e})')\n"
        "logging.disable(logging.WARNING)\n"
        "from qualibrate import QualibrationLibrary\n"
        "lib = QualibrationLibrary.get_active_library()\n"
        f"if {name!r} in lib.nodes or {name!r} in lib.graphs: print('library: {name} found')\n"
        f"else: print('LIBRARY  {name} is not in the qualibrate library (it failed to load; run the node file to see why)'); sys.exit(1)\n"
    )
    r = subprocess.run([sys.executable, "-c", code], cwd=WORKSPACE, capture_output=True, text=True)
    out = [l for l in (r.stdout + r.stderr).splitlines() if " - INFO " not in l]
    print("\n".join(out).strip())
    return ok and r.returncode == 0


# --------------------------------------------------------------------------- commands


def cmd_list(args) -> int:
    with tempfile.TemporaryDirectory() as tmp:
        up, sha = fetch(args.ref, Path(tmp) / "qua-libs")
        print(f"qua-libs {args.ref} @ {sha[:10]}   (* = already in calibrations/)")
        for p in upstream_nodes(up):
            rel = p.relative_to(up / "calibrations").as_posix()
            if args.filter and args.filter.lower() not in rel.lower():
                continue
            print(f"{'*' if (WORKSPACE / 'calibrations' / p.name).exists() else ' '} {rel}")
    return 0


def cmd_import(args) -> int:
    with tempfile.TemporaryDirectory() as tmp:
        up, sha = fetch(args.ref, Path(tmp) / "qua-libs")
        node = find_node(up, args.node)
        items, kept, errors = plan(up, node)
    print(f"qua-libs {args.ref} @ {sha[:10]}: {node.relative_to(up).as_posix()}")
    for it in items:
        print(f"  {it.state:8} {it.dest}")
    for top in kept:
        print(f"  {'local':8} {UTILS}/{top} (workspace's own copy)")
    if errors:
        for e in errors:
            print(f"ERROR  {e}", file=sys.stderr)
        return 2

    differs = [it.dest for it in items if it.state == "differs"]
    if differs and not args.overwrite:
        print(
            "\nNot written: these files already exist here with different content (an older/newer "
            "upstream version, or local edits). Nothing was changed. Re-run with --overwrite to replace "
            "them, which can break other nodes that use the same package:\n  " + "\n  ".join(differs),
            file=sys.stderr,
        )
        return 3
    if differs:
        dirty = git_dirty(differs)
        if dirty:
            print("ERROR  --overwrite refused: uncommitted changes in\n  " + "\n  ".join(dirty)
                  + "\nCommit them first, so the overwrite can be undone with git.", file=sys.stderr)
            return 3

    graph_nodes = sorted(set(GRAPH_NODE_RE.findall(items[0].text)))
    missing = [n for n in graph_nodes if not (WORKSPACE / "calibrations" / f"{n}.py").exists()]

    to_write = [it for it in items if it.state in ("new", "differs")]
    if args.dry_run:
        print(f"\n(dry run) would write {len(to_write)} file(s)")
    else:
        for it in to_write:
            p = WORKSPACE / it.dest
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(it.text.encode())
        print(f"\nwrote {len(to_write)} file(s); upstream commit {sha}")
    if missing:
        print("\nGRAPH  this is a graph script; nodes it uses that are not in calibrations/:\n  " + "\n  ".join(missing))
    if args.dry_run:
        return 0
    print("\nverify:")
    return 0 if verify(items) else 4


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("list", help="list upstream nodes (* = already here)")
    p.add_argument("filter", nargs="?")
    p.add_argument("--ref", default="main", help="qua-libs branch or tag (default: main)")
    p.set_defaults(fn=cmd_list)
    p = sub.add_parser("import", help="import one node and the calibration_utils packages it needs")
    p.add_argument("node", help="node file stem (e.g. 09b_ramsey_vs_detuning) or a unique part of it")
    p.add_argument("--ref", default="main", help="qua-libs branch or tag (default: main)")
    p.add_argument("--dry-run", action="store_true", help="show what would be written, write nothing")
    p.add_argument("--overwrite", action="store_true", help="replace existing files that differ (needs a clean git tree for them)")
    p.set_defaults(fn=cmd_import)
    args = ap.parse_args()
    try:
        return args.fn(args)
    except ImportError_ as e:
        print(f"ERROR  {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
