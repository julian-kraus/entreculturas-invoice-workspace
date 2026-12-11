"""Changes the assistant proposes. People approve or reject them on the workspace page.

Usage:
  ./.tools/uv run tools/proposals.py corrections        # what reviewers corrected, for suggesting changes
  ./.tools/uv run tools/proposals.py propose <draft.json>
  ./.tools/uv run tools/proposals.py list               # proposals still waiting

The draft is a list of changes to existing items:
[
  {
    "kind": "field",                   # field, invoice_type or rule
    "target": "VIA_002",               # the item's id
    "changes": {"hint": "New text for how to find this value"},
    "reason": "Reviewers corrected this value 3 times: the funds request number was expected.",
    "evidence": ["a3693-travel-fuel", "u0204-taxi"]
  },
  {
    "kind": "project",                 # project details: period_start, period_end (YYYY-MM-DD), currency,
                                       # exchange_rate (local currency per 1 EUR), reporting_currency
    "target": "project",
    "changes": {"period_start": "2025-03-01", "period_end": "2026-02-28"},
    "reason": "The project information says the project runs from 1 March 2025 to 28 February 2026.",
    "evidence": ["Project information"]
  }
]
New rules are proposed with tools/rules.py instead.
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

from review_lock import review_lock
from common import (
    WorkspaceError, current_project, load_config, load_json, log, now_iso, print_json, project_dir, result_path, save_json,
)
from expenses import normalize_project

EDITABLE = {
    "field": ("fields.json", {"label", "hint", "required", "kind"}),
    "invoice_type": ("invoice_types.json", {"name", "description", "what_to_look_for"}),
    "rule": ("rules.json", {"name", "description", "hint", "severity", "value", "field"}),
}
PROJECT_KEYS = {"period_start", "period_end", "currency", "exchange_rate", "reporting_currency"}
TEXT_KEYS = {"currency", "exchange_rate", "reporting_currency"}


def path(slug: str) -> Path:
    return project_dir(slug) / "proposals.json"


def pending(slug: str) -> list[dict]:
    return [p for p in load_json(path(slug), []) if p.get("status") == "pending"]


def _iso_date(value) -> bool:
    try:
        return isinstance(value, str) and date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _project_problem(current: dict, changes: dict, taken: set) -> str | None:
    """Why a change to the project details can't be proposed, or None."""
    unknown = set(changes) - PROJECT_KEYS
    if not changes or unknown:
        return f"you can change {sorted(PROJECT_KEYS)}; got {sorted(changes) or 'nothing'}."
    if taken & set(changes):
        return f"another proposal already waits for approval on {sorted(taken & set(changes))}."
    if any(not _iso_date(changes[k]) for k in changes if k not in TEXT_KEYS):
        return "dates must be real dates written as YYYY-MM-DD."
    empty = [k for k in TEXT_KEYS & set(changes) if not (isinstance(changes[k], str) and changes[k].strip())
             and not (k == "exchange_rate" and isinstance(changes[k], (int, float))
                      and not isinstance(changes[k], bool))]
    if empty:
        return f"{sorted(empty)} can't be empty."
    try:
        normalize_project(changes)
    except WorkspaceError as error:
        return str(error)
    merged = current | changes
    if merged.get("period_start") and merged.get("period_end") and merged["period_start"] > merged["period_end"]:
        return "the project start must be on or before the project end."
    return None


def _propose_project(slug: str, draft: dict, taken: set) -> tuple[str | None, dict]:
    changes = draft.get("changes") or {}
    if draft.get("target") != "project":
        return "the target of a project change must be 'project'.", {}
    if not isinstance(changes, dict):
        return "the changes must be a set of values.", {}
    if isinstance(changes.get("currency"), str):
        changes = changes | {"currency": changes["currency"].strip()}
    try:
        changes = normalize_project(changes)
    except WorkspaceError:
        pass  # explained by _project_problem below
    current = load_json(project_dir(slug) / "project.json", {})
    problem = _project_problem(current, changes, taken)
    before = {k: current.get(k) for k in changes}
    if not problem and before == changes:
        problem = "this is already the current value."
    return problem, {"target_name": "Project details", "before": before, "after": changes}


def _correction_snapshot(invoice_id: str, result: dict, kind: str, target: str, item: dict) -> dict:
    """Record which confirmed corrections were cited, without storing their values."""
    review = result.get("review") or {}
    fields = review.get("fields") or {}
    decisions = review.get("rules") or {}
    reasons = review.get("rule_reasons") or {}
    if kind == "field":
        names = [item.get("name")] if result.get("type_id") == item.get("type_id") else []
        field_ids = [target for name in names if name in fields]
        rule_ids = []
    elif kind == "rule":
        field_ids = []
        rule_ids = [target] if target in decisions or target in reasons else []
    else:
        field_ids = sorted(fields)
        rule_ids = sorted(decisions.keys() | reasons.keys())
    supplier_corrections = []
    suppliers = result.get("supplier_invoices") or []
    for index, values in (review.get("supplier_fields") or {}).items():
        if not isinstance(index, str) or not index.isdecimal() or str(int(index)) != index or int(index) >= len(suppliers) or not isinstance(values, dict):
            continue
        original_suppliers = (result.get("ai_original") or result).get("supplier_invoices") or suppliers
        if int(index) >= len(original_suppliers):
            continue
        original_fields = original_suppliers[int(index)].get("fields") or {}
        for name, value in values.items():
            previous = (original_fields.get(name) or {}).get("value")
            if previous == value or (previous in (None, "") and value in (None, "")):
                continue
            if kind == "field" and (result.get("type_id") != item.get("type_id") or name != item.get("name")):
                continue
            if kind not in ("field", "invoice_type"):
                continue
            supplier_corrections.append({"supplier_invoice": int(index) + 1, "field": name})
    original = {entry.get("rule_id"): entry.get("outcome") for entry in
                (result.get("ai_original") or {}).get("rule_results", []) if isinstance(entry, dict)}
    outcomes = {"passed", "failed", "unclear", "not_applicable"}
    rule_corrections = []
    for rule_id in rule_ids:
        before, after = original.get(rule_id), decisions.get(rule_id)
        rule_corrections.append({"rule_id": rule_id,
                                 "assistant_outcome": before if before in outcomes else None,
                                 "reviewer_outcome": after if after in outcomes else None,
                                 "reason_provided": bool(reasons.get(rule_id))})
    snapshot = {"invoice": invoice_id, "field_corrections": field_ids, "rule_corrections": rule_corrections}
    if supplier_corrections:
        snapshot["supplier_field_corrections"] = supplier_corrections
    return snapshot


def propose(slug: str, drafts: list[dict], who: str = "assistant") -> list[str]:
    with review_lock(slug):
        return _propose(slug, drafts, who)


def _propose(slug: str, drafts: list[dict], who: str = "assistant") -> list[str]:
    proposals = load_json(path(slug), [])
    problems, added = [], []
    for index, draft in enumerate(drafts, start=1):
        kind, target = draft.get("kind"), draft.get("target")
        label = f"Change {index} ({kind} {target})"
        if kind == "project":
            taken = {k for p in pending(slug) + added if p["kind"] == "project" for k in p["after"]}
            problem, change = _propose_project(slug, draft, taken)
            if not problem and not str(draft.get("reason", "")).strip():
                problem = "say why, in one plain sentence."
            if problem:
                problems.append(f"{label}: {problem}")
                continue
            added.append(_proposal(slug, proposals, added, draft, who, kind="project", target="project", **change))
            continue
        if kind not in EDITABLE:
            problems.append(f"{label}: kind must be field, invoice_type, rule or project.")
            continue
        filename, allowed = EDITABLE[kind]
        items = {i["id"]: i for i in load_json(project_dir(slug) / filename, [])}
        if target not in items:
            problems.append(f"{label}: there is no {kind} with id '{target}'.")
            continue
        changes = draft.get("changes") or {}
        unknown = set(changes) - allowed
        if not changes or unknown:
            problems.append(f"{label}: you can change {sorted(allowed)}; got {sorted(changes) or 'nothing'}.")
            continue
        if not str(draft.get("reason", "")).strip():
            problems.append(f"{label}: say why, in one plain sentence.")
            continue
        evidence = draft.get("evidence", [])
        if not isinstance(evidence, list) or any(not isinstance(item, str) for item in evidence):
            problems.append(f"{label}: evidence must be a list of reviewed invoice IDs.")
            continue
        snapshots = []
        for invoice_id in evidence:
            try:
                result = load_json(result_path(slug, invoice_id), {}) or {}
            except WorkspaceError:
                result = {}
            if (result.get("review") or {}).get("status") != "confirmed":
                problems.append(f"{label}: confirm the review of '{invoice_id}' before using it as evidence.")
            elif len(snapshots) < 10:
                snapshots.append(_correction_snapshot(invoice_id, result, kind, target, items[target]))
        before = {k: items[target].get(k) for k in changes}
        if before == changes:
            problems.append(f"{label}: this is already the current value.")
            continue
        added.append(_proposal(slug, proposals, added, draft, who, kind=kind, target=target,
                               target_name=items[target].get("label") or items[target].get("name") or target,
                               before=before, after=changes, correction_snapshot=snapshots))
    if problems:
        raise WorkspaceError("Fix these before proposing:\n- " + "\n- ".join(problems))
    save_json(path(slug), proposals + added)
    log(slug, who, "changes proposed", {"proposals": [p["id"] for p in added]})
    return [p["id"] for p in added]


def _proposal(slug: str, proposals: list, added: list, draft: dict, who: str, **change) -> dict:
    number = len(proposals) + len(added) + 1
    evidence = [str(e) for e in draft.get("evidence", [])][:10]
    return {"id": f"C{number:03d}", **change, "reason": draft["reason"].strip(), "evidence": evidence,
            "status": "pending", "proposed_by": who, "created": now_iso(),
            "basis": _basis(slug, change["kind"], change["target"], evidence)}


def decide(slug: str, proposal_id: str, approve: bool, who: str = "staff", *,
           expected: dict | None = None, edits: dict | None = None) -> dict:
    proposals = load_json(path(slug), [])
    proposal = next((p for p in proposals if p["id"] == proposal_id), None)
    if not proposal or proposal.get("status") != "pending":
        raise WorkspaceError("This proposal is no longer waiting for a decision.")
    if expected is not None and proposal != expected:
        raise WorkspaceError("This proposal changed since you opened it.")
    applied = {**proposal["after"], **(edits or {})}
    if edits:
        if not approve or not edits.keys() <= proposal["after"].keys():
            raise WorkspaceError("Edit only the values included in the proposal.")
        for key, value in edits.items():
            if key == "required" and not isinstance(value, bool):
                raise WorkspaceError("Choose whether this field is required.")
            if key == "kind" and value not in ("text", "date", "amount"):
                raise WorkspaceError("Choose a valid field kind.")
            if key == "severity" and value not in ("warning", "error"):
                raise WorkspaceError("Choose a valid rule severity.")
            if key in {"name", "label"} and (not isinstance(value, str) or not value.strip()):
                raise WorkspaceError("Enter a name before confirming.")
            original = proposal["after"][key]
            if original is not None and type(original) is not type(value):
                raise WorkspaceError(f"Keep the value type of {key}.")
    if approve:
        if proposal["kind"] == "project":
            file = project_dir(slug) / "project.json"
            item = items = load_json(file, {})
        else:
            file = project_dir(slug) / EDITABLE[proposal["kind"]][0]
            items = load_json(file, [])
            item = next((i for i in items if i["id"] == proposal["target"]), None)
        if item is None:
            raise WorkspaceError("The item this proposal changes no longer exists.")
        current = {k: item.get(k) for k in proposal["before"]}
        if current != proposal["before"]:
            raise WorkspaceError("Someone changed this item after the proposal was made. Reject it and ask for a new one.")
        item.update(applied)
        if proposal["kind"] == "project" and item.get("period_start") and item.get("period_end") \
                and item["period_start"] > item["period_end"]:
            raise WorkspaceError("Approving this would put the project start after the project end. Reject it or change the dates in Project setup first.")
        if edits:
            proposal["reviewed_after"] = applied
        save_json(file, items)
    proposal.update({"status": "approved" if approve else "rejected", "decided_by": who, "decided_at": now_iso()})
    save_json(path(slug), proposals)
    log(slug, who, f"proposal {'approved' if approve else 'rejected'}", {
        "proposal": proposal_id, "what": proposal["target_name"] if proposal["kind"] == "project" else f"{proposal['kind']} {proposal['target_name']}",
        "before": proposal["before"], "after": applied, "reason": proposal["reason"],
        **({"proposed": proposal["after"]} if edits else {})})
    return proposal


def review_corrections(slug: str, invoice_id: str, result: dict, config: dict | None = None) -> list[dict]:
    """What the reviewer changed on one confirmed invoice: field values and rule outcomes."""
    from checks import record_for_display

    config = config or load_config(slug)
    review = result.get("review") or {}
    if review.get("status") != "confirmed":
        return []
    labels = {(f["type_id"], f["name"]): (f["id"], f["label"]) for f in config["fields"]}
    original = (result.get("ai_original") or result).get("fields", {})
    items = []
    for name, value in (review.get("fields") or {}).items():
        field_id, label = labels.get((result.get("type_id"), name), (None, name))
        items.append({"invoice": invoice_id, "type_id": result.get("type_id"), "field_id": field_id,
                      "field": label, "assistant_read": (original.get(name) or {}).get("value"),
                      "reviewer": value, "assistant_note": (original.get(name) or {}).get("note")})
    suppliers = (result.get("ai_original") or result).get("supplier_invoices") or []
    for index, values in (review.get("supplier_fields") or {}).items():
        if not isinstance(index, str) or not index.isdecimal() or str(int(index)) != index or int(index) >= len(suppliers) or not isinstance(values, dict):
            continue
        supplier_fields = suppliers[int(index)].get("fields") or {}
        for name, value in values.items():
            field_id, label = labels.get((result.get("type_id"), name), (None, name))
            reading = supplier_fields.get(name) or {}
            previous = reading.get("value")
            if previous == value or (previous in (None, "") and value in (None, "")):
                continue
            items.append({"invoice": invoice_id, "type_id": result.get("type_id"), "field_id": field_id,
                          "field": label, "supplier_invoice": int(index) + 1,
                          "assistant_read": reading.get("value"), "reviewer": value,
                          "assistant_note": reading.get("note")})
    findings = {f["rule_id"]: f for f in (record_for_display(result) or {}).get("rule_results", [])}
    decisions = review.get("rules") or {}
    reasons = review.get("rule_reasons") or {}
    for rule_id in sorted(decisions.keys() | reasons.keys()):
        finding = findings.get(rule_id, {})
        items.append({"invoice": invoice_id, "type_id": result.get("type_id"), "rule_id": rule_id,
                      "rule": finding.get("name", rule_id), "assistant_outcome": finding.get("ai_outcome"),
                      "reviewer_outcome": decisions.get(rule_id), "reviewer_reason": reasons.get(rule_id)})
    return items


def corrections(slug: str) -> dict:
    """Collect review corrections, project tips and pending proposals."""
    config = load_config(slug)
    results_dir = project_dir(slug) / "results"
    items = []
    for result_file in sorted(results_dir.glob("*.json")) if results_dir.exists() else []:
        items += review_corrections(slug, result_file.stem, load_json(result_file, {}) or {}, config)
    return {"corrections": items, "learnings": config["learnings"],
            "pending_proposals": pending(slug)}


def feedback_summary(slug: str) -> dict:
    """Return aggregate counts only; project data and unstructured text are excluded."""
    with review_lock(slug):
        results = project_dir(slug) / "results"
        review_count = field_count = rule_count = 0
        for file in sorted(results.glob("*.json")):
            result = load_json(file, {}) or {}
            review = result.get("review") or {}
            if review.get("status") != "confirmed":
                continue
            review_count += 1
            field_count += len(review.get("fields") or {})
            suppliers = result.get("supplier_invoices") or []
            for index, values in (review.get("supplier_fields") or {}).items():
                if isinstance(index, str) and index.isdecimal() and str(int(index)) == index and int(index) < len(suppliers) and isinstance(values, dict):
                    original_suppliers = (result.get("ai_original") or result).get("supplier_invoices") or suppliers
                    if int(index) >= len(original_suppliers):
                        continue
                    original_fields = original_suppliers[int(index)].get("fields") or {}
                    for name, value in values.items():
                        previous = (original_fields.get(name) or {}).get("value")
                        if previous != value and not (previous in (None, "") and value in (None, "")):
                            field_count += 1
            rule_count += len((review.get("rules") or {}).keys() | (review.get("rule_reasons") or {}).keys())
        changes = load_json(path(slug), []) or []
        statuses = {status: sum(1 for item in changes if item.get("status") == status)
                    for status in ("pending", "approved", "rejected")}
        history_file = project_dir(slug) / "history.jsonl"
        history_count = 0
        if history_file.exists():
            with history_file.open(encoding="utf-8") as source:
                for line in source:
                    try:
                        if isinstance(json.loads(line), dict):
                            history_count += 1
                    except json.JSONDecodeError:
                        continue
        return {
            "format": "invoice-workspace-feedback-counts/1",
            "confirmed_reviews": review_count,
            "corrected_fields": field_count,
            "corrected_or_explained_rules": rule_count,
            "saved_tips": len(load_json(project_dir(slug) / "learnings.json", []) or []),
            "proposals": statuses,
            "recorded_history_entries": history_count,
        }


def _basis(slug: str, kind: str, target: str, evidence: list[str]) -> dict:
    """The corrections and tips a proposal rests on, kept with it so later reviews can't change them."""
    config = load_config(slug)
    found = []
    for invoice_id in dict.fromkeys(evidence):
        try:
            result = load_json(result_path(slug, invoice_id), {}) or {}
        except WorkspaceError:
            continue
        found += review_corrections(slug, invoice_id, result, config)
    for item in found:
        item["about_target"] = (kind == "invoice_type" and item.get("type_id") == target) or \
            (kind == "field" and item.get("field_id") == target) or (kind == "rule" and item.get("rule_id") == target)
    if kind == "project":
        type_id = None
    elif kind == "invoice_type":
        type_id = target
    else:
        file = EDITABLE[kind][0]
        type_id = next((i.get("type_id") for i in load_json(project_dir(slug) / file, []) if i["id"] == target), None)
    learnings = [{"id": item.get("id"), "type_id": item.get("type_id"), "text": item.get("text")}
                 for item in config["learnings"] if item.get("active", True)
                 and (type_id is None or item.get("type_id") in (type_id, "ALL"))]
    return {"captured_at": now_iso(), "corrections": found, "learnings": learnings}


def basis_summary(proposal: dict) -> str:
    """A plain line on what a proposal rests on, without repeating any invoice values."""
    basis = proposal.get("basis")
    if basis is None:
        return "Not recorded (proposed before this was kept)."
    count = len(basis.get("corrections") or [])
    invoices = len({c.get("invoice") for c in basis.get("corrections") or []})
    tips = len(basis.get("learnings") or [])
    about = sum(bool(c.get("about_target")) for c in basis.get("corrections") or [])
    text = (f"{count} correction{'s' if count != 1 else ''} on {invoices} reviewed "
            f"invoice{'s' if invoices != 1 else ''}")
    if proposal.get("kind") != "project":
        text += f", {about} of them about this item"
    return text + (f" and {tips} tip{'s' if tips != 1 else ''}" if tips else "")



def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] not in {"corrections", "propose", "list"}:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        slug = current_project()
        if sys.argv[1] == "corrections":
            print_json(corrections(slug))
        elif sys.argv[1] == "list":
            print_json([{k: v for k, v in p.items() if k != "basis"} | {"basis_summary": basis_summary(p)}
                        for p in pending(slug)])
        else:
            if len(sys.argv) != 3:
                raise WorkspaceError("Give the draft file.")
            drafts = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
            if not isinstance(drafts, list):
                raise WorkspaceError("The draft must be a list of changes.")
            print_json({"proposed": propose(slug, drafts)})
    except json.JSONDecodeError as error:
        print(f"Error: the draft is not valid JSON ({error}).", file=sys.stderr)
        return 1
    except WorkspaceError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
