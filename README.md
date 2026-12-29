# SkillForge

SkillForge turns successful task traces into reusable Agent Skills with explicit scope, independently supplied validation evidence, and human approval before release.

![SkillForge pipeline from annotated trace through validation and review to a versioned skill library](docs/images/workflow.png)

SkillForge runs locally with Python and SQLite. It compiles structured traces deterministically, keeps evidence and reviews tied to candidate revisions, and exports an Agent Skills package headed by `SKILL.md`.

## Run the WebGL example

Use Python 3.10 or newer. From the repository root, run the following in PowerShell. The bundled trace and validation report use synthetic WebGL initialization scenarios. Start with a fresh demo database.

```powershell
New-Item -ItemType Directory -Force -Path '.skillforge/demo' | Out-Null
$db = '.skillforge/demo/library.sqlite3'
$skill = 'webgl-initialization-debugging'

python -m skillforge --db $db extract examples/webgl-trace.json
python -m skillforge --db $db extract examples/webgl-trace.json --apply
python -m skillforge --db $db validate $skill 1 examples/webgl-validation.json
python -m skillforge --db $db show $skill 1
```

After inspecting the procedure, scope, and evidence, record your review and release it locally. Run each command after the preceding one succeeds.

```powershell
python -m skillforge --db $db review $skill 1 --validation 1 --decision approve --reviewer demo-reviewer --checked accuracy scope safety --note 'Reviewed both synthetic cases and the candidate scope.'
python -m skillforge --db $db publish $skill 1 0.1.0
python -m skillforge --db $db publish $skill 1 0.1.0 --apply
python -m skillforge --db $db list
python -m skillforge --db $db export $skill 0.1.0 .skillforge/demo
```

![Terminal output from an actual local run showing validation, review, release, and the versioned library](docs/images/terminal.png)

The example exports the following package into `.skillforge/demo/`. The export leaves an existing destination intact.

```text
webgl-initialization-debugging/
├── SKILL.md
├── references/
│   └── observations.md
└── tests/
    └── cases.json
```

## Develop a skill from your own work

1. Use [the example trace](examples/webgl-trace.json) as a template. Include an opaque source task ID, a successful outcome, scope boundaries, and ordered events. Mark generalizable actions and observations with `"reusable": true`. Run `extract` to preview the generated package before saving it.
2. Define at least one case where the procedure should be applied and one where it should stop. Run each case on a different task outside the original trace. In [the report format](examples/webgl-validation.json), give each case a unique task ID and record the observed outcome and evidence. Use the expected text as a standardized outcome label and describe what happened in `evidence`.
3. Run `validate` for the candidate revision. All cases must match their expected outcome. A completed report with failing cases returns exit code 2 and remains in the candidate history.
4. Inspect the evidence with `show`. Record a human approval or rejection against the validation number displayed there. Approval requires an explicit check of accuracy, scope, and safety. A newer validation supersedes the approval.
5. Preview `publish`, then add `--apply`. Each published revision is immutable, and release versions must increase for the same skill. Edit the source trace and extract again to develop a new revision.

The compiler filters out unselected events and masks common credential patterns, email addresses, URLs, and paths. Use local input files and inspect previews before saving or sharing. Pattern-based redaction only covers recognized formats. Keep real names, internal identifiers, and secret material out of the selected content. The database retains opaque task IDs and review evidence locally. Export includes the skill manifest, acceptance cases, and selected observations.

Independence and reviewer identity are attestations in this local workflow. SkillForge checks case coverage, outcome labels, distinct task IDs, revision binding, and approval state. An evaluator runs the tasks and a reviewer assesses the evidence.

## Verify

```powershell
python -m unittest discover -s tests -v
```
