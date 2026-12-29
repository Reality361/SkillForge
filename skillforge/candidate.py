"""Compile an annotated, successful task trace into a portable skill candidate."""

import json
import re


class SkillForgeError(ValueError):
    """An input or workflow state needs correction."""


SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
SENSITIVE = (
    (re.compile(r"(?i)\b(?:authorization|api[ _-]?key|access[ _-]?token|password|passwd|secret|cookie)\s*[:=]\s*(?:bearer\s+)?(?:\"[^\"\n]*\"|'[^'\n]*'|[^\s,;]+)"), "credential"),
    (re.compile(r"(?i)\b(?:github_pat_[A-Za-z0-9_]+|gh[pousr]_[A-Za-z0-9]+|sk-[A-Za-z0-9_-]{12,}|AKIA[A-Z0-9]{16})\b"), "credential"),
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "email"),
    (re.compile(r"(?i)\b(?:https?|file)://[^\s<>\"']+"), "url"),
    (re.compile(r"""(?<!\w)(?:"(?:[A-Za-z]:[\\/]|\\\\)[^"\n]+"|'(?:[A-Za-z]:[\\/]|\\\\)[^'\n]+'|(?:[A-Za-z]:[\\/]|\\\\)[^\s<>"']+)"""), "path"),
    (re.compile(r"""(?<![\w/])/(?:home|Users|private|tmp|var|mnt|opt|etc)/[^\s<>"']+"""), "path"),
)


def object_value(value, field):
    if not isinstance(value, dict):
        raise SkillForgeError(f"{field} must be an object")
    return value


def array_value(value, field):
    if not isinstance(value, list) or not value:
        raise SkillForgeError(f"{field} must be a nonempty array")
    return value


def text_value(value, field):
    if not isinstance(value, str) or not value.strip():
        raise SkillForgeError(f"{field} must be nonempty text")
    return value.strip()


def identifier(value, field):
    value = text_value(value, field)
    if not IDENTIFIER.fullmatch(value) or any(
        pattern.search(value) for pattern, _ in SENSITIVE
    ):
        raise SkillForgeError(f"{field} must be a non-sensitive identifier")
    return value


def clean(value, field, private_value=None):
    value = text_value(value, field)
    if any(ord(char) < 32 and char not in "\n\t\r" for char in value):
        raise SkillForgeError(f"{field} contains unsupported control characters")
    if "-----BEGIN " in value:
        raise SkillForgeError(f"{field} contains key-like material. Remove it at the source.")
    if private_value:
        task_pattern = rf"(?<![\w.-]){re.escape(private_value)}(?![\w-]|\.\w)"
        value = re.sub(task_pattern, "[redacted:task]", value, flags=re.IGNORECASE)
    for pattern, category in SENSITIVE:
        value = pattern.sub(f"[redacted:{category}]", value)
    return " ".join(value.split())


def compile_candidate(trace):
    """Keep only selected actions and observations, with explicit scope and cases."""
    trace = object_value(trace, "trace")
    if trace.get("outcome") != "success":
        raise SkillForgeError("a candidate requires a successful source task")

    source_task = identifier(trace.get("task_id"), "task_id")
    slug = text_value(trace.get("skill"), "skill")
    reserved = {"con", "prn", "aux", "nul"}
    reserved.update(f"{prefix}{number}" for prefix in ("com", "lpt") for number in range(1, 10))
    if (len(slug) > 64 or not SLUG.fullmatch(slug) or slug in reserved
            or any(pattern.search(slug) for pattern, _ in SENSITIVE)):
        raise SkillForgeError("skill must be a portable lowercase slug of at most 64 characters")
    if source_task.casefold() == slug:
        raise SkillForgeError("task_id and skill must be distinct")

    def safe(value, field):
        return clean(value, field, source_task)

    scope = object_value(trace.get("scope"), "scope")
    steps = []
    observations = []
    for event in array_value(trace.get("events"), "events"):
        event = object_value(event, "events[]")
        kind = event.get("kind")
        if kind not in ("action", "observation", "error", "feedback"):
            raise SkillForgeError("events[].kind must be action, observation, error or feedback")
        if event.get("reusable") is not True:
            continue
        if kind == "action":
            steps.append(safe(event.get("text"), "events[].text"))
        if kind == "observation":
            observations.append(safe(event.get("text"), "events[].text"))
    if not steps:
        raise SkillForgeError("at least one action must be marked reusable")

    cases = {}
    for case in array_value(trace.get("cases"), "cases"):
        case = object_value(case, "cases[]")
        key = identifier(case.get("id"), "cases[].id")
        kind = case.get("kind")
        if key in cases or key.casefold() == source_task.casefold() or kind not in ("proceed", "stop"):
            raise SkillForgeError("cases need unique IDs and a kind of proceed or stop")
        expected = safe(case.get("expected"), "cases[].expected")
        if "[redacted:" in expected:
            raise SkillForgeError("case expectations must use a non-sensitive outcome label")
        cases[key] = {
            "id": key,
            "kind": kind,
            "scenario": safe(case.get("scenario"), "cases[].scenario"),
            "expected": expected,
        }
    if {case["kind"] for case in cases.values()} != {"proceed", "stop"}:
        raise SkillForgeError("add at least one proceed case and one stop case")

    description = safe(trace.get("description"), "description")
    if len(description) > 1024:
        raise SkillForgeError("description must be at most 1024 characters")
    document = {
        "skill": slug,
        "title": safe(trace.get("title"), "title"),
        "description": description,
        "applies_when": safe(scope.get("applies_when"), "scope.applies_when"),
        "stop_when": safe(scope.get("stop_when"), "scope.stop_when"),
        "steps": steps,
        "observations": observations,
        "cases": list(cases.values()),
    }
    return source_task, document


def skill_markdown(document):
    """Render the Agent Skills manifest and procedure."""
    lines = [
        "---",
        f"name: {document['skill']}",
        "description: " + json.dumps(document["description"], ensure_ascii=False),
        "---",
        "",
        "# " + document["title"],
        "",
        "## Scope",
        "",
        "- Apply when " + document["applies_when"],
        "- Stop when " + document["stop_when"],
        "",
        "## Procedure",
        "",
    ]
    lines.extend(f"{index}. {step}" for index, step in enumerate(document["steps"], 1))
    lines.extend(["", "## Verification", "", "See [acceptance cases](tests/cases.json)."])
    if document["observations"]:
        lines.append("See [field observations](references/observations.md).")
    return "\n".join(lines) + "\n"


def package_files(document):
    files = {
        "SKILL.md": skill_markdown(document),
        "tests/cases.json": json.dumps(document["cases"], ensure_ascii=False, indent=2) + "\n",
    }
    if document["observations"]:
        notes = "\n".join("- " + note for note in document["observations"])
        files["references/observations.md"] = "# Field observations\n\n" + notes + "\n"
    return files
