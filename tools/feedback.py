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
Written reasons, notes, tips and proposal reasons are included as written.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import sys
from pathlib import Path

from checks import DUPLICATE_RULE, record_for_display
from common import (
    WorkspaceError, current_project, invoice_files, load_config, load_json, log, now_iso, print_json, project_dir,
)
from expenses import effective_fields
from values import parse_amount, parse_date, plain

FORMAT = "invoice-workspace-feedback/1"
KEY_FILE = "feedback-key"
SHAPE_LENGTH = 40

ABOUT = {
    "masking": "Invoice names are replaced by codes such as inv-1a2b3c4d. Values read from invoices never leave "
               "the computer: each field shows the kind of correction and the value's shape (9 for a digit, a or A "
               "for a letter), and values without digits, such as names, have no shape. People are shown as staff "
               "or assistant. Reasons, notes, tips and proposal reasons are included as written.",
    "invoices": "One row per checked invoice: its type, the assistant's check result, the result after review, "
                "the review state, how many values and findings the reviewer changed, and how many questions "
                "and what summary the assistant left for the reviewer.",
    "field_reviews": "One row per field of each invoice with a confirmed review: what the assistant found, "
                     "whether the reviewer corrected it and what kind of correction it was: not corrected, not "
                     "read (the assistant gave no reading and the reviewer entered nothing), filled in, cleared "
                     "(the reviewer removed the value), format only, amount differs, date differs or text "
                     "differs. location_corrected says the reviewer moved the mark on the page. Built-in expense "
                     "fields use their name as field_id. Invoices without a confirmed review have no rows here.",
    "rule_reviews": "One row per rule finding of each invoice with a confirmed review: the assistant's outcome, "
                    "the final outcome and whether the reviewer overrode it, with the written reasons. "
                    "check_method says whether the assistant judged it from the page or it was calculated from "
                    "the fields; the final outcome can also change because a field was corrected.",
    "rules": "The project's rules, who proposed them (assistant from guidelines, shared rules or staff) and "
             "whether they were confirmed or rejected.",
    "learnings": "Tips for the assistant written by staff, active or switched off.",
    "proposals": "Changes the assistant suggested for descriptions and project details, and what staff decided.",
    "proposal_basis": "The corrections each suggestion was based on, as they were when it was made. "
                      "about_target says whether the correction concerns the item the suggestion changes.",
    "history": "The change history. Setup changes keep before and after; invoice events keep only the action.",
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
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(secrets.token_hex(32) + "\n", encoding="utf-8")
    return path.read_text(encoding="utf-8").strip().encode()


def invoice_code(slug: str, invoice_id: str) -> str:
    digest = hmac.new(_key(slug), str(invoice_id).encode(), hashlib.sha256).hexdigest()
    return f"inv-{digest[:8]}"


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
    """Replace invoice ids and file names in any exported text by the invoice's code."""

    def __init__(self, slug: str):
        self.slug = slug
        self.known = _known_invoices(slug)
        names = []
        for invoice_id, files in self.known.items():
            names += [(name, invoice_id) for name in files if name]
            names.append((invoice_id, invoice_id))
        names.sort(key=lambda pair: len(pair[0]), reverse=True)
        # Whole names only, so a short invoice id never replaces part of a word or number.
        self.pattern = re.compile("(?<![A-Za-z0-9])(?:" + "|".join(re.escape(name) for name, _ in names)
                                  + ")(?![A-Za-z0-9])") if names else None
        self.owner = dict(names)

    def code(self, invoice_id) -> str | None:
        return invoice_code(self.slug, invoice_id) if invoice_id else None

    def text(self, value):
        if value is None:
            return None
        value = str(value)
        if self.pattern is None:
            return value
        return self.pattern.sub(lambda m: invoice_code(self.slug, self.owner[m.group(0)]), value)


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
    shape = "".join("9" if c.isdigit() else ("A" if c.isupper() else "a") if c.isalpha() else c for c in text)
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
        invoices.append({
            "invoice": code, "type_id": result.get("type_id"), "checked_at": result.get("checked_at"),
            "assistant_check_status": (result.get("ai_original") or result).get("status"),
            "check_status": result.get("status"), "review_status": review.get("status"),
            "reviewed_at": review.get("at"),
            "fields_read": sum((f or {}).get("status") in ("found", "uncertain") for f in original.values()),
            "fields_corrected": len(changed),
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
                "field": field.get("label") or name, "kind": field.get("kind") or "text",
                "assistant_status": read.get("status"),
                "corrected": correction not in ("not corrected", "not read"), "location_corrected": moved,
                "correction": correction, "assistant_read_masked": mask_value(read.get("value")),
                "reviewer_entered_masked": mask_value(reviewer), "assistant_note": codes.text(read.get("note")),
            })
        for finding in findings:
            rule_rows.append({
                "invoice": code, "type_id": result.get("type_id"), "rule_id": finding["rule_id"],
                "rule": finding.get("name"),
                "check_method": "assistant judgement" if finding["rule_id"] in visual else "calculated from fields",
                "assistant_outcome": finding.get("ai_outcome"),
                "final_outcome": finding.get("outcome"), "overridden": bool(finding.get("overridden")),
                # Automatic checks write their messages from the invoice's values; only the
                # assistant's own visual judgements are kept as written.
                "assistant_message": codes.text(finding.get("ai_message") or None)
                if finding["rule_id"] in visual else None,
                "reviewer_reason": codes.text(finding.get("review_reason") or None),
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
            "target_name": proposal.get("target_name"), "changed": ", ".join(after),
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
                   "item_id": item.get("field_id") if is_field else item.get("rule_id"),
                   "item_name": item.get("field") if is_field else item.get("rule"),
                   "about_target": (proposal.get("kind") == "invoice_type" and item.get("type_id") == proposal.get("target"))
                   or (item.get("field_id" if is_field else "rule_id") == proposal.get("target")
                       and proposal.get("kind") == ("field" if is_field else "rule")),
                   "correction": None, "assistant_read_masked": None, "reviewer_entered_masked": None,
                   "assistant_outcome": None, "reviewer_outcome": None, "assistant_note": None,
                   "reviewer_reason": None}
            if is_field:
                kind = kinds.get((item.get("type_id"), item.get("field_id")), "text")
                row |= {"correction": classify(kind, item.get("assistant_read"), item.get("reviewer")),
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
        elif action == "changes proposed":
            base["item"] = _as_text(detail.get("proposals")) or None
        elif action == "rules proposed":
            base["item"] = _as_text(detail.get("rules")) or None
        rows.append(base)
    return rows


def build(slug: str) -> dict:
    """The feedback document. Reads the project; writes nothing except the code key on first use."""
    config = load_config(slug)
    codes = _Codes(slug)
    invoices, field_rows, rule_rows = _invoice_tables(slug, config, codes)
    proposal_rows, basis_rows = _proposal_tables(slug, config, codes)
    tables = {
        "invoices": invoices, "field_reviews": field_rows, "rule_reviews": rule_rows,
        "rules": [{"rule_id": r.get("id"), "type_id": r.get("type_id"), "rule": r.get("name"),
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
    return {"format": FORMAT, "exported_at": now_iso(), "project": config["project"].get("name", slug),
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
    return f"{slug}-feedback-{document['exported_at'][:10].replace('-', '')}.json", data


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
