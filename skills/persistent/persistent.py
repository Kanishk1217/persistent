#!/usr/bin/env python3
"""persistent: mechanical gates for an order-of-magnitude improvement loop.

An agent can say "tests pass, 100x faster". This script is how it proves it:
it records a baseline, hashes the check files so they cannot be weakened,
breaks the code on purpose to prove the checks can fail, counts passes against
a budget, discounts noisy metrics, and reports the real ratio against the
target. Standard library only, Python 3.9+.

Run state lives in ./.persistent/state.json, the per-project mode flag in
./.persistent/mode. A global mode flag lives in ~/.claude/.persistent-active
(CLAUDE_CONFIG_DIR overrides ~/.claude).
Exit codes: 0 ok, 1 check failed, 2 usage or metric error, 3 locked file
changed, 5 canary check is blind, 6 restore failed, 7 run is closed.
"""
import argparse
import fnmatch
import hashlib
import json
import os
import shlex
import shutil
import statistics
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

STATE_DIR = ".persistent"
STATE_PATH = os.path.join(STATE_DIR, "state.json")
PROJECT_MODE = os.path.join(STATE_DIR, "mode")
OK, CHECK_FAILED, USAGE, TAMPERED, BLIND, NOT_RESTORED, RUN_CLOSED = 0, 1, 2, 3, 5, 6, 7
# level: (max passes, consecutive green passes without gain before the run stops)
LEVEL_RULES = {"lite": (3, 1), "full": (8, 2), "ultra": (20, 3)}
LEVELS = tuple(LEVEL_RULES)
MAX_BLOCKS = 3  # Stop-hook nudges allowed without a new verify, so a stuck agent can still end


class Fail(Exception):
    """A user-facing failure that maps to an exit code."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


def sh(cmd: str, timeout: int) -> Tuple[int, str]:
    """Run a shell command the user supplied. Returns (exit code, stdout)."""
    # No .pyc: a same-size edit in the same second would otherwise run stale
    # bytecode and make a sabotaged check look blind.
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    try:
        done = subprocess.run(
            cmd, shell=True, capture_output=True, text=True, timeout=timeout, env=env
        )
    except subprocess.TimeoutExpired:
        return 124, ""
    return done.returncode, done.stdout


def sha(path: str) -> str:
    try:
        with open(path, "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()
    except OSError as exc:
        raise Fail(USAGE, "cannot read locked file %s: %s" % (path, exc))


def ensure_state_dir() -> None:
    """Create .persistent/ with a catch-all .gitignore so it is never committed."""
    os.makedirs(STATE_DIR, exist_ok=True)
    ignore = os.path.join(STATE_DIR, ".gitignore")
    if not os.path.exists(ignore):
        with open(ignore, "w") as fh:
            fh.write("*\n")


def load() -> Dict[str, Any]:
    try:
        with open(STATE_PATH) as fh:
            return json.load(fh)
    except FileNotFoundError:
        raise Fail(USAGE, "no state here. Run `init` first.")


def save(state: Dict[str, Any]) -> None:
    ensure_state_dir()
    with open(STATE_PATH, "w") as fh:
        json.dump(state, fh, indent=2)


def measure(state: Dict[str, Any]) -> Tuple[float, float]:
    """Median of the metric over `runs` runs, and the relative spread (max-min)/median."""
    values: List[float] = []
    for _ in range(state["runs"]):
        code, out = sh(state["metric"], state["timeout"])
        lines = [ln for ln in out.splitlines() if ln.strip()]
        if code != 0 or not lines:
            raise Fail(USAGE, "metric command failed (exit %d)" % code)
        try:
            values.append(float(lines[-1]))
        except ValueError:
            raise Fail(USAGE, "metric output is not a number: %r" % lines[-1])
    value = statistics.median(values)
    if value <= 0:
        raise Fail(USAGE, "metric must be greater than 0, got %s. It is too coarse to "
                          "measure this result: print more digits or use a bigger workload." % value)
    return value, (max(values) - min(values)) / value


def ratio(state: Dict[str, Any], value: float) -> float:
    base = state["baseline"]
    return base / value if state["direction"] == "lower" else value / base


def tampered(state: Dict[str, Any]) -> List[str]:
    return [p for p, h in state["locked"].items() if not os.path.exists(p) or sha(p) != h]


def is_test_file(path: str) -> bool:
    parts = path.split("/")
    name = parts[-1]
    if any(d in ("tests", "test", "__tests__", "spec") for d in parts[:-1]):
        return True
    patterns = ("test_*.py", "*_test.py", "conftest.py", "*.test.*", "*.spec.*", "*_test.go", "*Test.java")
    return any(fnmatch.fnmatch(name, pat) for pat in patterns)


def discover_tests() -> List[str]:
    """Tracked files that look like tests. Needs git, because 'tracked' is what makes the list trustworthy."""
    try:
        done = subprocess.run(["git", "ls-files"], capture_output=True, text=True)
    except FileNotFoundError:
        raise Fail(USAGE, "--autolock needs git on PATH. Pass --lock explicitly instead.")
    if done.returncode != 0:
        raise Fail(USAGE, "--autolock needs a git repository. Pass --lock explicitly instead.")
    return [p for p in done.stdout.splitlines() if is_test_file(p)]


def cmd_init(a: argparse.Namespace) -> int:
    if os.path.exists(STATE_PATH) and not a.force:
        raise Fail(USAGE, "already initialised. Use --force to start over.")
    locked = list(a.lock)
    if a.autolock:
        locked += [p for p in discover_tests() if p not in locked]
    budget, stall_limit = LEVEL_RULES[a.level]
    state = {
        "check": a.check, "metric": a.metric, "target": a.target,
        "direction": a.direction, "runs": a.runs, "timeout": a.timeout,
        "locked": {p: sha(p) for p in locked}, "baseline": None, "base_spread": 0.0,
        "level": a.level, "budget": a.max_passes or budget, "stall_limit": stall_limit,
        "passes": 0, "stalls": 0, "best": 1.0, "blocks": 0,
        "open": True, "closed_reason": None, "ledger": [], "canary": None,
    }
    code, _ = sh(a.check, a.timeout)
    if code != 0:
        raise Fail(CHECK_FAILED, "baseline check is already failing (exit %d). Fix it first." % code)
    state["baseline"], state["base_spread"] = measure(state)
    save(state)
    print("baseline=%s direction=%s target=%sx locked=%d files level=%s budget=%d passes" % (
        state["baseline"], a.direction, a.target, len(state["locked"]), a.level, state["budget"]))
    if a.runs == 1:
        print("note: --runs 1 means noise is unknown, so ratios are taken at face value. Use --runs 3 or more.")
    return OK


def close_reason(state: Dict[str, Any], conservative: Optional[float]) -> Optional[str]:
    if conservative is not None and conservative >= state["target"]:
        return "target met"
    if state["passes"] >= state["budget"]:
        return "budget exhausted"
    if state["stalls"] >= state["stall_limit"]:
        return "stalled: %d green passes with no gain" % state["stalls"]
    return None


def cmd_verify(a: argparse.Namespace) -> int:
    state = load()
    if not state["open"]:
        print("RUN CLOSED (%s). Report the result, or start over with init --force." % state["closed_reason"])
        return RUN_CLOSED
    bad = tampered(state)
    if bad:
        print("LOCKED FILE CHANGED: %s" % ", ".join(bad))
        print("A check was edited after baseline. Revert it, or re-run init if the change is real.")
        return TAMPERED
    code, _ = sh(state["check"], state["timeout"])
    entry: Dict[str, Any] = {"t": int(time.time()), "check_ok": code == 0,
                             "value": None, "ratio": None, "conservative": None, "spread": None}
    state["passes"] += 1
    state["blocks"] = 0
    if code == 0:
        value, spread = measure(state)
        raw = ratio(state, value)
        cons = raw / (1 + state["base_spread"] + spread)  # discount the noise on both measurements
        entry.update(value=value, ratio=round(raw, 4), conservative=round(cons, 4), spread=round(spread, 4))
        if cons > state["best"]:
            state["best"], state["stalls"] = cons, 0
        else:
            state["stalls"] += 1
    reason = close_reason(state, entry["conservative"])
    if reason:
        state["open"], state["closed_reason"] = False, reason
    state["ledger"].append(entry)
    save(state)
    if code != 0:
        print("CHECK FAILED (exit %d). This pass does not count as a gain." % code)
    else:
        print("value=%s baseline=%s ratio=%sx (noise-adjusted %sx, spread %.1f%%) target=%sx %s" % (
            entry["value"], state["baseline"], entry["ratio"], entry["conservative"],
            entry["spread"] * 100, state["target"],
            "TARGET MET" if reason == "target met" else "target not met"))
    print("pass %d/%d, no-gain streak %d/%d" % (
        state["passes"], state["budget"], state["stalls"], state["stall_limit"]))
    if reason:
        print("RUN CLOSED: %s" % reason)
    return OK if code == 0 else CHECK_FAILED


def cmd_close(a: argparse.Namespace) -> int:
    state = load()
    state["open"], state["closed_reason"] = False, "closed early: %s" % a.reason
    save(state)
    print("run closed (%s)" % state["closed_reason"])
    return OK


def cmd_canary(a: argparse.Namespace) -> int:
    state = load()
    timeout = state["timeout"]
    try:
        broke, _ = sh(a.break_cmd, timeout)
        caught_code, _ = sh(state["check"], timeout)
    finally:
        sh(a.restore, timeout)
    restored, _ = sh(state["check"], timeout)
    if broke != 0:
        raise Fail(USAGE, "the break command failed, so nothing was proven")
    if restored != 0:
        return _canary_exit(NOT_RESTORED, "restore did not bring the check back to green")
    if caught_code == 0:
        state["canary"] = "blind"
        save(state)
        return _canary_exit(BLIND, "check stayed green on broken code. It cannot fail. Fix the check.")
    state["canary"] = "caught"
    save(state)
    print("canary caught: the check went red on broken code and green after restore")
    return OK


def _canary_exit(code: int, message: str) -> int:
    print("CANARY: " + message)
    return code


def cmd_report(a: argparse.Namespace) -> int:
    state = load()
    good = [e for e in state["ledger"] if e["check_ok"]]
    last: Optional[Dict[str, Any]] = good[-1] if good and state["ledger"][-1]["check_ok"] else None
    best = max((e["conservative"] for e in good), default=None)
    canary = {"caught": "caught", "blind": "BLIND, checks cannot be trusted", None: "skipped, never run"}[state["canary"]]
    print("aimed %sx, got %s" % (state["target"], "%sx" % last["conservative"] if last else "no passing result"))
    if last:
        print("raw ratio %sx, noise spread %.1f%% (the first number is the raw ratio shrunk by that noise)" % (
            last["ratio"], last["spread"] * 100))
    print("passes: %d of %d (%d passed the check)" % (len(state["ledger"]), state["budget"], len(good)))
    print("best noise-adjusted ratio seen: %s" % (("%sx" % best) if best is not None else "none"))
    print("run: %s" % ("open" if state["open"] else "closed (%s)" % state["closed_reason"]))
    print("canary: %s" % canary)
    print("locked files: %d" % len(state["locked"]))
    met = last is not None and last["conservative"] >= state["target"]
    if met and state["canary"] == "caught":
        print("verdict: target met with checks proven able to fail")
    elif met:
        print("verdict: target met, but the checks were not proven able to fail")
    else:
        print("verdict: target not met. Report the real ratio and the bottleneck, not the target.")
    return OK


# ---- mode: a project flag and a global flag ----------------------------------

def config_dir() -> str:
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")


def global_mode_file() -> str:
    return os.path.join(config_dir(), ".persistent-active")


def _level_in(path: str) -> Optional[str]:
    try:
        with open(path) as fh:
            level = fh.readline().strip()
    except FileNotFoundError:
        return None
    return level if level in LEVELS else "full"


def read_mode() -> Optional[Tuple[str, str]]:
    """(level, scope) for the current directory: the project flag wins over the global one."""
    level = _level_in(PROJECT_MODE)
    if level:
        return level, "project"
    level = _level_in(global_mode_file())
    return (level, "global") if level else None


def cmd_mode(a: argparse.Namespace) -> int:
    path = global_mode_file() if a.is_global else PROJECT_MODE
    scope = "global" if a.is_global else "project"
    if a.state == "on":
        if scope == "project":
            ensure_state_dir()
        else:
            os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(a.level + "\n")
        print("persistent mode on (%s) [%s]" % (a.level, scope))
    elif a.state == "off":
        if os.path.exists(path):
            os.remove(path)
        if os.path.exists(STATE_PATH):
            state = load()
            if state["open"]:
                state["open"], state["closed_reason"] = False, "closed early: mode turned off"
                save(state)
        rest = read_mode()
        print("persistent mode off [%s]" % scope + (
            ". Still on via the %s flag." % rest[1] if rest else ""))
    else:
        mode = read_mode()
        print("persistent mode on (%s) [%s]" % mode if mode else "persistent mode off")
    return OK


HOOK_TEXT = (
    "PERSISTENT MODE ACTIVE (level: %s). For a big target, follow the persistent skill: "
    "restate it as an order-of-magnitude goal with invariants, wire the checks with "
    "persistent.py init, run the canary, loop with verify, finish with an independent "
    "verifier and the report. For small edits, work normally. Never claim a target the "
    "report did not confirm."
)


def stop_hook() -> int:
    """Block the turn from ending while a run is open, within a bounded number of nudges."""
    try:
        state = load()
    except Fail:
        return OK  # no run in this project: nothing to enforce
    blocks = state.get("blocks", 0)
    if not state["open"] or blocks >= MAX_BLOCKS:
        return OK
    state["blocks"] = blocks + 1
    save(state)
    me = shlex.quote(os.path.abspath(__file__))
    print(json.dumps({"decision": "block", "reason": (
        "A persistent run is still open: pass %d of %d, best noise-adjusted ratio %.4gx, target %sx. "
        "Make the next single change and run `python3 %s verify`. If you truly must stop, run "
        "`python3 %s close --reason \"...\"` and then `report`, and say why."
        % (state["passes"], state["budget"], state["best"], state["target"], me, me))}))
    return OK


def cmd_hook(a: argparse.Namespace) -> int:
    """SessionStart, UserPromptSubmit and Stop hook entry point."""
    payload: Dict[str, Any] = {}
    raw = "" if sys.stdin.isatty() else sys.stdin.read()
    if raw.strip():
        try:
            loaded = json.loads(raw)
            payload = loaded if isinstance(loaded, dict) else {}
        except ValueError:
            pass  # a hook must never break the prompt; fall back to defaults
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and os.path.isdir(cwd):
        os.chdir(cwd)
    event = payload.get("hook_event_name") or "UserPromptSubmit"
    if event == "Stop":
        return stop_hook()
    mode = read_mode()
    if mode:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": event, "additionalContext": HOOK_TEXT % mode[0]}}))
    return OK


def cmd_statusline(a: argparse.Namespace) -> int:
    payload: Dict[str, Any] = {}
    raw = "" if sys.stdin.isatty() else sys.stdin.read()
    if raw.strip():
        try:
            loaded = json.loads(raw)
            payload = loaded if isinstance(loaded, dict) else {}
        except ValueError:
            pass  # a status line must never error; show the badge for the current directory
    workspace = payload.get("workspace")
    cwd = payload.get("cwd") or (workspace.get("current_dir") if isinstance(workspace, dict) else None)
    if isinstance(cwd, str) and os.path.isdir(cwd):
        os.chdir(cwd)
    mode = read_mode()
    if not mode:
        return OK
    badge = "∞ persistent" + ("" if mode[0] == "full" else ":" + mode[0])
    try:
        state = load()
    except Fail:
        state = {"open": False}
    if state["open"]:
        badge += " %d/%d" % (state["passes"], state["budget"])
    print(badge, end="")
    return OK


# ---- status line installer ----------------------------------------------------

WRAPPER = """#!/usr/bin/env bash
# Generated by persistent.py install-statusline. Re-run it to regenerate.
input=$(cat)
prev=%s
script=%s
[ -f "$script" ] || script=$(find "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/plugins" -path '*skills/persistent/persistent.py' 2>/dev/null | sort | tail -n 1)
a=""
[ -n "$prev" ] && a=$(printf '%%s' "$input" | bash -c "$prev")
b=""
[ -n "$script" ] && b=$(printf '%%s' "$input" | python3 -I "$script" statusline)
printf '%%s' "$a${a:+${b:+ }}$b"
"""


def cmd_install_statusline(a: argparse.Namespace) -> int:
    base = config_dir()
    settings_path = a.settings or os.path.join(base, "settings.json")
    wrapper_path = os.path.join(base, "persistent-statusline.sh")
    raw = ""
    settings: Dict[str, Any] = {}
    if os.path.exists(settings_path):
        with open(settings_path) as fh:
            raw = fh.read()
        try:
            settings = json.loads(raw)
        except ValueError as exc:
            raise Fail(USAGE, "%s is not valid JSON: %s" % (settings_path, exc))
    prev = (settings.get("statusLine") or {}).get("command", "")
    if "persistent-statusline.sh" in prev:
        print("already installed: %s" % prev)
        return OK
    new_cmd = "bash " + shlex.quote(wrapper_path)
    if a.dry_run:
        print("would write %s (chaining %r) and point statusLine at it" % (wrapper_path, prev))
        return OK
    os.makedirs(base, exist_ok=True)
    with open(wrapper_path, "w") as fh:
        script = os.path.realpath(__file__)
        stable = os.path.join(base, "plugins", "marketplaces", "persistent", "skills", "persistent", "persistent.py")
        if os.sep + "cache" + os.sep in script and os.path.exists(stable):
            script = stable  # the cache path carries a version and goes stale on update
        fh.write(WRAPPER % (shlex.quote(prev), shlex.quote(script)))
    os.chmod(wrapper_path, 0o755)
    backup = ""
    if raw:
        backup = "%s.bak-persistent-%s" % (settings_path, time.strftime("%Y%m%d-%H%M%S"))
        shutil.copyfile(settings_path, backup)
    old_json = json.dumps(prev)
    if prev and raw.count(old_json) == 1:
        text = raw.replace(old_json, json.dumps(new_cmd))  # keep the file's own formatting
    else:
        settings["statusLine"] = {"type": "command", "command": new_cmd}
        text = json.dumps(settings, indent=2) + "\n"
    with open(settings_path, "w") as fh:
        fh.write(text)
    print("status line installed. wrapper: %s%s" % (wrapper_path, ("  backup: " + backup) if backup else ""))
    return OK


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="persistent", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init", help="record config and baseline, open a run")
    i.add_argument("--check", required=True, help="command that exits 0 while correctness holds (tests)")
    i.add_argument("--metric", required=True, help="command whose last stdout line is one number")
    i.add_argument("--target", required=True, type=float, help="wanted ratio, e.g. 100 for 100x")
    i.add_argument("--direction", choices=["lower", "higher"], default="lower",
                   help="lower: smaller metric is better (time). higher: bigger is better (throughput)")
    i.add_argument("--level", choices=LEVELS, default="full", help="sets the pass budget and stall limit")
    i.add_argument("--max-passes", type=int, default=0, help="override the level's pass budget")
    i.add_argument("--lock", nargs="*", default=[], help="files that must not change (tests, benchmark)")
    i.add_argument("--autolock", action="store_true", help="also lock every tracked test file (needs git)")
    i.add_argument("--runs", type=int, default=3, help="metric runs per measurement; median and spread are used")
    i.add_argument("--timeout", type=int, default=600, help="seconds per command")
    i.add_argument("--force", action="store_true")
    i.set_defaults(fn=cmd_init)
    sub.add_parser("verify", help="run locks, check and metric; count the pass").set_defaults(fn=cmd_verify)
    c = sub.add_parser("canary", help="break the code on purpose; the check must go red")
    c.add_argument("--break", dest="break_cmd", required=True, help="command that breaks the code under test")
    c.add_argument("--restore", required=True, help="command that undoes the break")
    c.set_defaults(fn=cmd_canary)
    cl = sub.add_parser("close", help="end the run early, with a reason")
    cl.add_argument("--reason", required=True)
    cl.set_defaults(fn=cmd_close)
    sub.add_parser("report", help="print the honest summary").set_defaults(fn=cmd_report)
    m = sub.add_parser("mode", help="turn persistent mode on or off (this project, or --global)")
    m.add_argument("state", choices=["on", "off", "status"])
    m.add_argument("level", nargs="?", choices=LEVELS, default="full")
    m.add_argument("--global", dest="is_global", action="store_true", help="apply to every project")
    m.set_defaults(fn=cmd_mode)
    sub.add_parser("hook", help="hook entry point (reads the hook JSON on stdin)").set_defaults(fn=cmd_hook)
    sub.add_parser("statusline", help="print the badge for the status line").set_defaults(fn=cmd_statusline)
    s = sub.add_parser("install-statusline", help="add the badge to your status line, keeping the current one")
    s.add_argument("--settings", help="settings.json to edit (default: <config dir>/settings.json)")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(fn=cmd_install_statusline)
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except Fail as exc:
        print("error: %s" % exc, file=sys.stderr)
        return exc.code


if __name__ == "__main__":
    sys.exit(main())
