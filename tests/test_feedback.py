"""Acceptance tests for the feedback export (issue #12, tasks 1 and 2).

All data here is invented: no real suppliers, people, amounts or invoices.
The feedback module is imported inside each test so that a missing or broken
module fails the tests one by one instead of the whole file at collection.
"""

import json
import os
import re
import subprocess
import sys
import threading
from datetime import date, datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "app")]

import common  # noqa: E402
import proposals  # noqa: E402
import results  # noqa: E402


def fb():
    import feedback
    return feedback


FORMAT = "invoice-workspace-feedback/1"
SETUP_FORMAT = "invoice-workspace-setup/1"
TABLE_COLUMNS = {
    "invoices": ["invoice", "type_id", "checked_at", "assistant_check_status", "check_status", "review_status", "reviewed_at",
                 "fields_read", "fields_corrected", "rules_checked", "rules_overridden", "assistant_questions",
                 "assistant_summary"],
    "field_reviews": ["invoice", "type_id", "field_id", "supplier_invoice", "field", "kind", "assistant_status", "corrected",
                      "location_corrected",
                      "correction", "assistant_read_masked", "reviewer_entered_masked", "assistant_note"],
    "rule_reviews": ["invoice", "type_id", "rule_id", "rule", "scope", "supplier_invoice", "check_method", "assistant_outcome", "final_outcome", "overridden",
                     "assistant_message", "reviewer_reason"],
    "rules": ["rule_id", "type_id", "type_ids", "rule", "status", "enabled", "proposed_by", "source"],
    "learnings": ["learning_id", "type_id", "text", "active", "created"],
    "proposals": ["proposal_id", "kind", "target", "target_name", "changed", "before", "after", "staff_edited_to",
                  "reason", "status", "proposed_by", "created", "decided_at", "evidence_count", "basis_recorded"],
    "proposal_basis": ["proposal_id", "invoice", "item", "supplier_invoice", "item_id", "item_name", "about_target", "correction",
                       "assistant_read_masked", "reviewer_entered_masked", "assistant_outcome", "reviewer_outcome",
                       "assistant_note", "reviewer_reason"],
    "history": ["at", "who", "action", "invoice", "item", "before", "after"],
}
CLASSES = {"not read", "not corrected", "filled in", "cleared", "format only", "amount differs", "date differs", "text differs"}
SCALARS = (str, int, float, bool, type(None))

INV1, INV2, INV3, INV4 = "factura-ejemplo-1", "factura-ejemplo-2", "factura-ejemplo-3", "factura-ejemplo-4"
REVIEWER = "Ana Ejemplo"
# Every value the assistant read or the reviewer entered in the scenario; none may leave the computer.
RAW_VALUES = [
    "Proveedor Ejemplo SL", "FE-2025-0417", "17/03/2025", "4.321,50", "Luis Muestra",          # INV1 read
    "Proveedor Ejemplar SA", "18/03/2025", "5.432,75", "Luisa Muestra",                         # INV1 entered
    "PROVEEDOR EJEMPLO S.L.", "FE-2025-0533", "9.876,00", "Marta Muestra",                      # INV2 read
    "02/04/2025",                                                                                # INV2 entered
    "Suministros Prueba SA", "FE-2025-0688", "21/05/2025", "3.210,40", "Pedro Prueba",         # INV3 read
    "7.777,70",                                                                                  # INV3 draft
]
NOTE_INV1 = f"Total partly hidden, see {INV1} page 1"
STAMP_MESSAGE = "No funding stamp visible."
OVERRIDE_REASON = f"The stamp is on the second page of {INV1}.png"
TIP = f"Check the stamp position as in {INV1}"
P1_REASON = f"Reviewers corrected the total on {INV1}"


# -- setup helpers --------------------------------------------------------------

@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.delenv("INVOICE_PROJECT", raising=False)
    monkeypatch.setattr(common, "PROJECTS", tmp_path / "projects")
    monkeypatch.setattr(common, "WORKSPACE_FILE", tmp_path / "workspace.json")
    return tmp_path


def make_project(slug, name="Proyecto Ejemplo", *, empty=False):
    base = common.PROJECTS / slug
    (base / "invoices").mkdir(parents=True)
    common.save_json(base / "project.json", {"name": name, "period_start": "2025-01-01", "period_end": "2025-12-31",
                                             "notes": "Period 2025."})
    common.save_json(base / "invoice_types.json", [{"id": "GASTO", "name": "Expense", "enabled": True},
                                                   {"id": "VIAJE", "name": "Travel", "enabled": True}])
    common.save_json(base / "fields.json", [
        {"id": "F_SUP", "type_id": "GASTO", "name": "supplier", "label": "Supplier", "kind": "text"},
        {"id": "F_NUM", "type_id": "GASTO", "name": "invoice_number", "label": "Invoice number", "kind": "text"},
        {"id": "F_DATE", "type_id": "GASTO", "name": "invoice_date", "label": "Invoice date", "kind": "date"},
        {"id": "F_AMT", "type_id": "GASTO", "name": "total_amount", "label": "Total amount", "kind": "amount"},
        {"id": "F_PAYEE", "type_id": "GASTO", "name": "payee", "label": "Payee"},
    ])
    if empty:
        common.save_json(base / "rules.json", [])
        common.save_json(base / "learnings.json", [])
        return slug
    common.save_json(base / "rules.json", [
        {"id": "R1", "type_id": "GASTO", "name": "Total present", "check": "required", "field": "total_amount",
         "severity": "error", "status": "confirmed", "enabled": True, "source": "Guide, page 3"},
        {"id": "R2", "type_id": "GASTO", "name": "Date in period", "check": "date_in_period",
         "field": "invoice_date", "severity": "error", "status": "confirmed", "enabled": True,
         "source": "Guide, page 4"},
        {"id": "R3", "type_id": "GASTO", "name": "Stamp present", "check": "visual", "severity": "error",
         "status": "confirmed", "enabled": True, "source": "Guide, page 5"},
    ])
    common.save_json(base / "learnings.json", [
        {"id": "L001", "type_id": "GASTO", "text": "The total is usually at the bottom right.",
         "created": "2025-05-01T10:00:00+00:00", "active": True},
        {"id": "L002", "type_id": "GASTO", "text": "Old tip no longer used.",
         "created": "2025-05-02T10:00:00+00:00", "active": False},
        {"id": "L003", "type_id": "VIAJE", "text": "Tickets show the date near the top.",
         "created": "2025-05-03T10:00:00+00:00", "active": True},
    ])
    for invoice in (INV1, INV2, INV3, INV4):
        Image.new("RGB", (300, 400), "white").save(base / "invoices" / f"{invoice}.png")
    return slug


def reading(supplier, number, day, amount, payee, *, stamp="pass", stamp_reason="Funding stamp seen.",
            amount_note=None):
    def found(value):
        return {"value": value, "status": "found", "unmarked_reason": "Synthetic reading"} if value is not None else {"value": None, "status": "not_found"}
    amount_field = found(amount) | ({"note": amount_note} if amount_note else {})
    return {"type_id": "GASTO",
            "fields": {"supplier": found(supplier), "invoice_number": found(number), "invoice_date": found(day),
                       "total_amount": amount_field, "payee": found(payee),
                       "expense_description": found(None), "payment_date": found(None),
                       "payment_method": found(None)},
            "visual": {"R3": {"verdict": stamp, "reason": stamp_reason, "unmarked_reason": "Synthetic reading"}},
            "questions": [], "summary": "Expense receipt."}


def review(slug, invoice, fields, status="confirmed", rules=None, reasons=None, tip=None):
    body = {"revision": results.detail_state(slug, invoice)["revision"], "status": status, "fields": fields,
            "rules": rules or {}, "rule_reasons": reasons or {}, "by": REVIEWER}
    if tip:
        body["learning"] = tip
    return results.save_review(slug, invoice, body)


INV1_FIELDS = {"supplier": "Proveedor Ejemplar SA", "invoice_date": "18/03/2025", "total_amount": "5.432,75",
               "payee": "Luisa Muestra"}


def scenario(slug="demo", name="Proyecto Ejemplo"):
    """Three checked invoices (two confirmed, one draft), one unchecked, setup edits and two proposals."""
    make_project(slug, name)
    results.save(slug, INV1, reading("Proveedor Ejemplo SL", "FE-2025-0417", "17/03/2025", "4.321,50",
                                     "Luis Muestra", stamp="fail", stamp_reason=STAMP_MESSAGE,
                                     amount_note=NOTE_INV1))
    results.save(slug, INV2, reading("PROVEEDOR EJEMPLO S.L.", "FE-2025-0533", None, "9.876,00", "Marta Muestra"))
    results.save(slug, INV3, reading("Suministros Prueba SA", "FE-2025-0688", "21/05/2025", "3.210,40",
                                     "Pedro Prueba"))
    review(slug, INV1, dict(INV1_FIELDS), rules={"R3": "passed"}, reasons={"R3": OVERRIDE_REASON}, tip=TIP)
    review(slug, INV2, {"supplier": "Proveedor Ejemplo SL", "invoice_date": "02/04/2025", "total_amount": ""})
    review(slug, INV3, {"total_amount": "7.777,70"}, status="draft")

    # Setup edits, logged the way the workspace page logs them.
    base = common.project_dir(slug)
    rules_before = common.load_json(base / "rules.json")
    rules_after = [dict(r) for r in rules_before]
    rules_after[2]["name"] = "Funding stamp visible"
    common.save_json(base / "rules.json", rules_after)
    common.log(slug, REVIEWER, "rules edited", common.describe_changes(rules_before, rules_after))
    details_before = common.load_json(base / "project.json")
    details_after = details_before | {"notes": "Period 2025. Partner budget agreed in March."}
    common.save_json(base / "project.json", details_after)
    common.log(slug, REVIEWER, "project edited", common.describe_changes(details_before, details_after))

    p1, = proposals.propose(slug, [{"kind": "field", "target": "F_AMT",
                                    "changes": {"hint": "Read the total at the bottom right."},
                                    "reason": P1_REASON, "evidence": [INV1]}])
    p2, = proposals.propose(slug, [{"kind": "rule", "target": "R3",
                                    "changes": {"hint": "Look for the funding stamp.",
                                                "description": "A funding stamp is on the invoice."},
                                    "reason": "Stamps were judged wrongly.", "evidence": [INV1, INV2]}])
    proposals.decide(slug, p1, approve=True, who=REVIEWER, edits={"hint": "Read the total in the last line."})
    return {"slug": slug, "p1": p1, "p2": p2}


def stored_proposals(slug):
    return {p["id"]: p for p in common.load_json(proposals.path(slug), [])}


def feedback_id(slug, kind, value):
    return fb()._Codes(slug).identifier(kind, value)


def rows(document, table, **match):
    kinds = {"type_id": "type", "field_id": "field", "rule_id": "rule",
             "proposal_id": "proposal", "learning_id": "tip"}
    def matches(row, key, value):
        kind = kinds.get(key)
        if key == "item_id":
            kind = "field" if row.get("item") == "field" else "rule"
        if not kind or value is None:
            return row.get(key) == value
        return any(row.get(key) == feedback_id(path.name, kind, value)
                   for path in common.PROJECTS.iterdir() if path.is_dir())
    return [r for r in document["tables"][table] if all(matches(r, k, v) for k, v in match.items())]


def one(document, table, **match):
    found = rows(document, table, **match)
    assert len(found) == 1, (table, match, found)
    return found[0]


def file_bytes(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


# -- 1. document shape ----------------------------------------------------------

def test_document_has_format_eight_tables_and_flat_rows(ws):
    feedback = fb()
    slug = scenario()["slug"]
    document = feedback.build(slug)
    assert document["format"] == FORMAT
    assert isinstance(document["exported_at"], str) and document["exported_at"]
    assert document["project"] is None
    assert set(document["tables"]) == set(TABLE_COLUMNS)
    assert set(TABLE_COLUMNS) <= set(document["about"])
    assert set(document["about"]) <= set(TABLE_COLUMNS) | {"masking"}
    assert all(isinstance(text, str) and text.strip() for text in document["about"].values())
    for table, columns in TABLE_COLUMNS.items():
        assert isinstance(document["tables"][table], list)
        assert document["tables"][table], f"scenario should fill {table}"
        for row in document["tables"][table]:
            assert isinstance(row, dict)
            assert sorted(row) == sorted(columns), (table, sorted(row))
            for key, value in row.items():
                assert isinstance(value, SCALARS) or (table == "rules" and key == "type_ids" and isinstance(value, list) and all(isinstance(v, str) for v in value)), (table, key, value)
    assert json.loads(json.dumps(document)) == document


def test_build_does_not_log(ws):
    feedback = fb()
    slug = scenario()["slug"]
    before = (common.project_dir(slug) / "history.jsonl").read_bytes()
    feedback.build(slug)
    assert (common.project_dir(slug) / "history.jsonl").read_bytes() == before


# -- 2. masking -------------------------------------------------------------------

def test_export_leaves_out_ids_file_names_values_and_names(ws):
    feedback = fb()
    slug = scenario()["slug"]
    _, data = feedback.export(slug)
    text = data.decode("utf-8")
    document = json.loads(text)
    for invoice in (INV1, INV2, INV3, INV4):
        assert invoice not in text
        assert f"{invoice}.png" not in text
    for value in RAW_VALUES:
        assert value not in text, value
    assert REVIEWER not in text
    for field_id in ("F_SUP", "F_NUM", "F_DATE", "F_AMT", "F_PAYEE"):
        assert feedback_id(slug, "field", field_id) in {r["field_id"] for r in document["tables"]["field_reviews"]}
    assert {"text differs", "amount differs", "date differs", "format only", "filled in", "cleared",
            "not corrected"} <= {r["correction"] for r in document["tables"]["field_reviews"]}
    for invoice in (INV1, INV2, INV3):
        assert feedback.invoice_code(slug, invoice) in text


def test_masked_shapes_and_classes_in_field_reviews(ws):
    feedback = fb()
    slug = scenario()["slug"]
    document = feedback.build(slug)
    c1, c2, c3 = (feedback.invoice_code(slug, i) for i in (INV1, INV2, INV3))

    def field(code, field_id):
        return one(document, "field_reviews", invoice=code, field_id=field_id)

    supplier = field(c1, "F_SUP")
    assert (supplier["kind"], supplier["corrected"], supplier["correction"]) == ("text", True, "text differs")
    assert supplier["assistant_read_masked"] is None and supplier["reviewer_entered_masked"] is None
    assert supplier["field"] is None and supplier["type_id"] == feedback_id(slug, "type", "GASTO")
    assert supplier["assistant_status"] == "found"
    number = field(c1, "F_NUM")
    assert (number["corrected"], number["correction"]) == (False, "not corrected")
    assert number["assistant_read_masked"] == "AA-9999-9999" and number["reviewer_entered_masked"] is None
    day = field(c1, "F_DATE")
    assert (day["kind"], day["correction"]) == ("date", "date differs")
    assert day["assistant_read_masked"] == "99/99/9999" == day["reviewer_entered_masked"]
    amount = field(c1, "F_AMT")
    assert (amount["kind"], amount["corrected"], amount["correction"]) == ("amount", True, "amount differs")
    assert amount["assistant_read_masked"] == "9.999,99" == amount["reviewer_entered_masked"]
    payee = field(c1, "F_PAYEE")
    assert payee["kind"] == "text"  # kind missing in fields.json -> text
    assert (payee["correction"], payee["assistant_read_masked"], payee["reviewer_entered_masked"]) == \
        ("text differs", None, None)

    assert field(c2, "F_SUP")["correction"] == "format only"
    assert field(c2, "F_SUP")["corrected"] is True
    filled = field(c2, "F_DATE")
    assert (filled["correction"], filled["assistant_status"]) == ("filled in", "not_found")
    assert filled["assistant_read_masked"] is None and filled["reviewer_entered_masked"] == "99/99/9999"
    cleared = field(c2, "F_AMT")
    assert (cleared["correction"], cleared["assistant_read_masked"], cleared["reviewer_entered_masked"]) == \
        ("cleared", "9.999,99", None)
    assert field(c2, "F_NUM")["correction"] == "not corrected"
    assert field(c2, "F_PAYEE")["correction"] == "not corrected"
    # Only confirmed reviews are described field by field.
    assert rows(document, "field_reviews", invoice=c3) == []
    assert rows(document, "rule_reviews", invoice=c3) == []
    for row in document["tables"]["field_reviews"]:
        assert row["correction"] in CLASSES
        assert row["corrected"] is (row["correction"] not in ("not corrected", "not read"))


# -- 3. texts kept as written, ids replaced by codes ------------------------------

def test_free_form_text_is_omitted_but_counts_and_outcomes_remain(ws):
    feedback = fb()
    ids = scenario()
    slug = ids["slug"]
    document = feedback.build(slug)
    c1 = feedback.invoice_code(slug, INV1)

    amount = one(document, "field_reviews", invoice=c1, field_id="F_AMT")
    assert amount["assistant_note"] is None
    stamp = one(document, "rule_reviews", invoice=c1, rule_id="R3")
    assert stamp["assistant_message"] is None and stamp["reviewer_reason"] is None
    assert stamp["final_outcome"] == "passed"
    assert all(tip["text"] is None for tip in document["tables"]["learnings"])
    assert one(document, "proposals", proposal_id=ids["p1"])["reason"] is None


# -- 4. mask_value and classify ----------------------------------------------------

@pytest.mark.parametrize("value, expected", [
    ("30.000", "99.999"),
    ("B-12345678", "A-99999999"),
    ("Ana Ejemplo", None),
    ("Proveedor Ejemplo SL", None),
    (None, None),
    ("", None),
    ("2025-03-05", "9999-99-99"),
    ("05/03/2025", "99/99/9999"),
    ("fe-1", "aa-9"),
    ("Calle Ejemplo 12", "Aaaaa Aaaaaaa 99"),
    ("1" * 50, "9" * 40),
])
def test_mask_value(value, expected):
    assert fb().mask_value(value) == expected


@pytest.mark.parametrize("kind, assistant, reviewer, expected", [
    ("amount", "30.000", "30000", "format only"),
    ("amount", "1.234,56", "1234.56", "format only"),
    ("date", "05/03/2025", "2025-03-05", "format only"),
    ("text", "Proveedor Ejemplo SL", "PROVEEDOR EJEMPLO S.L.", "format only"),
    ("text", "Ana Ejemplo", "  ana   ejemplo ", "format only"),
    ("text", "Árbol Ejemplo", "arbol ejemplo", "format only"),
    (None, "Proveedor Ejemplo SL", "proveedor ejemplo sl", "format only"),
    ("amount", "100", "125", "amount differs"),
    ("date", "05/03/2025", "06/03/2025", "date differs"),
    ("text", "Proveedor Ejemplo SL", "Proveedor Ejemplar SA", "text differs"),
    (None, "Proveedor Ejemplo SL", "Otro Proveedor SA", "text differs"),
    ("amount", None, "100", "filled in"),
    ("date", "", "05/03/2025", "filled in"),
    ("text", "Proveedor Ejemplo SL", "", "cleared"),
    ("amount", "100", "", "cleared"),
    ("amount", "100", None, "not corrected"),
    ("text", None, None, "not corrected"),
])
def test_classify(kind, assistant, reviewer, expected):
    assert fb().classify(kind, assistant, reviewer) == expected


# -- 5. invoice codes and the secret ----------------------------------------------

def test_invoice_code_is_stable_per_project_and_maps_back(ws):
    feedback = fb()
    scenario("demo", "Proyecto Ejemplo")
    scenario("otro", "Otro Proyecto")
    code = feedback.invoice_code("demo", INV1)
    assert re.fullmatch(r"inv-[0-9a-f]{8}", code)
    assert feedback.invoice_code("demo", INV1) == code
    assert feedback.invoice_code("demo", INV2) != code
    assert feedback.invoice_code("otro", INV1) != code
    first = feedback.build("demo")
    second = feedback.build("demo")
    codes = lambda doc: sorted(r["invoice"] for r in doc["tables"]["invoices"])  # noqa: E731
    assert codes(first) == codes(second)
    assert code in codes(first)
    assert feedback.lookup("demo", code) == INV1
    assert feedback.lookup("demo", feedback.invoice_code("demo", INV3)) == INV3
    assert feedback.lookup("demo", "inv-00000000") is None


def test_secret_never_leaves_in_feedback_or_setup(ws):
    import project as project_tool
    feedback = fb()
    slug = scenario()["slug"]
    _, data = feedback.export(slug)
    key_file = common.project_dir(slug) / "feedback-key"
    assert key_file.is_file()
    secret = key_file.read_text(encoding="utf-8").strip()
    assert secret
    assert secret not in data.decode("utf-8")
    setup = project_tool.export_setup(slug)
    setup_text = json.dumps(setup, ensure_ascii=False)
    assert secret not in setup_text
    assert "feedback" not in setup_text.lower()
    assert setup["format"] == SETUP_FORMAT
    assert set(setup) == {"format", "exported_at", "project", "invoice_types", "fields", "rules", "learnings",
                          "exports"}


# -- 6. review counts and outcomes ------------------------------------------------

def test_rule_reviews_and_invoice_counts(ws):
    feedback = fb()
    slug = scenario()["slug"]
    document = feedback.build(slug)
    c1, c2, c3, c4 = (feedback.invoice_code(slug, i) for i in (INV1, INV2, INV3, INV4))

    def rule(code, rule_id):
        return one(document, "rule_reviews", invoice=code, rule_id=rule_id)

    for rule_id in ("R1", "R2"):
        row = rule(c1, rule_id)
        assert (row["assistant_outcome"], row["final_outcome"], row["overridden"]) == ("passed", "passed", False)
    stamp = rule(c1, "R3")
    assert (stamp["assistant_outcome"], stamp["final_outcome"], stamp["overridden"]) == ("failed", "passed", True)
    assert stamp["type_id"] == feedback_id(slug, "type", "GASTO")
    # INV2: clearing the total makes the rule fail without the reviewer overriding it.
    total = rule(c2, "R1")
    assert (total["assistant_outcome"], total["final_outcome"], total["overridden"]) == ("passed", "failed", False)
    assert rule(c2, "R3")["overridden"] is False
    assert len(rows(document, "rule_reviews", invoice=c1)) == 3
    assert len(rows(document, "rule_reviews", invoice=c2)) == 3

    invoices = {r["invoice"]: r for r in document["tables"]["invoices"]}
    assert set(invoices) == {c1, c2, c3}  # the unchecked invoice has no row
    assert c4 not in invoices
    assert (invoices[c1]["fields_corrected"], invoices[c1]["rules_overridden"]) == (4, 1)
    assert (invoices[c2]["fields_corrected"], invoices[c2]["rules_overridden"]) == (3, 0)
    assert invoices[c1]["review_status"] == "confirmed" and invoices[c2]["review_status"] == "confirmed"
    assert invoices[c3]["review_status"] == "draft"
    assert invoices[c1]["check_status"] == "passes"
    assert invoices[c2]["check_status"] == "fails rules"
    for row in invoices.values():
        assert row["type_id"] == feedback_id(slug, "type", "GASTO")
        assert row["rules_checked"] == 3
        assert isinstance(row["fields_read"], int) and not isinstance(row["fields_read"], bool)
        assert isinstance(row["checked_at"], str)
    assert isinstance(invoices[c1]["reviewed_at"], str)

    corrected = [r for r in document["tables"]["field_reviews"] if r["corrected"]]
    assert len(corrected) == 7
    assert sum(r["overridden"] for r in document["tables"]["rule_reviews"]) == 1


# -- 7. history -------------------------------------------------------------------

def test_history_rows_keep_setup_changes_and_hide_invoice_details(ws):
    feedback = fb()
    slug = scenario()["slug"]
    document = feedback.build(slug)
    history = document["tables"]["history"]
    codes = {feedback.invoice_code(slug, i) for i in (INV1, INV2, INV3, INV4)}
    assert {r["who"] for r in history} == {"staff", "assistant"}

    rule_edit = [r for r in history if r["action"] == "rules edited"]
    assert rule_edit and all(r["before"] is None and r["after"] is None for r in rule_edit)
    assert all(r["who"] == "staff" for r in rule_edit)
    project_edit = [r for r in history if r["action"] == "project edited"]
    assert project_edit and all(r["before"] is None and r["after"] is None for r in project_edit)
    approved = [r for r in history if r["action"] == "proposal approved"]
    assert approved and all(r["before"] is None and r["after"] is None for r in approved)

    invoice_rows = [r for r in history if r["action"] in ("invoice checked", "review saved")]
    assert len([r for r in invoice_rows if r["action"] == "invoice checked"]) == 3
    assert len([r for r in invoice_rows if r["action"] == "review saved"]) == 3
    for row in invoice_rows:
        assert row["before"] is None and row["after"] is None
        assert row["invoice"] in codes
    assert all(r["who"] == "staff" for r in invoice_rows if r["action"] == "review saved")
    assert all(r["who"] == "assistant" for r in invoice_rows if r["action"] == "invoice checked")
    for row in history:
        assert row["invoice"] is None or row["invoice"] in codes


# -- 8. export logs once, names the file, changes nothing else ---------------------

def test_export_logs_counts_and_leaves_files_alone(ws):
    feedback = fb()
    slug = scenario()["slug"]
    base = common.project_dir(slug)
    feedback.build(slug)  # may create the key file; nothing else must change afterwards
    results_before = file_bytes(base / "results")
    proposals_before = (base / "proposals.json").read_bytes()
    learnings_before = (base / "learnings.json").read_bytes()
    history_before = (base / "history.jsonl").read_bytes()

    filename, data = feedback.export(slug)

    match = re.fullmatch(r"review-feedback-(\d{8})\.json", filename)
    assert match
    assert match.group(1) in {date.today().strftime("%Y%m%d"), datetime.now(timezone.utc).strftime("%Y%m%d")}
    assert isinstance(data, bytes)
    assert json.loads(data.decode("utf-8"))["format"] == FORMAT
    assert file_bytes(base / "results") == results_before
    assert (base / "proposals.json").read_bytes() == proposals_before
    assert (base / "learnings.json").read_bytes() == learnings_before
    history_after = (base / "history.jsonl").read_bytes()
    assert history_after.startswith(history_before)
    added = history_after[len(history_before):].decode("utf-8").splitlines()
    assert len(added) == 1
    entry = json.loads(added[0])
    assert entry["action"] == "feedback exported"
    assert entry["detail"]
    assert all(isinstance(v, int) and not isinstance(v, bool) for v in entry["detail"].values()), entry["detail"]


# -- 9. summary --------------------------------------------------------------------

def test_summary_counts(ws):
    feedback = fb()
    slug = scenario()["slug"]
    summary = feedback.summary(slug)
    keys = {"reviewed_invoices", "corrected_fields", "overridden_rules", "learnings", "proposals",
            "approved_proposals"}
    assert keys <= set(summary)
    assert all(isinstance(summary[k], int) and not isinstance(summary[k], bool) for k in keys)
    assert summary["reviewed_invoices"] == 2
    assert summary["corrected_fields"] == 7
    assert summary["overridden_rules"] == 1
    assert summary["proposals"] == 2
    assert summary["approved_proposals"] == 1
    document = feedback.build(slug)
    assert len(document["tables"]["learnings"]) == 4  # every tip, active or not
    assert summary["learnings"] == len(document["tables"]["learnings"])


# -- 10. proposal snapshot -----------------------------------------------------------

def test_proposal_keeps_the_corrections_it_was_based_on(ws):
    feedback = fb()
    ids = scenario()
    slug = ids["slug"]
    p1 = stored_proposals(slug)[ids["p1"]]
    basis = p1["basis"]
    assert isinstance(basis["captured_at"], str) and basis["captured_at"]
    amount = [c for c in basis["corrections"] if c.get("invoice") == INV1 and c.get("field_id") == "F_AMT"]
    assert len(amount) == 1
    assert {k: amount[0].get(k) for k in ("invoice", "type_id", "field_id", "field", "assistant_read", "reviewer",
                                          "assistant_note")} == {
        "invoice": INV1, "type_id": "GASTO", "field_id": "F_AMT", "field": "Total amount",
        "assistant_read": "4.321,50", "reviewer": "5.432,75", "assistant_note": NOTE_INV1}
    stamp = [c for c in basis["corrections"] if c.get("rule_id") == "R3"]
    assert len(stamp) == 1
    assert {k: stamp[0].get(k) for k in ("invoice", "type_id", "assistant_outcome", "reviewer_outcome",
                                         "reviewer_reason")} == {
        "invoice": INV1, "type_id": "GASTO", "assistant_outcome": "failed", "reviewer_outcome": "passed",
        "reviewer_reason": OVERRIDE_REASON}
    field_corrections = {c["field_id"] for c in basis["corrections"] if c.get("field_id")}
    assert field_corrections == {"F_SUP", "F_DATE", "F_AMT", "F_PAYEE"}
    assert len(basis["corrections"]) == 5

    learnings = common.load_json(common.project_dir(slug) / "learnings.json")
    active_gasto = {l["id"] for l in learnings if l["type_id"] == "GASTO" and l.get("active", True)}
    assert {l["id"] for l in basis["learnings"]} == active_gasto
    assert "L002" not in active_gasto and "L003" not in active_gasto
    assert all(set(l) >= {"id", "type_id", "text"} for l in basis["learnings"])
    assert TIP in {l["text"] for l in basis["learnings"]}  # unmasked on the computer

    # A later review changes the live corrections but not the snapshot.
    review(slug, INV1, INV1_FIELDS | {"total_amount": "6.543,10"}, rules={"R3": "passed"},
           reasons={"R3": OVERRIDE_REASON})
    assert stored_proposals(slug)[ids["p1"]]["basis"] == basis
    live = [c for c in proposals.corrections(slug)["corrections"]
            if c["invoice"] == INV1 and c.get("field_id") == "F_AMT"]
    assert [c["reviewer"] for c in live] == ["6.543,10"]

    _, data = feedback.export(slug)
    text = data.decode("utf-8")
    assert "5.432,75" not in text and "6.543,10" not in text and "4.321,50" not in text
    document = json.loads(text)
    c1 = feedback.invoice_code(slug, INV1)
    stored = stored_proposals(slug)
    for proposal_id in (ids["p1"], ids["p2"]):
        assert len(rows(document, "proposal_basis", proposal_id=proposal_id)) == \
            len(stored[proposal_id]["basis"]["corrections"])
    field_row = one(document, "proposal_basis", proposal_id=ids["p1"], item="field", item_id="F_AMT")
    assert field_row["invoice"] == c1
    assert field_row["item_name"] is None
    assert field_row["correction"] == "amount differs"
    assert field_row["assistant_read_masked"] == "9.999,99" == field_row["reviewer_entered_masked"]
    rule_row = one(document, "proposal_basis", proposal_id=ids["p1"], item="rule", item_id="R3")
    assert rule_row["invoice"] == c1 and rule_row["correction"] is None
    assert (rule_row["assistant_outcome"], rule_row["reviewer_outcome"]) == ("failed", "passed")
    assert rule_row["reviewer_reason"] is None
    proposal_row = one(document, "proposals", proposal_id=ids["p1"])
    assert proposal_row["basis_recorded"] is True and proposal_row["evidence_count"] == 1


def test_proposal_rows_describe_the_change(ws):
    feedback = fb()
    ids = scenario()
    document = feedback.build(ids["slug"])
    p1 = one(document, "proposals", proposal_id=ids["p1"])
    assert (p1["kind"], p1["target"], p1["target_name"], p1["status"]) == ("field", feedback_id(ids["slug"], "field", "F_AMT"), None, "approved")
    assert p1["changed"] == "hint"
    assert p1["after"] is None and p1["staff_edited_to"] is None
    assert isinstance(p1["decided_at"], str) and p1["proposed_by"] == "assistant"
    p2 = one(document, "proposals", proposal_id=ids["p2"])
    assert {k.strip() for k in p2["changed"].split(",")} == {"hint", "description"}
    assert p2["after"] is None
    assert p2["status"] == "pending" and p2["staff_edited_to"] is None and p2["decided_at"] is None
    assert p2["evidence_count"] == 2 and p2["basis_recorded"] is True
    rules = {r["rule_id"]: r for r in document["tables"]["rules"]}
    assert set(rules) == {feedback_id(ids["slug"], "rule", rule) for rule in ("R1", "R2", "R3")}
    stamp = rules[feedback_id(ids["slug"], "rule", "R3")]
    assert stamp["enabled"] is True and stamp["source"] is None
    assert stamp["status"] == "confirmed" and stamp["type_id"] == feedback_id(ids["slug"], "type", "GASTO")


# -- 11. proposals.py list -------------------------------------------------------------

def test_proposals_list_omits_basis_and_shows_summary(ws, monkeypatch, capsys):
    ids = scenario()
    monkeypatch.setenv("INVOICE_PROJECT", ids["slug"])
    monkeypatch.setattr(sys, "argv", ["proposals.py", "list"])
    assert proposals.main() == 0
    listed = json.loads(capsys.readouterr().out)
    assert [p["id"] for p in listed] == [ids["p2"]]
    entry = listed[0]
    assert "basis" not in entry
    assert isinstance(entry["basis_summary"], str) and entry["basis_summary"].strip()
    assert "8" in entry["basis_summary"] and "2 reviewed invoices" in entry["basis_summary"]
    assert "basis" in stored_proposals(ids["slug"])[ids["p2"]]


# -- 12. approving a proposal with a basis ----------------------------------------------

def test_proposal_with_basis_can_be_approved_with_expected(ws):
    ids = scenario()
    slug = ids["slug"]
    stored = stored_proposals(slug)[ids["p2"]]
    assert "basis" in stored
    decided = proposals.decide(slug, ids["p2"], approve=True, expected=stored)
    assert decided["status"] == "approved"
    rule = next(r for r in common.load_json(common.project_dir(slug) / "rules.json") if r["id"] == "R3")
    assert rule["hint"] == "Look for the funding stamp."
    assert stored_proposals(slug)[ids["p2"]]["basis"] == stored["basis"]


# -- 13. compatibility ------------------------------------------------------------------

def test_old_proposals_without_basis_load_decide_and_export(ws):
    feedback = fb()
    slug = make_project("demo")
    old = [{"id": "C001", "kind": "field", "target": "F_NUM", "target_name": "Invoice number",
            "before": {"hint": None}, "after": {"hint": "Use the number at the top."},
            "reason": "Reviewers expected the top number.", "evidence": [], "status": "pending",
            "proposed_by": "assistant", "created": "2025-05-01T10:00:00"},
           {"id": "C002", "kind": "field", "target": "F_SUP", "target_name": "Supplier",
            "before": {"hint": None}, "after": {"hint": "Use the letterhead."},
            "reason": "Reviewers expected the letterhead.", "evidence": [], "status": "pending",
            "proposed_by": "assistant", "created": "2025-05-01T10:00:00"}]
    common.save_json(proposals.path(slug), old)
    assert [p["id"] for p in proposals.pending(slug)] == ["C001", "C002"]
    proposals.decide(slug, "C001", approve=True, expected=old[0])
    document = feedback.build(slug)
    for proposal_id in ("C001", "C002"):
        row = one(document, "proposals", proposal_id=proposal_id)
        assert row["basis_recorded"] is False
    assert document["tables"]["proposal_basis"] == []
    assert one(document, "proposals", proposal_id="C001")["status"] == "approved"


def test_old_result_files_export_and_stay_identical(ws):
    feedback = fb()
    slug = make_project("demo")
    folder = common.project_dir(slug) / "results"
    legacy_plain = {"invoice": INV1, "type_id": "GASTO", "file": f"{INV1}.png", "checked_at": "2025-04-01T10:00:00",
                    "fields": {"total_amount": {"value": "4.321,50", "status": "found"}},
                    "rule_results": [{"rule_id": "R1", "name": "Total present", "severity": "error",
                                      "outcome": "passed", "message": ""}],
                    "rules_checked": 1, "status": "passes"}
    legacy_reviewed = legacy_plain | {"invoice": INV2, "file": f"{INV2}.png",
                                      "review": {"status": "confirmed", "fields": {"total_amount": "5.432,75"},
                                                 "rules": {}, "by": REVIEWER}}
    common.save_json(folder / f"{INV1}.json", legacy_plain)
    common.save_json(folder / f"{INV2}.json", legacy_reviewed)
    before = file_bytes(folder)
    _, data = feedback.export(slug)
    assert file_bytes(folder) == before
    text = data.decode("utf-8")
    for value in ("4.321,50", "5.432,75", REVIEWER, INV1, INV2):
        assert value not in text
    document = json.loads(text)
    c1, c2 = feedback.invoice_code(slug, INV1), feedback.invoice_code(slug, INV2)
    invoices = {r["invoice"]: r for r in document["tables"]["invoices"]}
    assert set(invoices) == {c1, c2}
    assert invoices[c1]["review_status"] is None
    assert invoices[c2]["review_status"] == "confirmed"
    amount = one(document, "field_reviews", invoice=c2, field_id="F_AMT")
    assert amount["correction"] == "amount differs" and amount["corrected"] is True


def test_old_setup_file_imports_unchanged(ws):
    import project as project_tool
    setup = {"format": SETUP_FORMAT, "exported_at": "2025-01-01T00:00:00+00:00",
             "project": {"name": "Antiguo", "period_start": "2025-01-01", "period_end": "2025-12-31"},
             "invoice_types": [{"id": "GASTO", "name": "Expense", "enabled": True}],
             "fields": [{"id": "F_AMT", "type_id": "GASTO", "name": "total_amount", "label": "Total amount",
                         "kind": "amount"}],
             "rules": [{"id": "R1", "type_id": "GASTO", "name": "Total present", "check": "required",
                        "field": "total_amount", "severity": "error", "status": "confirmed", "enabled": True}],
             "learnings": [{"id": "L001", "type_id": "GASTO", "text": "The total is at the bottom.",
                            "active": True}]}
    slug = project_tool.import_setup("Copia Antigua", json.loads(json.dumps(setup)))
    base = common.project_dir(slug)
    for key in ("invoice_types", "fields", "rules", "learnings"):
        assert common.load_json(base / f"{key}.json") == setup[key]
    exported = project_tool.export_setup(slug)
    assert exported["format"] == SETUP_FORMAT
    assert "feedback" not in json.dumps(exported).lower()


def test_project_without_history_proposals_or_learnings_exports_empty_tables(ws):
    feedback = fb()
    slug = make_project("vacio", "Proyecto Vacio", empty=True)
    base = common.project_dir(slug)
    assert not (base / "history.jsonl").exists() and not (base / "proposals.json").exists()
    document = feedback.build(slug)
    assert document["format"] == FORMAT
    assert document["tables"] == {table: [] for table in TABLE_COLUMNS}
    summary = feedback.summary(slug)
    assert all(summary[k] == 0 for k in ("reviewed_invoices", "corrected_fields", "overridden_rules", "learnings",
                                         "proposals", "approved_proposals"))
    filename, data = feedback.export(slug)
    assert filename.startswith("review-feedback-")
    assert json.loads(data)["tables"]["invoices"] == []


# -- 14. HTTP -----------------------------------------------------------------------------

@pytest.fixture
def api_base(ws, monkeypatch):
    import server
    monkeypatch.setattr(common, "ROOT", ws)
    monkeypatch.setattr(server, "ROOT", ws)
    monkeypatch.setattr(server, "PROJECTS", common.PROJECTS)
    http = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{http.server_port}"
    finally:
        http.shutdown()
        thread.join(timeout=3)
        http.server_close()


def test_http_feedback_download_and_summary(api_base):
    feedback = fb()
    slug = scenario()["slug"]
    common.set_current_project(slug)

    class TokenParser(HTMLParser):
        token = None

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag == "meta" and attrs.get("name") == "session-token":
                self.token = attrs.get("content")

    with urlopen(api_base + "/", timeout=10) as response:
        parser = TokenParser()
        parser.feed(response.read().decode("utf-8"))
    assert parser.token
    headers = {"Origin": api_base, "X-Session-Token": parser.token}
    request = Request(f"{api_base}/api/export/feedback.json?project={slug}", headers=headers)
    with urlopen(request, timeout=10) as response:
        assert response.status == 200
        disposition = response.headers.get("Content-Disposition", "")
        body = response.read()
    assert "attachment" in disposition
    assert re.search(r'filename="?review-feedback-\d{8}\.json', disposition)
    document = json.loads(body.decode("utf-8"))
    assert document["format"] == FORMAT
    assert set(document["tables"]) == set(TABLE_COLUMNS)
    assert INV1 not in body.decode("utf-8")
    assert [e["action"] for e in common.read_history(slug)].count("feedback exported") == 1

    with urlopen(f"{api_base}/api/feedback/summary?project={slug}", timeout=10) as response:
        assert response.status == 200
        summary = json.load(response)
    assert summary == feedback.summary(slug)
    assert summary["reviewed_invoices"] == 2

    # Even with a selected project, the download must name its project.
    with pytest.raises(HTTPError) as error:
        urlopen(Request(f"{api_base}/api/export/feedback.json", headers=headers), timeout=10)
    assert 400 <= error.value.code < 500 and error.value.code != 403


# -- 15. CLI --------------------------------------------------------------------------------

CHILD = """
import os, runpy, sys
from pathlib import Path
tools, workspace = sys.argv[1], sys.argv[2]
sys.path.insert(0, tools)
import common
common.PROJECTS = Path(workspace) / "projects"
common.WORKSPACE_FILE = Path(workspace) / "workspace.json"
sys.argv = ["feedback.py", *sys.argv[3:]]
runpy.run_path(str(Path(tools) / "feedback.py"), run_name="__main__")
"""


def run_cli(workspace, slug, *args):
    env = os.environ | {"INVOICE_PROJECT": slug}
    return subprocess.run([sys.executable, "-c", CHILD, str(ROOT / "tools"), str(workspace), *args],
                          capture_output=True, text=True, env=env, timeout=60)


def test_cli_export_summary_and_lookup(ws):
    feedback = fb()
    slug = scenario()["slug"]
    target = ws / "out" / "feedback.json"
    target.parent.mkdir()
    done = run_cli(ws, slug, "export", str(target))
    assert done.returncode == 0, done.stderr
    printed = json.loads(done.stdout)
    assert "file" in printed
    assert Path(printed["file"]).name == "feedback.json"
    document = json.loads(target.read_text(encoding="utf-8"))
    assert document["format"] == FORMAT
    assert INV1 not in target.read_text(encoding="utf-8")
    assert [e["action"] for e in common.read_history(slug)].count("feedback exported") == 1

    done = run_cli(ws, slug, "summary")
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == feedback.summary(slug)

    code = feedback.invoice_code(slug, INV2)
    done = run_cli(ws, slug, "lookup", code)
    assert done.returncode == 0, done.stderr
    assert INV2 in done.stdout and INV1 not in done.stdout


# -- review findings from verification ------------------------------------------------------

def test_value_resubmitted_unchanged_is_not_a_correction(ws):
    feedback = fb()
    assert feedback.classify("text", "Ana Ejemplo", "Ana Ejemplo") == "not corrected"
    assert feedback.classify("amount", "100", "100") == "not corrected"
    slug = make_project("demo")
    results.save(slug, INV1, reading("Proveedor Ejemplo SL", "FE-1", "17/03/2025", "100", "Ana Ejemplo"))
    review(slug, INV1, {"payee": "Ana Ejemplo", "total_amount": "125"})
    document = feedback.build(slug)
    code = feedback.invoice_code(slug, INV1)
    assert one(document, "field_reviews", invoice=code, field_id="F_PAYEE")["corrected"] is False
    assert one(document, "invoices", invoice=code)["fields_corrected"] == 1
    assert feedback.summary(slug)["corrected_fields"] == 1


def test_assistant_check_status_is_kept_next_to_the_status_after_review(ws):
    feedback = fb()
    slug = scenario()["slug"]
    row = one(feedback.build(slug), "invoices", invoice=feedback.invoice_code(slug, INV1))
    assert (row["assistant_check_status"], row["check_status"]) == ("fails rules", "passes")


def test_basis_marks_the_corrections_about_the_changed_item(ws):
    feedback = fb()
    ids = scenario()
    slug = ids["slug"]
    stored = stored_proposals(slug)
    about = [c for c in stored[ids["p2"]]["basis"]["corrections"] if c["about_target"]]
    assert [(c["invoice"], c["rule_id"]) for c in about] == [(INV1, "R3")]
    about = [c for c in stored[ids["p1"]]["basis"]["corrections"] if c["about_target"]]
    assert [c.get("field_id") for c in about] == ["F_AMT"]
    assert "1 of them about this item" in proposals.basis_summary(stored[ids["p2"]])
    document = feedback.build(slug)
    flags = {(r["item_id"], r["about_target"]) for r in rows(document, "proposal_basis", proposal_id=ids["p1"])}
    assert (feedback_id(slug, "field", "F_AMT"), True) in flags and (feedback_id(slug, "field", "F_SUP"), False) in flags


# -- audit findings ---------------------------------------------------------------------------

def test_audit_columns_for_assistant_output(ws):
    feedback = fb()
    slug = scenario()["slug"]
    # Legacy results can still have fields that were never read.
    path = common.result_path(slug, INV1)
    stored = common.load_json(path)
    (stored.get("ai_original") or stored)["fields"].pop("payment_method", None)
    common.save_json(path, stored)
    document = feedback.build(slug)
    c1 = feedback.invoice_code(slug, INV1)
    invoice = one(document, "invoices", invoice=c1)
    assert (invoice["assistant_questions"], invoice["assistant_summary"]) == (0, None)
    standard = one(document, "field_reviews", invoice=c1, field_id="payment_method")
    assert (standard["correction"], standard["corrected"]) == ("not read", False)
    assert one(document, "field_reviews", invoice=c1, field_id="F_AMT")["location_corrected"] is False
    assert one(document, "rule_reviews", invoice=c1, rule_id="R3")["check_method"] == "assistant judgement"
    assert one(document, "rule_reviews", invoice=c1, rule_id="R1")["check_method"] == "calculated from fields"


def test_about_target_is_worked_out_for_proposals_saved_without_it(ws):
    feedback = fb()
    ids = scenario()
    slug = ids["slug"]
    stored = common.load_json(proposals.path(slug))
    for proposal in stored:
        for item in proposal["basis"]["corrections"]:
            item.pop("about_target", None)
    common.save_json(proposals.path(slug), stored)
    document = feedback.build(slug)
    assert one(document, "proposal_basis", proposal_id=ids["p1"], item_id="F_AMT")["about_target"] is True
    assert one(document, "proposal_basis", proposal_id=ids["p2"], item_id="R3")["about_target"] is True
    assert one(document, "proposal_basis", proposal_id=ids["p1"], item_id="F_SUP")["about_target"] is False


def test_rules_from_shared_files_keep_who_proposed_them(ws):
    feedback = fb()
    slug = make_project("demo")
    base = common.project_dir(slug)
    rules = common.load_json(base / "rules.json")
    rules[0]["proposed_by"] = "shared rules"
    rules[1]["proposed_by"] = "assistant"
    common.save_json(base / "rules.json", rules)
    table = {r["rule_id"]: r["proposed_by"] for r in feedback.build(slug)["tables"]["rules"]}
    assert table == {feedback_id(slug, "rule", "R1"): "shared rules",
                     feedback_id(slug, "rule", "R2"): "assistant",
                     feedback_id(slug, "rule", "R3"): None}


def test_export_omits_personal_details_in_all_free_text(ws):
    feedback = fb()
    ids = scenario()
    slug = ids["slug"]
    base = common.project_dir(slug)
    sensitive = "Fatima received 30,000 XAF at 4 Main Street"
    path = base / "results" / f"{INV1}.json"
    result = common.load_json(path)
    result["summary"] = sensitive
    result["ai_original"]["summary"] = sensitive
    for field in result["ai_original"]["fields"].values():
        field["note"] = sensitive
    for finding in result["rule_results"]:
        finding["ai_message"] = sensitive
        finding["review_reason"] = sensitive
    common.save_json(path, result)
    proposals_file = proposals.path(slug)
    items = common.load_json(proposals_file)
    for proposal in items:
        proposal["reason"] = sensitive
        proposal["before"] = {"hint": sensitive}
        proposal["after"] = {"hint": sensitive}
        for item in (proposal.get("basis") or {}).get("corrections") or []:
            item["assistant_note"] = sensitive
            item["reviewer_reason"] = sensitive
    common.save_json(proposals_file, items)
    learnings = common.load_json(base / "learnings.json")
    for learning in learnings:
        learning["text"] = sensitive
    common.save_json(base / "learnings.json", learnings)
    common.log(slug, "staff", "project edited", {
        "changed": [{"what": sensitive, "before": sensitive, "after": sensitive}]
    })

    _, data = feedback.export(slug)
    text = data.decode("utf-8")
    assert sensitive not in text
    assert "Fatima" not in text
    assert "30,000 XAF" not in text
    assert "4 Main Street" not in text


def test_simultaneous_first_key_creation_is_stable(ws):
    from concurrent.futures import ThreadPoolExecutor
    import threading

    feedback = fb()
    slug = scenario()["slug"]
    barrier = threading.Barrier(8)

    def build_once(_):
        barrier.wait()
        document = feedback.build(slug)
        return tuple(sorted(row["invoice"] for row in document["tables"]["invoices"]))

    with ThreadPoolExecutor(max_workers=8) as pool:
        exports = list(pool.map(build_once, range(8)))
    assert len(set(exports)) == 1
    codes = list(exports[0])

    assert feedback.invoice_code(slug, INV1) in codes
    assert feedback.lookup(slug, feedback.invoice_code(slug, INV1)) == INV1


def test_untrusted_categories_and_identifiers_do_not_leave_export(ws):
    feedback = fb()
    slug = scenario()["slug"]
    base = common.project_dir(slug)
    sensitive = "Fatima received 30,000 XAF"
    config_rules = common.load_json(base / "rules.json")
    config_rules[0]["proposed_by"] = sensitive
    config_rules[0]["enabled"] = sensitive
    common.save_json(base / "rules.json", config_rules)
    learnings = common.load_json(base / "learnings.json")
    learnings[0]["active"] = {"untrusted": sensitive}
    common.save_json(base / "learnings.json", learnings)
    saved_proposals = common.load_json(proposals.path(slug))
    saved_proposals[0]["after"][sensitive] = "ignored"
    common.save_json(proposals.path(slug), saved_proposals)
    common.log(slug, "staff", sensitive, {"invoice": INV1})
    path = base / "results" / f"{INV1}.json"
    result = common.load_json(path)
    result["rules_checked"] = sensitive
    common.save_json(path, result)

    filename, data = feedback.export(slug)
    assert filename.startswith("review-feedback-") and slug not in filename
    text = data.decode("utf-8")
    assert sensitive not in text
    assert "Fatima" not in text and "30,000 XAF" not in text
    document = json.loads(text)
    assert any(row["proposed_by"] == "other" for row in document["tables"]["rules"])
    assert any(row["enabled"] is None for row in document["tables"]["rules"])
    assert any(row["active"] is None for row in document["tables"]["learnings"])
    assert any(row["action"] == "other" for row in document["tables"]["history"])
    assert all(sensitive not in row["changed"] for row in document["tables"]["proposals"])


def test_untrusted_metadata_is_sanitized_and_ids_are_consistent(ws):
    feedback = fb()
    slug = make_project("demo")
    codes = feedback._Codes(slug)
    sensitive = "Fatima 30000"
    tables = {"rules": [{"rule_id": sensitive, "type_id": sensitive,
                         "status": sensitive, "proposed_by": sensitive}],
              "invoices": [{"type_id": sensitive, "checked_at": sensitive,
                            "review_status": sensitive, "rules_checked": sensitive}],
              "proposal_basis": [{"item": "rule", "item_id": sensitive,
                                   "assistant_outcome": sensitive}],
              "history": [{"action": sensitive, "at": sensitive}]}
    feedback._sanitize_tables(tables, codes)
    assert sensitive not in json.dumps(tables)
    assert tables["rules"][0]["rule_id"] == tables["proposal_basis"][0]["item_id"]
    assert tables["rules"][0]["type_id"] == tables["invoices"][0]["type_id"]
    assert tables["rules"][0]["status"] == "other"
    assert tables["invoices"][0]["checked_at"] is None
    assert tables["invoices"][0]["rules_checked"] is None
    assert tables["history"][0]["action"] == "other"


def test_feedback_preserves_pseudonymized_multi_type_scopes(ws):
    slug = make_project("scoped")
    path = common.project_dir(slug) / "rules.json"
    rules = common.load_json(path)
    rules[0]["type_ids"] = ["GASTO", "VIAJE"]
    common.save_json(path, rules)
    row = fb().build(slug)["tables"]["rules"][0]
    assert row["type_ids"] == [fb()._Codes(slug).identifier("type", name) for name in ("GASTO", "VIAJE")]
    assert "GASTO" not in str(row) and "VIAJE" not in str(row)


def test_supplier_corrections_are_in_confirmed_feedback_and_proposal_basis(ws):
    slug = make_project("supplier-feedback")
    supplier_fields = [
        {"fields": {"supplier": {"value": "Alice private", "status": "found"}}},
        {"fields": {"supplier": {"value": "Bob private", "status": "found"}}},
    ]
    original = {"type_id": "GASTO", "fields": {}, "supplier_invoices": supplier_fields,
                "rule_results": [], "status": "passes"}
    result = original | {
        "ai_original": original,
        "review": {"status": "confirmed", "fields": {},
                   "supplier_fields": {"0": {"supplier": "Alice revised 412"},
                                       "1": {"supplier": "Bob revised 733"}}},
    }
    common.save_json(common.result_path(slug, INV1), result)
    draft_result = original | {
        "ai_original": original,
        "review": {"status": "draft", "supplier_fields": {"0": {"supplier": "Draft secret 901"}}},
    }
    common.save_json(common.result_path(slug, INV2), draft_result)

    corrections = proposals.corrections(slug)["corrections"]
    supplier_changes = [row for row in corrections if row.get("supplier_invoice")]
    assert [(row["supplier_invoice"], row["reviewer"]) for row in supplier_changes] == [
        (1, "Alice revised 412"), (2, "Bob revised 733")]
    assert proposals.feedback_summary(slug)["corrected_fields"] == 2

    proposal_id = proposals.propose(slug, [{"kind": "field", "target": "F_SUP",
                                            "changes": {"hint": "Read the supplier field carefully."},
                                            "reason": "Supplier values were corrected.",
                                            "evidence": [INV1]}])[0]
    proposal = next(item for item in common.load_json(proposals.path(slug)) if item["id"] == proposal_id)
    assert [row["supplier_invoice"] for row in proposal["basis"]["corrections"]] == [1, 2]
    assert proposal["correction_snapshot"][0]["supplier_field_corrections"] == [
        {"supplier_invoice": 1, "field": "supplier"}, {"supplier_invoice": 2, "field": "supplier"}]

    document = fb().build(slug)
    encoded = json.dumps(document)
    for private in ("Alice private", "Bob private", "Alice revised 412", "Bob revised 733", "Draft secret 901"):
        assert private not in encoded
    rows = [row for row in document["tables"]["field_reviews"] if row["supplier_invoice"]]
    assert [row["supplier_invoice"] for row in rows] == [1, 2]
    basis = [row for row in document["tables"]["proposal_basis"] if row["supplier_invoice"]]
    assert [row["supplier_invoice"] for row in basis] == [1, 2]
    assert all(row["about_target"] for row in basis)

    result["review"]["supplier_fields"]["0"]["supplier"] = None
    common.save_json(common.result_path(slug, INV1), result)
    cleared = [row for row in fb().build(slug)["tables"]["field_reviews"]
               if row.get("supplier_invoice") == 1]
    assert len(cleared) == 1 and cleared[0]["correction"] == "cleared"

    result["review"]["supplier_fields"]["0"]["supplier"] = "Alice private"
    result["review"]["supplier_fields"]["1"]["supplier"] = "Bob private"
    common.save_json(common.result_path(slug, INV1), result)
    assert not [row for row in proposals.corrections(slug)["corrections"] if row.get("supplier_invoice")]
    assert proposals.feedback_summary(slug)["corrected_fields"] == 0
    assert [row["supplier_invoice"] for row in common.load_json(proposals.path(slug))[0]["basis"]["corrections"]] == [1, 2]


def test_supplier_rule_feedback_distinguishes_aggregate_and_each_document(ws):
    slug = make_project("supplier-outcomes")
    original_finding = {"rule_id": "R1", "outcome": "failed",
                        "supplier_results": [{"outcome": "passed"}, {"outcome": "failed"}]}
    original = {"type_id": "GASTO", "fields": {}, "rule_results": [original_finding], "status": "fails rules"}
    result = original | {
        "ai_original": original,
        "review": {"status": "confirmed", "fields": {}, "rules": {}, "rule_reasons": {}},
    }
    common.save_json(common.result_path(slug, INV1), result)
    document = fb().build(slug)
    matching = [row for row in document["tables"]["rule_reviews"]
                if row["rule_id"] == feedback_id(slug, "rule", "R1")]
    assert [(row["scope"], row["supplier_invoice"], row["final_outcome"]) for row in matching] == [
        ("aggregate", None, "failed"), ("supplier_invoice", 1, "passed"),
        ("supplier_invoice", 2, "failed")]
    assert matching[1]["assistant_outcome"] == "passed"
    assert fb().summary(slug, document)["overridden_rules"] == 0
