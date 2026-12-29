"""Store candidate revisions, evidence, review decisions, and releases locally."""

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3

from .candidate import (
    SkillForgeError, array_value, clean, identifier, object_value, package_files,
)


REVIEW_CHECKS = {"accuracy", "scope", "safety"}
VERSION = re.compile(r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}\Z")
SCHEMA = """
CREATE TABLE IF NOT EXISTS candidates (
    skill TEXT NOT NULL,
    revision INTEGER NOT NULL,
    source_task TEXT NOT NULL,
    document TEXT NOT NULL,
    validations TEXT NOT NULL DEFAULT '[]',
    reviews TEXT NOT NULL DEFAULT '[]',
    version TEXT,
    released_at TEXT,
    PRIMARY KEY (skill, revision),
    UNIQUE (skill, version)
)
"""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def unpack(row):
    record = dict(row)
    for key in ("document", "validations", "reviews"):
        record[key] = json.loads(record[key])
    validation = record["validations"][-1] if record["validations"] else None
    review = record["reviews"][-1] if record["reviews"] else None
    state = "candidate"
    if validation:
        state = "validated" if validation["passed"] else "validation_failed"
        if review and review["validation"] == validation["number"]:
            state = "approved" if review["decision"] == "approve" else "rejected"
    if record["version"]:
        state = "published"
    record["state"] = state
    return record


def evaluate(record, report):
    report = object_value(report, "report")
    if report.get("skill") != record["skill"] or (
        type(report.get("revision")) is not int or report["revision"] != record["revision"]
    ):
        raise SkillForgeError("the report must target this skill and revision")

    source = record["source_task"]
    evaluator = identifier(report.get("evaluator"), "evaluator")
    if evaluator.casefold() == source.casefold():
        raise SkillForgeError("evaluator must not contain the source task identity")
    cases = {case["id"]: case for case in record["document"]["cases"]}
    results = {}
    task_ids = {source.casefold()}
    for item in array_value(report.get("results"), "results"):
        item = object_value(item, "results[]")
        key = identifier(item.get("case"), "results[].case")
        if key not in cases or key in results:
            raise SkillForgeError("report must contain each candidate case exactly once")
        task = identifier(item.get("task_id"), "results[].task_id")
        if task.casefold() in task_ids:
            raise SkillForgeError("each case needs a distinct task ID independent of the source")
        task_ids.add(task.casefold())
        observed = clean(item.get("observed"), "results[].observed", source)
        results[key] = {
            "case": key,
            "task_id": task,
            "observed": observed,
            "evidence": clean(item.get("evidence"), "results[].evidence", source),
            "passed": observed == cases[key]["expected"],
        }
    if results.keys() != cases.keys():
        raise SkillForgeError("report must contain each candidate case exactly once")
    return {
        "number": len(record["validations"]) + 1,
        "evaluator": evaluator,
        "recorded_at": now(),
        "passed": all(item["passed"] for item in results.values()),
        "results": [results[key] for key in cases],
    }


class Library:
    def __init__(self, path):
        self.path = Path(path)

    @contextmanager
    def connect(self, write=False):
        if write:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        elif not self.path.is_file():
            raise SkillForgeError("library does not exist. Run extract --apply first.")

        uri = self.path.resolve().as_uri() + ("?mode=rwc" if write else "?mode=ro")
        connection = sqlite3.connect(uri, uri=True)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                if write:
                    connection.execute("BEGIN IMMEDIATE")
                    connection.execute(SCHEMA)
                yield connection
        finally:
            connection.close()

    @staticmethod
    def get(connection, skill, revision):
        row = connection.execute(
            "SELECT * FROM candidates WHERE skill = ? AND revision = ?", (skill, revision)
        ).fetchone()
        if row is None:
            raise SkillForgeError("candidate revision does not exist")
        return unpack(row)

    def save(self, source_task, document):
        skill = document["skill"]
        serialized = encode(document)
        with self.connect(write=True) as connection:
            existing = connection.execute(
                """SELECT revision FROM candidates
                   WHERE skill = ? AND source_task = ? AND document = ?
                   ORDER BY revision DESC LIMIT 1""",
                (skill, source_task, serialized),
            ).fetchone()
            if existing is not None:
                return self.get(connection, skill, existing["revision"])

            revision = connection.execute(
                "SELECT COALESCE(MAX(revision), 0) + 1 FROM candidates WHERE skill = ?", (skill,)
            ).fetchone()[0]
            connection.execute(
                "INSERT INTO candidates (skill, revision, source_task, document) VALUES (?, ?, ?, ?)",
                (skill, revision, source_task, serialized),
            )
            return self.get(connection, skill, revision)

    def show(self, skill, revision):
        with self.connect() as connection:
            return self.get(connection, skill, revision)

    def list(self):
        if not self.path.is_file():
            return []
        with self.connect() as connection:
            rows = connection.execute("SELECT * FROM candidates ORDER BY skill, revision")
            return [unpack(row) for row in rows]

    def validate(self, skill, revision, report):
        with self.connect(write=True) as connection:
            record = self.get(connection, skill, revision)
            if record["state"] == "published":
                raise SkillForgeError("published revisions are immutable")
            validation = evaluate(record, report)
            record["validations"].append(validation)
            connection.execute(
                "UPDATE candidates SET validations = ? WHERE skill = ? AND revision = ?",
                (encode(record["validations"]), skill, revision),
            )
            return validation

    def review(self, skill, revision, validation, decision, reviewer, checks, note):
        with self.connect(write=True) as connection:
            record = self.get(connection, skill, revision)
            if record["state"] not in {"validated", "approved", "rejected"}:
                raise SkillForgeError("a passed validation is required on an unpublished revision")
            if record["validations"][-1]["number"] != validation:
                raise SkillForgeError("validation evidence has changed. Inspect the latest report.")
            if decision not in {"approve", "reject"}:
                raise SkillForgeError("decision must be approve or reject")
            if decision == "approve" and set(checks) != REVIEW_CHECKS:
                raise SkillForgeError("approval requires accuracy, scope and safety checks")
            reviewer = identifier(reviewer, "reviewer")
            if reviewer.casefold() == record["source_task"].casefold():
                raise SkillForgeError("reviewer must not contain the source task identity")
            record["reviews"].append({
                "validation": validation,
                "decision": decision,
                "reviewer": reviewer,
                "checked": sorted(set(checks)),
                "note": clean(note, "note", record["source_task"]),
                "recorded_at": now(),
            })
            connection.execute(
                "UPDATE candidates SET reviews = ? WHERE skill = ? AND revision = ?",
                (encode(record["reviews"]), skill, revision),
            )
            return self.get(connection, skill, revision)

    def publish(self, skill, revision, version, apply=False):
        if not VERSION.fullmatch(version):
            raise SkillForgeError("version must be MAJOR.MINOR.PATCH")
        with self.connect(write=apply) as connection:
            record = self.get(connection, skill, revision)
            if record["version"] == version:
                return record
            if record["state"] != "approved":
                raise SkillForgeError("release requires approval of the latest passing validation")
            releases = connection.execute(
                "SELECT version FROM candidates WHERE skill = ? AND version IS NOT NULL", (skill,)
            )
            version_key = tuple(map(int, version.split(".")))
            if any(tuple(map(int, row["version"].split("."))) >= version_key for row in releases):
                raise SkillForgeError("version must be greater than every previous release")
            if apply:
                connection.execute(
                    "UPDATE candidates SET version = ?, released_at = ? WHERE skill = ? AND revision = ?",
                    (version, now(), skill, revision),
                )
                return self.get(connection, skill, revision)
            return record

    def export(self, skill, version, parent):
        with self.connect() as connection:
            row = connection.execute(
                "SELECT document FROM candidates WHERE skill = ? AND version = ?", (skill, version)
            ).fetchone()
        if row is None:
            raise SkillForgeError("release does not exist")
        document = json.loads(row["document"])
        destination = Path(parent) / document["skill"]
        destination.mkdir()
        created_files = []
        created_directories = []
        try:
            for name, contents in package_files(document).items():
                target = destination / name
                if target.parent != destination:
                    target.parent.mkdir()
                    created_directories.append(target.parent)
                with target.open("x", encoding="utf-8", newline="\n") as handle:
                    created_files.append(target)
                    handle.write(contents)
        except OSError:
            for target in reversed(created_files):
                target.unlink(missing_ok=True)
            for directory in reversed(created_directories):
                directory.rmdir()
            destination.rmdir()
            raise
        return destination
