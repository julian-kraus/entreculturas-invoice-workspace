"""Build project workbooks and select data for individual invoice exports.

Usage:
  ./.tools/uv run tools/report.py
"""

from __future__ import annotations

import sys
from datetime import datetime

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from checks import applicable_rules, current_display, final_fields, supplier_required_fields
from common import WorkspaceError, current_project, load_config, load_json, log, print_json, project_dir, rel
from expenses import active_fields, switched_off, visible_fields
from export import spreadsheet_literal

FILLS = {"fails rules": "F8D7D2", "needs a look": "FBEBC8", "passes": "D6EEE3", "no applicable rules": "FBEBC8"}


SUMMARY_COLUMNS = ["Invoice", "File", "Type", "Status", "Date", "Total", "Currency", "Failed rules", "Reviewed", "Rules checked", "Coverage"]


def summary_row(result: dict, type_names: dict, config: dict | None = None) -> list:
    fields = visible_fields(result, config) if config else final_fields(result)
    failed = [o["name"] for o in result.get("rule_results", []) if o["outcome"] == "failed"]
    return [
        result["invoice"], result.get("display_file", result.get("file")), type_names.get(result["type_id"], result["type_id"]),
        result.get("status"), fields.get("invoice_date", {}).get("value"), fields.get("total_amount", {}).get("value"),
        fields.get("currency", {}).get("value"), "; ".join(failed),
        "yes" if (result.get("review") or {}).get("status") == "confirmed" else "no", result.get("rules_checked", 0),
        (result.get("coverage") or {}).get("state", "unknown"),
    ]



REGISTER_COLUMNS = [
    "Id", "Invoice Number", "Date", "Supplier/Issuer", "Address", "Client Name",
    "Items/Services", "Description", "Total Amount", "Currency", "Payment Method",
    "Language", "Expense Category", "Source file",
]


def register_row(result: dict, config: dict) -> list:
    """Map explicit extracted values into the team's register columns."""
    fields = visible_fields(result, config)
    labels = {f["name"]: f.get("label", "") for f in config["fields"]
              if f.get("type_id") == result.get("type_id")}

    def value(*names):
        for name in names:
            item = fields.get(name) or {}
            if item.get("status") != "not_found" and item.get("value") not in (None, ""):
                return item["value"]
        return None

    def invoice_value(supplier_name, generic_name):
        # The AEXCID setup uses generic invoice_number/date for a funds request.
        supplier = value(supplier_name)
        if supplier is not None:
            return supplier
        if "funds request" in labels.get(generic_name, "").lower():
            return None
        return value(generic_name)

    return [
        result.get("invoice"),
        invoice_value("supplier_invoice_number", "invoice_number"),
        invoice_value("supplier_invoice_date", "invoice_date"),
        value("vendor_name", "supplier", "supplier_name"),
        value("vendor_address", "supplier_address", "address"),
        value("client_name", "client", "beneficiary"),
        value("item_description", "items_services", "items"),
        value("description", "expense_description"),
        value("total_amount"),
        value("currency"), value("payment_method"), value("language"),
        value("expense_category"),
        result.get("source_url") or result.get("display_file") or result.get("file"),
    ]


def invoice_results(slug: str, invoice_id: str, result: dict) -> dict:
    """Select the saved findings and values for a single-invoice export."""
    config = load_config(slug)
    result = current_display(result, config)
    type_id = result.get("type_id")
    invoice_type = next((item.get("name") for item in config["invoice_types"] if item["id"] == type_id), None)
    labels = {item["name"]: item.get("label") for item in config["fields"] if item["type_id"] == type_id}
    review = result.get("review") or {}
    from bundles import final_supplier_invoices
    supplier_fields = [
        {"id": f"supplier_invoice_{index}.{name}", "name": f"Supplier invoice {index} · {labels.get(name) or name}",
         "value": field.get("value"), "status": field.get("status"), "corrected": field.get("corrected", False)}
        for index, supplier in enumerate(final_supplier_invoices(result), 1)
        for name, field in supplier_fields_with_unchecked(supplier, result, config).items()
        if name not in switched_off(config, type_id)
    ]
    return {
        "project": slug, "project_name": config["project"].get("name") or slug,
        "invoice": invoice_id, "file": result.get("display_file") or result.get("file") or invoice_id,
        "invoice_type": invoice_type or type_id, "status": result.get("status"),
        "coverage": result.get("coverage", {"state": "unknown"}),
        "has_applicable_rules": bool(applicable_rules(result, config)),
        "checked_at": result.get("checked_at"), "review_status": review.get("status"),
        "reviewed_at": review.get("at"), "rules_checked": result.get("rules_checked", 0),
        "findings": [
            {"id": finding["rule_id"], "name": finding["name"], "outcome": finding["outcome"],
             "reason": finding.get("message", "")}
            for finding in result.get("rule_results", [])
        ],
        "fields": [
            {"id": name, "name": labels.get(name) or name, "value": field.get("value"),
             "status": field.get("status"), "corrected": field.get("corrected", False)}
            for name, field in fields_with_unchecked(result, config).items()
        ] + supplier_fields,
    }


def fields_with_unchecked(result: dict, config: dict) -> dict:
    fields = visible_fields(result, config)
    for field in active_fields(config, result.get("type_id")):
        fields.setdefault(field["name"], {"status": "not checked"})
    return fields


def supplier_fields_with_unchecked(supplier: dict, result: dict, config: dict) -> dict:
    fields = dict(supplier.get("fields") or {})
    for name in supplier_required_fields(result, config):
        fields.setdefault(name, {"status": "not checked"})
    return fields


def build(slug: str, who: str = "assistant") -> str:
    from review_lock import review_lock
    with review_lock(slug):
        return _build(slug, who)


def _build(slug: str, who: str = "assistant") -> str:
    config = load_config(slug)
    type_names = {t["id"]: t.get("name", t["id"]) for t in config["invoice_types"]}
    results_dir = project_dir(slug) / "results"
    results = [current_display(load_json(p), config) for p in sorted(results_dir.glob("*.json")) if not p.name.startswith(".")]
    book = Workbook()
    summary = book.active
    summary.title = "Invoices"
    summary.append(SUMMARY_COLUMNS)
    register = book.create_sheet("Register")
    register.append(REGISTER_COLUMNS)
    findings = book.create_sheet("Findings")
    findings.append(["Invoice", "Rule", "Outcome", "Severity", "Explanation", "Changed by reviewer",
                     "Assistant outcome", "Assistant explanation", "Reviewer reason"])
    fields_sheet = book.create_sheet("Fields")
    fields_sheet.append(["Invoice", "Field", "Value", "Status", "Corrected by reviewer"])
    suppliers_sheet = book.create_sheet("Supplier invoices")
    suppliers_sheet.append(["Bundle", "Supplier invoice", "Page", "Field", "Value", "Status", "Corrected by reviewer"])
    from bundles import final_supplier_invoices
    for result in results:
        fields = fields_with_unchecked(result, config)
        summary.append(summary_row(result, type_names, config))
        register.append(register_row(result, config))
        fill = FILLS.get(result.get("status"))
        if fill:
            summary.cell(row=summary.max_row, column=4).fill = PatternFill("solid", fgColor=fill)
        for outcome in result.get("rule_results", []):
            findings.append([result.get("invoice"), outcome["name"], outcome["outcome"], outcome["severity"],
                             outcome.get("message", ""), "yes" if outcome.get("overridden") or outcome.get("review_reason") else "",
                             outcome.get("ai_outcome", outcome["outcome"]),
                             outcome.get("ai_message", outcome.get("message", "")), outcome.get("review_reason", "")])
        for name, field in fields.items():
            fields_sheet.append([result.get("invoice"), name, field.get("value"), field.get("status"),
                                 "yes" if field.get("corrected") else ""])
        for index, supplier in enumerate(final_supplier_invoices(result), 1):
            for name, field in supplier_fields_with_unchecked(supplier, result, config).items():
                if name in switched_off(config, result.get("type_id")):
                    continue
                suppliers_sheet.append([result.get("invoice"), index, supplier.get("page"), name,
                                        field.get("value"), field.get("status"),
                                        "yes" if field.get("corrected") else ""])
    for sheet in (summary, register, findings, fields_sheet, suppliers_sheet):
        for row in sheet.iter_rows():
            for cell in row:
                if isinstance(cell.value, str):
                    cell.data_type = "s"
        for cell in sheet[1]:
            cell.font = Font(bold=True)
        for index, column in enumerate(sheet.columns, start=1):
            width = max((len(str(c.value)) for c in column if c.value is not None), default=8)
            sheet.column_dimensions[get_column_letter(index)].width = min(max(width + 2, 10), 60)
        sheet.freeze_panes = "A2"
    path = results_dir / f"report-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}.xlsx"
    path.parent.mkdir(parents=True, exist_ok=True)
    book.save(path)
    log(slug, who, "report created", {"file": path.name, "invoices": len(results)})
    return rel(path)


def main() -> int:
    try:
        print_json({"report": build(current_project())})
    except WorkspaceError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())


def build_setup(slug: str, who: str = "staff") -> str:
    from review_lock import review_lock
    with review_lock(slug):
        return _build_setup(slug, who)


def _build_setup(slug: str, who: str = "staff") -> str:
    """A readable Excel copy of the project setup: invoice types, fields to extract, rules and tips."""
    config = load_config(slug)
    book = Workbook()
    sheets = [
        ("Invoice types", ["id", "name", "budget_line", "description", "what_to_look_for", "enabled"], config["invoice_types"]),
        ("Fields to extract", ["id", "type_id", "label", "name", "kind", "required", "hint", "export_key", "enabled"], config["fields"]),
        ("Rules", ["id", "type_id", "status", "name", "check", "field", "value", "severity", "description", "hint", "source", "enabled"], config["rules"]),
        ("Tips", ["id", "type_id", "text", "source_invoice", "created", "active"], config["learnings"]),
    ]
    for index, (title, columns, rows) in enumerate(sheets):
        sheet = book.active if index == 0 else book.create_sheet()
        sheet.title = title
        sheet.append(columns)
        for row in rows:
            sheet.append([str(row.get(c)) if isinstance(row.get(c), (list, dict)) else row.get(c) for c in columns])
        for cells in sheet.iter_rows():
            for cell in cells:
                if isinstance(cell.value, str):
                    cell.data_type = "s"
        for cell in sheet[1]:
            cell.font = Font(bold=True)
        for col, _ in enumerate(columns, start=1):
            sheet.column_dimensions[get_column_letter(col)].width = 18 if col < 4 else 45
        sheet.freeze_panes = "A2"
    results_dir = project_dir(slug) / "results"
    path = results_dir / f"setup-{slug}-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}.xlsx"
    path.parent.mkdir(parents=True, exist_ok=True)
    book.save(path)
    log(slug, who, "setup exported", {"file": path.name})
    return rel(path)
