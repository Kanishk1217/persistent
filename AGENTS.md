# Persistent mode for any coding agent

This repo is an open-source take on ChatGPT's Persistent mode. If you are a coding agent (Codex, Cursor, Gemini CLI, Claude Code or another) and the user asked for "persistent" on a big target ("100x faster", "delete half the code", "zero known bugs"), do this.

1. Read `skills/persistent/SKILL.md` and follow its steps. Ignore the Claude-specific frontmatter and the mention of a Stop hook.
2. All enforcement goes through the script, which needs only `python3` 3.9 or newer and a shell: `python3 skills/persistent/persistent.py <command>`. Commands: `init`, `canary`, `verify`, `close`, `report`.
3. Without a Stop hook, nothing forces you to continue, so you must honor the script. After every change run `verify`. Keep going while it exits 0 or 1. Stop only when it prints `RUN CLOSED` or exits 7. Then run `report` and state the real ratio against the target.
4. Never edit a locked file, weaken a check, or claim a target the report did not confirm.
