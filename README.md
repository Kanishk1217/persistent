# persistent

Aim an AI coding agent at an order-of-magnitude target, then let it loop on the task with no new prompts, using checks that a script enforces instead of the agent's own word.

It is a Claude Code plugin: one skill plus a small stdlib-only Python helper.

## Why it exists

"Delusional prompting" is the idea, posted by Lauren Tan (@poteto) on November 28, 2026, that you get better work from an agent by asking for the extreme version of a task ("make this 100x faster", "delete half the codebase without breaking anything") instead of a polite tweak. A huge target forces a rethink of the approach, and even a miss tends to expose the real bottleneck.

The catch is that big asks make it easier for an agent to claim success it did not earn. People who report good results say the same thing: a tight verification loop, tests that can really fail, and numbers measured before and after. Prompt text alone does not enforce any of that.

Dan McAteer's MIT-licensed [be-delusional](https://github.com/DannyMac180/skills/tree/main/be-delusional) skill rewrites your prompt into a bigger target and stops. This project is the other half: the loop that chases the target, and the gates that keep it honest.

## What it adds

- A **baseline** is recorded before any change, and the real ratio is computed from measured numbers.
- Test and benchmark files are **locked by hash**. If a pass edits one, verification fails, so a check cannot be quietly weakened.
- A **canary** breaks the code on purpose and requires the checks to go red. A check that stays green on broken code is flagged as blind.
- A pass that fails the check **does not count**, even if it is faster.
- A fresh **independent verifier** subagent hunts for cheating at the end, given the diff and not the agent's story.
- The **report** states the real number against the target: "aimed 100x, got 7x". It only says the target was met when it was.

## Install

Claude Code plugin (UNVERIFIED until this repo is published and tested):

```
/plugin marketplace add Kanishk1217/persistent
/plugin install persistent@persistent
```

Or copy `skills/persistent/` into `~/.claude/skills/`. The helper script travels with the skill folder.

## Use

```
/persistent full make the image resizer 100x faster
```

Levels set the pass budget, not the ambition:

| Level | Max passes | Stops early after N passes with no gain |
|-------|-----------|------------------------------------------|
| lite | 3 | 1 |
| full (default) | 8 | 2 |
| ultra | 20 | 3 |

The pass counts are untested guesses. Tune them after real use. The skill is for big targets. For a one-line fix it tells the agent to just do the work.

## The helper CLI

Python 3.9+, standard library only. The skill runs it for the agent, and you can run it by hand.

```
persistent.py init --check "<tests, exit 0 when correct>" --metric "<prints one number>" \
                   --target 100 --direction lower --lock <files that must not change>
persistent.py canary --break "<breaks the code>" --restore "<undoes it>"
persistent.py verify
persistent.py report
```

Exit codes: 0 ok, 1 check failed, 2 usage or metric error, 3 locked file changed, 5 canary check is blind, 6 restore failed.

A real run, on a deliberately slow recursive `fib`:

```
baseline=0.0478235 direction=lower target=100.0x locked=2 files
canary caught: the check went red on broken code and green after restore
value=8.83e-06 baseline=0.0478235 ratio=5414.1854x target=100.0x TARGET MET
CHECK FAILED (exit 1). This pass does not count.        <- faster but wrong version
LOCKED FILE CHANGED: test_fib.py                         <- edited the test
aimed 100.0x, got 5544.7536x
canary: caught
verdict: target met with checks proven able to fail
```

## Limits

- It cannot judge whether your metric is the right one. A metric that can be gamed will be gamed. The independent verifier step exists for that, and it is still an LLM reading a diff.
- Very small metrics make huge, noisy ratios. The 5414x above is a microsecond timing. Use `--runs` for a median and a workload big enough to measure.
- Only the files you pass to `--lock` are protected.
- Commands run through your shell with your permissions. Do not point it at commands you would not run yourself.
- Persistent loops use many tokens. Save them for targets worth it.

## Development

```
python3 -m unittest discover -s tests -v
```

The tests run the real CLI. They were mutation-checked: eight deliberate bugs (flipped ratio, skipped tamper check, blind canary accepted, and others) were each caught by at least one test.

## License

MIT
