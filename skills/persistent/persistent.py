#!/usr/bin/env python3
"""persistent: mechanical gates for an order-of-magnitude improvement loop.

An agent can say "tests pass, 100x faster". This script is how it proves it:
it records a baseline, hashes the check files so they cannot be weakened,
breaks the code on purpose to prove the checks can fail, and reports the real
ratio against the target. Standard library only, Python 3.9+.

State lives in ./.persistent/state.json (relative to the current directory).
The on/off mode flag lives in ~/.claude/.persistent-active (CLAUDE_CONFIG_DIR overrides ~/.claude).
Exit codes: 0 ok, 1 check failed, 2 usage or metric error, 3 locked file
changed, 5 canary check is blind, 6 restore failed.
"""
import argparse
import hashlib
import json
import os
import statistics
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

STATE_PATH = os.path.join(".persistent", "state.json")
OK, CHECK_FAILED, USAGE, TAMPERED, BLIND, NOT_RESTORED = 0, 1, 2, 3, 5, 6
LEVELS = ("lite", "full", "ultra")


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


def load() -> Dict[str, Any]:
    try:
        with open(STATE_PATH) as fh:
            return json.load(fh)
    except FileNotFoundError:
        raise Fail(USAGE, "no state here. Run `init` first.")


def save(state: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    with open(STATE_PATH, "w") as fh:
        json.dump(state, fh, indent=2)


def measure(state: Dict[str, Any]) -> float:
    """Median of the metric command over `runs` runs. Last stdout line is the number."""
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
    return value


def ratio(state: Dict[str, Any], value: float) -> float:
    base = state["baseline"]
    return base / value if state["direction"] == "lower" else value / base


def tampered(state: Dict[str, Any]) -> List[str]:
    return [p for p, h in state["locked"].items() if not os.path.exists(p) or sha(p) != h]


def cmd_init(a: argparse.Namespace) -> int:
    if os.path.exists(STATE_PATH) and not a.force:
        raise Fail(USAGE, "already initialised. Use --force to start over.")
    state = {
        "check": a.check, "metric": a.metric, "target": a.target,
        "direction": a.direction, "runs": a.runs, "timeout": a.timeout,
        "locked": {p: sha(p) for p in a.lock}, "baseline": None,
        "ledger": [], "canary": None,
    }
    code, _ = sh(a.check, a.timeout)
    if code != 0:
        raise Fail(CHECK_FAILED, "baseline check is already failing (exit %d). Fix it first." % code)
    state["baseline"] = measure(state)
    save(state)
    print("baseline=%s direction=%s target=%sx locked=%d files" % (
        state["baseline"], a.direction, a.target, len(state["locked"])))
    return OK


def cmd_verify(a: argparse.Namespace) -> int:
    state = load()
    bad = tampered(state)
    if bad:
        print("LOCKED FILE CHANGED: %s" % ", ".join(bad))
        print("A check was edited after baseline. Revert it, or re-run init if the change is real.")
        return TAMPERED
    code, _ = sh(state["check"], state["timeout"])
    entry = {"t": int(time.time()), "check_ok": code == 0, "value": None, "ratio": None}
    if code == 0:
        entry["value"] = measure(state)
        entry["ratio"] = round(ratio(state, entry["value"]), 4)
    state["ledger"].append(entry)
    save(state)
    if code != 0:
        print("CHECK FAILED (exit %d). This pass does not count." % code)
        return CHECK_FAILED
    met = entry["ratio"] >= state["target"]
    print("value=%s baseline=%s ratio=%sx target=%sx %s" % (
        entry["value"], state["baseline"], entry["ratio"], state["target"],
        "TARGET MET" if met else "target not met"))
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
    best = max((e["ratio"] for e in good), default=None)
    canary = {"caught": "caught", "blind": "BLIND, checks cannot be trusted", None: "skipped, never run"}[state["canary"]]
    print("aimed %sx, got %s" % (state["target"], "%sx" % last["ratio"] if last else "no passing result"))
    print("passes verified: %d (%d passed the check)" % (len(state["ledger"]), len(good)))
    print("best passing ratio seen: %s" % (("%sx" % best) if best is not None else "none"))
    print("canary: %s" % canary)
    print("locked files: %d" % len(state["locked"]))
    if last and last["ratio"] >= state["target"] and state["canary"] == "caught":
        print("verdict: target met with checks proven able to fail")
    elif last and last["ratio"] >= state["target"]:
        print("verdict: target met, but the checks were not proven able to fail")
    else:
        print("verdict: target not met. Report the real ratio and the bottleneck, not the target.")
    return OK


def mode_file() -> str:
    """Global on/off flag, shared by the toggle, the hook and the status line."""
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    return os.path.join(base, ".persistent-active")


def read_mode() -> Optional[str]:
    try:
        with open(mode_file()) as fh:
            level = fh.readline().strip()
    except FileNotFoundError:
        return None
    return level if level in LEVELS else "full"


def cmd_mode(a: argparse.Namespace) -> int:
    path = mode_file()
    if a.state == "on":
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(a.level + "\n")
        print("persistent mode on (%s)" % a.level)
    elif a.state == "off":
        if os.path.exists(path):
            os.remove(path)
        print("persistent mode off")
    else:
        level = read_mode()
        print("persistent mode on (%s)" % level if level else "persistent mode off")
    return OK


HOOK_TEXT = (
    "PERSISTENT MODE ACTIVE (level: %s). For a big target, follow the persistent skill: "
    "restate it as an order-of-magnitude goal with invariants, wire the checks with "
    "persistent.py init, run the canary, loop with verify, finish with an independent "
    "verifier and the report. For small edits, work normally. Never claim a target the "
    "report did not confirm."
)


def cmd_hook(a: argparse.Namespace) -> int:
    """SessionStart and UserPromptSubmit hook: inject the mode while it is on."""
    event = "UserPromptSubmit"  # documented default when stdin is empty or not JSON
    raw = "" if sys.stdin.isatty() else sys.stdin.read()
    if raw.strip():
        try:
            event = json.loads(raw).get("hook_event_name") or event
        except (ValueError, AttributeError):
            pass  # a hook must never break the prompt; keep the default event
    level = read_mode()
    if level:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": event, "additionalContext": HOOK_TEXT % level}}))
    return OK


def cmd_statusline(a: argparse.Namespace) -> int:
    level = read_mode()
    if level:
        print("\u221e persistent" + ("" if level == "full" else ":" + level), end="")
    return OK


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="persistent", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init", help="record config and baseline")
    i.add_argument("--check", required=True, help="command that exits 0 while correctness holds (tests)")
    i.add_argument("--metric", required=True, help="command whose last stdout line is one number")
    i.add_argument("--target", required=True, type=float, help="wanted ratio, e.g. 100 for 100x")
    i.add_argument("--direction", choices=["lower", "higher"], default="lower",
                   help="lower: smaller metric is better (time). higher: bigger is better (throughput)")
    i.add_argument("--lock", nargs="*", default=[], help="files that must not change (tests, benchmark)")
    i.add_argument("--runs", type=int, default=1, help="metric runs per measurement, median is used")
    i.add_argument("--timeout", type=int, default=600, help="seconds per command")
    i.add_argument("--force", action="store_true")
    i.set_defaults(fn=cmd_init)
    v = sub.add_parser("verify", help="run locks, check and metric; log the ratio")
    v.set_defaults(fn=cmd_verify)
    c = sub.add_parser("canary", help="break the code on purpose; the check must go red")
    c.add_argument("--break", dest="break_cmd", required=True, help="command that breaks the code under test")
    c.add_argument("--restore", required=True, help="command that undoes the break")
    c.set_defaults(fn=cmd_canary)
    r = sub.add_parser("report", help="print the honest summary")
    r.set_defaults(fn=cmd_report)
    m = sub.add_parser("mode", help="turn persistent mode on or off for every session")
    m.add_argument("state", choices=["on", "off", "status"])
    m.add_argument("level", nargs="?", choices=LEVELS, default="full")
    m.set_defaults(fn=cmd_mode)
    sub.add_parser("hook", help="hook entry point (reads the hook JSON on stdin)").set_defaults(fn=cmd_hook)
    sub.add_parser("statusline", help="print the badge for the status line").set_defaults(fn=cmd_statusline)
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
