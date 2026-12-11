"""Delete items that were added by mistake: invoices, guidelines, rules, invoice types, fields and tips.

Only the workspace page uses this module. It has no command line, so the assistant cannot delete:
staff do it on the page, after a confirmation that lists what else goes and what stays.

- Invoices and guidelines are removed from disk. They can be uploaded again.
- Rules, invoice types, fields and tips are removed from the setup. History keeps their full before state.
- An item that other data still needs can't be deleted. The answer says why, and staff can switch it off
  ("In use") instead. A switched-off field keeps its values in the saved results.
- History is append-only. A deleted invoice is recorded with its metadata only, never the values read from it.

impact() describes a deletion without changing anything. delete() runs it, after checking that nothing
changed since impact() was shown (`expected`) and, for bigger deletions, that the checkbox was ticked.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path

from checks import DUPLICATE_RULE
from common import (
    WorkspaceError, ambiguous_invoice_ids, check_id, invoice_display_name, invoice_files, load_json, log, now_iso,
    project_dir, result_path, save_json, slugify, work_dir,
)
from expenses import feeds_amounts, validate_fields
from proposals import path as proposals_path
from results import reconcile_effects
from review_lock import review_lock

KINDS = ("invoice", "guideline", "rule", "invoice_type", "field", "tip")
CONFIG_FILES = {"rule": "rules.json", "invoice_type": "invoice_types.json", "field": "fields.json",
                "tip": "learnings.json"}
ACTIONS = {"invoice": "invoice deleted", "guideline": "guideline deleted", "rule": "rule deleted",
           "invoice_type": "invoice type deleted", "field": "field deleted", "tip": "tip deleted"}
LIVE_RULES = ("proposed", "confirmed")


def _plural(count: int, word: str, many: str | None = None) -> str:
    return f"{count} {word if count == 1 else many or word + 's'}"


def _quoted(names) -> str:
    return ", ".join(f"'{name}'" for name in names)


def _check_request(kind, item_id) -> None:
    if not isinstance(kind, str) or kind not in KINDS:
        raise WorkspaceError("This kind of item can't be deleted.")
    if not isinstance(item_id, str) or not item_id or len(item_id) > 200:
        raise WorkspaceError("Choose an item from this project.")


def _items(slug: str, kind: str) -> list[dict]:
    items = load_json(project_dir(slug) / CONFIG_FILES[kind], []) or []
    return [item for item in items if isinstance(item, dict)]


def _find(slug: str, kind: str, item_id: str) -> dict:
    item = next((entry for entry in _items(slug, kind) if entry.get("id") == item_id), None)
    if item is None:
        raise WorkspaceError("This item no longer exists. Reload the page.")
    return item


def _results(slug: str):
    """Per checked invoice, its saved result and any waiting recheck. An unreadable file is returned as None."""
    for path in sorted((project_dir(slug) / "results").glob("*.json")):
        if path.name.startswith("."):
            continue
        try:
            stored = load_json(path)
        except (ValueError, OSError):
            stored = None
        if not isinstance(stored, dict):
            yield None
            continue
        candidate = (stored.get("pending_recheck") or {}).get("result")
        yield [stored] + ([candidate] if isinstance(candidate, dict) else [])


def _count(slug: str, test) -> int:
    """How many checked invoices have a reading (saved or waiting) that passes the test."""
    return sum(1 for readings in _results(slug) if readings and any(test(reading) for reading in readings))


def _unreadable(slug: str) -> list[str]:
    if any(readings is None for readings in _results(slug)):
        return ["A saved check result can't be read, so it isn't clear whether it uses this item. "
                "Ask for help to repair it first."]
    return []


def _pending_for(slug: str, targets: set[tuple[str, str]]) -> list[dict]:
    return [p for p in load_json(proposals_path(slug), []) or []
            if isinstance(p, dict) and p.get("status") == "pending" and (p.get("kind"), p.get("target")) in targets]


def _withdraw(slug: str, targets: set[tuple[str, str]], who: str) -> list[str]:
    """Take suggested changes to deleted items out of the Inbox. They stay in the file as withdrawn."""
    proposals = load_json(proposals_path(slug), []) or []
    withdrawn = []
    for proposal in proposals:
        if (isinstance(proposal, dict) and proposal.get("status") == "pending"
                and (proposal.get("kind"), proposal.get("target")) in targets):
            proposal.update({"status": "withdrawn", "decided_by": who, "decided_at": now_iso(),
                             "withdrawn_because": "The item it changes was deleted."})
            withdrawn.append(proposal.get("id"))
    if withdrawn:
        save_json(proposals_path(slug), proposals)
    return withdrawn


def _inbox_sentence(slug: str, targets: set[tuple[str, str]]) -> list[str]:
    count = len(_pending_for(slug, targets))
    return [f"{_plural(count, 'suggested change')} waiting in the Inbox."] if count else []


def _base(kind: str, item_id: str, name: str, expected) -> dict:
    return {"kind": kind, "id": item_id, "name": name, "blocked": [], "offer_switch_off": False,
            "also_deleted": [], "kept": [], "needs_checkbox": False, "expected": expected}


# -- invoices ---------------------------------------------------------------------------

def _file_digest(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def _invoice(slug: str, item_id: str) -> tuple[Path, dict | None]:
    check_id(item_id, "invoice")
    files = invoice_files(slug)
    if item_id not in files:
        raise WorkspaceError("This invoice is not in this project. Reload the page.")
    try:
        stored = load_json(result_path(slug, item_id))
    except (ValueError, OSError):
        stored = None
    return files[item_id], stored if isinstance(stored, dict) else None


def _invoice_traces(slug: str, item_id: str) -> list[Path]:
    results = project_dir(slug) / "results"
    marked = results / "marked"
    prefix = f"{item_id}-page-"
    legacy_pages = [path for path in marked.glob(f"{prefix}*.png")
                    if path.name[len(prefix):-len(".png")].isdigit()]
    return [result_path(slug, item_id), results / "archive" / item_id, marked / item_id,
            marked / f"{item_id}-marked.pdf", work_dir(slug, item_id),
            project_dir(slug) / "invoices" / ".upload-names" / f"{item_id}.json", *legacy_pages]


def _impact_invoice(slug: str, item_id: str) -> dict:
    source, stored = _invoice(slug, item_id)
    result_file = result_path(slug, item_id)
    expected = {"file": source.name, "source": _file_digest(source), "result": _file_digest(result_file)}
    impact = _base("invoice", item_id, invoice_display_name(slug, item_id, source=source), expected)
    same_stem = [path for path in invoice_files(slug).values() if slugify(path.stem) == slugify(source.stem)]
    if len(same_stem) > 1 or item_id in ambiguous_invoice_ids(slug):
        impact["blocked"].append("Several invoice files share this name, so deleting one here could mix up their "
                                 "results. Ask the person who maintains this workspace to remove it.")
    review = (stored or {}).get("review") or {}
    impact["also_deleted"].append("The invoice file.")
    if result_file.exists():
        impact["also_deleted"].append("Its check results and review." if review else "Its check results.")
    pending = (stored or {}).get("pending_recheck")
    if pending:
        impact["also_deleted"].append("Your review changes that are saved as a draft but not confirmed yet."
                                      if pending.get("origin") == "staff_draft"
                                      else "A newer check that was waiting to be compared.")
    if (result_file.parent / "archive" / item_id).exists():
        impact["also_deleted"].append("Earlier confirmed reviews kept for reference.")
    if (result_file.parent / "marked" / item_id).exists():
        impact["also_deleted"].append("The marked PDF.")
    impact["kept"] = ["The deletion entry in History keeps only the file name and status. Earlier History entries stay as they are.",
                      "Reports and tables you already downloaded don't change. Copies generated in this project's results folder also remain and may contain this invoice."]
    flagged = _count(slug, lambda stored: stored.get("invoice") != item_id and any(
        finding.get("rule_id") == DUPLICATE_RULE and item_id in str(finding.get("message", ""))
        for finding in stored.get("rule_results") or []))
    if flagged:
        impact["kept"].append(f"{_plural(flagged, 'other invoice still warns', 'other invoices still warn')} about the "
                              "same invoice number until checked again or its review is saved.")
    impact["needs_checkbox"] = review.get("status") == "confirmed"
    return impact


def _delete_invoice(slug: str, item_id: str, who: str) -> dict:
    source, stored = _invoice(slug, item_id)
    if stored is not None:
        reconcile_effects(slug, item_id)  # write a review's History entry and tip before its result goes
    stored = stored or {}
    review = stored.get("review") or {}
    name = invoice_display_name(slug, item_id, source=source)
    before = {"id": item_id, "file": name, "type_id": stored.get("type_id"), "status": stored.get("status", "not checked"),
              "review_status": review.get("status"), "checked_at": stored.get("checked_at")}
    base = project_dir(slug).resolve()
    for path in [source, *_invoice_traces(slug, item_id)]:
        if not path.resolve().is_relative_to(base):
            raise WorkspaceError("This invoice can't be deleted here.")
    source.unlink()
    for path in _invoice_traces(slug, item_id):
        if path.is_dir():
            shutil.rmtree(path)
        elif path.exists():
            path.unlink()
    return {"item": name, "before": before}


# -- guidelines -------------------------------------------------------------------------

def _guideline(slug: str, item_id: str) -> Path:
    folder = project_dir(slug) / "guidelines"
    if Path(item_id).name != item_id or item_id.startswith(".") or "\\" in item_id:
        raise WorkspaceError("Choose a guideline from this project.")
    path = folder / item_id
    if not path.is_file() or not path.resolve().is_relative_to(folder.resolve()):
        raise WorkspaceError("This guideline is not in this project. Reload the page.")
    return path


def _impact_guideline(slug: str, item_id: str) -> dict:
    path = _guideline(slug, item_id)
    impact = _base("guideline", item_id, item_id, {"file": item_id, "digest": _file_digest(path)})
    # Read the persisted state while holding the project lock. Calling status()
    # here would invert the detector's guard/project lock ordering.
    state = load_json(project_dir(slug) / "work" / "rule-detection.json", {}) or {}
    if state.get("status") == "running":
        impact["blocked"].append("Rules are being looked for in the guidelines right now. Try again when that has finished.")
    impact["also_deleted"].append("The guideline file.")
    citing = [rule.get("name") or rule["id"] for rule in _items(slug, "rule")
              if item_id.lower() in str(rule.get("source") or "").lower()]
    if citing:
        impact["kept"].append(f"{_plural(len(citing), 'rule cites', 'rules cite')} this document and "
                              f"{'stays' if len(citing) == 1 else 'stay'}: {_quoted(citing)}.")
    return impact


def _delete_guideline(slug: str, item_id: str, who: str) -> dict:
    _guideline(slug, item_id).unlink()
    return {"item": item_id, "before": {"file": item_id}}


# -- rules ------------------------------------------------------------------------------

def _impact_rule(slug: str, item_id: str) -> dict:
    rule = _find(slug, "rule", item_id)
    impact = _base("rule", item_id, rule.get("name") or item_id,
                   {"item": rule, "proposals": _pending_for(slug, {("rule", item_id)})})
    impact["also_deleted"] += _inbox_sentence(slug, {("rule", item_id)})
    decided = _count(slug, lambda stored: (
        item_id in ((stored.get("review") or {}).get("rules") or {})
        or item_id in ((stored.get("review") or {}).get("rule_reasons") or {})))
    if decided:
        impact["also_deleted"].append(f"Your decision on this rule in {_plural(decided, 'reviewed invoice')}, "
                                      "the next time each review is saved.")
        impact["needs_checkbox"] = True
    if _unreadable(slug):
        impact["kept"].append("A saved check result can't be read, so it may still hold a decision on this rule.")
        impact["needs_checkbox"] = True
    if rule.get("status") == "confirmed":
        impact["kept"].append("Invoices already checked keep this finding until they are checked again "
                              "or their review is saved.")
    if rule.get("status") == "rejected":
        impact["kept"].append("The assistant may propose this rule again, because the record that it was rejected goes.")
    return impact


def _delete_rule(slug: str, item_id: str, who: str) -> dict:
    rules = _items(slug, "rule")
    rule = next(r for r in rules if r.get("id") == item_id)
    save_json(project_dir(slug) / CONFIG_FILES["rule"], [r for r in rules if r.get("id") != item_id])
    withdrawn = _withdraw(slug, {("rule", item_id)}, who)
    return {"item": rule.get("name") or item_id, "before": rule} | ({"proposals_withdrawn": withdrawn} if withdrawn else {})


# -- fields -----------------------------------------------------------------------------

def _rules_on_field(slug: str, field: dict, statuses) -> list[dict]:
    from rules import rule_applies
    return [rule for rule in _items(slug, "rule")
            if rule.get("field") == field.get("name") and rule.get("status") in statuses
            and rule_applies(rule, field.get("type_id"))]


def _impact_field(slug: str, item_id: str) -> dict:
    field = _find(slug, "field", item_id)
    rejected = [r for r in _rules_on_field(slug, field, ("rejected",)) if r.get("type_id") == field.get("type_id")]
    impact = _base("field", item_id, field.get("label") or field.get("name") or item_id,
                   {"item": field, "rules": rejected,
                    "proposals": _pending_for(slug, {("field", item_id)} | {("rule", r["id"]) for r in rejected})})
    for rule in _rules_on_field(slug, field, LIVE_RULES):
        impact["blocked"].append(f"The rule '{rule.get('name') or rule['id']}' checks this field. "
                                 "Change or delete that rule first.")
    for rule in _rules_on_field(slug, field, ("rejected",)):
        if len(rule.get("type_ids") or []) > 1:
            impact["blocked"].append(f"The shared rule '{rule.get('name') or rule['id']}' checks this field. Change or delete that rule first.")
    name = field.get("name")
    # A reading that lists the field, even without a value, needs it to stay defined for the type.
    used = _count(slug, lambda stored: stored.get("type_id") == field.get("type_id") and (
        name in (stored.get("fields") or {}) or name in ((stored.get("review") or {}).get("fields") or {})
        or any(name in (supplier.get("fields") or {}) for supplier in (stored.get("supplier_invoices") or []) if isinstance(supplier, dict))
        or any(name in fields for fields in (((stored.get("review") or {}).get("supplier_fields") or {}).values()) if isinstance(fields, dict))))
    if used:
        impact["blocked"].append(f"{_plural(used, 'checked invoice was', 'checked invoices were')} read with this field.")
    impact["blocked"] += _unreadable(slug)
    try:
        validate_fields([f for f in _items(slug, "field") if f.get("id") != item_id])
    except WorkspaceError:
        impact["blocked"].append("Without it, the amounts in euros would come from a field that is switched off. "
                                 "Switch that field on first.")
    impact["offer_switch_off"] = (bool(impact["blocked"]) and field.get("enabled") is not False
                                  and not feeds_amounts(field, _items(slug, "field")))
    if rejected:
        impact["also_deleted"].append(f"{_plural(len(rejected), 'rejected rule')} on this field: "
                                      f"{_quoted(r.get('name') or r['id'] for r in rejected)}.")
    impact["also_deleted"] += _inbox_sentence(slug, {("field", item_id)})
    return impact


def _delete_field(slug: str, item_id: str, who: str) -> dict:
    fields = _items(slug, "field")
    field = next(f for f in fields if f.get("id") == item_id)
    rejected = {r["id"] for r in _rules_on_field(slug, field, ("rejected",)) if r.get("type_id") == field.get("type_id")}
    save_json(project_dir(slug) / CONFIG_FILES["field"], [f for f in fields if f.get("id") != item_id])
    detail = {"item": field.get("label") or field.get("name") or item_id, "before": field}
    if rejected:
        rules = _items(slug, "rule")
        save_json(project_dir(slug) / CONFIG_FILES["rule"], [r for r in rules if r.get("id") not in rejected])
        detail["also_deleted"] = {"rules": [r for r in rules if r.get("id") in rejected]}
    withdrawn = _withdraw(slug, {("field", item_id)} | {("rule", rule_id) for rule_id in rejected}, who)
    return detail | ({"proposals_withdrawn": withdrawn} if withdrawn else {})


# -- invoice types ----------------------------------------------------------------------

def _type_parts(slug: str, type_id: str) -> dict[str, list[dict]]:
    return {"fields": [f for f in _items(slug, "field") if f.get("type_id") == type_id],
            "rules": [r for r in _items(slug, "rule") if r.get("type_id") == type_id],
            "learnings": [t for t in _items(slug, "tip") if t.get("type_id") == type_id]}


def _type_targets(type_id: str, parts: dict) -> set[tuple[str, str]]:
    return ({("invoice_type", type_id)} | {("field", f["id"]) for f in parts["fields"]}
            | {("rule", r["id"]) for r in parts["rules"]})


def _impact_invoice_type(slug: str, item_id: str) -> dict:
    invoice_type = _find(slug, "invoice_type", item_id)
    parts = _type_parts(slug, item_id)
    impact = _base("invoice_type", item_id, invoice_type.get("name") or item_id, {"item": invoice_type, "proposals": _pending_for(slug, _type_targets(item_id, parts))} | parts)
    shared = [r for r in _items(slug, "rule") if item_id in (r.get("type_ids") or [])
              and len(r.get("type_ids") or []) > 1]
    impact["expected"]["shared_rules"] = shared
    for rule in shared:
        impact["blocked"].append(f"The shared rule '{rule.get('name') or rule['id']}' uses this type. Change or delete that rule first.")
    used = _count(slug, lambda stored: stored.get("type_id") == item_id)
    if used:
        impact["blocked"].append(f"{_plural(used, 'checked invoice is', 'checked invoices are')} of this type.")
    impact["blocked"] += _unreadable(slug)
    impact["offer_switch_off"] = bool(impact["blocked"]) and invoice_type.get("enabled") is not False
    if parts["fields"]:
        impact["also_deleted"].append(f"{_plural(len(parts['fields']), 'field')}: "
                                      f"{_quoted(f.get('label') or f.get('name') for f in parts['fields'])}.")
    if parts["rules"]:
        impact["also_deleted"].append(f"{_plural(len(parts['rules']), 'rule')}: "
                                      f"{_quoted(r.get('name') or r['id'] for r in parts['rules'])}.")
    if parts["learnings"]:
        impact["also_deleted"].append(f"{_plural(len(parts['learnings']), 'tip')} for this type.")
    impact["also_deleted"] += _inbox_sentence(slug, _type_targets(item_id, parts))
    impact["needs_checkbox"] = any(parts.values())
    if any(r.get("type_id") == "ALL" for r in _items(slug, "rule")):
        impact["kept"].append("Rules for all invoice types stay.")
    return impact


def _delete_invoice_type(slug: str, item_id: str, who: str) -> dict:
    types = _items(slug, "invoice_type")
    invoice_type = next(t for t in types if t.get("id") == item_id)
    parts = _type_parts(slug, item_id)
    base = project_dir(slug)
    save_json(base / CONFIG_FILES["invoice_type"], [t for t in types if t.get("id") != item_id])
    for kind, key in (("field", "fields"), ("rule", "rules"), ("tip", "learnings")):
        if parts[key]:
            save_json(base / CONFIG_FILES[kind], [i for i in _items(slug, kind) if i.get("type_id") != item_id])
    withdrawn = _withdraw(slug, _type_targets(item_id, parts), who)
    return ({"item": invoice_type.get("name") or item_id, "before": invoice_type, "also_deleted": parts}
            | ({"proposals_withdrawn": withdrawn} if withdrawn else {}))


# -- tips -------------------------------------------------------------------------------

def _tip_name(tip: dict) -> str:
    text = " ".join(str(tip.get("text") or "").split())
    return (text[:77] + "…" if len(text) > 80 else text) or "Tip"


def _impact_tip(slug: str, item_id: str) -> dict:
    tip = _find(slug, "tip", item_id)
    return _base("tip", item_id, _tip_name(tip), tip)


def _delete_tip(slug: str, item_id: str, who: str) -> dict:
    tips = _items(slug, "tip")
    tip = next(t for t in tips if t.get("id") == item_id)
    save_json(project_dir(slug) / CONFIG_FILES["tip"], [t for t in tips if t.get("id") != item_id])
    return {"item": _tip_name(tip), "before": tip}


IMPACT = {"invoice": _impact_invoice, "guideline": _impact_guideline, "rule": _impact_rule,
          "invoice_type": _impact_invoice_type, "field": _impact_field, "tip": _impact_tip}
DELETE = {"invoice": _delete_invoice, "guideline": _delete_guideline, "rule": _delete_rule,
          "invoice_type": _delete_invoice_type, "field": _delete_field, "tip": _delete_tip}


def impact(slug: str, kind: str, item_id: str) -> dict:
    """What deleting this item would remove, keep or be blocked by. Changes nothing."""
    _check_request(kind, item_id)
    value = IMPACT[kind](slug, item_id)
    # Decisions shown in the confirmation can depend on other reviews or rules.
    # Record their revisions as well as the visible impact to reject stale consent.
    files = []
    if kind in ("invoice", "rule", "invoice_type", "field"):
        files = sorted((project_dir(slug) / "results").glob("*.json"))
    if kind == "guideline":
        files = [project_dir(slug) / "rules.json"]
    value["expected"] = {
        "item": value["expected"],
        "dependencies": {path.name: _file_digest(path) for path in files},
        "also_deleted": value["also_deleted"],
        "kept": value["kept"],
        "needs_checkbox": value["needs_checkbox"],
    }
    return value


def _allowed(slug: str, kind: str, item_id: str, expected, confirmed) -> dict:
    current = impact(slug, kind, item_id)
    if current["blocked"]:
        raise WorkspaceError(" ".join(current["blocked"]))
    if current["expected"] != expected:
        raise WorkspaceError("This item changed since you opened it. Close this and try again.")
    if current["needs_checkbox"] and confirmed is not True:
        raise WorkspaceError("Tick the box to confirm what else is deleted.")
    return current


def _journal_paths(slug: str, kind: str, item_id: str) -> list[Path]:
    base = project_dir(slug)
    paths = [base / name for name in ("invoice_types.json", "fields.json", "rules.json",
                                      "learnings.json", "proposals.json")]
    if kind == "invoice":
        source, _ = _invoice(slug, item_id)
        paths += [source, *_invoice_traces(slug, item_id)]
    elif kind == "guideline":
        paths.append(_guideline(slug, item_id))
    return paths


def _remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def _recover_journal(base: Path, journal: Path) -> None:
    manifest = load_json(journal / "manifest.json")
    if manifest is None:
        # A writer died while making the backup. No changes were made yet.
        shutil.rmtree(journal)
        return
    if manifest.get("committed"):
        history = base / "history.jsonl"
        transaction = manifest["transaction"]
        recorded = False
        for line in history.read_text(encoding="utf-8").splitlines() if history.exists() else []:
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(entry, dict) and (entry.get("detail") or {}).get("deletion_transaction") == transaction:
                recorded = True
                break
        if not recorded:
            log(manifest["slug"], manifest["who"], manifest["action"],
                manifest["detail"] | {"deletion_transaction": transaction})
        shutil.rmtree(journal)
        return
    for entry in manifest["paths"]:
        path = base / entry["path"]
        if not path.resolve().is_relative_to(base.resolve()):
            raise WorkspaceError("The deletion recovery record is invalid. Ask for help.")
        backup = journal / entry["backup"]
        if entry["kind"] == "directory":
            _remove(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(backup, path)
        elif entry["kind"] == "file":
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".recovery-")
            os.close(fd)
            try:
                shutil.copy2(backup, temp)
                os.replace(temp, path)
            finally:
                Path(temp).unlink(missing_ok=True)
        else:
            _remove(path)
    shutil.rmtree(journal)


def recover_pending_deletions(slug: str) -> None:
    """Restore an interrupted deletion. Caller must hold the project review lock."""
    base = project_dir(slug)
    root = base / "work" / "deletion-journal"
    for journal in sorted(root.iterdir()) if root.exists() else []:
        if journal.is_dir():
            _recover_journal(base, journal)


def _backup_deletion(slug: str, kind: str, item_id: str) -> Path:
    base = project_dir(slug)
    root = base / "work" / "deletion-journal"
    root.mkdir(parents=True, exist_ok=True)
    journal = Path(tempfile.mkdtemp(prefix="delete-", dir=root))
    entries = []
    try:
        for index, path in enumerate(_journal_paths(slug, kind, item_id)):
            relative = path.relative_to(base)
            if not path.resolve().is_relative_to(base.resolve()):
                raise WorkspaceError("This item can't be deleted here.")
            backup = journal / str(index)
            entry_kind = "missing"
            if path.is_dir():
                shutil.copytree(path, backup)
                entry_kind = "directory"
            elif path.exists():
                shutil.copy2(path, backup)
                entry_kind = "file"
            entries.append({"path": relative.as_posix(), "backup": str(index), "kind": entry_kind})
        save_json(journal / "manifest.json", {"paths": entries, "committed": False})
    except BaseException:
        shutil.rmtree(journal, ignore_errors=True)
        raise
    return journal


def delete(slug: str, kind: str, item_id: str, *, expected, confirmed=False, who: str = "staff") -> dict:
    """Delete the item if nothing changed since impact() and nothing needs it. Logs one history entry."""
    with review_lock(slug):
        current = _allowed(slug, kind, item_id, expected, confirmed)
        journal = _backup_deletion(slug, kind, item_id)
        try:
            detail = DELETE[kind](slug, item_id, who)
            manifest = load_json(journal / "manifest.json")
            manifest.update({"committed": True, "slug": slug, "who": who, "action": ACTIONS[kind],
                             "detail": detail, "transaction": journal.name})
            save_json(journal / "manifest.json", manifest)
        except BaseException:
            _recover_journal(project_dir(slug), journal)
            raise
        _recover_journal(project_dir(slug), journal)
    return {"deleted": kind, "id": item_id, "name": current["name"]}
