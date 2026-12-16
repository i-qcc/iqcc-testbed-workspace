"""Thin client for the Qualibrate runner — submit nodes/graphs, watch status, read results.

Routes are resolved from the server's /openapi.json by handler function name, so the
script does not depend on the URL layout (e.g. an `/execution` prefix).

Usage (from the repo root):
    uv run python .claude/skills/node-run/node_run.py ping
    uv run python .claude/skills/node-run/node_run.py routes
    uv run python .claude/skills/node-run/node_run.py info  node|graph <name>
    uv run python .claude/skills/node-run/node_run.py node  <name> [-p key=value ...] [--json '{...}']
    uv run python .claude/skills/node-run/node_run.py graph <name> [-p key=value ...] [--json '{...}']
    uv run python .claude/skills/node-run/node_run.py status
    uv run python .claude/skills/node-run/node_run.py watch [--interval 30]
    uv run python .claude/skills/node-run/node_run.py logs [-n 5]
    uv run python .claude/skills/node-run/node_run.py result
    uv run python .claude/skills/node-run/node_run.py stop
    uv run python .claude/skills/node-run/node_run.py accept <state_key> [<state_key> ...]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time

import httpx

BASE = os.environ.get("QUALIBRATE_URL", "http://127.0.0.1:8001").rstrip("/")
TERMINAL = {"finished", "error", "aborted", "skipped"}

# Log line -> phase. First match (scanning newest log line first) wins.
# Refine these after a real run; anything unmatched is reported as plain "running".
PHASES = [
    ("queued", re.compile(r"queue|waiting|pending|position", re.IGNORECASE)),
    ("executing", re.compile(r"execut|running job|job .*start|progress|fetching", re.IGNORECASE)),
    ("analysing", re.compile(r"analy|fit", re.IGNORECASE)),
    ("saving", re.compile(r"sav|snapshot|storage", re.IGNORECASE)),
]

_client = httpx.Client(base_url=BASE, timeout=30)
_ops: dict[str, tuple[str, str, list[str]]] | None = None


def ops() -> dict[str, tuple[str, str, list[str]]]:
    """Map handler function name -> (method, path, query param names) from openapi.json."""
    global _ops
    if _ops is None:
        spec = _client.get("/openapi.json").raise_for_status().json()
        _ops = {}
        for path, methods in spec.get("paths", {}).items():
            for method, op in methods.items():
                if method.startswith("x-"):
                    continue
                op_id = op.get("operationId", "")
                query = [p["name"] for p in op.get("parameters", []) if p.get("in") == "query"]
                # FastAPI operationIds look like "<func>_<path>_<method>"; keep the first
                # match per function so the runner's own routes win over app duplicates.
                _ops.setdefault(op_id, (method.upper(), path, query))
    return _ops


def find(func: str) -> tuple[str, str, list[str]]:
    # Runner routes live under /execution; the storage API has same-named handlers.
    matches = [v for k, v in ops().items() if k == func or k.startswith(func + "_execution_")]
    matches += [v for k, v in ops().items() if k == func or k.startswith(func + "_")]
    if matches:
        return matches[0]
    sys.exit(f"route for '{func}' not found in /openapi.json — run `routes` and update node_run.py")


def call(func: str, *, params: dict | None = None, body=None):
    method, path, query = find(func)
    params = dict(params or {})
    # Path parameters like /{name}
    for key in re.findall(r"{(\w+)}", path):
        path = path.replace("{" + key + "}", str(params.pop(key)))
    # Map a generic "name" onto whatever the route calls it.
    if "name" in params and "name" not in query:
        alias = next((q for q in query if q in ("node_name", "graph_name", "node", "graph", "key")), None)
        if alias:
            params[alias] = params.pop("name")
    r = _client.request(method, path, params=params or None, json=body)
    if r.status_code >= 400:
        sys.exit(f"{method} {path} -> {r.status_code}: {r.text[:500]}")
    try:
        return r.json()
    except ValueError:
        return r.text


def parse_value(v: str):
    try:
        return json.loads(v)
    except ValueError:
        return v


def build_params(pairs: list[str], raw: str | None) -> dict:
    out = json.loads(raw) if raw else {}
    for pair in pairs or []:
        k, _, v = pair.partition("=")
        out[k] = parse_value(v)
    return out


def ping() -> bool:
    try:
        _client.get("/openapi.json", timeout=3).raise_for_status()
        return True
    except httpx.HTTPError:
        return False


def is_running() -> bool:
    return bool(call("check_running"))


def phase_from_logs(n: int = 5) -> str | None:
    logs = call("get_output_logs", params={"num_entries": n * 4, "reverse": True}) or []
    # Drop the web app's own chatter (snapshot/storage lookups) — only run output counts.
    logs = [e for e in logs if not (isinstance(e, dict) and str(e.get("name", "")).startswith("qualibrate.app"))][:n]
    for entry in logs:
        msg = str(entry.get("message", entry)) if isinstance(entry, dict) else str(entry)
        for name, pat in PHASES:
            if pat.search(msg):
                return name
    return None


def short_status() -> dict:
    last = call("get_last_run") or {}
    out = {
        "name": last.get("name"),
        "type": last.get("runnable_type"),
        "status": last.get("status"),
        "started_at": last.get("started_at"),
        "completed_at": last.get("completed_at"),
    }
    if out["type"] == "graph":
        wf = call("get_workflow_status") or {}
        out["graph"] = {k: wf.get(k) for k in ("status", "current_node", "finished_nodes", "total_nodes", "run_duration") if k in wf}
    if out["status"] == "running":
        out["phase"] = phase_from_logs() or "running"
    if last.get("error"):
        err = last["error"]
        out["error"] = err.get("message") if isinstance(err, dict) else err
    return out


def submit(kind: str, name: str, parameters: dict) -> None:
    if not ping():
        sys.exit(f"RUNNER_DOWN: no Qualibrate runner at {BASE}")
    if is_running():
        sys.exit(f"BUSY: a run is already in progress: {json.dumps(short_status())}")
    if kind == "node":
        res = call("submit_node_run", params={"name": name}, body=parameters)
    else:
        body = parameters if "parameters" in parameters or "nodes" in parameters else {"parameters": parameters}
        res = call("submit_workflow_run", params={"name": name}, body=body)
    print(json.dumps({"submitted": kind, "name": name, "parameters": parameters, "response": res}))
    if kind == "graph":
        print(f"WARNING: graph '{name}' is running and will write its calibration results "
              "to the QUAM state as each node finishes.")


def watch(interval: int) -> None:
    last_line = None
    while True:
        s = short_status()
        line = json.dumps({k: s.get(k) for k in ("name", "status", "phase", "graph", "error")})
        if line != last_line:
            print(time.strftime("%H:%M:%S"), line, flush=True)
            last_line = line
        if s.get("status") in TERMINAL:
            return
        time.sleep(interval)


def result() -> None:
    last = call("get_last_run") or {}
    out = {k: last.get(k) for k in ("name", "runnable_type", "status", "idx", "started_at", "completed_at", "error")}
    rr = last.get("run_result") or {}
    out["outcomes"] = rr.get("outcomes")
    out["run_result"] = {k: v for k, v in rr.items() if k not in ("outcomes", "initial_targets", "parameters")}
    out["state_updates"] = {
        k: {"old": v.get("old"), "new": v.get("new"), "updated": v.get("updated")}
        for k, v in (last.get("state_updates") or {}).items()
    }
    if last.get("runnable_type") == "graph":
        hist = call("get_execution_history") or {}
        out["history"] = [
            {k: item.get(k) for k in ("id", "name", "status", "outcomes", "error") if k in item}
            for item in (hist.get("items") or [])
        ]
    print(json.dumps(out, indent=1, default=str))


def accept(keys: list[str]) -> None:
    """Write proposed state updates of the last node run, as the web app's accept does:
    set the value in the QUAM state (via the run's snapshot), then mark it as updated."""
    last = call("get_last_run") or {}
    updates = last.get("state_updates") or {}
    idx = last.get("idx")
    if idx is None:
        sys.exit("no finished run to accept updates from")
    for key in keys:
        if key not in updates:
            sys.exit(f"'{key}' is not a proposed update of run #{idx}: {sorted(updates)}")
        new = updates[key].get("new")
        call("update_entry", params={"id": idx}, body={"data_path": key, "value": new})
        call("state_updated", params={"key": key})
        print(json.dumps({"accepted": key, "old": updates[key].get("old"), "new": new}, default=str))


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("ping")
    sub.add_parser("routes")
    p = sub.add_parser("info")
    p.add_argument("kind", choices=["node", "graph"])
    p.add_argument("name")
    for kind in ("node", "graph"):
        p = sub.add_parser(kind)
        p.add_argument("name")
        p.add_argument("-p", "--param", action="append", default=[], help="key=value (value JSON-parsed)")
        p.add_argument("--json", help="raw JSON parameters, merged under -p")
    sub.add_parser("status")
    p = sub.add_parser("watch")
    p.add_argument("--interval", type=int, default=30)
    p = sub.add_parser("logs")
    p.add_argument("-n", type=int, default=5)
    sub.add_parser("result")
    sub.add_parser("stop")
    p = sub.add_parser("accept")
    p.add_argument("keys", nargs="+")
    a = ap.parse_args()

    if a.cmd == "ping":
        ok = ping()
        print("UP" if ok else f"RUNNER_DOWN: no Qualibrate runner at {BASE}")
        sys.exit(0 if ok else 1)
    if a.cmd != "ping" and not ping():
        sys.exit(f"RUNNER_DOWN: no Qualibrate runner at {BASE}")
    if a.cmd == "routes":
        for op_id, (m, path, q) in sorted(ops().items(), key=lambda x: x[1][1]):
            print(f"{m:6} {path:55} {op_id}  query={q}")
    elif a.cmd == "info":
        func = "get_node" if a.kind == "node" else "get_graph"
        info = call(func, params={"name": a.name})
        print(json.dumps(info, indent=1, default=str)[:6000])
    elif a.cmd in ("node", "graph"):
        submit(a.cmd, a.name, build_params(a.param, a.json))
    elif a.cmd == "status":
        print(json.dumps(short_status(), default=str))
    elif a.cmd == "watch":
        watch(a.interval)
    elif a.cmd == "logs":
        print(json.dumps(call("get_output_logs", params={"num_entries": a.n, "reverse": True}), indent=1, default=str))
    elif a.cmd == "result":
        result()
    elif a.cmd == "stop":
        print(json.dumps(call("stop_running")))
    elif a.cmd == "accept":
        accept(a.keys)


if __name__ == "__main__":
    main()
