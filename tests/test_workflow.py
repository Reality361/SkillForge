import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SKILL = "webgl-initialization-debugging"
SOURCE = ROOT / "examples/webgl-trace.json"
REPORT = ROOT / "examples/webgl-validation.json"
CHECKS = ["accuracy", "scope", "safety"]


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="skillforge ")
        self.addCleanup(folder.cleanup)
        self.parent = Path(folder.name) / "项目 [demo] & review"
        self.parent.mkdir()
        self.db = self.parent / "library.sqlite3"
        self.report = json.loads(REPORT.read_text(encoding="utf-8"))

    def cli(self, *args, code=0):
        result = subprocess.run(
            [sys.executable, "-X", "utf8", "-m", "skillforge", "--db", str(self.db), *map(str, args)],
            cwd=ROOT, capture_output=True, encoding="utf-8",
        )
        self.assertEqual(result.returncode, code, result.stdout + "\n" + result.stderr)
        return result.stdout or result.stderr

    def write_report(self):
        filepath = self.parent / "report.json"
        filepath.write_text(json.dumps(self.report), encoding="utf-8")
        return filepath

    def review_args(self, number=1, decision="approve", checks=CHECKS):
        return ("review", SKILL, 1, "--validation", number, "--decision", decision,
                "--reviewer", "tester", "--note", "Reviewed example evidence", "--checked", *checks)

    def test_complete_release_and_export_without_overwrite(self):
        self.assertIn("SKILL.md", self.cli("extract", SOURCE))
        self.assertFalse(self.db.exists())
        self.assertIn("r1", self.cli("extract", SOURCE, "--apply"))
        self.assertIn("r1", self.cli("extract", SOURCE, "--apply"))
        self.assertIn("requires approval", self.cli("publish", SKILL, 1, "0.1.0", code=1))
        self.assertIn("2/2", self.cli("validate", SKILL, 1, REPORT))
        self.assertIn("accuracy, scope and safety", self.cli(*self.review_args(checks=["scope"]), code=1))
        self.assertIn("approved", self.cli(*self.review_args()))
        self.assertIn("Preview:", self.cli("publish", SKILL, 1, "0.1.0"))
        self.assertIn("release does not exist", self.cli("export", SKILL, "0.1.0", self.parent, code=1))
        self.assertIn("Published", self.cli("publish", SKILL, 1, "0.1.0", "--apply"))
        self.assertIn("Published", self.cli("publish", SKILL, 1, "0.1.0", "--apply"))
        self.assertIn("immutable", self.cli("validate", SKILL, 1, REPORT, code=1))
        self.assertIn("published", self.cli("list"))
        self.cli("export", SKILL, "0.1.0", self.parent)
        skill_dir = self.parent / SKILL
        manifest = skill_dir / "SKILL.md"
        self.assertIn("## Scope", manifest.read_text(encoding="utf-8"))
        self.assertTrue((skill_dir / "references/observations.md").is_file())
        self.assertEqual(len(json.loads((skill_dir / "tests/cases.json").read_text(encoding="utf-8"))), 2)
        manifest.write_text("keep existing", encoding="utf-8")
        self.cli("export", SKILL, "0.1.0", self.parent, code=1)
        self.assertEqual(manifest.read_text(encoding="utf-8"), "keep existing")

    def test_failed_or_stale_evidence_cannot_be_published(self):
        self.cli("extract", SOURCE, "--apply")
        self.report["results"][0]["task_id"] = "DEMO-WEBGL-SOURCE-001"
        self.assertIn("independent", self.cli("validate", SKILL, 1, self.write_report(), code=1))
        self.cli("validate", SKILL, 1, REPORT)
        self.cli(*self.review_args())
        self.report = json.loads(REPORT.read_text(encoding="utf-8"))
        self.report["results"][0]["observed"] = "Reproduction did not match."
        self.assertIn("failed (1/2 cases)", self.cli("validate", SKILL, 1, self.write_report(), code=2))
        self.assertIn("requires approval", self.cli("publish", SKILL, 1, "0.1.0", "--apply", code=1))
        self.cli("validate", SKILL, 1, REPORT)
        self.assertIn("evidence has changed", self.cli(*self.review_args(), code=1))
        self.assertIn("rejected", self.cli(*self.review_args(3, "reject")))
        state = json.loads(self.cli("show", SKILL, 1))
        self.assertEqual([item["passed"] for item in state["validations"]], [True, False, True])
        self.assertEqual(state["state"], "rejected")
        self.assertIn("requires approval", self.cli("publish", SKILL, 1, "0.1.0", "--apply", code=1))

    def test_new_candidate_can_ship_a_new_version_and_keep_old_release(self):
        self.cli("extract", SOURCE, "--apply")
        self.cli("validate", SKILL, 1, REPORT)
        self.cli(*self.review_args())
        self.cli("publish", SKILL, 1, "0.1.0", "--apply")
        updated_trace = json.loads(SOURCE.read_text(encoding="utf-8"))
        updated_trace["title"] += " on desktop"
        path = self.parent / "new trace.json"
        path.write_text(json.dumps(updated_trace), encoding="utf-8")
        self.assertIn("r2", self.cli("extract", path, "--apply"))
        self.assertIn("target this skill and revision", self.cli("validate", SKILL, 2, REPORT, code=1))
        self.report["revision"] = 2
        self.cli("validate", SKILL, 2, self.write_report())
        args = list(self.review_args())
        args[2] = 2
        self.cli(*args)
        self.assertIn("greater than", self.cli("publish", SKILL, 2, "0.1.0", code=1))
        self.cli("publish", SKILL, 2, "0.2.0", "--apply")
        self.assertIn("0.1.0", self.cli("list"))
        self.assertIn("0.2.0", self.cli("list"))
