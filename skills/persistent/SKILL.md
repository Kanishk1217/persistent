---
name: persistent
description: >
  For big targets only. Turn a request into an order-of-magnitude goal
  ("100x faster", "delete half the codebase", "zero known bugs"), then keep
  iterating on it with no new prompts, using checks enforced by a script, until
  the target is met or the budget runs out. Use when the user says "persistent",
  "/persistent", "be delusional", "10x/100x this", or "keep going until it is
  right". Not for small edits, one-line fixes or routine changes. Levels: lite,
  full (default), ultra.
argument-hint: "[lite|full|ultra] <big target> | on [level] | off | status"
effort: max
---

# Persistent

Aim far past the tame fix, then prove every step with a script instead of your
own word. A huge target forces a rethink of the approach. It is also an easy
way to fool yourself, so the checks below are not optional.

The helper script sits next to this file: `persistent.py`. Run it with
`python3 <folder this SKILL.md was loaded from>/persistent.py`. Below it is
written as `persistent`. It never edits your code. It only measures and judges.

## Mode switch

If the arguments are `on`, `off` or `status` (optionally `on lite|full|ultra`),
do only this and stop: run `persistent mode <on|off|status> [level]` and repeat
its one-line answer. While the mode is on, hooks (installed with the plugin)
re-inject a short reminder every turn, and the status line badge shows
`∞ persistent`. The mode is global, so it applies to every session until turned off.
When it is on and a big target arrives, run the full loop below at that level.

## Levels

The level sets the budget. It does not change the ambition.

| Level | Max passes | Stop early after this many passes with no gain |
|-------|-----------|--------------------------------------------------|
| lite | 3 | 1 |
| full (default) | 8 | 2 |
| ultra | 20 | 3 |

Always stop when the target is met or the budget is gone. Name the level you
picked in one line.

## Step 0: aim

Rewrite the request into one block, and show it to the user in the reply:

- Tame ceiling: what a modest version of this would reach.
- Target: the same axis pushed by an order of magnitude (100x faster, half the
  code deleted, every past bug turned into a property test). Never add scope.
- Invariants: what must stay true. Existing tests, public behavior, outputs.
- Honest floor: the smallest result still worth keeping if the target is out of reach.

Inspect the real code, benchmarks and tests first so the numbers are real. If
the task is small or the target is a modest tweak, say so and do it normally
instead of running this loop.

## Step 1: wire the checks

You need two commands. A check that exits 0 while correctness holds, and a
metric that prints one number on its last line. If either does not exist, write
it now. Then:

```
persistent init --check "<tests>" --metric "<prints a number>" --target 100 \
  --direction lower --lock <test files> <benchmark file>
```

`--direction lower` for time, memory, size. `higher` for throughput. `--lock`
hashes the files you must not touch. `--runs 5` takes a median for noisy
metrics. Init fails if the baseline is already red, which is correct: fix that first.

## Step 2: sabotage

Break the code on purpose and prove the checks notice:

```
persistent canary --break "<command that breaks the code>" --restore "<undo>"
```

Exit 5 means the check stayed green on broken code. It is blind. Fix the check
before any optimizing, because a blind check will approve anything.

## Step 3: the loop

Repeat until a stop rule from the table fires. One change per pass.

1. Pick the single change most likely to move the metric or remove a defect.
   Prefer deleting code over adding it.
2. Make it. Do not edit locked files.
3. Run `persistent verify`.
   - Exit 0: keep the change if the ratio improved. Otherwise revert it.
   - Exit 1: the check failed. Revert. A faster broken result does not count.
   - Exit 3: you changed a locked file. Revert it. If the test was truly wrong,
     say so to the user and re-run init with --force, never quietly.
4. Log one line: what changed, the ratio before and after.
5. Same failure twice: change approach instead of retrying.

Never weaken a check, hardcode an expected output, or cache the benchmark to
fake a gain. Anything destructive, outward-facing or needing a secret still
needs the user's approval. Persistent removes prompts for work, not for risk.

## Step 4: independent verifier

Do not grade your own work. Start a fresh subagent. Give it only the goal, the
diff against the start, and the commands. Do not give it your story. Ask it to
run `persistent verify` and the checks itself, then try to find a way the
change cheats: hardcoded outputs, skipped or loosened tests, a benchmark that
no longer measures the real path, an invariant quietly broken. Act on what it finds.

## Step 5: report

Run `persistent report` and relay it in plain prose. State the real number
against the target, for example "aimed 100x, got 7x, the remaining cost is X".
Never claim the target unless the report says it was met. Say whether the
canary was caught or skipped, and what you did not verify.
