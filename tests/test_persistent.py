import json
import os
import subprocess
import sys
import tempfile
import unittest

# PERSISTENT_SCRIPT lets the mutation check point these tests at a broken copy.
SCRIPT = os.environ.get("PERSISTENT_SCRIPT") or os.path.join(
    os.path.dirname(__file__), "..", "skills", "persistent", "persistent.py"
)


class Case(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = self._tmp.name
        self.addCleanup(self._tmp.cleanup)
        self.write("val.txt", "10")        # the metric
        self.write("code.txt", "ok")       # the code under test
        self.write("spec.txt", "spec v1")  # a locked check file

    def write(self, name, text):
        with open(os.path.join(self.dir, name), "w") as fh:
            fh.write(text)

    def read(self, name):
        with open(os.path.join(self.dir, name)) as fh:
            return fh.read().strip()

    def run_cli(self, *args, stdin=""):
        # Isolated config dir: tests must never touch the real mode flag.
        env = dict(os.environ, CLAUDE_CONFIG_DIR=os.path.join(self.dir, "cfg"))
        return subprocess.run(
            [sys.executable, SCRIPT] + list(args),
            cwd=self.dir, capture_output=True, text=True, env=env, input=stdin,
        )

    def init(self, check="grep -q ok code.txt", direction="lower", target="100", extra=()):
        return self.run_cli(
            "init", "--check", check, "--metric", "cat val.txt", "--target", target,
            "--direction", direction, "--lock", "spec.txt", *extra,
        )

    def state(self):
        with open(os.path.join(self.dir, ".persistent", "state.json")) as fh:
            return json.load(fh)


class EnvTests(Case):
    def test_children_run_without_bytecode_caching(self):
        res = self.init(check='test "$PYTHONDONTWRITEBYTECODE" = 1')
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_zero_metric_explains_itself(self):
        self.write("val.txt", "0.0")
        res = self.init()
        self.assertEqual(res.returncode, 2)
        self.assertIn("too coarse", res.stderr)


class InitTests(Case):
    def test_records_baseline_and_hashes(self):
        res = self.init()
        self.assertEqual(res.returncode, 0, res.stderr)
        s = self.state()
        self.assertEqual(s["baseline"], 10)
        self.assertIn("spec.txt", s["locked"])

    def test_refuses_a_red_baseline(self):
        self.write("code.txt", "bad")
        self.assertEqual(self.init().returncode, 1)

    def test_refuses_to_overwrite_without_force(self):
        self.init()
        self.assertEqual(self.init().returncode, 2)
        self.assertEqual(self.init(extra=["--force"]).returncode, 0)

    def test_non_numeric_metric_is_a_usage_error(self):
        self.write("val.txt", "fast")
        self.assertEqual(self.init().returncode, 2)


class VerifyTests(Case):
    def test_ratio_when_lower_is_better(self):
        self.init()
        self.write("val.txt", "2")
        res = self.run_cli("verify")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.state()["ledger"][-1]["ratio"], 5.0)
        self.assertIn("target not met", res.stdout)

    def test_ratio_when_higher_is_better(self):
        self.init(direction="higher")
        self.write("val.txt", "40")
        self.run_cli("verify")
        self.assertEqual(self.state()["ledger"][-1]["ratio"], 4.0)

    def test_target_met_is_reported(self):
        self.init(target="5")
        self.write("val.txt", "2")
        self.assertIn("TARGET MET", self.run_cli("verify").stdout)

    def test_failing_check_does_not_count(self):
        self.init()
        self.write("val.txt", "1")      # looks 10x faster...
        self.write("code.txt", "bad")   # ...but it is broken
        res = self.run_cli("verify")
        self.assertEqual(res.returncode, 1)
        last = self.state()["ledger"][-1]
        self.assertFalse(last["check_ok"])
        self.assertIsNone(last["ratio"])

    def test_edited_locked_file_is_caught(self):
        self.init()
        self.write("spec.txt", "spec v1 but weaker")
        res = self.run_cli("verify")
        self.assertEqual(res.returncode, 3)
        self.assertEqual(self.state()["ledger"], [])

    def test_deleted_locked_file_is_caught(self):
        self.init()
        os.remove(os.path.join(self.dir, "spec.txt"))
        self.assertEqual(self.run_cli("verify").returncode, 3)

    def test_verify_before_init_is_a_usage_error(self):
        self.assertEqual(self.run_cli("verify").returncode, 2)


class CanaryTests(Case):
    BREAK = "echo bad > code.txt"
    RESTORE = "echo ok > code.txt"

    def canary(self):
        return self.run_cli("canary", "--break", self.BREAK, "--restore", self.RESTORE)

    def test_good_check_catches_the_break_and_code_is_restored(self):
        self.init()
        res = self.canary()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(self.state()["canary"], "caught")
        self.assertEqual(self.read("code.txt"), "ok")

    def test_blind_check_is_flagged_and_code_is_still_restored(self):
        self.init(check="true")
        res = self.canary()
        self.assertEqual(res.returncode, 5)
        self.assertEqual(self.state()["canary"], "blind")
        self.assertEqual(self.read("code.txt"), "ok")

    def test_bad_restore_is_reported(self):
        self.init()
        res = self.run_cli("canary", "--break", self.BREAK, "--restore", "true")
        self.assertEqual(res.returncode, 6)

    def test_break_command_that_fails_proves_nothing(self):
        self.init()
        res = self.run_cli("canary", "--break", "false", "--restore", self.RESTORE)
        self.assertEqual(res.returncode, 2)


class ReportTests(Case):
    def test_states_real_ratio_and_skipped_canary(self):
        self.init()
        self.write("val.txt", "2")
        self.run_cli("verify")
        out = self.run_cli("report").stdout
        self.assertIn("aimed 100.0x, got 5.0x", out)
        self.assertIn("canary: skipped", out)
        self.assertIn("target not met", out)

    def test_target_met_needs_a_caught_canary_for_full_verdict(self):
        self.init(target="5")
        self.write("val.txt", "2")
        self.run_cli("verify")
        self.assertIn("not proven able to fail", self.run_cli("report").stdout)
        self.run_cli("canary", "--break", "echo bad > code.txt", "--restore", "echo ok > code.txt")
        self.assertIn("proven able to fail", self.run_cli("report").stdout)

    def test_last_failing_pass_means_no_passing_result(self):
        self.init()
        self.write("code.txt", "bad")
        self.run_cli("verify")
        self.assertIn("no passing result", self.run_cli("report").stdout)


def git_init(case):
    for cmd in (["git", "init", "-q"], ["git", "add", "-A"]):
        subprocess.run(cmd, cwd=case.dir, check=True)


class BudgetTests(Case):
    def test_budget_exhaustion_closes_the_run(self):
        self.init(extra=["--max-passes", "2"])
        self.write("val.txt", "9")
        self.run_cli("verify")
        self.write("val.txt", "8")
        out = self.run_cli("verify").stdout
        self.assertIn("RUN CLOSED: budget exhausted", out)
        res = self.run_cli("verify")
        self.assertEqual(res.returncode, 7)

    def test_stall_closes_the_run_at_the_level_limit(self):
        self.init(extra=["--level", "lite"])  # stall limit 1
        res = self.run_cli("verify")           # green, no gain over baseline
        self.assertIn("stalled", res.stdout)
        self.assertEqual(self.run_cli("verify").returncode, 7)

    def test_a_gain_resets_the_streak(self):
        self.init()  # full: stall limit 2
        self.run_cli("verify")                 # no gain, streak 1
        self.write("val.txt", "5")
        out = self.run_cli("verify").stdout    # gain, streak back to 0
        self.assertIn("no-gain streak 0/2", out)

    def test_failed_check_spends_budget_but_not_the_streak(self):
        self.init(extra=["--level", "lite"])
        self.write("code.txt", "bad")
        self.run_cli("verify")
        s = self.state()
        self.assertEqual((s["passes"], s["stalls"], s["open"]), (1, 0, True))

    def test_target_met_closes_the_run(self):
        self.init(target="5")
        self.write("val.txt", "2")
        self.assertIn("RUN CLOSED: target met", self.run_cli("verify").stdout)

    def test_close_ends_the_run_with_a_reason(self):
        self.init()
        self.assertEqual(self.run_cli("close", "--reason", "out of ideas").returncode, 0)
        self.assertIn("out of ideas", self.state()["closed_reason"])
        self.assertEqual(self.run_cli("verify").returncode, 7)

    def test_level_sets_the_budget(self):
        self.init(extra=["--level", "ultra"])
        s = self.state()
        self.assertEqual((s["budget"], s["stall_limit"]), (20, 3))


class NoiseTests(Case):
    NOISY = ('python3 -c "import os;n=int(open(\'c\').read()) if os.path.exists(\'c\') else 0;'
             'open(\'c\',\'w\').write(str(n+1));print(10+n)"')

    def test_spread_discounts_the_ratio(self):
        self.write("c", "0")
        res = self.run_cli("init", "--check", "true", "--metric", self.NOISY, "--target", "100", "--runs", "3")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertGreater(self.state()["base_spread"], 0)
        self.write("c", "5")  # the next three runs print 15, 16, 17: spread above zero
        self.run_cli("verify")
        entry = self.state()["ledger"][-1]
        self.assertGreater(entry["spread"], 0)
        self.assertLess(entry["conservative"], entry["ratio"])

    def test_single_run_warns_that_noise_is_unknown(self):
        self.assertIn("noise is unknown", self.init(extra=["--runs", "1"]).stdout)


class AutolockTests(Case):
    def test_locks_tracked_test_files_only(self):
        os.makedirs(os.path.join(self.dir, "tests"))
        self.write("tests/test_a.py", "x")
        self.write("app.py", "x")
        git_init(self)
        self.assertEqual(self.init(extra=["--autolock"]).returncode, 0)
        locked = self.state()["locked"]
        self.assertIn("tests/test_a.py", locked)
        self.assertNotIn("app.py", locked)

    def test_editing_an_autolocked_test_is_caught(self):
        os.makedirs(os.path.join(self.dir, "tests"))
        self.write("tests/test_a.py", "x")
        git_init(self)
        self.init(extra=["--autolock"])
        self.write("tests/test_a.py", "weaker")
        self.assertEqual(self.run_cli("verify").returncode, 3)

    def test_needs_git(self):
        self.assertEqual(self.init(extra=["--autolock"]).returncode, 2)


class ModeTests(Case):
    FLAG = "cfg/.persistent-active"

    def test_project_mode_is_the_default_scope(self):
        self.assertIn("off", self.run_cli("mode", "status").stdout)
        self.run_cli("mode", "on", "ultra")
        self.assertEqual(self.read(".persistent/mode"), "ultra")
        self.assertFalse(os.path.exists(os.path.join(self.dir, self.FLAG)))
        self.assertIn("on (ultra) [project]", self.run_cli("mode", "status").stdout)
        self.run_cli("mode", "off")
        self.assertFalse(os.path.exists(os.path.join(self.dir, ".persistent", "mode")))

    def test_project_state_dir_ignores_itself_in_git(self):
        self.run_cli("mode", "on")
        self.assertEqual(self.read(".persistent/.gitignore"), "*")

    def test_global_flag_applies_everywhere_and_project_wins(self):
        self.run_cli("mode", "on", "lite", "--global")
        self.assertEqual(self.read(self.FLAG), "lite")
        self.assertIn("on (lite) [global]", self.run_cli("mode", "status").stdout)
        self.run_cli("mode", "on", "ultra")
        self.assertIn("on (ultra) [project]", self.run_cli("mode", "status").stdout)
        out = self.run_cli("mode", "off").stdout
        self.assertIn("Still on via the global flag", out)

    def test_off_closes_an_open_run(self):
        self.init()
        self.run_cli("mode", "on")
        self.run_cli("mode", "off")
        self.assertFalse(self.state()["open"])

    def test_default_level_is_full_and_bad_level_is_rejected(self):
        self.run_cli("mode", "on")
        self.assertEqual(self.read(".persistent/mode"), "full")
        self.assertEqual(self.run_cli("mode", "on", "extreme").returncode, 2)

    def test_corrupt_flag_file_falls_back_to_full(self):
        os.makedirs(os.path.join(self.dir, ".persistent"))
        self.write(".persistent/mode", "bogus\n")
        self.assertIn("on (full)", self.run_cli("mode", "status").stdout)
        self.assertEqual(self.run_cli("statusline").stdout, "\u221e persistent")

    def test_hook_is_silent_when_off(self):
        res = self.run_cli("hook", stdin='{"hook_event_name": "SessionStart"}')
        self.assertEqual((res.returncode, res.stdout), (0, ""))

    def test_hook_injects_context_with_the_calling_event(self):
        self.run_cli("mode", "on", "lite")
        for event in ("SessionStart", "UserPromptSubmit"):
            out = json.loads(self.run_cli("hook", stdin=json.dumps({"hook_event_name": event})).stdout)
            spec = out["hookSpecificOutput"]
            self.assertEqual(spec["hookEventName"], event)
            self.assertIn("level: lite", spec["additionalContext"])

    def test_hook_uses_the_cwd_from_its_input(self):
        self.run_cli("mode", "on", "lite")
        elsewhere = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(elsewhere, ignore_errors=True))
        env = dict(os.environ, CLAUDE_CONFIG_DIR=os.path.join(self.dir, "cfg"))
        payload = json.dumps({"hook_event_name": "SessionStart", "cwd": self.dir})
        res = subprocess.run([sys.executable, SCRIPT, "hook"], cwd=elsewhere, input=payload,
                             capture_output=True, text=True, env=env)
        self.assertIn("level: lite", res.stdout)

    def test_hook_survives_garbage_stdin(self):
        self.run_cli("mode", "on")
        for junk in ("", "not json", "[1, 2]"):
            res = self.run_cli("hook", stdin=junk)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(json.loads(res.stdout)["hookSpecificOutput"]["hookEventName"], "UserPromptSubmit")

    def test_statusline_badge_and_pass_counter(self):
        self.assertEqual(self.run_cli("statusline").stdout, "")
        self.run_cli("mode", "on")
        self.assertEqual(self.run_cli("statusline").stdout, "\u221e persistent")
        self.run_cli("mode", "on", "ultra")
        self.assertEqual(self.run_cli("statusline").stdout, "\u221e persistent:ultra")
        self.init(extra=["--level", "ultra"])
        self.run_cli("verify")
        self.assertEqual(self.run_cli("statusline").stdout, "\u221e persistent:ultra 1/20")

    def test_statusline_reads_the_workspace_from_stdin(self):
        self.run_cli("mode", "on")
        payload = json.dumps({"workspace": {"current_dir": self.dir}})
        elsewhere = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(elsewhere, ignore_errors=True))
        env = dict(os.environ, CLAUDE_CONFIG_DIR=os.path.join(self.dir, "cfg"))
        res = subprocess.run([sys.executable, SCRIPT, "statusline"], cwd=elsewhere, input=payload,
                             capture_output=True, text=True, env=env)
        self.assertEqual(res.stdout, "\u221e persistent")


class StopHookTests(Case):
    STOP = json.dumps({"hook_event_name": "Stop"})

    def test_silent_with_no_run(self):
        res = self.run_cli("hook", stdin=self.STOP)
        self.assertEqual((res.returncode, res.stdout), (0, ""))

    def test_blocks_while_a_run_is_open(self):
        self.init()
        out = json.loads(self.run_cli("hook", stdin=self.STOP).stdout)
        self.assertEqual(out["decision"], "block")
        self.assertIn("pass 0 of 8", out["reason"])
        self.assertIn("verify", out["reason"])

    def test_gives_up_after_max_blocks_so_a_stuck_agent_can_stop(self):
        self.init()
        outputs = [self.run_cli("hook", stdin=self.STOP).stdout for _ in range(5)]
        self.assertEqual([bool(o) for o in outputs], [True, True, True, False, False])

    def test_a_verify_resets_the_nudge_count(self):
        self.init()
        for _ in range(3):
            self.run_cli("hook", stdin=self.STOP)
        self.write("val.txt", "9")
        self.run_cli("verify")
        self.assertTrue(self.run_cli("hook", stdin=self.STOP).stdout)

    def test_silent_once_the_run_is_closed(self):
        self.init()
        self.run_cli("close", "--reason", "done")
        self.assertEqual(self.run_cli("hook", stdin=self.STOP).stdout, "")


class InstallStatuslineTests(Case):
    def setUp(self):
        super().setUp()
        self.settings = os.path.join(self.dir, "cfg", "settings.json")
        os.makedirs(os.path.dirname(self.settings))

    def install(self, *extra):
        return self.run_cli("install-statusline", "--settings", self.settings, *extra)

    def settings_text(self):
        with open(self.settings) as fh:
            return fh.read()

    def write_settings(self, text):
        with open(self.settings, "w") as fh:
            fh.write(text)

    def test_chains_the_existing_status_line_and_keeps_formatting(self):
        original = '{\n    "theme": "dark",\n    "statusLine": {"type": "command", "command": "echo PREV"}\n}\n'
        self.write_settings(original)
        res = self.install()
        self.assertEqual(res.returncode, 0, res.stderr)
        text = self.settings_text()
        self.assertIn('"theme": "dark"', text)
        self.assertIn("persistent-statusline.sh", text)
        self.assertEqual(len([n for n in os.listdir(os.path.dirname(self.settings)) if ".bak-persistent-" in n]), 1)
        wrapper = os.path.join(self.dir, "cfg", "persistent-statusline.sh")
        env = dict(os.environ, CLAUDE_CONFIG_DIR=os.path.join(self.dir, "cfg"))
        self.run_cli("mode", "on", "--global")
        out = subprocess.run(["bash", wrapper], input="{}", capture_output=True, text=True, env=env, cwd=self.dir).stdout
        self.assertEqual(out, "PREV \u221e persistent")

    def test_prefers_the_stable_marketplace_path_over_a_versioned_cache_path(self):
        cfg = os.path.join(self.dir, "cfg")
        cache = os.path.join(cfg, "plugins", "cache", "p", "p", "0.1.0", "skills", "persistent")
        stable = os.path.join(cfg, "plugins", "marketplaces", "persistent", "skills", "persistent")
        for d in (cache, stable):
            os.makedirs(d)
        shutil_copy = __import__("shutil").copyfile
        shutil_copy(SCRIPT, os.path.join(cache, "persistent.py"))
        shutil_copy(SCRIPT, os.path.join(stable, "persistent.py"))
        self.write_settings('{"theme": "dark"}')
        env = dict(os.environ, CLAUDE_CONFIG_DIR=cfg)
        res = subprocess.run([sys.executable, os.path.join(cache, "persistent.py"), "install-statusline",
                              "--settings", self.settings], capture_output=True, text=True, env=env, cwd=self.dir)
        self.assertEqual(res.returncode, 0, res.stderr)
        with open(os.path.join(cfg, "persistent-statusline.sh")) as fh:
            wrapper = fh.read()
        self.assertIn(os.path.join(stable, "persistent.py"), wrapper)
        self.assertNotIn("0.1.0", wrapper)

    def test_works_with_no_existing_status_line(self):
        self.write_settings('{"theme": "dark"}')
        self.assertEqual(self.install().returncode, 0)
        cfg = json.loads(self.settings_text())
        self.assertEqual(cfg["theme"], "dark")
        self.assertIn("persistent-statusline.sh", cfg["statusLine"]["command"])

    def test_second_run_changes_nothing(self):
        self.write_settings('{"statusLine": {"type": "command", "command": "echo PREV"}}')
        self.install()
        before = self.settings_text()
        self.assertIn("already installed", self.install().stdout)
        self.assertEqual(self.settings_text(), before)

    def test_dry_run_writes_nothing(self):
        self.write_settings('{"statusLine": {"type": "command", "command": "echo PREV"}}')
        before = self.settings_text()
        self.install("--dry-run")
        self.assertEqual(self.settings_text(), before)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "cfg", "persistent-statusline.sh")))

    def test_invalid_settings_json_is_refused(self):
        self.write_settings("{not json")
        self.assertEqual(self.install().returncode, 2)


class PackagingTests(unittest.TestCase):
    ROOT = os.path.join(os.path.dirname(__file__), "..")

    def test_hooks_file_wires_all_three_events_to_the_hook_command(self):
        with open(os.path.join(self.ROOT, "hooks", "hooks.json")) as fh:
            hooks = json.load(fh)["hooks"]
        for event in ("SessionStart", "UserPromptSubmit", "Stop"):
            cmd = hooks[event][0]["hooks"][0]["command"]
            self.assertIn("${CLAUDE_PLUGIN_ROOT}/skills/persistent/persistent.py", cmd)
            self.assertTrue(cmd.endswith(" hook"))
        self.assertNotIn("matcher", hooks["Stop"][0])  # Stop does not support matchers

    def test_skill_frontmatter(self):
        with open(os.path.join(self.ROOT, "skills", "persistent", "SKILL.md")) as fh:
            head = fh.read().split("---")[1]
        self.assertIn("name: persistent", head)
        self.assertIn("effort: max", head)


if __name__ == "__main__":
    unittest.main()
