# persistent

Open-source Persistent mode, like ChatGPT's, for any coding agent. Give an AI coding agent one big, order-of-magnitude task and it keeps iterating on it with no new prompts, using checks that a script enforces instead of the agent's own word.

It is an independent open-source project and is not made by or affiliated with OpenAI or Anthropic.

The core is a small stdlib-only Python script plus a loop described in plain instructions, so any agent that can run shell commands can use it. Claude Code gets the full experience as a plugin: a skill, three hooks and a status line badge.

## Why it exists

"Delusional prompting" is the idea, posted by Lauren Tan (@poteto) on November 28, 2026, that you get better work from an agent by asking for the extreme version of a task ("make this 100x faster", "delete half the codebase without breaking anything") instead of a polite tweak. A huge target forces a rethink of the approach, and even a miss tends to expose the real bottleneck.

The catch is that big asks make it easier for an agent to claim success it did not earn. People who report good results say the same thing: a tight verification loop, tests that can really fail, and numbers measured before and after. Prompt text alone does not enforce any of that.

Dan McAteer's MIT-licensed [be-delusional](https://github.com/DannyMac180/skills/tree/main/be-delusional) skill rewrites your prompt into a bigger target and stops. This project is the other half: the loop that chases the target, and the gates that keep it honest.

## What it enforces

- A **baseline** is recorded before any change, and the ratio is computed from measured numbers.
- Test and benchmark files are **locked by hash**. `--autolock` locks every tracked test file. If a pass edits or deletes one, verification fails, so a check cannot be quietly weakened.
- A **canary** breaks the code on purpose and requires the checks to go red. A check that stays green on broken code is flagged as blind.
- A pass that fails the check **does not count**, even if it is faster.
- **Noise is discounted.** The metric runs several times. The ratio is shrunk by the run-to-run spread of both the baseline and the new measurement, and the shrunk number is the one compared with the target.
- **Budgets are counted by the script**, not by the agent: lite is 3 passes, full is 8, ultra is 20, and a run also stops after a few green passes with no gain.
- A **Stop hook** refuses to let the turn end while a run is open. It nudges at most three times without a new `verify`, so a stuck agent can still stop.
- A fresh **independent verifier** subagent hunts for cheating at the end, given the diff and not the agent's story.
- The **report** states the real number against the target: "aimed 100x, got 7x". It only says the target was met when it was.

## Install

From GitHub (private repos work if your git credentials can read them; these commands are UNVERIFIED against GitHub until the test in the last section is run):

```
/plugin marketplace add Kanishk1217/persistent
/plugin install persistent@persistent
```

From a local clone (verified): `claude plugin marketplace add <path to clone>` then `claude plugin install persistent@persistent`.

Or copy `skills/persistent/` into `~/.claude/skills/`. The script travels with the skill folder, but the hooks only come with the plugin install.

## Other coding agents

`AGENTS.md` gives Codex, Cursor, Gemini CLI and similar agents the same loop, driven entirely through `python3 skills/persistent/persistent.py`. Honest status: only Claude Code has been tested. Elsewhere there is no Stop hook, so nothing forces the agent to keep going. It has to honor the script: keep verifying until it prints `RUN CLOSED`. The budgets, locks, canary, noise discount and report are enforced by the script on every agent. The mode toggle, the reminder hooks and the badge are Claude Code only.

## Use

```
/persistent full make the image resizer 100x faster
```

| Level | Max passes | Run stops after this many green passes with no gain |
|-------|-----------|------------------------------------------------------|
| lite | 3 | 1 |
| full (default) | 8 | 2 |
| ultra | 20 | 3 |

The pass counts are starting guesses. The skill is for big targets. For a one-line fix it tells the agent to just do the work.

## Persistent mode and the infinity badge

```
/persistent on          # this project; or: on lite | on ultra | on --global
/persistent off         # also closes an open run here
/persistent status
```

While the mode is on, hooks re-inject a short reminder every turn, including after resume, clear and compact. The flag is per project (`.persistent/mode`, which ignores itself in git), and `--global` turns it on everywhere. A project flag wins over the global one. The skill also sets `effort: max` in its frontmatter.

Claude Code has no documented way for a plugin to add an entry to the built-in effort selector or to ship a status line. So the badge is a one-time opt-in:

```
python3 skills/persistent/persistent.py install-statusline
```

It writes a wrapper script, backs up `settings.json`, and points `statusLine` at the wrapper. Your existing status line is kept and runs first, so you get both. Use `--dry-run` to preview. While the mode is on you see `∞ persistent`, with the level if it is not full, and the pass count during a run, for example `∞ persistent:ultra 3/20`. If the clone moves, the wrapper falls back to searching `~/.claude/plugins`; re-run the command to refresh it.

## The helper CLI

Python 3.9+, standard library only. The skill runs it for the agent, and you can run it by hand.

```
persistent.py init --check "<tests, exit 0 when correct>" --metric "<prints one number>" \
                   --target 100 --level full --autolock --lock <benchmark file>
persistent.py canary --break "<breaks the code>" --restore "<undoes it>"
persistent.py verify
persistent.py close --reason "<why you must stop early>"
persistent.py report
persistent.py mode on|off|status [lite|full|ultra] [--global]
persistent.py install-statusline [--dry-run]
persistent.py statusline        # badge text; reads status line JSON on stdin
persistent.py hook              # hook entry point; reads hook JSON on stdin
```

Exit codes: 0 ok, 1 check failed, 2 usage or metric error, 3 locked file changed, 5 canary check is blind, 6 restore failed, 7 run is closed.

`examples/slow-fib/demo.sh` runs the whole flow on a deliberately slow `fib` and exits non-zero if any step misbehaves. CI runs it. Real output:

```
baseline=0.046164875 ... locked=2 files level=full budget=8 passes
canary caught: the check went red on broken code and green after restore
CHECK FAILED (exit 1). This pass does not count as a gain.     <- faster but wrong
LOCKED FILE CHANGED: test_fib.py                                <- edited the test
value=8.75e-06 ... ratio=5275.9857x (noise-adjusted 4580.5672x, spread 11.9%) target=100.0x TARGET MET
RUN CLOSED: target met
verdict: target met with checks proven able to fail
```

## Limits

- It cannot judge whether your metric is the right one. A metric that can be gamed will be gamed. The independent verifier step exists for that, and it is still an LLM reading a diff.
- Very small metrics make huge, noisy ratios. The noise discount helps, but a microsecond timing is still fragile. Use a workload big enough to measure.
- Only files you lock, or that `--autolock` finds in a git repo, are protected.
- The mode and the Stop hook only act where a run is open or a flag is set. A turn ended by an interrupt skips the Stop hook.
- Persistent loops use many tokens. Save them for targets worth it.
- The pass counts and the three-nudge cap were chosen by judgment, not measured.

## Security

`--check`, `--metric`, `--break` and `--restore` run through your shell with your permissions, exactly as if you typed them. Never feed them text you did not write or read. `install-statusline` edits `settings.json` and keeps a timestamped backup next to it. The hooks run `persistent.py hook`, which reads hook JSON on stdin, may change directory to the `cwd` it names, and only ever prints to stdout.

## Development

```
python3 -m unittest discover -s tests -v
bash examples/slow-fib/demo.sh
```

The tests run the real CLI and use an isolated config directory, so they never touch your own mode flag or settings. They were mutation-checked: deliberate bugs in the ratio math, tamper detection, canary, budgets, noise discount, Stop hook bounds, autolock, mode scope and installer were each caught by at least one test.

## License

MIT
