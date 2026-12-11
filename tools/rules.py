"""Add proposed rules. People confirm or reject them on the workspace page.

Usage:
  ./.tools/uv run tools/rules.py propose <draft.json>

The draft is a list of rules:
[
  {
    "type_id": "VOLUNTARIOS",              # or "ALL" for every invoice type
    "type_ids": ["VOLUNTARIOS", "VIAJES"], # optional: selected invoice types
    "currency": "EUR",                     # optional: currency of range limits
    "name": "receipt signed by the volunteer",
    "check": "visual",                    # visual, required, regex, range, enum or date_in_period
    "field": null,                        # field name for non-visual checks
    "value": "",                          # pattern, "min,max" or "a,b,c" where the check needs it
    "severity": "error",                  # error or warning
    "description": "Plain sentence a reviewer understands.",
    "hint": "Where to look on the document.",       # required
    "reason": "Why this rule: what in the guideline asks for it.",
    "source": "Guía AEXCID 2025.pdf, page 14, section 4.2"
  }
]
For a rule that comes from the project's free-text notes, use "source": "Project information".
Possible duplicates are reported for review; distinct proposals are still saved.
"""

from __future__ import annotations

import json
import re
import sys
from difflib import SequenceMatcher
from pathlib import Path

from review_lock import review_lock
from values import parse_amount
from common import (
    WorkspaceError, describe_changes, current_project, load_config, load_json, log, now_iso, print_json,
    project_dir, retired_ids, save_json,
)

CHECKS = {"visual", "required", "regex", "range", "enum", "date_in_period"}


def rule_type_ids(rule: dict) -> list[str]:
    """Return the explicitly selected types, keeping older single-type rules valid."""
    return rule.get("type_ids") or [rule.get("type_id")]


def rule_applies(rule: dict, type_id: str) -> bool:
    types = rule_type_ids(rule)
    return "ALL" in types or type_id in types


def validate_scope_and_check(rule: dict, config: dict) -> None:
    known = {item["id"] for item in config["invoice_types"]}
    raw = rule.get("type_ids")
    if raw is not None and (not isinstance(raw, list) or not raw or any(not isinstance(t, str) or not t for t in raw) or len(raw) != len(set(raw))):
        raise WorkspaceError("Choose one or more distinct invoice types.")
    selected = rule_type_ids(rule)
    if raw is not None and rule.get("type_id") and rule["type_id"] != selected[0]:
        raise WorkspaceError("The primary invoice type must match the first selected type.")
    if any(t not in known and t != "ALL" for t in selected) or ("ALL" in selected and len(selected) != 1):
        raise WorkspaceError("Choose invoice types from this project, or every invoice type.")
    check = rule.get("check")
    if check not in CHECKS:
        raise WorkspaceError("Choose how this rule is checked.")
    currency = rule.get("currency") or ""
    if not isinstance(currency, str) or (currency and not re.fullmatch(r"[A-Z]{3}", currency)):
        raise WorkspaceError("Use a three-letter currency code, for example EUR.")
    if currency and check != "range":
        raise WorkspaceError("A rule currency is only supported for range checks.")
    if rule.get("document_scope", "bundle") not in ("bundle", "supplier_invoice"):
        raise WorkspaceError("Choose a valid document scope.")
    if check == "visual":
        return
    target_types = known if selected == ["ALL"] else set(selected)
    from expenses import effective_fields
    available = {t: {f["name"]: f for f in effective_fields(config, t)} for t in target_types}
    missing = sorted(t for t in target_types if rule.get("field") not in available[t])
    if not target_types or missing:
        raise WorkspaceError("Choose a field present for every selected invoice type" + (f". Missing for: {', '.join(missing)}." if missing else "."))
    if currency and any(available[t][rule["field"]].get("kind") != "amount" for t in target_types):
        raise WorkspaceError("A currency limit needs an amount field for every selected invoice type.")
    value = str(rule.get("value") or "")
    if check == "range":
        bounds = value.split(",")
        if len(bounds) != 2 or not any(b.strip() for b in bounds):
            raise WorkspaceError("Enter the range as minimum,maximum. Either limit can be empty.")
        low, high = (parse_amount(b) for b in bounds)
        if any(b.strip() and n is None for b, n in zip(bounds, (low, high))) or (low is not None and high is not None and low > high):
            raise WorkspaceError("Enter valid lower and upper limits.")
    if check == "enum" and not any(v.strip() for v in value.split(",")):
        raise WorkspaceError("Enter at least one allowed value.")
    if check == "regex":
        if not value:
            raise WorkspaceError("Enter a pattern.")
        try:
            re.compile(value)
        except re.error as error:
            raise WorkspaceError("Enter a valid pattern.") from error



def validate_edited_check(slug: str, rule: dict, edits: dict) -> None:
    if "severity" in edits and rule["severity"] not in ("error", "warning"):
        raise WorkspaceError("Choose a valid severity.")
    if edits.keys() & {"check", "field", "type_id", "type_ids", "value", "currency", "document_scope"}:
        validate_scope_and_check(rule, load_config(slug))



def set_rule_status(slug: str, rule_id: str, status: str, who: str, expected: dict | None = None,
                    edits: dict | None = None) -> dict:
    if status not in ("confirmed", "proposed", "rejected"):
        raise WorkspaceError("Unknown status.")
    path = project_dir(slug) / "rules.json"
    rules = load_json(path, [])
    rule = next((r for r in rules if r.get("id") == rule_id), None)
    if rule is None:
        raise WorkspaceError("This rule no longer exists.")
    if expected is not None and rule != expected:
        raise WorkspaceError("This rule changed. Reopen Project setup to review the latest version.")
    before = dict(rule)
    if edits:
        editable = {"name", "description", "hint", "source", "type_id", "type_ids", "check", "severity", "field", "value", "currency", "document_scope", "enabled"}
        if status != "confirmed" or not edits.keys() <= editable:
            raise WorkspaceError("Only rule settings can be edited when confirming.")
        for key, value in edits.items():
            if not isinstance(value, bool if key == "enabled" else list if key == "type_ids" else str):
                raise WorkspaceError(f"Invalid value for {key}.")
        if "name" in edits and not edits["name"].strip():
            raise WorkspaceError("Enter a rule name before confirming.")
        rule.update(edits)
        validate_edited_check(slug, rule, edits)
    if status == "confirmed":
        validate_scope_and_check(rule, load_config(slug))
    rule["status"] = status
    save_json(path, rules)
    log(slug, who, "rules edited", describe_changes([before], [rule]))
    return rule



def propose(slug: str, drafts: list[dict], *, skipped: list[dict] | None = None,
            warnings: list[dict] | None = None) -> list[str]:
    with review_lock(slug):
        return _propose(slug, drafts, skipped=skipped, warnings=warnings)


def _propose(slug: str, drafts: list[dict], *, skipped: list[dict] | None = None,
             warnings: list[dict] | None = None) -> list[str]:
    config = load_config(slug)
    path = project_dir(slug) / "rules.json"
    rules = load_json(path, [])
    taken = {r["id"] for r in rules} | retired_ids(slug)
    added, problems = [], []
    for index, draft in enumerate(drafts, start=1):
        label = f"Rule {index} ({draft.get('name', 'no name')})"
        try:
            validate_scope_and_check(draft, config)
        except WorkspaceError as error:
            problems.append(f"{label}: {error}")
        if not str(draft.get("reason", "")).strip():
            problems.append(f"{label}: explain which guideline requirement supports the rule.")
        if not str(draft.get("source", "")).strip():
            problems.append(f"{label}: every proposed rule needs a source (document and page, or 'Project information').")
        if not str(draft.get("description", "")).strip():
            problems.append(f"{label}: add a plain description.")
        if not str(draft.get("hint", "")).strip():
            problems.append(f"{label}: say where to look on the document (hint).")
    if problems:
        raise WorkspaceError("Fix these before proposing:\n- " + "\n- ".join(problems))
    existing = {(tuple(sorted(rule_type_ids(rule))), " ".join(str(rule.get("name", "")).split()).casefold()): rule
                for rule in rules if rule.get("name")}
    number = 1
    for draft in drafts:
        draft = dict(draft)
        draft.setdefault("type_id", rule_type_ids(draft)[0])
        key = (tuple(sorted(rule_type_ids(draft))), " ".join(str(draft.get("name", "")).split()).casefold())
        if key[1] and key in existing:
            if skipped is not None:
                match = existing[key]
                skipped.append({"name": draft["name"], "type_id": draft["type_id"],
                                "matches": match["id"], "status": match.get("status", "proposed")})
            continue
        if warnings is not None:
            for other in rules:
                if not set(rule_type_ids(draft)).intersection(rule_type_ids(other)) and "ALL" not in rule_type_ids(draft) and "ALL" not in rule_type_ids(other):
                    continue
                same_check = draft.get("field") and draft.get("field") == other.get("field") and draft.get("check") == other.get("check")
                first = str(draft.get("description", "")).strip().casefold()
                second = str(other.get("description", "")).strip().casefold()
                similar = first and second and SequenceMatcher(None, first, second).ratio() >= 0.85
                if same_check or similar:
                    warnings.append({"name": draft.get("name"), "matches": other.get("id"),
                                     "reason": "same field and check" if same_check else "similar description"})
        while f"P{number:03d}" in taken:
            number += 1
        rule_id = f"P{number:03d}"
        taken.add(rule_id)
        rules.append({
            "id": rule_id, "type_id": draft["type_id"], "name": draft.get("name", rule_id), "check": draft["check"],
            "field": draft.get("field"), "value": draft.get("value", ""), "severity": draft.get("severity", "error"),
            "description": draft["description"], "hint": draft.get("hint", ""), "source": draft["source"],
            "status": "proposed", "enabled": True, "proposed_by": "assistant", "proposed_at": now_iso(),
            "reason": draft.get("reason", ""),
            **({"type_ids": draft["type_ids"]} if draft.get("type_ids") else {}),
            **({"currency": draft["currency"]} if draft.get("currency") else {}),
            **({"document_scope": draft["document_scope"]} if draft.get("document_scope") else {}),
        })
        added.append(rule_id)
        if key[1]:
            existing[key] = rules[-1]
    if added:
        save_json(path, rules)
        log(slug, "assistant", "rules proposed", {"rules": added})
    return added


def main() -> int:
    if len(sys.argv) != 3 or sys.argv[1] != "propose":
        print(__doc__, file=sys.stderr)
        return 2
    try:
        drafts = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
        if not isinstance(drafts, list):
            raise WorkspaceError("The draft must be a list of rules.")
        skipped, warnings = [], []
        proposed = propose(current_project(), drafts, skipped=skipped, warnings=warnings)
        print_json({"proposed": proposed, "skipped": skipped, "possible_duplicates": warnings})
    except json.JSONDecodeError as error:
        print(f"Error: the draft is not valid JSON ({error}).", file=sys.stderr)
        return 1
    except WorkspaceError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
