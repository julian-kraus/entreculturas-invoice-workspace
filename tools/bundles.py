"""Supplier-document readings and consistency observations in invoice bundles."""

from __future__ import annotations

SUPPLIER_FIELDS = {
    "vendor_name", "vendor_tax_id", "vendor_address", "supplier", "supplier_name",
    "supplier_tax_id", "supplier_address", "supplier_invoice_number", "supplier_invoice_date",
}
SUPPLIER_DOCUMENT_FIELDS = SUPPLIER_FIELDS | {"total_amount", "currency", "item_description"}


def validate_bundle(result: dict, known: set[str], *, strict: bool = False, required_fields: set[str] | None = None) -> list[str]:
    from checks import FIELD_STATUSES, _box_problems, _unmarked_problems, meaningful_reason

    problems = []
    suppliers = result.get("supplier_invoices", [])
    if not isinstance(suppliers, list):
        return ["supplier_invoices must be a list."]
    for index, supplier in enumerate(suppliers, 1):
        if not isinstance(supplier, dict) or not isinstance(supplier.get("fields"), dict):
            problems.append(f"Supplier invoice {index} needs a fields object.")
            continue
        if strict:
            missing = (required_fields or set()) - set(supplier["fields"])
            if missing:
                problems.append(f"Supplier invoice {index}: missing fields: {', '.join(sorted(missing))}.")
        page = supplier.get("page")
        if page is not None and (type(page) is not int or page < 1):
            problems.append(f"Supplier invoice {index} needs a valid page number.")
        visual = supplier.get("visual", {})
        if not isinstance(visual, dict):
            problems.append(f"Supplier invoice {index}: visual verdicts must be an object.")
        else:
            from checks import VERDICTS
            for rule_id, verdict in visual.items():
                if not isinstance(verdict, dict) or verdict.get("verdict") not in VERDICTS:
                    problems.append(f"Supplier invoice {index}: visual rule '{rule_id}' needs a valid verdict.")
                else:
                    if (strict and not meaningful_reason(verdict.get("reason"))) or (not strict and verdict["verdict"] == "not_applicable" and not str(verdict.get("reason") or "").strip()):
                        problems.append(f"Supplier invoice {index}: visual rule '{rule_id}' needs a reason for this verdict.")
                    problems.extend(_box_problems(f"Supplier invoice {index} visual rule '{rule_id}'", verdict, validate_page_only=strict))
                    if strict:
                        problems.extend(_unmarked_problems(f"Supplier invoice {index} visual rule '{rule_id}'", verdict))
        for name, value in supplier["fields"].items():
            if name not in known:
                problems.append(f"Supplier invoice {index}: field '{name}' is not a supplier field for this type.")
            if not isinstance(value, dict) or value.get("status") not in FIELD_STATUSES:
                problems.append(f"Supplier invoice {index}: field '{name}' needs a valid status.")
            else:
                problems.extend(_box_problems(f"Supplier invoice {index} field '{name}'", value, validate_page_only=strict))
                if strict and value["status"] in {"found", "uncertain"}:
                    problems.extend(_unmarked_problems(f"Supplier invoice {index} field '{name}'", value))
    observations = result.get("consistency_findings", [])
    if not isinstance(observations, list):
        problems.append("consistency_findings must be a list.")
    else:
        for index, item in enumerate(observations, 1):
            if (not isinstance(item, dict) or not isinstance(item.get("description"), str)
                    or not item["description"].strip()):
                problems.append(f"Consistency finding {index} needs a description.")
            elif item.get("page") is not None and (type(item["page"]) is not int or item["page"] < 1):
                problems.append(f"Consistency finding {index} needs a valid page number.")
            elif item.get("box") is not None:
                problems.extend(_box_problems(f"Consistency finding {index}", item))
    return problems


def final_supplier_invoices(result: dict) -> list[dict]:
    """Apply reviewer corrections without changing the saved assistant reading."""
    suppliers = []
    corrections = (result.get("review") or {}).get("supplier_fields") or {}
    locations = ((result.get("review") or {}).get("evidence") or {}).get("supplier_fields") or {}
    for index, supplier in enumerate(result.get("supplier_invoices") or []):
        fields = {name: dict(value) for name, value in supplier.get("fields", {}).items()}
        for name, value in (corrections.get(str(index)) or {}).items():
            entry = fields.setdefault(name, {})
            entry["value"] = value
            entry["status"] = "found" if value not in (None, "") else "not_found"
            entry["corrected"] = True
        for name, location in (locations.get(str(index)) or {}).items():
            if name in fields:
                fields[name].update({"box": None} | location)
        suppliers.append(supplier | {"fields": fields})
    return suppliers


def apply_supplier_rules(outcomes: list[dict], rules: list[dict], result: dict, project: dict, apply_rule) -> list[dict]:
    suppliers = final_supplier_invoices(result)
    by_id = {rule["id"]: rule for rule in rules}
    if not suppliers:
        # Without explicit document readings the bundle-level result cannot prove
        # that every supplier invoice satisfies a supplier-scoped rule.
        return [
            item | {"outcome": "unclear", "message": "No supplier invoice readings were provided.",
                    "evidence": None}
            if by_id[item["rule_id"]].get("document_scope") == "supplier_invoice"
            and not (by_id[item["rule_id"]].get("check") == "visual"
                     and (result.get("visual") or {}).get(item["rule_id"], {}).get("verdict") == "not_applicable")
            else item
            for item in outcomes
        ]
    updated = []
    priority = {"failed": 3, "unclear": 2, "passed": 1, "not_applicable": 0}
    for outcome in outcomes:
        rule = by_id[outcome["rule_id"]]
        field = rule.get("field")
        scoped = rule.get("document_scope") == "supplier_invoice"
        visual_supplier = rule.get("check") == "visual" and scoped
        # Legacy rules default to the whole bundle, just as the editor displays.
        # Scoped rules may target any configured field on each supplier document.
        supplier_field = scoped and bool(field)
        if not visual_supplier and (not supplier_field or rule.get("check") == "visual"):
            updated.append(outcome)
            continue
        per_invoice = []
        for supplier in suppliers:
            # Bundle-level currency choices do not establish the currency of an
            # individual supplier invoice. Use the supplier's own reading.
            review = {key: value for key, value in (result.get("review") or {}).items()
                      if key != "paid_in_reporting_currency"}
            reading = result | {"review": review}
            if visual_supplier:
                reading["visual"] = supplier.get("visual", {})
            evaluated = apply_rule(rule, reading, supplier.get("fields", {}), project)
            per_invoice.append(evaluated)
        worst = max(per_invoice, key=lambda item: priority.get(item["outcome"], 2))
        messages = [
            f"Supplier invoice {index}: {item['message'] or item['outcome']}"
            for index, item in enumerate(per_invoice, 1)
        ]
        location = worst.get("evidence")
        if not location or not location.get("page"):
            location = next((item["evidence"] for item in per_invoice if (item.get("evidence") or {}).get("page")), location)
        updated.append(outcome | {"outcome": worst["outcome"], "message": "; ".join(messages),
                                  "evidence": location, "supplier_results": per_invoice})
    return updated


def consistency_findings(result: dict) -> list[dict]:
    """Preserve observed discrepancies as warnings for the reviewer."""
    findings = []
    for index, item in enumerate(result.get("consistency_findings") or [], 1):
        from checks import evidence_location
        evidence = evidence_location(item)
        findings.append({"rule_id": f"BUNDLE_CONSISTENCY_{index}", "name": "Document consistency",
                         "severity": "warning", "outcome": "failed", "message": item["description"],
                         "evidence": evidence})
    return findings
