import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
GENERATED = [
    ".cursor/rules/persistent.mdc", ".windsurf/rules/persistent.md", ".clinerules/persistent.md",
    ".kiro/steering/persistent.md", "gemini-extension.json",
]


class RuleFilesTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = self._tmp.name
        for rel in ["AGENTS.md", ".claude-plugin/plugin.json", "scripts/build_rules.py"] + GENERATED:
            dest = os.path.join(self.root, rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copyfile(os.path.join(ROOT, rel), dest)

    def check(self):
        return subprocess.run([sys.executable, os.path.join(self.root, "scripts", "build_rules.py"), "--check"],
                              capture_output=True, text=True)

    def test_generated_files_in_the_repo_are_current(self):
        res = self.check()
        self.assertEqual(res.returncode, 0, res.stdout)

    def test_editing_a_generated_file_is_flagged(self):
        with open(os.path.join(self.root, ".clinerules", "persistent.md"), "a") as fh:
            fh.write("sneaky edit\n")
        res = self.check()
        self.assertEqual(res.returncode, 1)
        self.assertIn(".clinerules/persistent.md", res.stdout)

    def test_editing_agents_md_without_regenerating_is_flagged(self):
        with open(os.path.join(self.root, "AGENTS.md"), "a") as fh:
            fh.write("new rule\n")
        self.assertEqual(self.check().returncode, 1)

    def test_a_missing_generated_file_is_flagged(self):
        os.remove(os.path.join(self.root, ".kiro", "steering", "persistent.md"))
        self.assertEqual(self.check().returncode, 1)

    def test_manifest_version_follows_the_plugin_version(self):
        with open(os.path.join(ROOT, "gemini-extension.json")) as fh:
            manifest = json.load(fh)
        with open(os.path.join(ROOT, ".claude-plugin", "plugin.json")) as fh:
            self.assertEqual(manifest["version"], json.load(fh)["version"])
        self.assertEqual(manifest["contextFileName"], "AGENTS.md")

    def test_install_doc_mentions_every_generated_rule_file(self):
        with open(os.path.join(ROOT, "INSTALL.md")) as fh:
            doc = fh.read()
        for rel in GENERATED[:-1]:  # the manifest is installed by `gemini extensions install`, not copied
            self.assertIn(rel, doc)
        self.assertIn("gemini extensions install", doc)

    def test_agents_md_stands_alone(self):
        with open(os.path.join(ROOT, "AGENTS.md")) as fh:
            text = fh.read()
        for needle in ("init", "canary", "verify", "report", "RUN CLOSED", "tools/persistent.py", "curl -fsSL"):
            self.assertIn(needle, text)
        self.assertNotIn("SKILL.md", text)  # a user's project has no SKILL.md to read


if __name__ == "__main__":
    unittest.main()
