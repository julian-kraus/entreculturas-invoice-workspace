"""Multiple supplier documents must not hide missing supplier information."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from bundles import apply_supplier_rules, consistency_findings, validate_bundle
from checks import apply_rule


def reading(value, status="found"):
    return {"value": value, "status": status}


def test_supplier_rule_checks_every_document():
    rule = {"id": "TAX", "name": "Supplier tax ID", "field": "vendor_tax_id",
            "check": "required", "severity": "error", "document_scope": "supplier_invoice"}
    suppliers = [
        {"page": 2, "fields": {"vendor_tax_id": reading("ABC")}},
        {"page": 4, "fields": {"vendor_tax_id": reading(None, "not_found")}},
    ]
    baseline = apply_rule(rule, {}, suppliers[0]["fields"], {})
    result = apply_supplier_rules([baseline], [rule], {"supplier_invoices": suppliers}, {}, apply_rule)[0]
    assert result["outcome"] == "failed"
    assert "Supplier invoice 2" in result["message"]
    assert [item["outcome"] for item in result["supplier_results"]] == ["passed", "failed"]


def test_bundle_validation_rejects_malformed_and_unsupported_fields():
    result = {"supplier_invoices": [{"page": 0, "fields": {"total_amount": reading("100")}}],
              "consistency_findings": [{"description": ""}]}
    problems = validate_bundle(result, {"vendor_name"})
    assert len(problems) == 3


def test_consistency_observation_is_a_visible_warning():
    result = {"consistency_findings": [{"description": "Invoice total differs from its line items."}]}
    finding = consistency_findings(result)[0]
    assert finding["outcome"] == "failed"
    assert finding["severity"] == "warning"
    assert finding["message"] == "Invoice total differs from its line items."


def test_supplier_correction_survives_review_and_export(tmp_path, monkeypatch):
    from PIL import Image
    from openpyxl import load_workbook
    import common
    import report
    import results

    base = tmp_path / "projects"
    monkeypatch.setattr(common, "PROJECTS", base)
    root = base / "demo"
    (root / "invoices").mkdir(parents=True)
    Image.new("RGB", (72, 72), "white").save(root / "invoices" / "receipt.png")
    common.save_json(root / "project.json", {"name": "Demo"})
    common.save_json(root / "invoice_types.json", [{"id": "DOC", "name": "Document"}])
    common.save_json(root / "fields.json", [
        {"id": "TAX", "name": "vendor_tax_id", "label": "Tax ID", "type_id": "DOC"}
    ])
    common.save_json(root / "rules.json", [
        {"id": "R1", "type_id": "DOC", "status": "confirmed", "name": "Supplier tax ID",
         "field": "vendor_tax_id", "check": "required", "severity": "error", "document_scope": "supplier_invoice"}
    ])
    result = {"type_id": "DOC", "fields": {"vendor_tax_id": reading("ABC")},
              "supplier_invoices": [
                  {"page": 1, "fields": {"vendor_tax_id": reading("ABC")}},
                  {"page": 1, "fields": {}},
              ],
              "consistency_findings": [{"description": "Invoice totals differ."}]}
    results.save("demo", "receipt", result, intent="initial")
    detail = results.detail_state("demo", "receipt")
    assert detail["result"]["status"] == "fails rules"
    saved = results.save_review("demo", "receipt", {
        "status": "confirmed", "revision": detail["revision"],
        "supplier_fields": {"1": {"vendor_tax_id": "XYZ"}},
    })
    assert saved["rule_results"][0]["outcome"] == "passed"
    assert saved["review"]["supplier_fields"]["1"]["vendor_tax_id"] == "XYZ"
    assert saved["rule_results"][1]["message"] == "Invoice totals differ."
    exported = report.invoice_results("demo", "receipt", saved)
    second_tax = next(field for field in exported["fields"] if field["id"] == "supplier_invoice_2.vendor_tax_id")
    assert second_tax["value"] == "XYZ" and second_tax["corrected"]
    book = load_workbook(report.build("demo"), read_only=True)
    try:
        rows = list(book["Supplier invoices"].iter_rows(min_row=2, values_only=True))
        assert rows[1][4] == "XYZ"
        assert rows[1][6] == "yes"
    finally:
        book.close()
    fields = common.load_json(root / "fields.json")
    fields[0]["enabled"] = False
    common.save_json(root / "fields.json", fields)
    book = load_workbook(report.build("demo"), read_only=True)
    try:
        assert list(book["Supplier invoices"].iter_rows(min_row=2, values_only=True)) == []
    finally:
        book.close()
    fields[0]["enabled"] = True
    common.save_json(root / "fields.json", fields)
    book = load_workbook(report.build("demo"), read_only=True)
    try:
        assert len(list(book["Supplier invoices"].iter_rows(min_row=2, values_only=True))) == 2
    finally:
        book.close()


def test_supplier_scoped_visual_checks_all_documents():
    rule = {"id": "STAMP", "name": "Supplier stamp", "check": "visual",
            "document_scope": "supplier_invoice", "severity": "error"}
    suppliers = [
        {"page": 2, "fields": {}, "visual": {"STAMP": {"verdict": "pass", "reason": "Stamp visible"}}},
        {"page": 4, "fields": {}, "visual": {"STAMP": {"verdict": "fail", "reason": "Stamp absent"}}},
    ]
    baseline = {"rule_id": "STAMP", "outcome": "passed"}
    result = apply_supplier_rules([baseline], [rule], {"supplier_invoices": suppliers}, {}, apply_rule)[0]
    assert result["outcome"] == "failed"
    assert "Supplier invoice 2: Stamp absent" in result["message"]
    suppliers[1]["visual"] = {}
    result = apply_supplier_rules([baseline], [rule], {"supplier_invoices": suppliers}, {}, apply_rule)[0]
    assert result["outcome"] == "unclear"
    assert "Not judged" in result["message"]


def test_bundled_template_labels_keep_document_numbers_distinct():
    import json
    template = json.loads((Path(__file__).resolve().parents[1] / "templates" / "example-aexcid.json").read_text())
    fields = {(field["type_id"], field["name"]): field for field in template["fields"]}
    rules = {rule["id"]: rule for rule in template["rules"]}
    assert "funds request" in fields["EQUIPOS", "invoice_number"]["label"].lower()
    assert "supplier" in fields["EQUIPOS", "supplier_invoice_number"]["label"].lower()
    assert rules["R_EQ_002"]["field"] == "supplier_invoice_number"
    assert rules["R_EQ_003"]["field"] == "supplier_invoice_date"
    assert "traveller_name" == rules["R_VIA_003"]["field"]
    assert all("allowed values" not in field.get("hint", "").lower() for field in template["fields"])


def test_supplier_scoped_visual_requires_each_document():
    from checks import validate
    config = {"invoice_types": [{"id": "DOC"}], "fields": [], "project": {}, "learnings": [],
              "rules": [{"id": "STAMP", "name": "Stamp", "type_id": "DOC", "check": "visual",
                         "document_scope": "supplier_invoice", "status": "confirmed"}]}
    draft = {"type_id": "DOC", "fields": {}, "visual": {},
             "supplier_invoices": [
                 {"fields": {}, "visual": {"STAMP": {"verdict": "pass", "reason": "visible"}}},
                 {"fields": {}, "visual": {}},
             ]}
    problems = validate(draft, config, require_visual=True)
    assert any("STAMP (supplier invoice 2)" in problem for problem in problems)
    draft["supplier_invoices"][1]["visual"]["STAMP"] = {"verdict": "fail", "reason": "missing"}
    assert validate(draft, config, require_visual=True) == []


def test_supplier_scope_without_document_readings_cannot_pass():
    visual = {"id": "STAMP", "name": "Stamp", "check": "visual",
              "document_scope": "supplier_invoice", "severity": "error"}
    reading = {"visual": {"STAMP": {"verdict": "pass", "reason": "visible"}}}
    baseline = apply_rule(visual, reading, {}, {})
    result = apply_supplier_rules([baseline], [visual], reading, {}, apply_rule)[0]
    assert result["outcome"] == "unclear"
    assert "No supplier invoice readings" in result["message"]

    reading["visual"]["STAMP"] = {"verdict": "not_applicable", "reason": "No supplier invoice exists"}
    baseline = apply_rule(visual, reading, {}, {})
    assert apply_supplier_rules([baseline], [visual], reading, {}, apply_rule)[0]["outcome"] == "not_applicable"

    required = {"id": "TAX", "name": "Tax", "check": "required", "field": "vendor_tax_id",
                "document_scope": "supplier_invoice", "severity": "error"}
    baseline = apply_rule(required, {}, {"vendor_tax_id": {"value": "A", "status": "found"}}, {})
    assert apply_supplier_rules([baseline], [required], {}, {}, apply_rule)[0]["outcome"] == "unclear"


def test_explicit_bundle_scope_keeps_bundle_outcome():
    rule = {"id": "TAX", "name": "Supplier tax ID", "check": "required", "field": "vendor_tax_id",
            "document_scope": "bundle", "severity": "error"}
    result = {"fields": {"vendor_tax_id": reading("ABC")}, "supplier_invoices": [
        {"page": 1, "fields": {"vendor_tax_id": reading("ABC")}},
        {"page": 2, "fields": {}}]}
    original = apply_rule(rule, result, result["fields"], {})
    assert apply_supplier_rules([original], [rule], result, {}, apply_rule)[0]["outcome"] == "passed"
    assert apply_supplier_rules([original], [rule | {"document_scope": "supplier_invoice"}], result, {}, apply_rule)[0]["outcome"] == "failed"


def test_legacy_and_explicit_bundle_scope_remain_bundle_level():
    rule = {"id": "TAX", "name": "Tax", "check": "required", "field": "vendor_tax_id"}
    bundle = {"fields": {"vendor_tax_id": reading("ABC")},
              "supplier_invoices": [{"fields": {}}, {"fields": {}}]}
    original = apply_rule(rule, bundle, bundle["fields"], {})
    assert apply_supplier_rules([original], [rule], bundle, {}, apply_rule)[0]["outcome"] == "passed"
    assert apply_supplier_rules([original], [rule | {"document_scope": "bundle"}], bundle, {}, apply_rule)[0]["outcome"] == "passed"


def test_supplier_scope_supports_any_configured_field():
    from checks import validate
    rule = {"id": "REF", "name": "Reference", "check": "required", "field": "custom_reference",
            "type_id": "DOC", "status": "confirmed", "document_scope": "supplier_invoice"}
    draft = {"type_id": "DOC", "fields": {"custom_reference": reading("reference")},
             "supplier_invoices": [{"fields": {"custom_reference": reading("reference")}}, {"fields": {}}]}
    config = {"invoice_types": [{"id": "DOC"}], "fields": [{"type_id": "DOC", "name": "custom_reference"}],
              "rules": [rule], "project": {}, "learnings": []}
    assert validate(draft, config) == []
    baseline = apply_rule(rule, draft, draft["fields"], {})
    assert apply_supplier_rules([baseline], [rule], draft, {}, apply_rule)[0]["outcome"] == "failed"


def test_supplier_currencies_do_not_use_bundle_review_override():
    rule = {"id": "LIMIT", "name": "Limit", "check": "range", "field": "total_amount",
            "value": ",100", "currency": "EUR", "document_scope": "supplier_invoice"}
    project = {"currency": "XAF", "reporting_currency": "EUR", "exchange_rate": "655.957"}
    suppliers = [
        {"fields": {"total_amount": reading("50000"), "currency": reading("XAF")}},
        {"fields": {"total_amount": reading("99"), "currency": reading("EUR")}},
    ]
    baseline = {"rule_id": "LIMIT", "outcome": "failed"}
    for override in (True, False):
        result = {"review": {"paid_in_reporting_currency": override}, "supplier_invoices": suppliers}
        outcomes = apply_supplier_rules([baseline], [rule], result, project, apply_rule)[0]
        assert [outcome["outcome"] for outcome in outcomes["supplier_results"]] == ["passed", "passed"]
    suppliers[1]["fields"]["currency"] = reading(None, "not_found")
    outcomes = apply_supplier_rules([baseline], [rule], {"supplier_invoices": suppliers}, project, apply_rule)[0]
    assert outcomes["outcome"] == "unclear"


def test_uncertain_empty_supplier_value_stays_unclear():
    rule = {"id": "TAX", "name": "Supplier tax ID", "field": "vendor_tax_id",
            "check": "required", "severity": "error", "document_scope": "supplier_invoice"}
    suppliers = [
        {"page": 1, "fields": {"vendor_tax_id": reading("ABC")}},
        {"page": 2, "fields": {"vendor_tax_id": reading(None, "uncertain")}},
    ]
    baseline = apply_rule(rule, {}, suppliers[0]["fields"], {})
    result = apply_supplier_rules([baseline], [rule], {"supplier_invoices": suppliers}, {}, apply_rule)[0]
    assert result["outcome"] == "unclear"
    assert result["supplier_results"][1]["outcome"] == "unclear"
