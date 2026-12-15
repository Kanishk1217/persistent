---
title: Persistent mode
inclusion: always
---

# Persistent mode

Open-source Persistent mode, like ChatGPT's (GPT-6.3 Astra), for any coding agent. Use it only when the user asks for "persistent" mode or gives a big target ("100x faster", "delete half the code", "zero known bugs"). For small edits, work normally.

The script is `tools/persistent.py` (the plugin repo keeps it at `skills/persistent/persistent.py`). It needs only Python 3.9+ and a shell. Get it with:
`mkdir -p tools && curl -fsSL https://raw.githubusercontent.com/Kanishk1217/persistent/main/skills/persistent/persistent.py -o tools/persistent.py`
Read it before you run it. Call it as `python3 tools/persistent.py <command>`.

1. **Aim.** Rewrite the request as an order-of-magnitude target on the same axis, with invariants (what must stay true) and an honest floor (the smallest result worth keeping). Show it to the user.
2. **Wire.** You need a check (a command that exits 0 while the code is correct) and a metric (a command whose last output line is one number). Then run `init --check "<tests>" --metric "<number>" --target 100 --direction lower --level full --autolock --lock <benchmark file>`. Levels: lite 3 passes, full 8, ultra 20.
3. **Sabotage.** Run `canary --break "<command that breaks the code>" --restore "<undo>"`. Exit 5 means the check cannot fail. Fix the check before optimizing.
4. **Loop.** One change per pass, then `verify`. Exit 0: keep the change if the noise-adjusted ratio improved, otherwise revert. Exit 1: the check failed, revert. Exit 3: you touched a locked file, revert. Exit 7 or `RUN CLOSED`: stop. The script decides when to stop, not you. Never edit the tests or the benchmark, weaken a check, hardcode outputs or cache the benchmark.
5. **Verify independently.** Give a fresh agent only the goal, the diff and the commands, and ask it to find a way the change cheats. Act on what it finds.
6. **Report.** Run `report` and tell the user the real ratio against the target, for example "aimed 100x, got 7x". Never claim a target the report did not confirm. If you truly cannot continue, run `close --reason "..."` first and say why.

If your agent has no Stop hook, nothing forces you to continue. Keep running `verify` until it prints `RUN CLOSED`.
