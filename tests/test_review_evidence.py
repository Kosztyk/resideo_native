"""Reviewer regressions: metadata and honest hardware-validation wording."""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMP = ROOT / "custom_components/resideo_native"

class HACSWriteVerificationTests(unittest.TestCase):
    def test_versioned_frontend_assets_match_manifest(self):
        version = json.loads((COMP / "manifest.json").read_text())["version"]
        editor = (COMP / "www/schedule-editor.js").read_text()
        launcher = (COMP / "www/schedule-entity.js").read_text()
        self.assertIn(f'const EDITOR_VERSION = "{version}";', editor)
        self.assertIn(f'./schedule-editor-{version}.js', launcher)
        for module in ("picker", "week"):
            self.assertIn(f"./schedule-{module}.js?v={version}", editor)

    def test_upgrade_frontend_aliases(self):
        import ast
        tree = ast.parse((COMP / "frontend.py").read_text())
        assignments = {
            node.targets[0].id: node.value.value
            for node in tree.body
            if isinstance(node, ast.Assign) and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and isinstance(node.value, ast.Constant)
        }
        assets = next(node.value for node in ast.walk(tree)
                      if isinstance(node, ast.Assign)
                      and any(isinstance(t, ast.Name) and t.id == "assets" for t in node.targets))
        registered = {k.id: ast.unparse(v) for k, v in zip(assets.keys, assets.values)
                      if isinstance(k, ast.Name)}
        for version, prefix in (("0.5.0", "STABLE_050"), ("0.5.1", "STABLE_051"), ("0.5.1b1", "BETA_051B1"),
                                ("0.5.1b2", "BETA_051B2"), ("0.5.2b1", "BETA_052B1"),
                                ("0.5.2b2", "BETA_052B2"), ("0.5.2b3", "BETA_052B3"),
                                ("0.5.2b4", "BETA_052B4"), ("0.5.2b5", "BETA_052B5"),
                                ("0.5.2b6", "BETA_052B6"), ("0.5.2b7", "BETA_052B7"),
                                ("0.5.2b8", "BETA_052B8"), ("0.5.2", "STABLE_052"),
                                ("0.5.3b1", "BETA_053B1"), ("0.5.3", "STABLE_053"),
                                ("0.5.4b1", "BETA_054B1"), ("0.5.4b2", "BETA_054B2"),
                                ("0.5.4b3", "BETA_054B3"), ("0.5.4b4", "BETA_054B4"),
                                ("0.5.4b5", "BETA_054B5"), ("0.5.4b6", "BETA_054B6"),
                                ("0.5.4b7", "BETA_054B7")):
            for kind, asset in (("EDITOR", "editor"), ("ENTITY", "entity")):
                key = f"{prefix}_{kind}_URL"
                self.assertEqual(assignments[key], f"/resideo_native/schedule-{asset}-{version}.js")
                self.assertEqual(registered[key], "editor" if kind == "EDITOR" else
                                 "component / 'www' / 'schedule-entity.js'")

    def test_stable_release_gate_and_versioned_notes(self):
        version = json.loads((COMP / "manifest.json").read_text())["version"]
        workflow = (ROOT / ".github/workflows/release.yml").read_text()
        # A beta must never qualify for the stable publication job.
        gate = re.search(r'\[\[ "\$VERSION" != "(\d+\.\d+\.\d+)" \]\]', workflow)
        self.assertIsNotNone(gate)
        if re.fullmatch(r"\d+\.\d+\.\d+", version):
            self.assertEqual(gate.group(1), version)
            # A skipped prerelease job would still count against the publisher's
            # five required jobs. Check the stable workflow before promotion.
            validation = (ROOT / ".github/workflows/validate.yml").read_text()
            names = re.findall(r"^    name: (.+)$", validation, re.MULTILINE)
            self.assertEqual(len(names), 5)
            self.assertEqual(len(set(names)), len(names))
            for name in names:
                self.assertIn(f'"{name}"', workflow)
            self.assertIn("unzip -tq", workflow)
        else:
            self.assertNotEqual(gate.group(1), version)
        self.assertIn("github.event.workflow_run.conclusion == 'success'", workflow)
        self.assertIn("github.event.workflow_run.event == 'push'", workflow)
        self.assertIn("github.event.workflow_run.head_branch == 'main'", workflow)
        self.assertIn('[[ "$CURRENT_SHA" != "$VALIDATED_SHA" ]]', workflow)
        self.assertTrue((ROOT / f"RELEASE_NOTES_{version}.md").is_file())
        for name in ("package.json", "package-lock.json"):
            self.assertEqual(json.loads((ROOT / name).read_text())["version"], version)

    def test_review_documentation_identifies_hardware_and_unknown_firmware(self):
        readme = (ROOT / "README.md").read_text()
        validation = (ROOT / "VALIDATION.md").read_text()
        self.assertIn("Jasper", readme)
        self.assertIn("Lyric T6 Pro", readme)
        self.assertIn("6.0.1.50", readme)
        self.assertIn("6.0.1.50", validation)
        self.assertIn("set_mode", validation)
        self.assertIn("set_temperature", validation)
        self.assertIn("set_hold", validation)
        self.assertIn("sw_version", validation)
        self.assertNotIn("Physical command acceptance remains to be verified on real devices.", readme)

if __name__ == "__main__":
    unittest.main()
