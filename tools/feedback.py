"""Review feedback for the developers: one file that shows where the assistant needed correcting.

Usage:
  ./.tools/uv run tools/feedback.py export <file>   # write the feedback file
  ./.tools/uv run tools/feedback.py summary         # counts shown on the workspace page
  ./.tools/uv run tools/feedback.py lookup <code>   # which invoice an invoice code stands for

The file is a set of flat tables, one row per item, so it opens straight into a spreadsheet:
invoices, field_reviews, rule_reviews, rules, learnings, proposals, proposal_basis and history.
Invoice names become codes (inv-1a2b3c4d) made with a key that stays in the project folder, so the
same invoice keeps its code from one export to the next. Field values never leave: each one is
described by what kind of correction it got and by its shape (digits as 9, letters as a or A).
Free-form summaries, notes, reasons, tips and descriptions are omitted.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import tempfile
from pathlib import Path
from datetime import datetime

from checks import DUPLICATE_RULE, record_for_display
from common import (
    WorkspaceError, current_project, invoice_files, load_config, load_json, log, now_iso, print_json, project_dir,
)
from expenses import effective_fields
from review_lock import review_lock
from values import parse_amount, parse_date, plain

FORMAT = "invoice-workspace-feedback/1"
KEY_FILE = "feedback-key"
SHAPE_LENGTH = 40

ABOUT = {
    "masking": "Invoice names are replaced by project-specific codes. Values are classified and their shapes "
               "may be shown. Free-form summaries, notes, reasons, tips, descriptions and names are omitted. "
               "Pseudonymous identifiers, timestamps and value shapes remain and can still be sensitive. "
               "Review the file before sharing it.",
    "invoices": "Check and review status and counts for each coded invoice.",
    "field_reviews": "Correction categories and value shapes for confirmed reviews.",
    "rule_reviews": "Aggregate and supplier-document outcomes for confirmed reviews. Reviewer overrides apply to the aggregate.",
    "rules": "Rule identifiers, scope and status.",
    "learnings": "Tip identifiers and active status; tip text is omitted.",
    "proposals": "Proposal identifiers, target identifiers, statuses and evidence counts.",
    "proposal_basis": "Correction categories and outcomes captured when each proposal was created.",
    "history": "Timestamps, roles and actions; free-form change details are omitted.",
}
TABLES = ["invoices", "field_reviews", "rule_reviews", "rules", "learnings", "proposals", "proposal_basis",
          "history"]
# History actions whose before and after describe the setup, never invoice values.
SETUP_ACTIONS = {"rules edited", "fields edited", "invoice types edited", "learnings edited", "project edited",
                 "export layouts edited", "assistant settings changed"}
DECISIONS = {"proposal approved", "proposal rejected"}


# -- invoice codes -----------------------------------------------------------------

def _key(slug: str) -> bytes:
    path = project_dir(slug) / KEY_FILE
    with review_lock(slug):
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            descriptor, temporary = tempfile.mkstemp(prefix=".feedback-key-", dir=path.parent)
            try:
                with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                    handle.write(secrets.token_hex(32) + "\n")
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, path)
            finally:
                Path(temporary).unlink(missing_ok=True)
        return path.read_text(encoding="utf-8").strip().encode()


def _invoice_code(key: bytes, invoice_id: str) -> str:
    digest = hmac.new(key, str(invoice_id).encode(), hashlib.sha256).hexdigest()
    return f"inv-{digest[:8]}"


def invoice_code(slug: str, invoice_id: str) -> str:
    return _invoice_code(_key(slug), invoice_id)


def _known_invoices(slug: str) -> dict[str, list[str]]:
    """Every invoice id the project knows, with the file names that stand for it."""
    base = project_dir(slug)
    known: dict[str, list[str]] = {}
    for invoice_id, path in invoice_files(slug).items():
        known.setdefault(invoice_id, []).append(path.name)
    for folder in (base / "results", base / "results" / "archive"):
        if folder.exists():
            for item in folder.iterdir():
                known.setdefault(item.stem if item.is_file() else item.name, [])
    for result in (base / "results").glob("*.json") if (base / "results").exists() else []:
        stored = load_json(result, {}) or {}
        for key in ("file", "display_file"):
            if isinstance(stored, dict) and stored.get(key):
                known[result.stem].append(str(stored[key]))
    for meta in (base / "invoices" / ".upload-names").glob("*.json") if (base / "invoices").exists() else []:
        stored = load_json(meta, {}) or {}
        if isinstance(stored, dict) and stored.get("original"):
            known.setdefault(meta.stem, []).append(str(stored["original"]))
    return known


def lookup(slug: str, code: str) -> str | None:
    return next((i for i in _known_invoices(slug) if invoice_code(slug, i) == code), None)


class _Codes:
    """Create consistent invoice codes for one feedback export."""

    def __init__(self, slug: str):
        self.key = _key(slug)

    def code(self, invoice_id) -> str | None:
        return _invoice_code(self.key, invoice_id) if invoice_id else None

    def text(self, value):
        # Free-form text can contain personal details and invoice values.
        return None

    def identifier(self, kind, value):
        if not isinstance(value, str) or not value:
            return None
        digest = hmac.new(self.key, (kind + "\0" + value).encode(), hashlib.sha256).hexdigest()
        return f"{kind}-{digest[:12]}"



# -- values ------------------------------------------------------------------------

def _empty(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def mask_value(value) -> str | None:
    """The shape of a value that holds a digit: 30.000 -> 99.999. Values without digits get no shape."""
    if _empty(value):
        return None
    text = str(value)
    if not re.search(r"\d", text):
        return None
    shape = "".join("9" if c.isdigit() else ("A" if c.isupper() else "a") if c.isalpha()
                    else c if c in " .,/:-" else "?" for c in text)
    return shape[:SHAPE_LENGTH]


def _same_text(a, b) -> bool:
    return re.sub(r"[^a-z0-9]", "", plain(a)) == re.sub(r"[^a-z0-9]", "", plain(b))


def classify(kind, assistant, reviewer) -> str:
    """The kind of correction a reviewer made, without keeping either value."""
    if reviewer is None or (assistant is not None and str(assistant) == str(reviewer)):
        return "not corrected"
    if _empty(assistant) and _empty(reviewer):
        return "not corrected"
    if _empty(assistant):
        return "filled in"
    if _empty(reviewer):
        return "cleared"
    if kind == "amount":
        a, b = parse_amount(assistant), parse_amount(reviewer)
        if a is not None and b is not None:
            return "format only" if a == b else "amount differs"
    if kind == "date":
        a, b = parse_date(assistant), parse_date(reviewer)
        if a is not None and b is not None:
            return "format only" if a == b else "date differs"
    if _same_text(assistant, reviewer):
        return "format only"
    return {"amount": "amount differs", "date": "date differs"}.get(kind, "text differs")


def _as_text(value) -> str | None:
    """A before or after value as one line of text."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (list, tuple)):
        return ", ".join(t for t in (_as_text(v) for v in value) if t is not None)
    if isinstance(value, dict):
        if not value:
            return None
        if len(value) == 1:
            return _as_text(next(iter(value.values())))
        return "; ".join(f"{k}: {_as_text(v) if v is not None else ''}" for k, v in value.items())
    return str(value)


def _who(who) -> str:
    return "assistant" if who == "assistant" else "staff"


# -- tables ------------------------------------------------------------------------

def _results(slug: str) -> list[tuple[str, dict]]:
    folder = project_dir(slug) / "results"
    found = []
    for path in sorted(folder.glob("*.json")) if folder.exists() else []:
        stored = load_json(path, {})
        if isinstance(stored, dict) and stored:
            found.append((path.stem, stored))
    return found


def _invoice_tables(slug: str, config: dict, codes: _Codes) -> tuple[list, list, list]:
    invoices, field_rows, rule_rows = [], [], []
    visual = {r["id"] for r in config["rules"] if r.get("check") == "visual"}
    for invoice_id, stored in _results(slug):
        result = record_for_display(stored) or {}
        review = result.get("review") or {}
        original = (result.get("ai_original") or result).get("fields", {}) or {}
        corrected = review.get("fields") or {}
        findings = [f for f in result.get("rule_results", []) if f.get("rule_id") != DUPLICATE_RULE]
        code = codes.code(invoice_id)
        changed = [name for name, value in corrected.items()
                   if classify(None, (original.get(name) or {}).get("value"), value) != "not corrected"]
        suppliers = (result.get("ai_original") or result).get("supplier_invoices") or []
        supplier_corrections = review.get("supplier_fields") or {}
        supplier_changed = 0
        if review.get("status") == "confirmed":
            for index, values in supplier_corrections.items():
                if not isinstance(index, str) or not index.isdecimal() or str(int(index)) != index or int(index) >= len(suppliers) or not isinstance(values, dict):
                    continue
                supplier_fields = suppliers[int(index)].get("fields") or {}
                supplier_changed += sum(classify(None, (supplier_fields.get(name) or {}).get("value"), "" if value is None else value) != "not corrected"
                                        for name, value in values.items())
        invoices.append({
            "invoice": code, "type_id": result.get("type_id"), "checked_at": result.get("checked_at"),
            "assistant_check_status": (result.get("ai_original") or result).get("status"),
            "check_status": result.get("status"), "review_status": review.get("status"),
            "reviewed_at": review.get("at"),
            "fields_read": sum((f or {}).get("status") in ("found", "uncertain") for f in original.values()),
            "fields_corrected": len(changed) + supplier_changed,
            "rules_checked": result.get("rules_checked", len(findings)),
            "rules_overridden": len(review.get("rules") or {}),
            "assistant_questions": len((result.get("ai_original") or result).get("questions") or []),
            "assistant_summary": codes.text((result.get("ai_original") or result).get("summary") or None),
        })
        if review.get("status") != "confirmed":
            continue
        for field in effective_fields(config, result.get("type_id")):
            name = field.get("name")
            read = original.get(name) or {}
            reviewer = corrected.get(name)
            correction = classify(field.get("kind") or "text", read.get("value"), reviewer)
            if correction == "not corrected" and not read.get("status") and _empty(read.get("value")):
                correction = "not read"
            moved = name in ((review.get("evidence") or {}).get("fields") or {})
            field_rows.append({
                "invoice": code, "type_id": result.get("type_id"), "field_id": field.get("id") or name,
                "supplier_invoice": None,
                "field": None, "kind": field.get("kind") or "text",
                "assistant_status": read.get("status"),
                "corrected": correction not in ("not corrected", "not read"), "location_corrected": moved,
                "correction": correction, "assistant_read_masked": mask_value(read.get("value")),
                "reviewer_entered_masked": mask_value(reviewer), "assistant_note": codes.text(read.get("note")),
            })
        fields_by_name = {field.get("name"): field for field in effective_fields(config, result.get("type_id"))}
        for index, values in supplier_corrections.items():
            if not isinstance(index, str) or not index.isdecimal() or str(int(index)) != index or int(index) >= len(suppliers) or not isinstance(values, dict):
                continue
            supplier_fields = suppliers[int(index)].get("fields") or {}
            for name, reviewer in values.items():
                field = fields_by_name.get(name)
                if not field:
                    continue
                read = supplier_fields.get(name) or {}
                correction = classify(field.get("kind") or "text", read.get("value"), "" if reviewer is None else reviewer)
                if correction == "not corrected":
                    continue
                field_rows.append({
                    "invoice": code, "type_id": result.get("type_id"), "field_id": field.get("id") or name,
                    "supplier_invoice": int(index) + 1, "field": None, "kind": field.get("kind") or "text",
                    "assistant_status": read.get("status"), "corrected": True, "location_corrected": False,
                    "correction": correction, "assistant_read_masked": mask_value(read.get("value")),
                    "reviewer_entered_masked": mask_value(reviewer), "assistant_note": None,
                })
        for finding in findings:
            rule_rows.append({
                "invoice": code, "type_id": result.get("type_id"), "rule_id": finding["rule_id"],
                "rule": None, "scope": "aggregate", "supplier_invoice": None,
                "check_method": "assistant judgement" if finding["rule_id"] in visual else "calculated from fields",
                "assistant_outcome": finding.get("ai_outcome"),
                "final_outcome": finding.get("outcome"), "overridden": bool(finding.get("overridden")),
                # Automatic checks write their messages from the invoice's values; only the
                # assistant's own visual judgements are kept as written.
                "assistant_message": codes.text(finding.get("ai_message") or None)
                if finding["rule_id"] in visual else None,
                "reviewer_reason": codes.text(finding.get("review_reason") or None),
            })
            original_findings = (result.get("ai_original") or {}).get("rule_results") or []
            original_finding = next((item for item in original_findings
                                     if item.get("rule_id") == finding["rule_id"]), {})
            original_supplier = original_finding.get("supplier_results") or []
            for index, supplier_result in enumerate(finding.get("supplier_results") or []):
                if not isinstance(supplier_result, dict):
                    continue
                prior = original_supplier[index] if index < len(original_supplier) and isinstance(original_supplier[index], dict) else {}
                rule_rows.append({
                    "invoice": code, "type_id": result.get("type_id"), "rule_id": finding["rule_id"],
                    "rule": None, "scope": "supplier_invoice", "supplier_invoice": index + 1,
                    "check_method": "assistant judgement" if finding["rule_id"] in visual else "calculated from fields",
                    "assistant_outcome": prior.get("outcome"),
                    "final_outcome": supplier_result.get("outcome"), "overridden": False,
                    "assistant_message": None, "reviewer_reason": None,
                })
    return invoices, field_rows, rule_rows


def _proposal_tables(slug: str, config: dict, codes: _Codes) -> tuple[list, list]:
    kinds = {(f.get("type_id"), f.get("id")): f.get("kind") or "text" for f in config["fields"]}
    proposal_rows, basis_rows = [], []
    for proposal in load_json(project_dir(slug) / "proposals.json", []) or []:
        after = proposal.get("after") or {}
        basis = proposal.get("basis")
        proposal_rows.append({
            "proposal_id": proposal.get("id"), "kind": proposal.get("kind"), "target": proposal.get("target"),
            "target_name": None, "changed": ", ".join(sorted(set(after) & {
                "label", "hint", "required", "kind", "name", "description",
                "what_to_look_for", "severity", "value", "field"
            })),
            "before": codes.text(_as_text(proposal.get("before"))), "after": codes.text(_as_text(after)),
            "staff_edited_to": codes.text(_as_text(proposal.get("reviewed_after"))),
            "reason": codes.text(proposal.get("reason")), "status": proposal.get("status"),
            "proposed_by": _who(proposal.get("proposed_by")), "created": proposal.get("created"),
            "decided_at": proposal.get("decided_at"), "evidence_count": len(proposal.get("evidence") or []),
            "basis_recorded": basis is not None,
        })
        for item in (basis or {}).get("corrections") or []:
            is_field = "rule_id" not in item
            row = {"proposal_id": proposal.get("id"), "invoice": codes.code(item.get("invoice")),
                   "item": "field" if is_field else "rule",
                   "supplier_invoice": item.get("supplier_invoice"),
                   "item_id": item.get("field_id") if is_field else item.get("rule_id"),
                   "item_name": None,
                   "about_target": (proposal.get("kind") == "invoice_type" and item.get("type_id") == proposal.get("target"))
                   or (item.get("field_id" if is_field else "rule_id") == proposal.get("target")
                       and proposal.get("kind") == ("field" if is_field else "rule")),
                   "correction": None, "assistant_read_masked": None, "reviewer_entered_masked": None,
                   "assistant_outcome": None, "reviewer_outcome": None, "assistant_note": None,
                   "reviewer_reason": None}
            if is_field:
                kind = kinds.get((item.get("type_id"), item.get("field_id")), "text")
                reviewer = item.get("reviewer")
                if item.get("supplier_invoice") is not None and reviewer is None:
                    reviewer = ""
                row |= {"correction": classify(kind, item.get("assistant_read"), reviewer),
                        "assistant_read_masked": mask_value(item.get("assistant_read")),
                        "reviewer_entered_masked": mask_value(item.get("reviewer")),
                        "assistant_note": codes.text(item.get("assistant_note"))}
            else:
                row |= {"assistant_outcome": item.get("assistant_outcome"),
                        "reviewer_outcome": item.get("reviewer_outcome"),
                        "reviewer_reason": codes.text(item.get("reviewer_reason"))}
            basis_rows.append(row)
    return proposal_rows, basis_rows


def _history_entries(slug: str) -> list[dict]:
    path = project_dir(slug) / "history.jsonl"
    entries = []
    for line in path.read_text(encoding="utf-8").splitlines() if path.exists() else []:
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(entry, dict):
            entries.append(entry)
    return entries


def _history_table(slug: str, codes: _Codes) -> list[dict]:
    rows = []
    for entry in _history_entries(slug):
        detail = entry.get("detail") if isinstance(entry.get("detail"), dict) else {}
        action = str(entry.get("action", ""))
        base = {"at": entry.get("at"), "who": _who(entry.get("who")), "action": action,
                "invoice": codes.code(detail.get("invoice")) if isinstance(detail.get("invoice"), str) else None,
                "item": None, "before": None, "after": None}
        if action in SETUP_ACTIONS and isinstance(detail.get("changed"), list) and detail["changed"]:
            for change in detail["changed"]:
                if not isinstance(change, dict):
                    continue
                before, after = change.get("before"), change.get("after")
                if change.get("change") == "added":
                    before = None
                rows.append(base | {"item": codes.text(change.get("what")),
                                    "before": codes.text(_as_text(before)), "after": codes.text(_as_text(after))})
            continue
        if action in DECISIONS:
            base |= {"item": codes.text(f"{detail.get('proposal', '')} {detail.get('what', '')}".strip()) or None,
                     "before": codes.text(_as_text(detail.get("before"))),
                     "after": codes.text(_as_text(detail.get("after")))}
        rows.append(base)
    return rows



# Inputs can include old imports or locally edited JSON, so only known categories
# are carried through. Arbitrary identifiers are pseudonymized across tables.
OUTCOMES = {"passed", "failed", "unclear", "not_applicable"}
CHECK_STATUSES = {"passes", "fails rules", "needs a look", "no applicable rules"}
REVIEW_STATUSES = {"confirmed", "draft"}
RULE_STATUSES = {"confirmed", "proposed", "rejected"}
PROPOSAL_STATUSES = {"pending", "approved", "rejected"}
KINDS = {"text", "amount", "date", "field", "invoice_type", "rule"}
ACTIONS = SETUP_ACTIONS | DECISIONS | {
    "invoice checked", "review saved", "recheck ready for review", "recheck accepted",
    "invoice added", "guideline added", "project created", "project selected",
    "changes proposed", "rules proposed", "feedback exported", "setup exported",
    "report created", "tips added", "project created from a setup file"
}


def _category(value, allowed):
    if value is None:
        return None
    return value if isinstance(value, str) and value in allowed else "other"


def _timestamp(value):
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value).isoformat()
    except ValueError:
        return None


def _sanitize_tables(tables, codes):
    for table, rows in tables.items():
        for row in rows:
            for field in ("enabled", "active", "corrected", "location_corrected",
                          "overridden", "basis_recorded", "about_target"):
                if field in row and type(row[field]) is not bool:
                    row[field] = None
            for field in ("supplier_invoice", "fields_read", "fields_corrected", "rules_checked",
                          "rules_overridden", "assistant_questions", "evidence_count"):
                if field in row and (type(row[field]) is not int or row[field] < 0):
                    row[field] = None
            for field in ("checked_at", "reviewed_at", "created", "decided_at", "at"):
                if field in row:
                    row[field] = _timestamp(row[field])
            for field, kind in (("type_id", "type"), ("field_id", "field"),
                                ("rule_id", "rule"), ("proposal_id", "proposal"),
                                ("learning_id", "tip")):
                if field in row:
                    row[field] = codes.identifier(kind, row[field])
            if "scope" in row:
                row["scope"] = _category(row["scope"], {"aggregate", "supplier_invoice"})
            if "type_ids" in row:
                row["type_ids"] = [codes.identifier("type", value) for value in row["type_ids"]
                                   if isinstance(value, str) and value] if isinstance(row["type_ids"], list) else []
            if "item_id" in row:
                row["item_id"] = codes.identifier(
                    "field" if row.get("item") == "field" else "rule", row["item_id"])
            if "target" in row:
                target_kind = {"field": "field", "rule": "rule", "invoice_type": "type"}.get(row.get("kind"))
                row["target"] = codes.identifier(target_kind, row["target"]) if target_kind else None
            if "kind" in row:
                row["kind"] = _category(row["kind"], KINDS)
            for field in ("assistant_outcome", "final_outcome", "reviewer_outcome"):
                if field in row:
                    row[field] = _category(row[field], OUTCOMES)
            for field in ("assistant_check_status", "check_status"):
                if field in row:
                    row[field] = _category(row[field], CHECK_STATUSES)
            if "assistant_status" in row:
                row["assistant_status"] = _category(row["assistant_status"], {"found", "not_found", "uncertain"})
            if "review_status" in row:
                row["review_status"] = _category(row["review_status"], REVIEW_STATUSES)
            if "status" in row:
                row["status"] = _category(row["status"],
                                          RULE_STATUSES if table == "rules" else PROPOSAL_STATUSES)
            if "proposed_by" in row:
                row["proposed_by"] = _category(row["proposed_by"], {"staff", "assistant", "shared rules"})
            if "action" in row:
                row["action"] = _category(row["action"], ACTIONS)

def build(slug: str) -> dict:
    """The feedback document. Reads the project; writes nothing except the code key on first use."""
    config = load_config(slug)
    codes = _Codes(slug)
    invoices, field_rows, rule_rows = _invoice_tables(slug, config, codes)
    proposal_rows, basis_rows = _proposal_tables(slug, config, codes)
    tables = {
        "invoices": invoices, "field_reviews": field_rows, "rule_reviews": rule_rows,
        "rules": [{"rule_id": r.get("id"), "type_id": r.get("type_id"),
                   "type_ids": r.get("type_ids") or ([r["type_id"]] if r.get("type_id") else []), "rule": None,
                   "status": r.get("status"), "enabled": r.get("enabled", True),
                   "proposed_by": (_who(r["proposed_by"]) if r["proposed_by"] in ("assistant", "staff")
                                   else str(r["proposed_by"])) if r.get("proposed_by") else None,
                   "source": codes.text(r.get("source"))} for r in config["rules"]],
        "learnings": [{"learning_id": item.get("id"), "type_id": item.get("type_id"),
                       "text": codes.text(item.get("text")), "active": item.get("active", True),
                       "created": item.get("created")} for item in config["learnings"]],
        "proposals": proposal_rows, "proposal_basis": basis_rows,
        "history": _history_table(slug, codes),
    }
    _sanitize_tables(tables, codes)
    return {"format": FORMAT, "exported_at": now_iso(), "project": None,
            "about": dict(ABOUT), "tables": {name: tables[name] for name in TABLES}}


def summary(slug: str, document: dict | None = None) -> dict:
    tables = (document or build(slug))["tables"]
    return {
        "reviewed_invoices": sum(r["review_status"] == "confirmed" for r in tables["invoices"]),
        "corrected_fields": sum(r["corrected"] for r in tables["field_reviews"]),
        "overridden_rules": sum(r["overridden"] for r in tables["rule_reviews"]),
        "learnings": len(tables["learnings"]),
        "proposals": len(tables["proposals"]),
        "approved_proposals": sum(r["status"] == "approved" for r in tables["proposals"]),
    }


def export(slug: str, who: str = "staff") -> tuple[str, bytes]:
    """The feedback file's name and contents. The export is logged with counts only."""
    document = build(slug)
    data = json.dumps(document, ensure_ascii=False, indent=2).encode("utf-8")
    log(slug, who, "feedback exported", {name: len(rows) for name, rows in document["tables"].items()})
    return f"review-feedback-{document['exported_at'][:10].replace('-', '')}.json", data


def main() -> int:
    command = sys.argv[1] if len(sys.argv) > 1 else None
    if command not in {"export", "summary", "lookup"} or len(sys.argv) != (2 if command == "summary" else 3):
        print(__doc__, file=sys.stderr)
        return 2
    try:
        slug = current_project()
        if command == "summary":
            print_json(summary(slug))
        elif command == "lookup":
            invoice = lookup(slug, sys.argv[2])
            if invoice is None:
                raise WorkspaceError("No invoice in this project has that code.")
            print_json({"code": sys.argv[2], "invoice": invoice})
        else:
            target = Path(sys.argv[2])
            _, data = export(slug, who="assistant")
            target.write_bytes(data)
            document = json.loads(data)
            print_json({"file": str(target), **summary(slug, document)})
    except (WorkspaceError, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
