import unittest

from skillforge.candidate import SkillForgeError, compile_candidate, package_files


def trace():
    return {
        "task_id": "session-123",
        "outcome": "success",
        "skill": "report-diagnosis",
        "title": "Diagnose a missing report",
        "description": "Use when the reporting job completed without emitting a report.",
        "scope": {"applies_when": "a local report is missing.", "stop_when": "the job failed."},
        "events": [
            {"kind": "action", "reusable": True,
             "text": 'Check "C:\\Example Folder\\data.txt" for session-123 and password="fake value".'},
            {"kind": "observation", "reusable": True, "text": "Record did not reach a@example.com."},
            {"kind": "error", "reusable": False, "text": "omit this internal detail"},
        ],
        "cases": [
            {"id": "missing", "kind": "proceed", "scenario": "No report", "expected": "inspect"},
            {"id": "failed", "kind": "stop", "scenario": "Failed job", "expected": "stop"},
        ],
    }


class CandidateTests(unittest.TestCase):
    def test_rendered_package_only_keeps_selected_and_scrubbed_data(self):
        _, document = compile_candidate(trace())
        files = package_files(document)
        combined = "".join(files.values())
        for raw in ("session-123", "Example Folder", "fake value", "a@example.com", "internal detail"):
            self.assertNotIn(raw, combined)
        self.assertIn("[redacted:path]", files["SKILL.md"])
        self.assertIn("[redacted:email]", files["references/observations.md"])
        self.assertTrue(files["SKILL.md"].startswith("---\nname: report-diagnosis\n"))

    def test_scope_requires_proceed_and_stop_cases(self):
        data = trace()
        data["cases"].pop()
        with self.assertRaisesRegex(SkillForgeError, "one proceed case and one stop case"):
            compile_candidate(data)

    def test_candidate_rejects_failed_source_and_nonportable_name(self):
        data = trace()
        data["outcome"] = "failed"
        with self.assertRaisesRegex(SkillForgeError, "successful source"):
            compile_candidate(data)
        data["outcome"] = "success"
        for slug in ("../outside", "con", "Mixed"):
            with self.subTest(slug=slug):
                data["skill"] = slug
                with self.assertRaisesRegex(SkillForgeError, "portable lowercase slug"):
                    compile_candidate(data)
