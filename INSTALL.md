# Install

Pick your agent below. Only Claude Code has been tested. Everything else follows the documented file conventions of each tool and is marked untested.

Every non-Claude route needs the script, because the rules call it:

```bash
mkdir -p tools && curl -fsSL https://raw.githubusercontent.com/Kanishk1217/persistent/main/skills/persistent/persistent.py -o tools/persistent.py
```

It is one file with no dependencies. Read it before you run it.

## Claude Code (tested)

```
claude plugin marketplace add Kanishk1217/persistent
claude plugin install persistent@persistent
```

Or type `/plugin marketplace add Kanishk1217/persistent` and `/plugin install persistent@persistent` in a session. Start a new session, then run `/persistent on`. For the infinity badge in your status line, run `/persistent badge`. It keeps your existing status line and backs up `settings.json`.

## Gemini CLI (untested)

```bash
gemini extensions install https://github.com/Kanishk1217/persistent
```

The extension manifest loads `AGENTS.md` as context. Also fetch the script as above.

## Codex, Amp, Jules, Junie and other `AGENTS.md` readers (untested)

Append the contents of `AGENTS.md` to your project's own `AGENTS.md`. Do not overwrite yours.

## Rules-file agents (untested)

Copy one file into your project:

| Agent | Copy | Into |
|---|---|---|
| Cursor | `.cursor/rules/persistent.mdc` | `.cursor/rules/` |
| Windsurf | `.windsurf/rules/persistent.md` | `.windsurf/rules/` |
| Cline | `.clinerules/persistent.md` | `.clinerules/` |
| Kiro | `.kiro/steering/persistent.md` | `.kiro/steering/` |

These files are generated from `AGENTS.md` by `scripts/build_rules.py`, and a test fails if they drift. Windsurf, Cline and Kiro load them on every session, so the rule says to act only when you ask for persistent mode or give a big target.

## What you do not get outside Claude Code

There is no Stop hook, so nothing forces the agent to keep going. It has to honor the script and keep running `verify` until it prints `RUN CLOSED`. The budgets, hash locks, canary, noise discount and report are enforced by the script on every agent. The mode toggle, the reminder hooks and the badge are Claude Code only.

## Uninstall

Claude Code: `claude plugin uninstall persistent@persistent`, then restore the `settings.json` backup that `/persistent badge` printed, if you used it. Other agents: delete the rule file and `tools/persistent.py`. Any project: delete the `.persistent/` folder.
