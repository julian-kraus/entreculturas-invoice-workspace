"""Projects: list, show, switch and create.

Usage:
  ./.tools/uv run tools/project.py list
  ./.tools/uv run tools/project.py show [--type <type-id>] [--include-all-rules]
  ./.tools/uv run tools/project.py details          # exact project snapshot for editing
  ./.tools/uv run tools/project.py edit-details <draft.json>
  ./.tools/uv run tools/project.py decide-rule <confirmed|rejected> <rule.json>
  ./.tools/uv run tools/project.py switch <project>
  ./.tools/uv run tools/project.py create "<name>" [--template | --copy-rules-from <project>] [--notes "<project information>"]

For edit-details the draft is {"expected": <complete details snapshot>, "changes": {"funder": "New funder"}}.
For decide-rule the file contains the complete reviewed proposed rule from show --include-all-rules.
Call these mutations only when explicitly requested by staff; stale snapshots are rejected.
"""

from __future__ import annotations

import argparse
import errno
import json
import sys
import tempfile
from pathlib import Path

from common import (
    WorkspaceError, describe_changes, current_project, existing_project, invoice_files, list_projects, load_config,
    load_json, log, now_iso, print_json, project_dir, result_path, save_json, set_current_project, slugify, storage_slug,
)
from expenses import active_fields, normalize_project, switched_off, validate_fields
from export import default_layout, load_layouts, validate_layouts
from review_lock import review_lock
from rules import set_rule_status


def guidelines_required(slug: str) -> bool:
    """Whether website onboarding still needs a successful guideline upload.

    Call while holding the project lock. A published file also recovers the
    case where an upload completed just before the process stopped.
    """
    marker = project_dir(slug) / ".guidelines-required"
    guidelines = project_dir(slug) / "guidelines"
    has_guidelines = any(path.is_file() and not path.name.startswith(".") for path in guidelines.iterdir()) if guidelines.is_dir() else False
    # Recover if an upload reached the project before the process stopped while
    # clearing the onboarding marker.
    if marker.exists() and has_guidelines:
        marker.unlink(missing_ok=True)
    return marker.exists() and not has_guidelines


def project_summary(slug: str) -> dict:
    config = load_config(slug)
    invoices = invoice_files(slug)
    checked = [i for i in invoices if result_path(slug, i).exists()]
    rules = config["rules"]
    return {
        "slug": slug,
        "name": config["project"].get("name", slug),
        "invoices": len(invoices),
        "checked": len(checked),
        "rules_confirmed": sum(1 for r in rules if r.get("status") == "confirmed" and r.get("enabled", True)),
        "rules_proposed": sum(1 for r in rules if r.get("status") == "proposed"),
        "guidelines_required": guidelines_required(slug),
    }


def show(slug: str, type_id: str | None = None, include_all_rules: bool = False) -> dict:
    """Everything needed to read invoices for this project, without proposed or rejected rules."""
    config = load_config(slug)
    types = [t for t in config["invoice_types"] if t.get("enabled", True)]
    if type_id is not None:
        if type_id not in {t["id"] for t in types}:
            raise WorkspaceError(f"No enabled invoice type '{type_id}' in this project.")
        types = [t for t in types if t["id"] == type_id]
    type_ids = dict.fromkeys([t["id"] for t in config["invoice_types"]] + [f["type_id"] for f in config["fields"]])
    if type_id is not None:
        type_ids = {type_id: None}
    fields_by_type = {type_id: [{
        "name": field["name"], "label": field.get("label", field["name"]), "kind": field.get("kind", "text"),
        "required": field.get("required", False), "hint": field.get("hint", ""),
    } for field in active_fields(config, type_id)] for type_id in type_ids}
    from rules import rule_applies
    rules = [
        {k: r.get(k) for k in ("id", "type_id", "type_ids", "document_scope", "currency", "name", "check", "field", "value", "severity", "description", "hint")}
        for r in config["rules"]
        if r.get("status") == "confirmed" and r.get("enabled", True)
        and any(rule_applies(r, invoice_type["id"]) and
                (not r.get("field") or r["field"] not in switched_off(config, invoice_type["id"]))
                for invoice_type in types)
    ]
    learnings = [l for l in config["learnings"] if l.get("active", True)]
    output = {
        "project": {"notes": ""} | config["project"] | {"slug": slug},
        "invoice_types": types,
        "fields_by_type": fields_by_type,
        "confirmed_rules": rules,
        "visual_rules_to_judge": [r if type_id is not None else r["id"] for r in rules if r["check"] == "visual"],
        "learnings": learnings,
    }
    if include_all_rules:
        output["all_rules"] = config["rules"]
    return output


def update_details(slug: str, expected: dict, changes: dict, who: str = "assistant") -> dict:
    """Apply explicit edits only against the reviewed project snapshot."""
    allowed = {"name", "funder", "period_start", "period_end", "currency",
               "reporting_currency", "exchange_rate", "notes"}
    if not isinstance(expected, dict) or not isinstance(changes, dict) or not changes:
        raise WorkspaceError("Provide the reviewed project and a non-empty set of changes.")
    if not changes.keys() <= allowed:
        raise WorkspaceError("Only project details may be edited.")
    if any(not isinstance(value, str) for value in changes.values()):
        raise WorkspaceError("Project details must be text.")
    with review_lock(slug):
        path = project_dir(slug) / "project.json"
        before = load_json(path, {})
        if before != expected:
            raise WorkspaceError("Project details changed. Review them again before editing.")
        after = normalize_project(before | changes)
        diff = describe_changes(before, after)
        if diff["changed"]:
            save_json(path, after)
            log(slug, who, "project edited", diff)
    return after


def decide_rule(slug: str, expected: dict, status: str, who: str = "assistant") -> dict:
    if not isinstance(expected, dict) or not isinstance(expected.get("id"), str):
        raise WorkspaceError("Provide the complete reviewed rule.")
    if status not in ("confirmed", "rejected"):
        raise WorkspaceError("Choose confirmed or rejected.")
    with review_lock(slug):
        if expected.get("status") != "proposed":
            raise WorkspaceError("Only proposed rules can be decided here.")
        return set_rule_status(slug, expected["id"], status, who, expected)


def _publish_project(name: str, setup: dict, *, require_guidelines: bool = False) -> str:
    name = name.strip()
    if not name:
        raise WorkspaceError("Give the project a name.")
    slug = storage_slug(name)
    target = project_dir(slug)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise WorkspaceError(f"A project called '{slug}' already exists.")
    # Publish only after the complete setup is readable; a failed copy/import
    # must not leave a half-created project that blocks a retry.
    with tempfile.TemporaryDirectory(prefix=".new-project-", dir=target.parent) as tmp:
        staging = Path(tmp) / "project"
        for sub in ("invoices", "results", "guidelines"):
            (staging / sub).mkdir(parents=True)
        for key in ("invoice_types", "fields", "rules", "learnings"):
            save_json(staging / f"{key}.json", setup[key])
        save_json(staging / "project.json", setup["project"] | {"name": name})
        save_json(staging / "exports.json", setup["exports"])
        if require_guidelines:
            (staging / ".guidelines-required").touch()
        try:
            staging.rename(target)
        except OSError as error:
            if error.errno in (errno.EEXIST, errno.ENOTEMPTY) or target.exists():
                raise WorkspaceError(f"A project called '{slug}' already exists.") from error
            raise
    return slug


def _notes(value) -> str:
    """Free-text project information: dates, exchange rate, partners, budget details."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise WorkspaceError("Project information must be text.")
    return value.strip()


def create(name: str, copy_from: str | None, notes: str = "", *, template: bool = False,
           require_guidelines: bool = False) -> str:
    notes = _notes(notes)
    if template:
        if copy_from:
            raise WorkspaceError("Choose one starting setup for your project.")
        bundled = Path(__file__).resolve().parents[1] / "templates" / "example-aexcid.json"
        return import_setup(name, load_json(bundled), notes or None, require_guidelines=require_guidelines)
    if copy_from:
        config = load_config(existing_project(copy_from))
        for rule in config["rules"]:
            if rule.get("status") == "confirmed":
                rule["status"] = "proposed"
    else:
        config = {"rules": [], "invoice_types": [{
            "id": "INVOICE", "name": "Invoice", "enabled": True,
            "description": "An invoice or receipt documenting an expense.",
            "what_to_look_for": "Look for the supplier, date, invoice number, total and currency.",
        }]}
        starter_fields = [
            ("supplier", "Supplier", "text"), ("invoice_number", "Invoice number", "text"),
            ("invoice_date", "Invoice date", "date"), ("total_amount", "Total amount", "amount"),
            ("currency", "Currency", "text"),
        ]
        config["fields"] = [
            {"id": f"INVOICE_{key}", "type_id": "INVOICE", "name": key, "label": label,
             "kind": kind, "hint": "", "required": False} for key, label, kind in starter_fields
        ]
    config["exports"] = load_layouts(copy_from) if copy_from else [default_layout()]
    config["project"] = {"funder": "", "period_start": "", "period_end": "", "currency": "", "reporting_currency": "EUR",
                         "exchange_rate": "", "notes": notes}
    config["learnings"] = []
    slug = _publish_project(name, config, require_guidelines=require_guidelines)
    log(slug, "staff", "project created", {"name": name, "copied_rules_from": copy_from, "notes": notes})
    return slug


SETUP_FORMAT = "invoice-workspace-setup/1"


def export_setup(slug: str) -> dict:
    """Everything a colleague needs to work the same way, without invoices or results, including export layouts."""
    config = load_config(slug)
    return {"format": SETUP_FORMAT, "exported_at": now_iso(), "project": {"notes": ""} | config["project"],
            "invoice_types": config["invoice_types"], "fields": config["fields"], "rules": config["rules"],
            "learnings": config["learnings"], "exports": load_layouts(slug)}


def import_setup(name: str, setup: dict, notes: str | None = None, *, require_guidelines: bool = False) -> str:
    if not isinstance(setup, dict) or setup.get("format") != SETUP_FORMAT:
        raise WorkspaceError("This file is not a setup exported from the invoice workspace.")
    project = setup.get("project", {})
    if not isinstance(project, dict):
        raise WorkspaceError("The project's details are invalid.")
    config = {"project": project | {"notes": _notes(notes) or _notes(project.get("notes"))}}
    for key in ("invoice_types", "fields", "rules", "learnings"):
        rows = setup.get(key, [])
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise WorkspaceError(f"The setup file has an invalid '{key}' part.")
        ids = [row.get("id") for row in rows]
        if any(not isinstance(i, str) or not i for i in ids) or len(set(ids)) != len(ids):
            raise WorkspaceError(f"Every entry in '{key}' needs its own id.")
        config[key] = rows
    validate_fields(config["fields"])
    try:
        config["exports"] = validate_layouts(setup["exports"]) if "exports" in setup else [default_layout()]
    except (WorkspaceError, json.JSONDecodeError, OSError) as error:
        raise WorkspaceError("The setup file has an invalid 'exports' part.") from error
    slug = _publish_project(name, config, require_guidelines=require_guidelines)
    log(slug, "staff", "project created from a setup file", {"exported_at": setup.get("exported_at"),
        "rules": len(setup.get("rules", [])), "types": len(setup.get("invoice_types", [])),
        "notes": config["project"]["notes"]})
    return slug


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    show_cmd = sub.add_parser("show")
    show_cmd.add_argument("--type", dest="type_id", help="Show the enabled type and its applicable rules.")
    show_cmd.add_argument("--include-all-rules", action="store_true", help="Include complete rules of every status.")
    sub.add_parser("details")
    edit = sub.add_parser("edit-details", help="Apply explicitly requested changes against a reviewed snapshot.")
    edit.add_argument("draft", help="JSON file containing expected project details and changes.")
    decision = sub.add_parser("decide-rule", help="Confirm or reject one explicitly reviewed proposed rule.")
    decision.add_argument("status", choices=["confirmed", "rejected"])
    decision.add_argument("snapshot", help="JSON file containing the complete reviewed rule.")
    switch = sub.add_parser("switch")
    switch.add_argument("project")
    new = sub.add_parser("create")
    new.add_argument("name")
    source = new.add_mutually_exclusive_group()
    source.add_argument("--copy-rules-from")
    source.add_argument("--template", action="store_true", help="Start from the bundled AEXCID Template project.")
    new.add_argument("--notes", default="", help="Project information: dates, exchange rate, partners, budget.")
    args = parser.parse_args()
    try:
        if args.command == "list":
            try:
                current = current_project()
            except WorkspaceError:
                current = None
            print_json({"current": current, "projects": [project_summary(p["slug"]) for p in list_projects()]})
        elif args.command == "show":
            print_json(show(current_project(), args.type_id, args.include_all_rules))
        elif args.command == "details":
            print_json(load_config(current_project())["project"])
        elif args.command == "edit-details":
            draft = json.loads(Path(args.draft).read_text(encoding="utf-8"))
            if not isinstance(draft, dict):
                raise WorkspaceError("The draft must be an object with expected and changes.")
            print_json(update_details(current_project(), draft.get("expected"), draft.get("changes")))
        elif args.command == "decide-rule":
            snapshot = json.loads(Path(args.snapshot).read_text(encoding="utf-8"))
            print_json(decide_rule(current_project(), snapshot, args.status))
        elif args.command == "switch":
            wanted = args.project
            matches = [p["slug"] for p in list_projects()
                       if wanted == p["slug"] or slugify(wanted) == p["slug"] or wanted.lower() in p["name"].lower()]
            if len(matches) != 1:
                raise WorkspaceError(f"Found {len(matches)} projects matching '{wanted}': {matches or 'none'}.")
            set_current_project(matches[0])
            log(matches[0], "assistant", "project selected", {})
            print_json({"current": matches[0]})
        elif args.command == "create":
            slug = create(args.name, args.copy_rules_from, args.notes, template=args.template)
            set_current_project(slug)
            result = {"created": slug, "current": slug}
            if args.template:
                result["template_defaults"] = load_config(slug)["project"]
            print_json(result)
    except (WorkspaceError, json.JSONDecodeError, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
