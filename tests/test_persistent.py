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

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, SCRIPT] + list(args),
            cwd=self.dir, capture_output=True, text=True,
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


if __name__ == "__main__":
    unittest.main()
