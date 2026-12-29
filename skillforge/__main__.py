"""Command line entry point for SkillForge."""

from argparse import ArgumentParser
import json
from pathlib import Path
import sqlite3
import sys

from .candidate import SkillForgeError, compile_candidate, package_files
from .library import Library, REVIEW_CHECKS


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as error:
        raise SkillForgeError(f"invalid JSON at line {error.lineno}, column {error.colno}") from error
    except UnicodeError as error:
        raise SkillForgeError("JSON inputs must be UTF-8") from error


def parser():
    cli = ArgumentParser(description="Build a local library of reviewed Agent Skills.")
    cli.add_argument("--db", type=Path, default=Path(".skillforge/library.sqlite3"),
                     help="path to the local SQLite library (before the subcommand)")
    commands = cli.add_subparsers(dest="command", required=True)

    extract = commands.add_parser("extract", help="preview or save an annotated trace as a candidate")
    extract.add_argument("trace", type=Path)
    extract.add_argument("--apply", action="store_true", help="save the candidate revision")

    for name, help_text in (
        ("show", "inspect a candidate, its evidence and review history"),
        ("validate", "check an independent task report against the candidate cases"),
        ("review", "record a human reviewer decision"),
        ("publish", "preview or create an immutable local release"),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("skill")
        command.add_argument("revision", type=int)
        if name == "validate":
            command.add_argument("report", type=Path)
        elif name == "review":
            command.add_argument("--validation", type=int, required=True)
            command.add_argument("--decision", choices=("approve", "reject"), required=True)
            command.add_argument("--reviewer", required=True)
            command.add_argument("--checked", nargs="+", choices=sorted(REVIEW_CHECKS), default=[])
            command.add_argument("--note", required=True)
        elif name == "publish":
            command.add_argument("version")
            command.add_argument("--apply", action="store_true", help="write the release to the library")

    commands.add_parser("list", help="list skill revisions and their lifecycle states")
    export = commands.add_parser("export", help="write a published skill into an existing directory")
    export.add_argument("skill")
    export.add_argument("version")
    export.add_argument("directory", type=Path)
    return cli


def main(argv=None):
    args = parser().parse_args(argv)
    library = Library(args.db)
    try:
        match args.command:
            case "extract":
                source, document = compile_candidate(read_json(args.trace))
                if args.apply:
                    record = library.save(source, document)
                    print(f"Saved {record['skill']} r{record['revision']} ({record['state']})")
                else:
                    print(json.dumps(package_files(document), indent=2))
            case "show":
                print(json.dumps(library.show(args.skill, args.revision), indent=2))
            case "validate":
                validation = library.validate(args.skill, args.revision, read_json(args.report))
                passed = sum(result["passed"] for result in validation["results"])
                count = len(validation["results"])
                status = "passed" if validation["passed"] else "failed"
                print(f"Validation #{validation['number']} {status} ({passed}/{count} cases)")
                if not validation["passed"]:
                    return 2
            case "review":
                record = library.review(
                    args.skill, args.revision, args.validation, args.decision,
                    args.reviewer, args.checked, args.note,
                )
                print(f"Review recorded: {record['state']} (validation #{args.validation})")
            case "publish":
                record = library.publish(args.skill, args.revision, args.version, args.apply)
                if record["state"] == "published":
                    print(f"Published {args.skill} v{args.version} (r{args.revision})")
                else:
                    print(f"Preview: {args.skill} v{args.version} is ready. Add --apply to publish.")
            case "list":
                print(f"{'SKILL':<40} {'REV':>4}  {'STATE':<18} VERSION")
                for record in library.list():
                    print(f"{record['skill']:<40} {record['revision']:>4}  "
                          f"{record['state']:<18} {record['version'] or '-'}")
            case "export":
                path = library.export(args.skill, args.version, args.directory)
                print(f"Exported to {path}")
    except (SkillForgeError, OSError, sqlite3.Error) as error:
        print(f"skillforge: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
