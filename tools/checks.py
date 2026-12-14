"""Check a result against the project's confirmed rules, the same way every time.

The assistant writes what it read into results/<invoice>.json. This tool validates that file,
applies the rules, adds checks across all invoices of the project (duplicate invoice numbers)
and writes the outcome back. Reviewer corrections in the "review" part always win.

Usage:
  ./.tools/uv run tools/checks.py run <invoice>
  ./.tools/uv run tools/checks.py run --all
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys

from common import WorkspaceError, current_project, load_config, load_json, now_iso, print_json, project_dir
from values import parse_amount, parse_date, plain

FIELD_STATUSES = {"found", "uncertain", "not_found"}
VERDICTS = {"pass", "fail", "unclear", "not_applicable"}
RULE_OUTCOMES = ("passed", "failed", "unclear", "not_applicable")
DUPLICATE_RULE = "DUPLICATE_NUMBER"


def validate(result: dict, config: dict, *, require_visual: bool = False, strict: bool = False) -> list[str]:
    problems = []
    type_ids = {t["id"] for t in config["invoice_types"]}
    if result.get("type_id") not in type_ids:
        problems.append(f"type_id must be one of {sorted(type_ids)}.")
    from expenses import effective_fields  # expenses reads corrected values from this module
    known = {f["name"] for f in effective_fields(config, result.get("type_id"))}
    if not isinstance(result.get("fields", {}), dict) or not isinstance(result.get("visual", {}), dict):
        return ["Fields and visual verdicts must be objects."]
    if strict:
        from expenses import active_fields
        missing = {f["name"] for f in active_fields(config, result.get("type_id"))} - set(result.get("fields", {}))
        if missing:
            problems.append("Missing fields: " + ", ".join(sorted(missing)) + ".")
    for name, field in result.get("fields", {}).items():
        if name not in known:
            problems.append(f"Field '{name}' is not defined for type {result.get('type_id')}.")
        if not isinstance(field, dict) or field.get("status") not in FIELD_STATUSES:
            problems.append(f"Field '{name}' needs a status of found, uncertain or not_found.")
            continue
        problems.extend(_box_problems(f"Field '{name}'", field, validate_page_only=strict))
        if strict and field["status"] in {"found", "uncertain"}:
            problems.extend(_unmarked_problems(f"Field '{name}'", field))
    for rule_id, verdict in (result.get("visual") or {}).items():
        if not isinstance(verdict, dict) or verdict.get("verdict") not in VERDICTS:
            problems.append(f"Visual rule '{rule_id}' needs a verdict of pass, fail, unclear or not_applicable.")
            continue
        if (strict and not meaningful_reason(verdict.get("reason"))) or (not strict and verdict["verdict"] == "not_applicable" and not str(verdict.get("reason") or "").strip()):
            problems.append(f"Visual rule '{rule_id}' needs a reason for this verdict.")
        problems.extend(_box_problems(f"Visual rule '{rule_id}'", verdict, validate_page_only=strict))
        if strict:
            problems.extend(_unmarked_problems(f"Visual rule '{rule_id}'", verdict))
    if require_visual:
        applicable = [r for r in applicable_rules(result, config) if r.get("check") == "visual"]
        suppliers = result.get("supplier_invoices")
        if not isinstance(suppliers, list):
            suppliers = []
        missing = []
        for rule in applicable:
            if rule.get("document_scope") == "supplier_invoice" and suppliers:
                for index, supplier in enumerate(suppliers, 1):
                    visual = supplier.get("visual", {}) if isinstance(supplier, dict) else {}
                    if not isinstance(visual, dict) or rule["id"] not in visual:
                        missing.append(f"{rule['id']} (supplier invoice {index})")
            elif rule["id"] not in (result.get("visual") or {}):
                missing.append(rule["id"])
        if missing:
            problems.append("Judge every applicable visual rule. Missing: " + ", ".join(sorted(missing)) + ".")
    from bundles import validate_bundle
    problems.extend(validate_bundle(result, known, strict=strict, required_fields=supplier_required_fields(result, config)))
    from rules import rule_applies
    supplier_visual_rules = {r["id"] for r in config["rules"]
                             if r.get("status") == "confirmed" and r.get("enabled", True)
                             and r.get("check") == "visual" and r.get("document_scope") == "supplier_invoice"
                             and rule_applies(r, result.get("type_id"))}
    suppliers = result.get("supplier_invoices")
    for index, supplier in enumerate(suppliers if isinstance(suppliers, list) else [], 1):
        if not isinstance(supplier, dict) or not isinstance(supplier.get("visual", {}), dict):
            continue
        unknown = set(supplier.get("visual", {})) - supplier_visual_rules
        if unknown:
            problems.append(f"Supplier invoice {index}: unknown supplier-scoped visual rules: {', '.join(sorted(unknown))}.")
    return problems


def meaningful_reason(value) -> bool:
    return isinstance(value, str) and any(c.isalnum() for c in value)


def _unmarked_problems(label: str, item: dict) -> list[str]:
    if item.get("box") is None and not meaningful_reason(item.get("unmarked_reason")):
        return [f"{label} needs an unmarked_reason explaining why it has no evidence box."]
    return []


def supplier_required_fields(result: dict, config: dict) -> set[str]:
    return {r["field"] for r in applicable_rules(result, config)
            if r.get("document_scope") == "supplier_invoice" and r.get("field") and r.get("check") != "visual"}


def _box_problems(label: str, item: dict, *, validate_page_only: bool = False) -> list[str]:
    box = item.get("box")
    page = item.get("page")
    if (validate_page_only or box is not None) and page is not None and (type(page) is not int or page < 1):
        return [f"{label} has an invalid page number."]
    if box is None:
        return []
    if (not isinstance(box, list) or len(box) != 4 or not all(type(v) in (int, float) for v in box)
            or not (0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1)):
        return [f"{label} has an invalid box; use the numbers printed by grid.py finalize."]
    if type(item.get("page")) is not int or item["page"] < 1:
        return [f"{label} has a box but no page number."]
    return []


def evidence_location(item: dict) -> dict | None:
    """Keep an explicitly reported page even when there is no drawable box."""
    if item.get("page") is None and item.get("box") is None and not item.get("unmarked_reason"):
        return None
    return {key: item[key] for key in ("page", "box", "unmarked_reason") if key in item}


def final_fields(result: dict) -> dict[str, dict]:
    """The AI's fields with reviewer corrections applied."""
    fields = {name: dict(value) for name, value in (result.get("fields") or {}).items()}
    for name, value in ((result.get("review") or {}).get("fields") or {}).items():
        entry = fields.setdefault(name, {"page": None, "box": None})
        entry["value"] = value
        entry["status"] = "found" if value not in (None, "") else "not_found"
        entry["corrected"] = True
    for name, location in (((result.get("review") or {}).get("evidence") or {}).get("fields") or {}).items():
        if name in fields:
            fields[name].update({"box": None} | location)
    return fields


def _field_value(fields: dict, name: str):
    field = fields.get(name) or {}
    if field.get("status") == "not_found":
        return None
    value = field.get("value")
    return None if value in (None, "") else value


def apply_rule(rule: dict, result: dict, fields: dict, project: dict) -> dict:
    check, name = rule.get("check"), rule.get("field")
    outcome, message, evidence = "passed", "", None
    if check == "visual":
        verdict = (result.get("visual") or {}).get(rule["id"])
        if not verdict:
            outcome, message = "unclear", "Not judged in this check."
        else:
            outcome = {"pass": "passed", "fail": "failed", "unclear": "unclear", "not_applicable": "not_applicable"}[verdict["verdict"]]
            message = verdict.get("reason", "")
            evidence = evidence_location(verdict)
    else:
        value = _field_value(fields, name)
        field = fields.get(name) or {}
        evidence = evidence_location(field)
        if name not in fields:
            outcome, message = "unclear", f"{name} was not checked."
        elif field.get("status") == "uncertain":
            outcome, message = "unclear", f"{name} was read but is uncertain."
        elif check == "required":
            if value is None:
                outcome, message = "failed", f"{name} was not found."
        elif value is None:
            outcome, message = "not_applicable", f"{name} is empty, so this rule does not apply."
        elif check == "regex":
            if not re.fullmatch(str(rule.get("value", "")), str(value).strip()):
                outcome, message = "failed", f"{name} '{value}' does not have the expected format."
        elif check == "range":
            from values import parse_decimal, parse_rate
            number = parse_decimal(value)
            bounds = str(rule.get("value", ",")).split(",")
            low, high = (parse_decimal(part) for part in (bounds + ["", ""])[:2])
            limit_currency = str(rule.get("currency") or "").upper()
            if number is None:
                outcome, message = "unclear", f"{name} '{value}' is not a number."
            elif limit_currency:
                currency_field = fields.get(project.get("_currency_field") or "currency") or {}
                source_currency = str(_field_value(fields, project.get("_currency_field") or "currency") or "").strip().upper()
                local = str(project.get("currency") or "").strip().upper()
                reporting = str(project.get("reporting_currency") or "EUR").strip().upper()
                review_currency = (result.get("review") or {}).get("paid_in_reporting_currency")
                if isinstance(review_currency, bool):
                    source_currency = reporting if review_currency else local
                elif source_currency in {"FCFA", "CFA", "F CFA"} and local in {"XAF", "XOF"}:
                    source_currency = local
                rate = parse_rate(project.get("exchange_rate"))
                if (not isinstance(review_currency, bool) and currency_field.get("status") == "uncertain") or not source_currency:
                    outcome, message = "unclear", "The invoice currency could not be confirmed."
                elif source_currency != limit_currency:
                    if not local or local == reporting or not rate or rate <= 0 or {source_currency, limit_currency} != {local, reporting}:
                        outcome, message = "unclear", f"No exchange rate is configured for {source_currency} and {limit_currency}."
                    elif source_currency == local:
                        number /= rate
                    else:
                        number *= rate
            if outcome == "passed" and number is not None and ((low is not None and number < low) or (high is not None and number > high)):
                outcome, message = "failed", f"{name} {number:g} {limit_currency} is outside {rule.get('value')}."
        elif check == "enum":
            allowed = [plain(v) for v in str(rule.get("value", "")).split(",") if v.strip()]
            if plain(value) not in allowed:
                outcome, message = "failed", f"{name} '{value}' is not one of: {rule.get('value')}."
        elif check == "date_in_period":
            day = parse_date(value)
            start, end = parse_date(project.get("period_start")), parse_date(project.get("period_end"))
            if day is None:
                outcome, message = "unclear", f"{name} '{value}' could not be read as a date."
            elif not (start and end):
                outcome, message = "unclear", "The project period is not set."
            elif not start <= day <= end:
                outcome, message = "failed", f"{day.isoformat()} is outside the project period {start} to {end}."
        else:
            outcome, message = "unclear", f"Unknown check type '{check}'."
    if outcome == "failed" and not message:
        message = rule.get("description", "")
    return {"rule_id": rule["id"], "name": rule.get("name", rule["id"]), "severity": rule.get("severity", "error"),
            "outcome": outcome, "message": message, "evidence": evidence}


def reviewed_findings(result: dict, findings: list[dict]) -> list[dict]:
    """Keep the initial reading, the automatic check and the reviewer's explanation distinct."""
    review = result.get("review") or {}
    if not review:
        return findings
    originals = {item["rule_id"]: item for item in (result.get("ai_original") or {}).get("rule_results", [])}
    decisions = review.get("rules") or {}
    reasons = review.get("rule_reasons") or {}
    reviewed = []
    for finding in findings:
        key = finding["rule_id"]
        # Older reviewed records stored the pre-override outcome in ai_outcome
        # and left the automatic explanation in message.
        automatic = finding.get("check_outcome", finding.get("ai_outcome", finding["outcome"]))
        explanation = finding.get("check_message", finding.get("message", ""))
        original = originals.get(key, {})
        decision = decisions.get(key)
        outcome = decision if decision in RULE_OUTCOMES else automatic
        reason = reasons.get(key, "")
        rule_locations = (review.get("evidence") or {}).get("rules", {})
        location = rule_locations.get(key)
        reviewed.append(finding | {
            "evidence": location if key in rule_locations else finding.get("evidence"),
            "ai_outcome": original.get("ai_outcome", original.get("outcome", automatic)),
            "ai_message": original.get("ai_message", original.get("message", explanation)),
            "check_outcome": automatic, "check_message": explanation,
            "outcome": outcome, "overridden": decision in RULE_OUTCOMES,
            "review_reason": reason, "message": reason or (explanation if outcome == automatic else ""),
        })
    return reviewed


def duplicate_number_key(number, type_id: str, config: dict) -> str:
    """Normalize numeric funds-request numbers without changing other identifiers."""
    normalized = plain(number)
    is_funds_request = any(
        field.get("type_id") == type_id and field.get("name") == "invoice_number"
        and "funds request" in (field.get("label") or "").lower()
        for field in config.get("fields", [])
    )
    if is_funds_request and normalized.isascii() and normalized.isdigit():
        return "funds-request:" + (normalized.lstrip("0") or "0")
    return normalized


def applicable_rules(result: dict, config: dict) -> list[dict]:
    """Confirmed rules in use for the result's type and enabled fields."""
    from expenses import switched_off

    from rules import rule_applies
    off = switched_off(config, result.get("type_id"))
    return [r for r in config["rules"]
            if r.get("status") == "confirmed" and r.get("enabled", True)
            and rule_applies(r, result.get("type_id"))
            and not (r.get("field") and r.get("field") in off)]


def rule_fingerprints(result: dict, config: dict) -> dict[str, str]:
    """Record exactly which rules were checked without copying their content."""
    from expenses import export_map
    project = config.get("project") or {}
    fingerprints = {}
    for rule in applicable_rules(result, config):
        context = {}
        if rule.get("check") == "date_in_period":
            context = {key: project.get(key) for key in ("period_start", "period_end")}
        elif rule.get("check") == "range" and rule.get("currency"):
            context = {key: project.get(key) for key in ("currency", "reporting_currency", "exchange_rate")}
            context["currency_field"] = export_map(config, result.get("type_id")).get("currency") or "currency"
        encoded = json.dumps({"rule": rule, "context": context}, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode()
        fingerprints[rule["id"]] = hashlib.sha256(encoded).hexdigest()
    return fingerprints


def coverage_for(result: dict, config: dict) -> dict:
    """Compute coverage from current setup without changing the saved reading."""
    from expenses import active_fields, switched_off
    from bundles import final_supplier_invoices

    off = switched_off(config, result.get("type_id"))
    fields = {name: field for name, field in final_fields(result).items() if name not in off}
    rules = applicable_rules(result, config)
    unchecked = sorted({f["name"] for f in active_fields(config, result.get("type_id"))} - set(fields))
    suppliers = final_supplier_invoices(result)
    required_supplier = supplier_required_fields(result, config)
    for index, supplier in enumerate(suppliers, 1):
        unchecked.extend(f"{name} (supplier invoice {index})" for name in sorted(required_supplier - set(supplier.get("fields", {}))))
    unjudged = []
    for rule in rules:
        if rule.get("check") != "visual":
            continue
        if rule.get("document_scope") == "supplier_invoice" and suppliers:
            unjudged.extend(f"{rule['id']} (supplier invoice {i})" for i, supplier in enumerate(suppliers, 1)
                            if rule["id"] not in (supplier.get("visual") or {}))
        elif rule["id"] not in (result.get("visual") or {}):
            unjudged.append(rule["id"])
    return {"state": "unknown" if not result.get("coverage_marker") else
            "incomplete" if unchecked or unjudged else "complete",
            "unchecked_fields": unchecked, "unjudged_visual_rules": unjudged}


def evaluate(result: dict, config: dict, duplicates: dict[str, list[str]]) -> dict:
    from expenses import export_map, switched_off
    off = switched_off(config, result.get("type_id"))
    fields = {name: field for name, field in final_fields(result).items() if name not in off}
    project = dict(config["project"])
    project["_currency_field"] = export_map(config, result.get("type_id")).get("currency") or "currency"
    rules = applicable_rules(result, config)
    outcomes = [apply_rule(rule, result, fields, project) for rule in rules]
    from bundles import apply_supplier_rules, consistency_findings
    outcomes = apply_supplier_rules(outcomes, rules, result, project, apply_rule)
    outcomes.extend(consistency_findings(result))
    number = _field_value(fields, "invoice_number")
    others = duplicates.get(duplicate_number_key(number, result.get("type_id"), config), []) if number else []
    others = [i for i in others if i != result.get("invoice")]
    if others:
        outcomes.append({"rule_id": DUPLICATE_RULE, "name": "Invoice number used only once", "severity": "warning",
                         "outcome": "failed", "message": f"Number {number} also appears on: {', '.join(others)}.",
                         "evidence": None})
    outcomes = reviewed_findings(result, outcomes)
    failed_errors = [o for o in outcomes if o["outcome"] == "failed" and o["severity"] == "error"]
    needs_look = [o for o in outcomes if o["outcome"] == "unclear" or (o["outcome"] == "failed" and o["severity"] != "error")]
    uncertain = [n for n, f in fields.items() if f.get("status") == "uncertain"]
    coverage = coverage_for(result, config)
    if not rules:
        status = "no applicable rules"
    elif failed_errors:
        status = "fails rules"
    elif (needs_look or uncertain or result.get("questions")
          or (result.get("coverage_marker") and coverage["state"] != "complete")):
        # Results saved before coverage tracking have no marker, so their
        # coverage is unknown; that alone must not downgrade them.
        status = "needs a look"
    else:
        status = "passes"
    return {"rule_results": outcomes, "rules_checked": len(rules), "status": status, "coverage": coverage, "rules_checked_at": now_iso()}


def record_for_display(stored: dict | None) -> dict | None:
    """Read older results without rewriting the files or rerunning current rules."""
    if stored is None:
        return None
    result = {k: v for k, v in stored.items() if k not in ("pending_recheck", "_pending_effects")}
    if "rule_results" in result:
        result["rule_results"] = reviewed_findings(result, result["rule_results"])
        result["rules_checked"] = sum(o["rule_id"] != DUPLICATE_RULE and not o["rule_id"].startswith("BUNDLE_CONSISTENCY_")
                                      for o in result["rule_results"])
        if not result["rules_checked"]:
            result["status"] = "no applicable rules"
    return result


def current_display(stored: dict | None, config: dict) -> dict | None:
    """Overlay current coverage for display without modifying stored results or revisions."""
    result = record_for_display(stored)
    if result is None:
        return None
    coverage = coverage_for(result, config)
    checked_ids = {item.get("rule_id") for item in result.get("rule_results", [])
                   if item.get("rule_id") and item["rule_id"] != DUPLICATE_RULE
                   and not item["rule_id"].startswith("BUNDLE_CONSISTENCY_")}
    current_fingerprints = rule_fingerprints(result, config)
    outdated_rules = sorted(checked_ids - current_fingerprints.keys())
    if outdated_rules:
        coverage["outdated_rules"] = outdated_rules
    # A rule added since this reading has not been evaluated, even if its
    # input field was extracted. Keep this a display-only overlay.
    if result.get("coverage_marker"):
        saved_fingerprints = result.get("checked_rule_fingerprints") or {}
        missing_rules = sorted(rule_id for rule_id, fingerprint in current_fingerprints.items()
                               if rule_id not in checked_ids or saved_fingerprints.get(rule_id) != fingerprint)
        if missing_rules or outdated_rules:
            coverage["state"] = "incomplete"
            coverage["unjudged_rules"] = missing_rules
    result["coverage"] = coverage
    if result.get("coverage_marker") and (outdated_rules or missing_rules) and result.get("status") == "fails rules":
        # A failed decision based on a changed or removed rule is historical.
        # Keep a failure only when a still-current error rule also failed.
        stale_rules = set(missing_rules) | set(outdated_rules)
        current_failures = [item for item in result.get("rule_results", [])
                            if item.get("outcome") == "failed" and item.get("severity") == "error"
                            and item.get("rule_id") not in stale_rules]
        if not current_failures:
            result["status"] = "needs a look"
    elif result.get("coverage_marker") and outdated_rules:
        result["status"] = "needs a look"
    elif (result.get("coverage_marker") and result.get("status") in ("passes", "no applicable rules")
            and coverage["state"] != "complete" and applicable_rules(result, config)):
        result["status"] = "needs a look"
    return result


def checked_result(slug: str, result: dict, *, require_visual: bool = False, strict: bool = False) -> dict:
    from expenses import switched_off  # expenses reads corrected values from this module
    config = load_config(slug)
    problems = validate(result, config, require_visual=require_visual, strict=strict)
    if problems:
        raise WorkspaceError("The result file needs fixing:\n- " + "\n- ".join(problems))
    if result.get("coverage_marker"):
        fingerprints = rule_fingerprints(result, config)
        if not strict:
            # Recalculation can apply field rules again, but it cannot judge a
            # changed visual rule from an old assistant verdict.
            previous = result.get("checked_rule_fingerprints") or {}
            for rule in applicable_rules(result, config):
                if rule.get("check") == "visual":
                    if rule["id"] in previous:
                        fingerprints[rule["id"]] = previous[rule["id"]]
                    else:
                        fingerprints.pop(rule["id"], None)
        result = result | {"checked_rule_fingerprints": fingerprints}
    # Evaluate the incoming reading in memory. It must not temporarily replace
    # a confirmed result just to participate in the duplicate-number check.
    results_dir = project_dir(slug) / "results"
    duplicates: dict[str, list[str]] = {}
    for path in results_dir.glob("*.json"):
        if path.name.startswith(".") or path.stem == result["invoice"]:
            continue
        try:
            other = load_json(path)
        except (ValueError, OSError) as error:
            raise WorkspaceError(f"Cannot check duplicate invoice numbers because result '{path.name}' cannot be read. Resolve it before checking.") from error
        if not isinstance(other, dict):
            raise WorkspaceError(f"Cannot check duplicate invoice numbers because result '{path.name}' is invalid. Resolve it before checking.")
        hidden = switched_off(config, other.get("type_id"))
        number = None if "invoice_number" in hidden else _field_value(final_fields(other), "invoice_number")
        if number:
            key = duplicate_number_key(number, other.get("type_id"), config)
            duplicates.setdefault(key, []).append(path.stem)
    return result | evaluate(result, config, duplicates)


def run(slug: str, invoice_id: str) -> dict:
    from results import recalculate
    return recalculate(slug, invoice_id)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["run"])
    parser.add_argument("invoice", nargs="?")
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()
    try:
        slug = current_project()
        if args.all:
            results_dir = project_dir(slug) / "results"
            ids = sorted(p.stem for p in results_dir.glob("*.json") if not p.name.startswith(".")) if results_dir.exists() else []
        elif args.invoice:
            ids = [args.invoice]
        else:
            raise WorkspaceError("Say which invoice, or use --all.")
        summary = []
        for invoice_id in ids:
            try:
                result = run(slug, invoice_id)
            except WorkspaceError as error:
                if not args.all:
                    raise
                summary.append({"invoice": invoice_id, "error": str(error)})
                continue
            summary.append({
                "invoice": invoice_id, "status": result["status"],
                "failed": [o["rule_id"] for o in result["rule_results"] if o["outcome"] == "failed"],
                "unclear": [o["rule_id"] for o in result["rule_results"] if o["outcome"] == "unclear"],
            })
        print_json(summary)
    except WorkspaceError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
