# /// script
# requires-python = ">=3.12,<=3.13"
# dependencies = ["copier"]
# ///
"""
iqcc_setup.py

Renders an iqcc-starter checkout via copier -- no credentials required, since
the template lives in the public i-qcc/iqcc-testbed-workspace repo. A checkout holds one
qualibrate project per backend and the calibration nodes for the hardware of
those backends (the common nodes always, plus fixed-frequency and/or
flux-tunable ones). This script asks which backends to set up (see
prompt_backends(); several can be picked), resolves the features they need
(node layers and extras, see resolve_features(); '--feature' adds more) for the
render, and passes the backends to the
checkout's install.py, which creates the projects. The 'os' choice is
auto-detected on the machine this script actually runs on (see detect_os()), so
this same iqcc_setup.py works whether you're on unix or windows. A backend
whose hardware the checkout already has can be added later with
'uv run install.py --backend <name>'; one that needs more nodes is added with
'uv run iqcc_setup.py --update --backend <name>' (see below).

Meant to be run straight from the published copy, with no local checkout of
anything:

    uv run https://raw.githubusercontent.com/i-qcc/iqcc-testbed-workspace/cloud/iqcc_setup.py

...or, if you already have a local copy of it:

    uv run iqcc_setup.py [dest_dir]

Destination defaults to ./iqcc-workspace; a positional argument overrides it
(a name or a relative path is taken from the current directory, an absolute or
'~' path as given), so several independent workspaces can live side by side.
Non-interactive use: '--backend <name>' (repeatable) skips the backend
prompt, and the IQCC API tokens are passed to install.py via environment
variables (IQCC_API_TOKEN_<BACKEND>, or IQCC_API_TOKEN for a single backend). '--template' and '--vcs-ref' choose the template source (default:
this repo's 'cloud' branch; e.g. a local clone with '--vcs-ref HEAD').
If the destination exists and is not empty (including an existing checkout),
this script stops without touching it: update a checkout with '--update', add a
backend with '--update --backend <name>'. The rendered
checkout is git-initialised and committed (before and after install.py), so
'uvx copier update --trust --skip-answered' works in it straight away.

'--update' updates an existing checkout instead (to '--vcs-ref'; default: the
newest tagged template version, i.e. the latest published snapshot): it commits
any local changes, runs 'copier update' (user edits are kept; overlapping
edits become inline conflict markers), re-runs install.py with
'--no-iqcc-setup' (no token step, local state untouched), and commits the
result. If copier left conflict markers, it stops before install/commit and
lists the conflicted files. '--template' is ignored in this mode; the
template source recorded in .copier-answers.yml is used. '--backend <name>'
(repeatable) also adds backends in this mode, and '--feature' features: the
rendered features are widened if those backends need ones the checkout lacks
(the answers file records them; an update never removes a feature),
and install.py then sets the new backends up, token and state download
included. A checkout rendered
when a checkout held a single backend is migrated on the way: its backend
(read from .copier-answers.yml before the update) becomes a qualibrate
project, keeping its state, data and token (install.py --migrate-from).
"""

# Manual equivalent, if you ever need to run copier yourself instead of this
# script (e.g. to debug a failed render or tweak a flag) -- pick os to match
# your machine and the backends you need:
#
#   uvx copier copy https://github.com/i-qcc/iqcc-testbed-workspace.git iqcc-workspace --vcs-ref cloud -d os=<unix|windows> -d environment=workstation -d features=<fixed_freq,tunable_transmon,tunable_coupler subset> --trust
#   cd iqcc-workspace && git init && git add -A && git commit -m "Initial render"
#   uv run install.py --backend <gilboa|arbel|qolab|toshiko|meiron> [--backend ...] && git add -A && git commit -m "Initial install"

import argparse
import base64
import getpass
import hashlib
import json
import re
import os
import platform
import shutil
import subprocess
import sys
import tomllib
import urllib.request
from pathlib import Path
from typing import Optional

REPO_URL = "https://github.com/i-qcc/iqcc-testbed-workspace.git"
VCS_REF = "cloud"
DEFAULT_DEST = "iqcc-workspace"
# Backends renamed upstream (old -> new); install.py moves the old folders over.
# Mirrored in install.py.jinja and iqcc_learn_setup.py.
# TEMPORARY (added 2026-11): remove once all lucy checkouts are updated.
RENAMED_BACKENDS = {"lucy": "toshiko"}

# Backend -> features (the hardware layer(s) whose nodes it needs, plus extras).
# Keep identical in iqcc_setup.py, iqcc_learn_setup.py and config/quam_builder/__init__.py.jinja.
# fixed_freq = fixed-frequency transmons; tunable_transmon = flux-tunable transmons,
# fixed couplers; tunable_coupler = flux-tunable transmons and tunable couplers.
BACKEND_TO_FEATURES = {'gilboa': ['tunable_transmon'], 'arbel': ['tunable_transmon'], 'qolab': ['tunable_transmon'], 'toshiko': ['fixed_freq'], 'meiron': ['tunable_coupler']}
# Hardware layers, least to most capable.
HARDWARE_LAYERS = ("fixed_freq", "tunable_transmon", "tunable_coupler")


def features_to_hardware(features):
    """The hardware a feature set describes: tunable_coupler > tunable_transmon > fixed_freq."""
    for layer in reversed(HARDWARE_LAYERS):
        if layer in features:
            return layer
    raise ValueError(f"no hardware layer in features {sorted(features)}")


# Every feature copier's `features` question accepts, in canonical order.
FEATURES = HARDWARE_LAYERS + ("instruments", "cloud_hooks")
# Which edition of the template this script belongs to. "public": backends and their
# features come from BACKEND_TO_FEATURES. "testbed" (the test-bed snapshot's build
# rewrites this line): features come from the backend's IQCC API token, looked up by
# hash in the edition's published testbed_features.toml, else from a prompt.
EDITION = "testbed"

TOKEN_ENV_VAR = "IQCC_API_TOKEN"
IQCC_CLOUD_CONFIG_FILE = Path.home() / ".config" / "iqcc_cloud" / "config.toml"
BACKEND_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
# Test-bed: tokens read here, handed to install.py so it doesn't ask again.
TOKENS: dict[str, str] = {}

CYAN = "\033[96m"
YELLOW = "\033[93m"
BOLD = "\033[1m"
RESET = "\033[0m"


def detect_os() -> str:
    # Best-effort: only picks which .vscode/settings.json variant copier
    # renders, not load-bearing for install correctness.
    return "windows" if platform.system() == "Windows" else "unix"


def log(msg: str) -> None:
    print(f"[iqcc-setup] {msg}")


def err(msg: str) -> None:
    print(f"[iqcc-setup][ERROR] {msg}", file=sys.stderr)
    sys.exit(1)


def check_prereqs() -> None:
    # 'uv' is assumed present, since 'uv run' is how this script got
    # invoked in the first place, and 'copier' isn't checked here either --
    # the '# /// script' dependency block above makes 'uv run' install it
    # into this script's ephemeral env regardless of what's on PATH.
    if shutil.which("git") is None:
        err("'git' is required but was not found on PATH.")
    log("Found git on PATH.")


def check_existing_dest(dest_dir: Path) -> None:
    if not (dest_dir.exists() and any(dest_dir.iterdir())):
        return
    if is_rendered_checkout(dest_dir):
        err(
            f"'{dest_dir}' is already an iqcc-starter checkout. Nothing was changed.\n"
            f"To update it, or add a backend to it, run this script with:\n\n"
            f"    --update {dest_dir} [--backend <name>]\n\n"
            f"For a separate workspace, pass a new path as the destination."
        )
    err(
        f"'{dest_dir}' already exists and is not empty. Nothing was changed.\n"
        f"Pass a new (or empty) directory as the destination."
    )


def uv_subprocess_env() -> dict[str, str]:
    # 'uv run iqcc_setup.py' sets VIRTUAL_ENV to its own ephemeral script
    # environment. The nested 'uv run install.py' call below should target
    # the newly rendered checkout's own .venv, not that ephemeral env, so
    # drop VIRTUAL_ENV to avoid uv's "does not match the project environment
    # path" mismatch warning.
    env = dict(os.environ)
    env.pop("VIRTUAL_ENV", None)
    # Trust the OS certificate store: behind a TLS-inspecting proxy uv's
    # bundled roots fail with "invalid peer certificate: UnknownIssuer".
    # UV_SYSTEM_CERTS for current uv, UV_NATIVE_TLS for older versions.
    env.setdefault("UV_SYSTEM_CERTS", "1")
    env.setdefault("UV_NATIVE_TLS", "1")
    return env


def prompt_backends() -> list[str]:
    choices = list(BACKEND_TO_FEATURES)
    while True:
        print()
        print(f"{CYAN}{BOLD}┌───────────────────────────────────────────────────┐{RESET}")
        print(f"{CYAN}{BOLD}│  ⚙️  Select backends                                  │{RESET}")
        print(f"{CYAN}{BOLD}└───────────────────────────────────────────────────┘{RESET}")
        for i, choice in enumerate(choices, 1):
            print(f"  {i}) {choice}")
        print(f"{YELLOW}Pick one or more, separated by spaces or commas (e.g. '1 4').{RESET}")
        print()
        raw = input(f"{BOLD}Backends:{RESET} ")
        print()
        picked: list[str] = []
        bad: list[str] = []
        for item in raw.replace(",", " ").split():
            if item.isdigit() and 1 <= int(item) <= len(choices):
                item = choices[int(item) - 1]
            if item in choices:
                if item not in picked:
                    picked.append(item)
            else:
                bad.append(item)
        if picked and not bad:
            return picked
        print(f"{YELLOW}Invalid selection '{raw.strip()}', try again.{RESET}")


def resolve_features(backend: str, only_backend: bool, given: list[str]) -> list[str]:
    # The features (node layers + extras) a backend needs.
    if EDITION == "public":
        if backend not in BACKEND_TO_FEATURES:
            err(f"Unknown backend '{backend}'. Known backends: {', '.join(BACKEND_TO_FEATURES)}.")
        return list(BACKEND_TO_FEATURES[backend])
    if EDITION == "testbed":
        return resolve_testbed_features(backend, only_backend, given)
    err(f"Unknown edition '{EDITION}'.")
    return []


# --- test-bed edition ----------------------------------------------------------------
# Never print or log a token or its hash.


def features_table_url() -> str:
    # testbed_features.toml on this edition's published branch, next to this script.
    # IQCC_FEATURES_TABLE overrides it (any urllib URL, e.g. file://; for testing).
    if os.environ.get("IQCC_FEATURES_TABLE"):
        return os.environ["IQCC_FEATURES_TABLE"]
    base = REPO_URL.removesuffix(".git").replace("https://github.com/", "https://raw.githubusercontent.com/", 1)
    return f"{base}/{VCS_REF}/testbed_features.toml"


def token_claims(token: str) -> Optional[dict]:
    # The JWT payload, if the token is structurally an IQCC token (same check as install.py).
    parts = token.split(".")
    if len(parts) != 3:
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
    except Exception:
        return None
    return payload if isinstance(payload, dict) and "qpu" in payload else None


def token_hash(token: str) -> str:
    # Same format as scripts/hash_token.py.
    return "sha256:" + hashlib.sha256(token.strip().encode()).hexdigest()


def saved_token(backend: str) -> str:
    if not IQCC_CLOUD_CONFIG_FILE.is_file():
        return ""
    try:
        with IQCC_CLOUD_CONFIG_FILE.open("rb") as f:
            token = tomllib.load(f).get("tokens", {}).get(backend, "")
    except (OSError, tomllib.TOMLDecodeError):
        return ""
    return token.strip() if isinstance(token, str) else ""


def read_token(backend: str, only_backend: bool) -> tuple[str, str]:
    # (token, source): env var, token saved by 'iqcc-cloud setup', or a hidden prompt.
    env_vars = [f"{TOKEN_ENV_VAR}_{backend.upper()}"] + ([TOKEN_ENV_VAR] if only_backend else [])
    for var in env_vars:
        token = os.environ.get(var, "").strip()
        if token:
            log(f"Using the IQCC API token for '{backend}' from {var}.")
            return token, "env"
    token = saved_token(backend)
    if token and token_claims(token):
        log(f"Using the IQCC API token already saved for '{backend}' in {IQCC_CLOUD_CONFIG_FILE}.")
        return token, "saved"
    if not sys.stdin.isatty():
        return "", ""
    print()
    print(f"{CYAN}{BOLD}Paste the IQCC Cloud API token for backend '{backend}'{RESET} (input hidden).")
    print(f"{YELLOW}Press Enter to skip; you'll then pick the features yourself.{RESET}")
    try:
        token = getpass.getpass(f"{BOLD}Token ({backend}):{RESET} ").strip()
    except EOFError:
        token = ""
    return token, "prompt" if token else ""


def load_features_table() -> Optional[list[dict]]:
    url = features_table_url()
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            data = tomllib.loads(response.read().decode())
    except Exception as exc:
        log(f"WARNING: could not load the features table ({url}): {exc}")
        return None
    entries = data.get("entry", [])
    return [e for e in entries if isinstance(e, dict)]


def prompt_features(backend: str) -> list[str]:
    if not sys.stdin.isatty():
        err(
            f"No features found for '{backend}' and there is no terminal to ask. Pass "
            f"'--feature <name>' (repeatable; at least one of {', '.join(HARDWARE_LAYERS)})."
        )
    while True:
        print()
        print(f"{CYAN}{BOLD}Select the features for '{backend}'{RESET}")
        for i, feature in enumerate(FEATURES, 1):
            print(f"  {i}) {feature}")
        print(f"{YELLOW}One or more, separated by spaces or commas; at least one of "
              f"{', '.join(HARDWARE_LAYERS)}.{RESET}")
        try:
            raw = input(f"{BOLD}Features:{RESET} ")
        except EOFError:
            raw = ""
        picked, bad = [], []
        for item in raw.replace(",", " ").split():
            if item.isdigit() and 1 <= int(item) <= len(FEATURES):
                item = FEATURES[int(item) - 1]
            (picked if item in FEATURES else bad).append(item)
        if picked and not bad and any(f in HARDWARE_LAYERS for f in picked):
            return canonical_features(picked)
        print(f"{YELLOW}Invalid selection '{raw.strip()}', try again.{RESET}")


def resolve_testbed_features(backend: str, only_backend: bool, given: list[str]) -> list[str]:
    # Token -> structural check -> qpu claim must name the backend -> hash -> table.
    # No token or no match: --feature if it names a hardware layer, else a prompt.
    if not BACKEND_NAME.match(backend):
        err(f"Invalid backend name '{backend}'.")
    token, source = read_token(backend, only_backend)
    if token:
        claims = token_claims(token)
        if claims is None:
            err(f"The IQCC API token for '{backend}' does not look valid (expected a JWT with a 'qpu' claim).")
        if claims.get("qpu") != backend:
            err(f"The IQCC API token you gave is not for backend '{backend}'. Use that backend's token.")
        if source != "saved":
            TOKENS[backend] = token
        table = load_features_table() or []
        digest = token_hash(token)
        for entry in table:
            if digest in entry.get("hashes", []):
                features = canonical_features(set(entry.get("features", [])))
                if any(f in HARDWARE_LAYERS for f in features):
                    log(f"Features for '{backend}' (from its token): {', '.join(features)}.")
                    return features
        log(f"No features registered for this token; choose the features for '{backend}'.")
    if any(f in HARDWARE_LAYERS for f in given):
        return canonical_features(given)
    return prompt_features(backend)


def prompt_backend_names() -> list[str]:
    # Test-bed: free-text backend names (no list shown).
    if not sys.stdin.isatty():
        err("No backend given and there is no terminal to ask. Pass '--backend <name>' (repeatable).")
    while True:
        print()
        raw = input(f"{BOLD}Backend name(s), separated by spaces or commas:{RESET} ")
        names = list(dict.fromkeys(raw.replace(",", " ").split()))
        if names and all(BACKEND_NAME.match(n) for n in names):
            return names
        print(f"{YELLOW}Invalid backend name(s) '{raw.strip()}', try again.{RESET}")


def canonical_features(features) -> list[str]:
    # Canonical order, as copier's `features` value. Copier adds tunable_transmon under
    # tunable_coupler, so it is not added here.
    return [f for f in FEATURES if f in features]


def install_spec(backend: str, features: list[str]) -> str:
    # How install.py gets a backend: a plain name when BACKEND_TO_FEATURES gives its
    # hardware, else '<name>:<hardware>' (install.py records it in config/backends.toml).
    hardware = features_to_hardware(features)
    if backend in BACKEND_TO_FEATURES and features_to_hardware(BACKEND_TO_FEATURES[backend]) == hardware:
        return backend
    return f"{backend}:{hardware}"


def existing_projects(dest_dir: Path) -> list[str]:
    # Backends that already have a (non-empty) qualibrate project in the checkout.
    projects = dest_dir / "config" / "qualibrate" / "projects"
    if not projects.is_dir():
        return []
    return sorted(
        p.name for p in projects.iterdir()
        if (p / "config.toml").is_file() and (p / "config.toml").read_text().strip()
    )


def checkout_features(dest_dir: Path, migrate_from: Optional[str]) -> set[str]:
    # The features a checkout has today: what its answers file records (`features`;
    # `hardware_layers` or a single `hardware` in older checkouts), plus those of its
    # backends. Read before 'copier update' changes the answers.
    answers = (dest_dir / ".copier-answers.yml").read_text()
    features: set[str] = set()
    for key in ("features", "hardware_layers", "hardware"):
        match = re.search(rf"^{key}:\s*(\S+)", answers, re.MULTILINE)
        if match:
            features.update(match.group(1).strip("'\"").split(","))
    projects = dest_dir / "config" / "qualibrate" / "projects"
    renamed = [new for old, new in RENAMED_BACKENDS.items() if (projects / old).is_dir()]
    backends = existing_projects(dest_dir) + renamed + ([migrate_from] if migrate_from else [])
    for backend in backends:
        features.update(BACKEND_TO_FEATURES.get(backend, []))
    return features & set(FEATURES)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Render and install an iqcc-starter checkout.")
    parser.add_argument("dest_dir", nargs="?", default=DEFAULT_DEST)
    parser.add_argument(
        "--backend", action="append", default=[],
        help="Backend to set up (repeatable). Skips the prompt; with --update, adds "
        "the backend (widening the rendered features if it needs more).",
    )
    parser.add_argument(
        "--feature", action="append", choices=FEATURES, default=[],
        help="Extra feature to render (repeatable), on top of those the backends need. "
        "--update only ever adds features.",
    )
    parser.add_argument("--template", default=REPO_URL)
    parser.add_argument(
        "--vcs-ref", default=None,
        help=f"Template branch/tag. Default: '{VCS_REF}' for a fresh render; "
        "the newest tagged version for --update.",
    )
    parser.add_argument(
        "--update", action="store_true",
        help="Update an existing checkout via 'copier update' (to --vcs-ref, "
        "default: the newest tagged template version), then re-run install.py.",
    )
    return parser.parse_args()


def is_rendered_checkout(dest_dir: Path) -> bool:
    return (dest_dir / ".copier-answers.yml").is_file()


def run_copier_copy(dest_dir: Path, template: str, vcs_ref: str, features: list[str]) -> None:
    os_choice = detect_os()
    log(f"Rendering checkout into '{dest_dir}' (os={os_choice} [auto-detected], features: {', '.join(features)})...")
    copier_cmd = [
        "copier", "copy", template, str(dest_dir),
        "--vcs-ref", vcs_ref,
        "-d", f"os={os_choice}",
        "-d", "environment=workstation",
        "-d", f"features={','.join(features)}",
        "--trust",
    ]
    try:
        subprocess.run(copier_cmd, check=True)
    except subprocess.CalledProcessError as exc:
        err(f"'copier copy' failed with exit code {exc.returncode}.")


def run_copier_update(dest_dir: Path, vcs_ref: Optional[str], features: list[str]) -> None:
    # Re-applies the template at vcs_ref (default: copier picks the newest
    # tagged version) on top of the user's edits (3-way merge against the
    # version recorded in .copier-answers.yml). Previous answers are kept;
    # overlapping edits are left as inline conflict markers.
    log(f"Updating '{dest_dir}' to template version '{vcs_ref or 'latest'}'...")
    copier_cmd = [
        "copier", "update", str(dest_dir),
        *(["--vcs-ref", vcs_ref] if vcs_ref else []),
        "-d", f"features={','.join(features)}",
        "--skip-answered",
        "--defaults",
        "--conflict", "inline",
        "--trust",
    ]
    try:
        subprocess.run(copier_cmd, check=True)
    except subprocess.CalledProcessError as exc:
        err(f"'copier update' failed with exit code {exc.returncode}.")


def git_commit_all(dest_dir: Path, message: str) -> None:
    # Stage everything and commit; no-op when the tree is already clean.
    # Falls back to a throwaway identity (for this one commit only, never
    # written to git config) when the machine has none configured.
    def git(*args: str, **kw):
        return subprocess.run(["git", *args], cwd=dest_dir, **kw)

    try:
        git("add", "-A", check=True)
        status = git("status", "--porcelain", check=True, capture_output=True, text=True)
        if not status.stdout.strip():
            return
        identity = git("config", "user.email", capture_output=True, text=True)
        fallback = (
            [] if identity.stdout.strip()
            else ["-c", "user.name=iqcc-setup", "-c", "user.email=iqcc-setup@localhost"]
        )
        git(*fallback, "commit", "-q", "-m", message, check=True)
    except subprocess.CalledProcessError as exc:
        err(f"git failed with exit code {exc.returncode}.")


def init_git_repo(dest_dir: Path) -> None:
    # 'copier update' only works on a git-tracked project with a clean tree.
    log("Initialising git repository...")
    try:
        subprocess.run(["git", "init", "-q"], cwd=dest_dir, check=True)
    except subprocess.CalledProcessError as exc:
        err(f"'git init' failed with exit code {exc.returncode}.")
    git_commit_all(dest_dir, "Initial render of iqcc-starter template")


def run_install(
    dest_dir: Path,
    backends: list[str],
    iqcc_setup: bool = True,
    migrate_from: Optional[str] = None,
) -> None:
    env = uv_subprocess_env()
    # Test-bed: tokens already read here go to install.py, so it doesn't ask again.
    for backend, token in TOKENS.items():
        env.setdefault(f"{TOKEN_ENV_VAR}_{backend.upper()}", token)
    log(f"Running install.py inside '{dest_dir}'...")
    cmd = ["uv", "run", "install.py"]
    for backend in backends:
        cmd += ["--backend", backend]
    if migrate_from:
        cmd += ["--migrate-from", migrate_from]
    stdin = None
    if not iqcc_setup:
        # Skip the token / state-download step entirely (and never prompt).
        cmd.append("--no-iqcc-setup")
        stdin = subprocess.DEVNULL
    try:
        subprocess.run(
            cmd, cwd=dest_dir, check=True, env=env, stdin=stdin,
        )
    except subprocess.CalledProcessError as exc:
        err(f"'uv run install.py' failed with exit code {exc.returncode}.")


def legacy_backend(dest_dir: Path) -> Optional[str]:
    # A checkout rendered when a checkout held a single backend recorded it in
    # .copier-answers.yml (and pyproject.toml's [tool.iqcc] project-name). Read
    # it before 'copier update' drops both.
    answers = (dest_dir / ".copier-answers.yml").read_text()
    match = re.search(r"^backend:\s*(\S+)", answers, re.MULTILINE)
    if match:
        name = match.group(1).strip("'\"")
        return RENAMED_BACKENDS.get(name, name)
    match = re.search(
        r"^project-name\s*=\s*\"([^\"]+)\"",
        (dest_dir / "pyproject.toml").read_text(),
        re.MULTILINE,
    )
    return RENAMED_BACKENDS.get(match.group(1), match.group(1)) if match else None


def find_conflict_files(dest_dir: Path) -> list[str]:
    # Tracked and new (non-ignored) files in the working tree containing
    # copier's inline conflict markers at the start of a line.
    result = subprocess.run(
        ["git", "grep", "-l", "-I", "--untracked", "--exclude-standard",
         "-E", "^(<<<<<<<|>>>>>>>) ", "--", "."],
        cwd=dest_dir, capture_output=True, text=True,
    )
    return result.stdout.split()

def no_base_conflicts(dest_dir: Path, files: list[str]) -> list[str]:
    # Conflicted files with no (or an empty) merge base: they existed in the
    # checkout before the template shipped them (e.g. added by hand), so the
    # local copy is usually an older draft of the template's file.
    result = subprocess.run(
        ["git", "ls-files", "-u", "--", *files],
        cwd=dest_dir, capture_output=True, text=True,
    )
    bases: dict[str, str] = {}
    for line in result.stdout.splitlines():
        meta, path = line.split("\t", 1)
        _, sha, stage = meta.split()
        bases.setdefault(path, "")
        if stage == "1":
            bases[path] = sha
    empty = "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"
    return [f for f in files if f in bases and bases[f] in ("", empty)]


def no_base_hint(dest_dir: Path, files: list[str]) -> str:
    fresh = no_base_conflicts(dest_dir, files)
    if not fresh:
        return ""
    return (
        "\nThese files existed in your checkout before the template shipped them, so the "
        "'before updating' side is probably an older copy of the same file:\n  "
        + "\n  ".join(fresh)
        + "\nIf you never edited them, take the template's version: "
        "'git checkout --theirs -- " + " ".join(fresh) + "'"
    )


def template_version(dest_dir: Path) -> str:
    # The version copier recorded in .copier-answers.yml after a copy/update.
    answers = (dest_dir / ".copier-answers.yml").read_text()
    match = re.search(r"^_commit:\s*(\S+)", answers, re.MULTILINE)
    return match.group(1) if match else "unknown"


# Per-machine files that older checkouts committed; the template now gitignores
# them. install.py regenerates the config (absolute paths); 'qualibrate start'
# copies its own demo nodes into calibrations/.
MACHINE_CONFIG = [
    "config/qualibrate/config.toml",
    "config/qualibrate/projects",
    "config/qualibrate/calibrations",
]


def untrack_machine_config(dest_dir: Path) -> None:
    # Stop tracking them; the files stay on disk. A no-op once untracked.
    result = subprocess.run(
        ["git", "rm", "-r", "-q", "--cached", "--ignore-unmatch", "--", *MACHINE_CONFIG],
        cwd=dest_dir, capture_output=True, text=True,
    )
    if result.returncode != 0:
        log(f"WARNING: could not untrack the qualibrate config: {result.stderr.strip()}")


def update_checkout(
    dest_dir: Path, vcs_ref: Optional[str], add_backends: list[str], add_features: list[str]
) -> None:
    if not is_rendered_checkout(dest_dir):
        err(f"'{dest_dir}' is not a rendered iqcc-starter checkout, so there is nothing to update.")
    # copier update needs a clean tree; this commit is also the restore point.
    git_commit_all(dest_dir, "Before template update")
    migrate_from = legacy_backend(dest_dir)
    if migrate_from:
        log(f"Single-backend checkout ('{migrate_from}'): it becomes qualibrate project '{migrate_from}'.")
    # Backends to add: not yet projects (an existing one keeps its local state).
    projects = dest_dir / "config" / "qualibrate" / "projects"
    configured = existing_projects(dest_dir) + [
        new for old, new in RENAMED_BACKENDS.items() if (projects / old).is_dir()
    ]
    new_backends = [b for b in add_backends if b not in configured and b != migrate_from]
    # Features only widen: what the checkout has, plus what new backends and --feature add.
    features = checkout_features(dest_dir, migrate_from)
    new_specs = []
    for backend in new_backends:
        needed = resolve_features(backend, len(new_backends) == 1, add_features)
        for feature in canonical_features(set(needed) - features):
            log(f"Backend '{backend}' needs the '{feature}' feature; adding it.")
        features.update(needed)
        new_specs.append(install_spec(backend, needed))
    for feature in canonical_features(set(add_features) - features):
        log(f"Adding the '{feature}' feature.")
    features.update(add_features)
    run_copier_update(dest_dir, vcs_ref, canonical_features(features))
    # copier leaves overlapping edits as inline conflict markers; never run
    # install.py on, or commit, files that still contain them.
    conflicted = find_conflict_files(dest_dir)
    if conflicted:
        err(
            "'copier update' left merge conflicts in:\n  "
            + "\n  ".join(conflicted)
            + "\nResolve the <<<<<<< / ======= / >>>>>>> markers, then run "
            f"'uv run install.py --no-iqcc-setup{f' --migrate-from {migrate_from}' if migrate_from else ''}'"
            f"{''.join(f' and then uv run install.py --backend {s}' for s in new_specs)}, "
            f"'git rm -r -q --cached --ignore-unmatch -- {' '.join(MACHINE_CONFIG)}', "
            "'git add -A' and commit "
            "(nothing was installed or committed). To abandon the update: "
            "'git reset --hard HEAD && git clean -fd' (restores the pre-update commit)."
            + no_base_hint(dest_dir, conflicted)
        )
    # The token and QPU state are already set up; install.py only needs to
    # sync dependencies and qualibrate config for the new template version.
    run_install(dest_dir, [], iqcc_setup=False, migrate_from=migrate_from)
    if new_backends:
        # Only the new backends: they get the token / state-download step, the
        # existing ones are left alone.
        run_install(dest_dir, new_specs)
    untrack_machine_config(dest_dir)
    version = template_version(dest_dir)
    message = f"Update iqcc-starter template to {version}"
    if new_backends:
        message += f" (added backends: {', '.join(new_backends)})"
    if migrate_from:
        message += f" (migrated to multi-backend: '{migrate_from}' is now a qualibrate project)"
    git_commit_all(dest_dir, message)
    log(f"Done. Checkout at {dest_dir} updated to {version}")


def main() -> None:
    args = parse_args()
    check_prereqs()
    dest_dir = (Path.cwd() / Path(args.dest_dir).expanduser()).resolve()
    if args.update:
        update_checkout(dest_dir, args.vcs_ref, args.backend, args.feature)
        return
    check_existing_dest(dest_dir)
    if not args.backend:
        args.backend = prompt_backends() if EDITION == "public" else prompt_backend_names()
    args.backend = list(dict.fromkeys(args.backend))
    log(f"Selected backends: {', '.join(args.backend)}.")
    features: set[str] = set(args.feature)
    specs = []
    for backend in args.backend:
        needed = resolve_features(backend, len(args.backend) == 1, args.feature)
        features.update(needed)
        specs.append(install_spec(backend, needed))
    run_copier_copy(dest_dir, args.template, args.vcs_ref or VCS_REF, canonical_features(features))
    init_git_repo(dest_dir)
    run_install(dest_dir, specs)
    git_commit_all(dest_dir, "Initial install: qualibrate config and QUAM state")
    log(f"Done. Checkout ready at {dest_dir}")


if __name__ == "__main__":
    main()
