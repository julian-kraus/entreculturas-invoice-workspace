"""Multiple supplier documents must not hide missing supplier information."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from bundles import apply_supplier_rules, consistency_findings, validate_bundle
from checks import apply_rule


def reading(value, status="found"):
    return {"value": value, "status": status, "unmarked_reason": "Synthetic reading without a confirmed box"}


def test_strict_unmarked_requirements_and_legacy_compatibility():
    from checks import validate
    config = {"invoice_types": [{"id": "DOC"}], "fields": [{"name": "vendor_name", "type_id": "DOC"}], "rules": []}
    draft = {"type_id": "DOC", "fields": {"vendor_name": {"status": "found", "value": "A", "page": 1}},
             "visual": {"V": {"verdict": "unclear", "reason": "Hard to read"}},
             "supplier_invoices": [{"fields": {"vendor_name": {"status": "uncertain", "value": "B"}},
                                    "visual": {}}]}
    errors = validate(draft, config, strict=True)
    assert sum("unmarked_reason" in error for error in errors) == 3
    assert not any("unmarked_reason" in error for error in validate(draft, config))
    draft["fields"]["vendor_name"]["unmarked_reason"] = "Cannot isolate the text"
    draft["visual"]["V"]["unmarked_reason"] = "Evidence could not be located"
    draft["supplier_invoices"][0]["fields"]["vendor_name"]["unmarked_reason"] = "Text is blurred"
    assert not any("unmarked_reason" in error for error in validate(draft, config, strict=True))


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


def test_page_only_locations_survive_findings_and_supplier_results():
    rule = {"id": "R", "name": "Receipt", "check": "visual", "severity": "error",
            "document_scope": "supplier_invoice"}
    suppliers = [{"fields": {}, "visual": {"R": {"verdict": "fail", "reason": "Missing signature",
                                                   "page": 2, "unmarked_reason": "Scanned page"}}}]
    result = apply_supplier_rules([apply_rule(rule, {}, {}, {})], [rule],
                                  {"supplier_invoices": suppliers}, {}, apply_rule)[0]
    assert result["evidence"] == {"page": 2, "unmarked_reason": "Scanned page"}
    assert result["supplier_results"][0]["evidence"]["page"] == 2
    no_location = apply_rule(rule, {"visual": {"R": {"verdict": "unclear", "reason": "Hard to read",
                                                      "unmarked_reason": "No location found"}}}, {}, {})
    assert no_location["evidence"] == {"unmarked_reason": "No location found"}
    assert consistency_findings({"consistency_findings": [{"description": "Mismatch", "page": 3}]})[0]["evidence"] == {"page": 3}
    assert validate_bundle({"supplier_invoices": [{"fields": {"vendor_name": {"status": "found", "page": -1}}}]}, {"vendor_name"}, strict=True)


def test_supplier_evidence_correction_and_removal_do_not_mutate_assistant_reading():
    from bundles import final_supplier_invoices
    from checks import reviewed_findings
    from marks import marks_for

    source = {"supplier_invoices": [{"fields": {"vendor_name": {"status": "found", "value": "A", "page": 1, "box": [0.1, 0.1, 0.2, 0.2]}}}],
              "review": {"evidence": {"supplier_fields": {"0": {"vendor_name": {"page": None, "box": None}}},
                                        "rules": {"R": {"page": None, "box": None}}}}}
    assert final_supplier_invoices(source)[0]["fields"]["vendor_name"]["box"] is None
    assert source["supplier_invoices"][0]["fields"]["vendor_name"]["box"] == [0.1, 0.1, 0.2, 0.2]
    finding = {"rule_id": "R", "name": "Rule", "outcome": "failed", "message": "", "evidence": {"page": 1, "box": [0.1, 0.1, 0.2, 0.2]},
               "supplier_results": [{"outcome": "failed", "evidence": {"page": 1, "box": [0.1, 0.1, 0.2, 0.2]}}]}
    reviewed = reviewed_findings(source, [finding])
    assert reviewed[0]["evidence"]["box"] is None
    assert marks_for(source | {"rule_results": reviewed}) == []


def test_supplier_rule_uses_first_location_if_worst_has_no_location():
    rule = {"id": "R", "name": "Receipt", "check": "visual", "severity": "error",
            "document_scope": "supplier_invoice"}
    suppliers = [{"fields": {}, "visual": {"R": {"verdict": "pass", "reason": "Signed", "page": 2}}},
                 {"fields": {}, "visual": {"R": {"verdict": "fail", "reason": "Not signed"}}}]
    finding = apply_supplier_rules([apply_rule(rule, {}, {}, {})], [rule],
                                   {"supplier_invoices": suppliers}, {}, apply_rule)[0]
    assert finding["outcome"] == "failed"
    assert finding["evidence"] == {"page": 2}


def test_supplier_finding_marks_have_rule_ids():
    from marks import marks_for
    result = {"rule_results": [{"rule_id": "R", "name": "Rule", "outcome": "failed", "evidence": None,
                                "supplier_results": [{"outcome": "failed", "evidence": {"page": 1, "box": [0.1, 0.1, 0.2, 0.2]}}]}]}
    assert marks_for(result)[0]["rule_id"] == "R"


def test_moving_supplier_rule_mark_does_not_keep_stale_supplier_mark():
    from checks import reviewed_findings
    from marks import marks_for
    old = {"page": 1, "box": [0.1, 0.1, 0.2, 0.2]}
    moved = {"page": 1, "box": [0.5, 0.5, 0.7, 0.7]}
    result = {"review": {"evidence": {"rules": {"R": moved}}}}
    finding = {"rule_id": "R", "name": "Rule", "outcome": "failed", "message": "", "evidence": old,
               "supplier_results": [{"outcome": "failed", "evidence": old}]}
    marked = marks_for(result | {"rule_results": reviewed_findings(result, [finding])})
    assert len(marked) == 1
    assert marked[0]["rule_id"] == "R" and marked[0]["box"] == moved["box"]


def test_rule_evidence_override_preserves_other_supplier_marks():
    from checks import reviewed_findings
    from marks import marks_for

    original = {"page": 1, "box": [0.1, 0.1, 0.2, 0.2]}
    other = {"page": 2, "box": [0.2, 0.2, 0.4, 0.4]}
    moved = {"page": 1, "box": [0.5, 0.5, 0.7, 0.7]}
    finding = {"rule_id": "R", "name": "Rule", "outcome": "failed", "message": "", "evidence": original,
               "supplier_results": [{"outcome": "failed", "evidence": original},
                                    {"outcome": "failed", "evidence": other}]}
    result = {"review": {"evidence": {"rules": {"R": moved}}}}
    marks = marks_for(result | {"rule_results": reviewed_findings(result, [finding])})
    assert [(mark["page"], mark["box"]) for mark in marks] == [(1, moved["box"]), (2, other["box"])]
    result["review"]["evidence"]["rules"]["R"] = {"page": None, "box": None}
    marks = marks_for(result | {"rule_results": reviewed_findings(result, [finding])})
    assert [(mark["page"], mark["box"]) for mark in marks] == [(2, other["box"])]


def test_scanned_multipage_rotated_pdf_marks_follow_rendered_coordinates(tmp_path, monkeypatch):
    import pypdfium2
    from PIL import Image
    import common
    import marks
    import pages

    monkeypatch.setattr(common, "PROJECTS", tmp_path / "projects")
    monkeypatch.setattr(pages, "detect_orientation", lambda image: {"status": "not_assessed"})
    root = common.PROJECTS / "demo"
    (root / "invoices").mkdir(parents=True)
    for filename, value in (("project.json", {"name": "Demo"}), ("invoice_types.json", [{"id": "DOC"}]),
                            ("fields.json", [{"id": "A", "type_id": "DOC", "name": "a"},
                                             {"id": "B", "type_id": "DOC", "name": "b"}]),
                            ("rules.json", [])):
        common.save_json(root / filename, value)
    raw = root / "invoices" / "original.pdf"
    images = [Image.new("RGB", (120, 200), "white") for _ in range(3)]
    images[0].save(raw, save_all=True, append_images=images[1:])
    doc = pypdfium2.PdfDocument(raw)
    page = doc[1]
    page.set_rotation(90)
    page.close()
    doc.save(root / "invoices" / "receipt.pdf")
    doc.close()
    raw.unlink()
    import pytest
    import results
    results._require_evidence_pages(root / "invoices" / "receipt.pdf", [{"page": 3}])
    with pytest.raises(common.WorkspaceError, match="outside this document"):
        results._require_evidence_pages(root / "invoices" / "receipt.pdf", [{"page": 4}])
    result = {"type_id": "DOC", "fields": {"a": {"status": "found", "value": "X", "page": 2, "box": [0.2, 0.3, 0.4, 0.5]},
                                          "b": {"status": "found", "value": "Y", "page": 3, "unmarked_reason": "Scanned page"}},
              "rule_results": []}
    rendered = marks.draw("demo", "receipt", result=result)
    assert len(rendered["pages"]) == 3
    assert [(mark["label"], mark["page"]) for mark in rendered["marks"]] == [("a", 2)]
    marked = Image.open(rendered["pages"][1]).convert("RGB")
    assert marked.width > marked.height  # PDF's second page is rotated 90 degrees.
    left = int(0.2 * marked.width)
    top = int(0.3 * marked.height)
    assert marked.getpixel((left, top)) == marks.COLORS["field"]
    assert Image.open(rendered["pages"][2]).convert("RGB").getpixel((left, top)) == (255, 255, 255)

    # A separate PDF has actual extractable text rather than a scanned image.
    stream = b"BT /F1 14 Tf 20 100 Td (Invoice total) Tj ET"
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
               b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream"]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(f"{index} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        pdf.extend(f"{offset:010d} 00000 n \n".encode())
    pdf.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    text_pdf = root / "invoices" / "text.pdf"
    text_pdf.write_bytes(pdf)
    text_doc = pypdfium2.PdfDocument(text_pdf)
    assert "Invoice total" in text_doc[0].get_textpage().get_text_range()
    text_doc.close()
    text_result = {"type_id": "DOC", "fields": {"a": {"status": "found", "value": "Invoice total", "page": 1,
                                                         "box": [0.1, 0.4, 0.6, 0.6]}}, "rule_results": []}
    text_mark = marks.draw("demo", "text", result=text_result)
    image = Image.open(text_mark["pages"][0]).convert("RGB")
    assert image.getpixel((int(0.1 * image.width), int(0.4 * image.height))) == marks.COLORS["field"]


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
    result = {"type_id": "DOC",
              "fields": {"vendor_tax_id": reading("ABC"),
                         "expense_description": reading(None, "not_found"),
                         "payment_date": reading(None, "not_found"),
                         "payment_method": reading(None, "not_found")},
              "supplier_invoices": [
                  {"page": 1, "fields": {"vendor_tax_id": reading("ABC")}},
                  {"page": 1, "fields": {"vendor_tax_id": reading(None, "not_found")}},
              ],
              "consistency_findings": [{"description": "Invoice totals differ."}]}
    results.save("demo", "receipt", result, intent="initial")
    detail = results.detail_state("demo", "receipt")
    assert detail["result"]["status"] == "fails rules"
    saved = results.save_review("demo", "receipt", {
        "status": "confirmed", "revision": detail["revision"],
        "supplier_fields": {"1": {"vendor_tax_id": "XYZ"}},
        "evidence": {"supplier_fields": {"1": {"vendor_tax_id": {"page": 1, "box": [0.1, 0.1, 0.2, 0.2]}}}},
    })
    assert saved["rule_results"][0]["outcome"] == "passed"
    assert saved["review"]["supplier_fields"]["1"]["vendor_tax_id"] == "XYZ"
    from bundles import final_supplier_invoices
    assert final_supplier_invoices(saved)[1]["fields"]["vendor_tax_id"]["box"] == [0.1, 0.1, 0.2, 0.2]
    assert saved["ai_original"]["supplier_invoices"][1]["fields"]["vendor_tax_id"].get("box") is None
    detail = results.detail_state("demo", "receipt")
    saved = results.save_review("demo", "receipt", {
        "status": "confirmed", "revision": detail["revision"],
        "supplier_fields": {"1": {"vendor_tax_id": "XYZ"}},
        "evidence": {"supplier_fields": {"1": {"vendor_tax_id": {"page": None, "box": None}}}},
    })
    assert final_supplier_invoices(saved)[1]["fields"]["vendor_tax_id"]["box"] is None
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
    unread = apply_supplier_rules([original], [rule | {"document_scope": "supplier_invoice"}], result, {}, apply_rule)[0]
    assert unread["outcome"] == "unclear"
    assert "not checked" in unread["message"].lower()
    result["supplier_invoices"][1]["fields"]["vendor_tax_id"] = reading(None, "not_found")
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
    unread = apply_supplier_rules([baseline], [rule], draft, {}, apply_rule)[0]
    assert unread["outcome"] == "unclear"
    assert "not checked" in unread["message"].lower()
    draft["supplier_invoices"][1]["fields"]["custom_reference"] = reading(None, "not_found")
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
