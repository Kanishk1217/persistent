<h1 align="center">persistent</h1>

<p align="center">
  <em>Replicates ChatGPT's Persistent mode as an open-source skill for your own coding agent.</em>
</p>

<p align="center">
  <img src="https://img.shields.io/github/actions/workflow/status/Kanishk1217/persistent/test.yml?branch=main&style=flat-square&label=tests" alt="Tests">
  <img src="https://img.shields.io/github/v/release/Kanishk1217/persistent?style=flat-square" alt="Release">
  <img src="https://img.shields.io/github/license/Kanishk1217/persistent?style=flat-square" alt="License">
  <img src="https://img.shields.io/badge/python-3.9%2B-blue?style=flat-square" alt="Python 3.9+">
</p>

OpenAI shipped Persistent mode with GPT-6.3 Astra: give it one request and it works on it for hours, checking its own progress and trying different approaches, without waiting for another prompt ([OpenAI's description](https://learn.chatgpt.com/docs/whats-new/gpt-63-astra)). It lives in ChatGPT and Codex.

This repo gives you that behavior in the coding agent you already use. Point it at a number, such as speed, lines of code or build time. It keeps changing your code, measures every change, throws away the ones that do not help, and stops only when a script says the target is met, the budget is spent, or progress has stalled. The same loop can be aimed at your architecture and codebase, not only speed: smaller, simpler, faster, one measured pass at a time.

It is an independent open-source project, not made by or affiliated with OpenAI or Anthropic.

## What a run looks like

A deliberately slow word-count function, target 100x faster, level `full`, one headless Claude Code run on a throwaway project:

```diff
+from collections import Counter
+
+
 def top_words(text, k):
-    words = text.lower().split()
-    seen = []
-    for w in words:
-        if w not in seen:
-            seen.append(w)
-    counted = [(w, words.count(w)) for w in seen]
-    counted.sort(key=lambda p: (-p[1], p[0]))
+    counted = sorted(Counter(text.lower().split()).items(), key=lambda p: (-p[1], p[0]))
     return counted[:k]
```

The real diff also has two explanatory comments, omitted here. The run happened on a machine that also has the ponytail plugin, which pushes agents toward minimal diffs, and the `# shortcut:` comment in the output is that plugin's convention. So the style of the change was shaped by it.

| | |
|---|---|
| Baseline | 3.29 s |
| After one pass | 0.007 s |
| Ratio | 458x raw, 403x after discounting measurement noise (spread 8.9%) |
| Target | 100x, so the script closed the run: `target met` |
| Canary | caught: the check went red when the code was broken on purpose |
| Tests and benchmark | locked by hash, unchanged |

That is one run on an easy target, not a benchmark. A quadratic function falls to 100x in a single pass, so it shows the machinery works, not how well the pass budgets are tuned. After the work finished, the agent stopped producing output and I stopped it at 24 minutes. The cause is not diagnosed: it could be the final verifier step, or a permission prompt on a command outside my allowlist. So the independent verifier step has not been proven end to end. The numbers above come from the script's own state file, and I reran the tests and the benchmark myself to confirm them.

## What keeps it honest

Asking for 100x makes it easy for an agent to claim a win it did not earn. So the script enforces what a prompt cannot. Every item below is enforced by code, except the verifier subagent, which is an instruction the agent follows:

- A **baseline** is measured before any change, and every ratio comes from measured numbers.
- Test and benchmark files are **locked by hash**. `--autolock` locks every tracked test file. Editing or deleting one fails verification, so a check cannot be quietly weakened.
- A **canary** breaks the code on purpose and requires the checks to go red. A check that stays green on broken code is flagged as blind.
- A pass that fails the check **does not count**, even if it is faster.
- **Noise is discounted.** The metric runs several times, and the ratio is shrunk by the run-to-run spread before it is compared with the target.
- **Budgets are counted by the script**: lite is 3 passes, full 8, ultra 20, and a run also stops after a few green passes with no gain.
- In Claude Code, a **Stop hook** refuses to let the turn end while a run is open. It nudges at most three times without a new `verify`, so a stuck agent can still stop.
- A fresh **independent verifier** subagent hunts for cheating at the end, given the diff and not the agent's story. This one is an instruction, not code.
- The **report** says "aimed 100x, got 7x". It only says the target was met when it was.

## How it works

```mermaid
flowchart TD
  A["Aim: order-of-magnitude target + invariants"] --> B["init: baseline, lock the tests"]
  B --> C{"canary: does the check go red on broken code?"}
  C -- "no, fix the check" --> B
  C -- yes --> D["make one change"]
  D --> E["verify"]
  E -- "gain, run still open" --> D
  E -- "check failed or no gain" --> R["revert"] --> D
  E -- "target met, budget used, or stalled" --> F["independent verifier"]
  F --> G["report: aimed 100x, got Nx"]
```

## Aim it at your codebase

The loop needs two commands: a **check** that exits 0 while the code is correct, and a **metric** that prints one number. Any measurable goal works:

| Goal | Check | Metric (lower is better) |
|---|---|---|
| Faster | your tests | a benchmark's seconds |
| Smaller codebase | your tests | `git ls-files '*.py' \| xargs cat \| wc -l` |
| Smaller bundle | build and tests | `du -sk dist \| cut -f1` |
| Fewer dependencies | your tests | `wc -l < requirements.txt` |
| Faster builds | build passes | a small script that prints the build's seconds |

Only the speed target has been run through the full loop. I ran the line-count and bundle-size metric commands once to confirm the script can read them. The rest is the same loop with a different number, so treat the other targets as untested. The metric has to measure what you actually care about: a number that can be gamed will be gamed, which is what the locks and the independent verifier are for.

## Install

**Claude Code** (skill, hooks, infinity badge). Tested:

```
claude plugin marketplace add Kanishk1217/persistent
claude plugin install persistent@persistent
```

Other agents (Gemini CLI, Codex and other `AGENTS.md` readers, Cursor, Windsurf, Cline, Kiro) are covered in [INSTALL.md](INSTALL.md). Those routes are untested. You need the one-file script and the rule file for your agent. Without a Stop hook the agent has to honor the script and keep verifying until it prints `RUN CLOSED`.

## Use

```
/persistent full make the image resizer 100x faster
```

| Level | Max passes | Run stops after this many green passes with no gain |
|---|---|---|
| lite | 3 | 1 |
| full (default) | 8 | 2 |
| ultra | 20 | 3 |

The pass counts are starting guesses. For a one-line fix the skill tells the agent to just do the work.

### Persistent mode and the infinity badge (Claude Code)

```
/persistent on          # this project; or: on lite | on ultra | on --global
/persistent off         # also closes an open run here
/persistent status
```

While the mode is on, hooks re-inject a short reminder every turn, including after resume, clear and compact. The flag is per project (`.persistent/mode`, which ignores itself in git), and `--global` turns it on everywhere. The skill sets `effort: max` in its frontmatter, and I confirmed a Stop hook sees `max` on that turn.

Claude Code has no documented way for a plugin to add an entry to its effort selector or to ship a status line, so the badge is a one-time opt-in:

```
/persistent badge
```

It runs `persistent.py install-statusline`: it writes a wrapper, backs up `settings.json`, and keeps your existing status line, so you get both. The wrapper points at the plugin's stable marketplace path, so it survives updates. While the mode is on you see `∞ persistent`, plus the pass count during a run, for example `∞ persistent:ultra 3/20`. Use `--dry-run` to preview.

## The script

Python 3.9+, standard library only. Agents run it for you, and you can run it by hand.

```
persistent.py init --check "<tests>" --metric "<number>" --target 100 --level full --autolock --lock <benchmark>
persistent.py canary --break "<breaks the code>" --restore "<undoes it>"
persistent.py verify
persistent.py close --reason "<why you must stop early>"
persistent.py report
persistent.py mode on|off|status [lite|full|ultra] [--global]
persistent.py install-statusline [--dry-run]
```

Exit codes: 0 ok, 1 check failed, 2 usage or metric error, 3 locked file changed, 5 canary check is blind, 6 restore failed, 7 run is closed.

`examples/slow-fib/demo.sh` runs the whole flow on a slow `fib` and exits non-zero if any step misbehaves. CI runs it.

## FAQ

**Is this OpenAI's feature?** No. OpenAI's Persistent mode is a model behavior in ChatGPT and Codex. This is an independent open-source re-creation of the loop around any coding agent, using a script to enforce the checks.

**Will it really hit 100x?** Often it will not, and the report says so: "aimed 100x, got 7x, the remaining cost is X". A big target forces the agent to rethink the approach, and even a miss tends to show the real bottleneck.

**How is this different from just asking for 100x?** A plain prompt trusts the agent's word. Here the baseline, the locks, the canary, the noise discount and the stop rules are enforced by code. I have not measured a plain-prompt run against this one, so I make no claim about how much better the results are.

**What does it cost?** Persistent loops use many tokens, like OpenAI's mode. Save them for targets worth it.

**What if my tests are weak?** The canary catches a check that cannot fail, and `--autolock` stops the agent editing tests. A suite that passes on wrong code still cannot be fixed by either, so the independent verifier step matters.

## Limits

- It cannot judge whether your metric is the right one.
- Very small metrics make huge, noisy ratios. The noise discount helps, but a microsecond timing is still fragile.
- Only files you lock, or that `--autolock` finds in a git repo, are protected.
- A turn ended by an interrupt skips the Stop hook.
- Only Claude Code has been tested. The pass counts and the three-nudge cap are judgment calls, not measured.

## Security

`--check`, `--metric`, `--break` and `--restore` run through your shell with your permissions, exactly as if you typed them. Never feed them text you did not write or read. `install-statusline` edits `settings.json` and keeps a timestamped backup next to it. The hooks run `persistent.py hook`, which reads hook JSON on stdin, may change directory to the `cwd` it names, and only ever prints to stdout.

## Development

```
python3 -m unittest discover -s tests -v
bash examples/slow-fib/demo.sh
python3 scripts/build_rules.py --check
```

The tests run the real CLI with an isolated config directory, so they never touch your own mode flag or settings. They were mutation-checked: deliberate bugs in the ratio math, tamper detection, canary, budgets, noise discount, Stop hook bounds, autolock, mode scope and installer were each caught by at least one test.

## Credits

The idea of asking agents for the extreme version of a task ("delusional prompting") comes from Lauren Tan (@poteto), November 28, 2026. Dan McAteer's MIT-licensed [be-delusional](https://github.com/DannyMac180/skills/tree/main/be-delusional) skill turns a prompt into a bigger target. This project is the loop and the gates that follow. The layout of this repo (rule files per agent generated from one `AGENTS.md`, a before/after up front) follows what the popular agent-skill repos do.

## License

MIT
