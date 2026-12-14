"""#11 deleting items from the workspace page: invoices, guidelines, rules, invoice types, fields and tips.

Acceptance tests for tools/deletion.py, the /api/delete routes and switching fields off. Invented data only.
"""

import base64
import importlib
import json
import sys
import threading
from io import BytesIO
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

import pytest
from openpyxl import load_workbook
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "app")]

import common  # noqa: E402
import detect_rules  # noqa: E402
import export  # noqa: E402
import project  # noqa: E402
import proposals  # noqa: E402
import report  # noqa: E402
import results  # noqa: E402
import server  # noqa: E402

SLUG = "demo"
SETUP_FORMAT = "invoice-workspace-setup/1"
KINDS = ("invoice", "guideline", "rule", "invoice_type", "field", "tip")
IMPACT_KEYS = {"kind", "id", "name", "blocked", "offer_switch_off", "also_deleted", "kept", "needs_checkbox",
               "expected"}
SUPPLIER = "Proveedor Ejemplo SL"
TOTAL = "100,00"
REFERENCE = "REF-7"


class _LazyModule:
    """Import tools/deletion.py on first use, so a missing module fails each test body, not the whole run."""

    def __getattr__(self, name):
        return getattr(importlib.import_module("deletion"), name)


deletion = _LazyModule()


# -- fixtures ------------------------------------------------------------------------

@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.delenv("INVOICE_PROJECT", raising=False)
    monkeypatch.setattr(common, "ROOT", tmp_path)
    monkeypatch.setattr(common, "PROJECTS", tmp_path / "projects")
    monkeypatch.setattr(common, "WORKSPACE_FILE", tmp_path / "workspace.json")
    monkeypatch.setattr(server, "ROOT", tmp_path)
    monkeypatch.setattr(server, "PROJECTS", common.PROJECTS)
    return tmp_path


@pytest.fixture
def api(workspace):
    http = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()

    class TokenParser(HTMLParser):
        token = None

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag == "meta" and attrs.get("name") == "workspace-token":
                self.token = attrs.get("content")

    try:
        origin = f"http://127.0.0.1:{http.server_port}"
        with urlopen(origin + "/", timeout=5) as response:
            page = response.read().decode("utf-8")
        parser = TokenParser()
        parser.feed(page)
        assert parser.token, "The workspace page must provide a session token"

        def call(path, data=None, method=None):
            raw = json.dumps(data).encode() if data is not None else None
            request = Request(f"{origin}{path}", data=raw, method=method,
                              headers={"Content-Type": "application/json", "Origin": origin,
                                       "X-Workspace-Token": parser.token})
            with urlopen(request, timeout=5) as response:
                if response.headers.get_content_type() == "application/json":
                    return json.load(response)
                return response.read()

        yield call
    finally:
        http.shutdown()
        thread.join(timeout=3)
        http.server_close()


def image_upload(name, fmt="PNG", colour="white"):
    buf = BytesIO()
    Image.new("RGB", (90, 120), colour).save(buf, fmt)
    return {"name": name, "data": base64.b64encode(buf.getvalue()).decode()}


def text_upload(name, text):
    return {"name": name, "data": base64.b64encode(text.encode("utf-8")).decode()}


INVOICE_TYPES = [
    {"id": "DOC", "name": "Documento", "enabled": True},
    {"id": "OTRO", "name": "Otro gasto", "enabled": True},
    {"id": "VACIO", "name": "Tipo sin uso", "enabled": True},
]
FIELDS = [
    {"id": "F_SUP", "type_id": "DOC", "name": "supplier", "label": "Supplier", "kind": "text", "required": False},
    {"id": "F_NUM", "type_id": "DOC", "name": "invoice_number", "label": "Invoice number", "kind": "text",
     "required": False},
    {"id": "F_TOT", "type_id": "DOC", "name": "total_amount", "label": "Total amount", "kind": "amount",
     "required": False},
    {"id": "F_CUR", "type_id": "DOC", "name": "currency", "label": "Currency", "kind": "text", "required": False},
    {"id": "F_REF", "type_id": "DOC", "name": "reference", "label": "Reference", "kind": "text", "required": False},
    {"id": "F_NOTE", "type_id": "DOC", "name": "internal_note", "label": "Internal note", "kind": "text",
     "required": False},
    {"id": "O_TOT", "type_id": "OTRO", "name": "total_amount", "label": "Ticket total", "kind": "amount",
     "required": False},
    {"id": "O_REF", "type_id": "OTRO", "name": "ticket_reference", "label": "Ticket reference", "kind": "text",
     "required": False},
]
RULES = [
    {"id": "R_TOT", "type_id": "DOC", "name": "Total present", "check": "required", "field": "total_amount",
     "severity": "error", "status": "confirmed", "enabled": True, "source": "guia-ejemplo.txt, page 2"},
    {"id": "R_STAMP", "type_id": "DOC", "name": "Funding stamp visible", "check": "visual", "severity": "error",
     "status": "confirmed", "enabled": True},
    {"id": "R_OLD", "type_id": "DOC", "name": "Old visual rule", "check": "visual", "severity": "warning",
     "status": "rejected", "enabled": True},
    {"id": "R_ALL", "type_id": "ALL", "name": "Signed by the organisation", "check": "visual", "severity": "error",
     "status": "confirmed", "enabled": True},
    {"id": "O_R1", "type_id": "OTRO", "name": "Ticket total present", "check": "required", "field": "total_amount",
     "severity": "error", "status": "confirmed", "enabled": True},
    {"id": "O_R2", "type_id": "OTRO", "name": "Ticket stamped", "check": "visual", "severity": "warning",
     "status": "confirmed", "enabled": True},
]
LEARNINGS = [
    {"id": "L001", "text": "Look for the stamp in the lower corner.", "type_id": "DOC", "active": True},
    {"id": "L002", "text": "Tickets show the total at the bottom.", "type_id": "OTRO", "active": True},
]


@pytest.fixture
def demo(api, workspace):
    """A project with three invoice types, fields, rules and tips, and one uploaded invoice (receipt-a)."""
    slug = project.create("Demo", None)
    assert slug == SLUG
    base = common.project_dir(slug)
    common.save_json(base / "project.json", {
        "name": "Demo", "funder": "", "period_start": "2025-01-01", "period_end": "2025-12-31",
        "currency": "XAF", "reporting_currency": "EUR", "exchange_rate": "655.957", "notes": ""})
    common.save_json(base / "invoice_types.json", INVOICE_TYPES)
    common.save_json(base / "fields.json", FIELDS)
    common.save_json(base / "rules.json", RULES)
    common.save_json(base / "learnings.json", LEARNINGS)
    common.set_current_project(slug)
    upload("receipt-a.png", api)
    return slug


def upload(name, api, slug=SLUG):
    saved = api(f"/api/invoices/upload?project={slug}", image_upload(name))
    return saved["id"]


def reading(reference=REFERENCE, stamp="pass", note=True):
    fields = {
        "supplier": {"value": SUPPLIER, "status": "found"},
        "invoice_number": {"value": "F-001", "status": "found"},
        "total_amount": {"value": TOTAL, "status": "found", "page": 1, "box": [0.6, 0.7, 0.9, 0.75]},
        "currency": {"value": "XAF", "status": "found"},
        "reference": {"value": reference, "status": "found"},
        # A new check lists every active field of the type, including the standard ones.
        "internal_note": {"value": None, "status": "not_found"},
        "expense_description": {"value": "Material de oficina", "status": "found"},
        "payment_date": {"value": None, "status": "not_found"},
        "payment_method": {"value": None, "status": "not_found"},
    }
    if not note:
        del fields["internal_note"]
    for field in fields.values():
        if field["status"] == "found" and not field.get("box"):
            field["unmarked_reason"] = "Synthetic reading"
    return {"type_id": "DOC", "fields": fields, "visual": {"R_STAMP": {"verdict": stamp, "reason": "Stamp seen.", "unmarked_reason": "Synthetic reading"},
                                                         "R_ALL": {"verdict": "pass", "reason": "Signature seen.", "unmarked_reason": "Synthetic reading"}}}


def check(invoice_id="receipt-a", slug=SLUG, **kwargs):
    return results.save(slug, invoice_id, reading(**kwargs))


def check_before_note_field(slug=SLUG):
    """Check receipt-a while the internal note field doesn't exist yet, then add it: the field stays unread."""
    common.save_json(config_file("fields", slug), [f for f in FIELDS if f["id"] != "F_NOTE"])
    saved = check(slug=slug, note=False)
    common.save_json(config_file("fields", slug), FIELDS)
    return saved


def revision(invoice_id="receipt-a", slug=SLUG):
    return results.detail_state(slug, invoice_id)["revision"]


def review(status, invoice_id="receipt-a", slug=SLUG, **extra):
    return results.save_review(slug, invoice_id, {"status": status, "revision": revision(invoice_id, slug)} | extra)


def base_dir(slug=SLUG):
    return common.project_dir(slug)


def config_file(part, slug=SLUG):
    return base_dir(slug) / f"{part}.json"


def items(part, slug=SLUG):
    return common.load_json(config_file(part, slug), [])


def ids(part, slug=SLUG):
    return [item["id"] for item in items(part, slug)]


def item(part, item_id, slug=SLUG):
    return next(entry for entry in items(part, slug) if entry["id"] == item_id)


def history_path(slug=SLUG):
    return base_dir(slug) / "history.jsonl"


def history_lines(slug=SLUG):
    path = history_path(slug)
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def deletion_entries(action, slug=SLUG):
    return [entry for entry in map(json.loads, history_lines(slug)) if entry["action"] == action]


def snapshot(workspace):
    """Every file under the projects folder, with its bytes."""
    root = workspace / "projects"
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file()}


def switch_field(api, field_id, enabled, slug=SLUG, **changes):
    fields = items("fields", slug)
    for field in fields:
        if field["id"] == field_id:
            field.update(changes, enabled=enabled)
    api(f"/api/config/fields?project={slug}", {"value": fields}, method="PUT")


def api_error(call):
    with pytest.raises(HTTPError) as caught:
        call()
    assert caught.value.code == 400
    body = json.loads(caught.value.read())
    assert isinstance(body.get("error"), str) and body["error"]
    return body["error"]


def remove(kind, item_id, *, confirmed=False, slug=SLUG):
    """Delete the way the page does: ask for the impact first, then send back what it returned."""
    impact = deletion.impact(slug, kind, item_id)
    return deletion.delete(slug, kind, item_id, expected=impact["expected"], confirmed=confirmed)


# -- module surface ----------------------------------------------------------------

def test_deletion_module_has_no_command_line():
    source = (ROOT / "tools" / "deletion.py").read_text(encoding="utf-8")
    assert "__main__" not in source
    assert callable(deletion.impact) and callable(deletion.delete)


@pytest.mark.parametrize("kind, item_id", [
    ("invoice", "receipt-a"), ("guideline", "guia-ejemplo.txt"), ("rule", "R_STAMP"),
    ("invoice_type", "VACIO"), ("field", "F_NOTE"), ("tip", "L001"),
])
def test_impact_describes_each_kind_in_plain_values(demo, api, kind, item_id):
    api(f"/api/guidelines/upload?project={demo}", text_upload("guia-ejemplo.txt", "Las facturas llevan sello."))
    impact = deletion.impact(demo, kind, item_id)
    assert IMPACT_KEYS <= set(impact)
    assert (impact["kind"], impact["id"]) == (kind, item_id)
    assert isinstance(impact["name"], str) and impact["name"].strip()
    for key in ("blocked", "also_deleted", "kept"):
        assert isinstance(impact[key], list) and all(isinstance(text, str) and text for text in impact[key])
    assert impact["blocked"] == []
    assert isinstance(impact["offer_switch_off"], bool) and impact["offer_switch_off"] is False
    assert isinstance(impact["needs_checkbox"], bool)
    json.dumps(impact["expected"])  # sent to the page and back


def test_impact_uses_plain_display_names(demo, api):
    api(f"/api/guidelines/upload?project={demo}", text_upload("guia-ejemplo.txt", "Las facturas llevan sello."))
    assert deletion.impact(demo, "invoice", "receipt-a")["name"] == "receipt-a.png"
    assert deletion.impact(demo, "guideline", "guia-ejemplo.txt")["name"] == "guia-ejemplo.txt"
    assert deletion.impact(demo, "rule", "R_STAMP")["name"] == "Funding stamp visible"
    assert deletion.impact(demo, "invoice_type", "VACIO")["name"] == "Tipo sin uso"
    assert deletion.impact(demo, "field", "F_NOTE")["name"] == "Internal note"


def test_impact_writes_nothing(demo, api, workspace):
    api(f"/api/guidelines/upload?project={demo}", text_upload("guia-ejemplo.txt", "Las facturas llevan sello."))
    check()
    review("confirmed")
    before, lines = snapshot(workspace), len(history_lines())
    for kind, item_id in [("invoice", "receipt-a"), ("guideline", "guia-ejemplo.txt"), ("rule", "R_TOT"),
                          ("rule", "R_STAMP"), ("invoice_type", "DOC"), ("invoice_type", "OTRO"),
                          ("field", "F_TOT"), ("field", "F_NOTE"), ("tip", "L001")]:
        deletion.impact(demo, kind, item_id)
        api(f"/api/delete/impact?project={demo}&kind={kind}&id={quote(item_id, safe='')}")
    assert len(history_lines()) == lines
    assert snapshot(workspace) == before


@pytest.mark.parametrize("kind, item_id", [
    ("invoice", "missing"), ("guideline", "missing.pdf"), ("rule", "NOPE"), ("invoice_type", "NOPE"),
    ("field", "NOPE"), ("tip", "NOPE"), ("budget", "R_TOT"), ("", "R_TOT"),
])
def test_unknown_kind_or_id_is_refused(demo, workspace, kind, item_id):
    before = snapshot(workspace)
    with pytest.raises(common.WorkspaceError):
        deletion.impact(demo, kind, item_id)
    with pytest.raises(common.WorkspaceError):
        deletion.delete(demo, kind, item_id, expected=None, confirmed=True)
    assert snapshot(workspace) == before


# -- invoices ------------------------------------------------------------------------

def invoice_traces(invoice_id="receipt-a", slug=SLUG):
    base = base_dir(slug)
    return {
        "result": base / "results" / f"{invoice_id}.json",
        "archive": base / "results" / "archive" / invoice_id,
        "marked": base / "results" / "marked" / invoice_id,
        "work": base / "work" / "invoices" / invoice_id,
        "upload name": base / "invoices" / ".upload-names" / f"{invoice_id}.json",
    }


def test_unchecked_invoice_is_deleted_without_checkbox(demo, api):
    source = common.invoice_path(demo, "receipt-a")
    impact = deletion.impact(demo, "invoice", "receipt-a")
    assert impact["blocked"] == [] and impact["needs_checkbox"] is False
    deletion.delete(demo, "invoice", "receipt-a", expected=impact["expected"])
    assert not source.exists()
    assert not invoice_traces()["upload name"].exists()
    assert api(f"/api/invoices?project={demo}") == []
    entry, = deletion_entries("invoice deleted")
    assert entry["who"] == "staff"
    assert entry["detail"]["item"] == "receipt-a.png"
    before = entry["detail"]["before"]
    assert before["file"] == "receipt-a.png"
    assert "type_id" in before and "status" in before
    assert before.get("review_status") is None


def test_checked_invoice_with_draft_review_is_deleted_with_all_its_files(demo, api):
    check()
    review("draft", fields={"supplier": "Proveedor Ejemplo Dos SL"})
    api(f"/api/result/receipt-a?project={demo}")  # the page renders the invoice pages
    traces = invoice_traces()
    assert all(traces[key].exists() for key in ("result", "marked", "work", "upload name"))
    impact = deletion.impact(demo, "invoice", "receipt-a")
    assert impact["blocked"] == [] and impact["needs_checkbox"] is False
    deletion.delete(demo, "invoice", "receipt-a", expected=impact["expected"])
    assert not any(path.exists() for path in traces.values())
    assert not common.invoice_files(demo)
    line, = [text for text in history_lines() if json.loads(text)["action"] == "invoice deleted"]
    before = json.loads(line)["detail"]["before"]
    assert (before["file"], before["type_id"], before["review_status"]) == ("receipt-a.png", "DOC", "draft")
    assert before["status"]
    for value in (SUPPLIER, "Proveedor Ejemplo Dos SL", TOTAL, "F-001", REFERENCE):
        assert value not in line


def test_invoice_with_confirmed_review_needs_the_checkbox(demo, api, workspace):
    check()
    review("confirmed")
    review("confirmed", fields={"reference": "REF-8"})  # replaces a confirmation, so an archive exists
    traces = invoice_traces()
    assert traces["archive"].exists()
    impact = deletion.impact(demo, "invoice", "receipt-a")
    assert impact["blocked"] == [] and impact["needs_checkbox"] is True
    before = snapshot(workspace)
    for confirmed in (False, "yes", 1):
        with pytest.raises(common.WorkspaceError):
            deletion.delete(demo, "invoice", "receipt-a", expected=impact["expected"], confirmed=confirmed)
    assert snapshot(workspace) == before
    assert not deletion_entries("invoice deleted")
    deletion.delete(demo, "invoice", "receipt-a", expected=impact["expected"], confirmed=True)
    assert not any(path.exists() for path in traces.values())
    line, = [text for text in history_lines() if json.loads(text)["action"] == "invoice deleted"]
    assert json.loads(line)["detail"]["before"]["review_status"] == "confirmed"
    for value in (SUPPLIER, TOTAL, REFERENCE, "REF-8"):
        assert value not in line


def report_invoices(slug=SLUG):
    book = load_workbook(common.ROOT / report.build(slug, who="staff"), read_only=True)
    try:
        return [row[0] for row in book["Invoices"].iter_rows(min_row=2, values_only=True)]
    finally:
        book.close()


def test_deleted_invoice_leaves_list_report_and_export(demo, api):
    upload("receipt-b.png", api)
    for invoice_id in ("receipt-a", "receipt-b"):
        check(invoice_id)
        review("confirmed", invoice_id)
    assert sorted(report_invoices()) == ["receipt-a", "receipt-b"]
    remove("invoice", "receipt-a", confirmed=True)
    assert [row["id"] for row in api(f"/api/invoices?project={demo}")] == ["receipt-b"]
    assert report_invoices() == ["receipt-b"]
    table = export.export_table(demo, export.default_layout(), {})
    assert table["invoices"] == ["receipt-b"] and len(table["rows"]) == 1
    with pytest.raises(common.WorkspaceError):
        export.export_table(demo, export.default_layout(), {"invoices": ["receipt-a"]})
    shown = api(f"/api/exports/rows?project={demo}&layout=expense-list")
    assert (shown["invoice_count"], shown["row_count"]) == (1, 1)


def test_reuploading_a_deleted_invoice_gets_a_new_id(demo, api):
    check()
    remove("invoice", "receipt-a")
    assert upload("receipt-a.png", api) == "receipt-a-2"
    row, = api(f"/api/invoices?project={demo}")
    assert (row["id"], row["file"], row["has_result"]) == ("receipt-a-2", "receipt-a.png", False)


def test_stale_invoice_impact_is_refused(demo, workspace):
    check()
    impact = deletion.impact(demo, "invoice", "receipt-a")
    review("draft", fields={"reference": "REF-8"})
    before = snapshot(workspace)
    with pytest.raises(common.WorkspaceError):
        deletion.delete(demo, "invoice", "receipt-a", expected=impact["expected"], confirmed=True)
    assert snapshot(workspace) == before
    assert not deletion_entries("invoice deleted")


# -- guidelines ------------------------------------------------------------------------

def test_deleted_guideline_keeps_rules_that_cite_it(demo, api):
    stored = api(f"/api/guidelines/upload?project={demo}",
                 text_upload("guia-ejemplo.txt", "Las facturas llevan sello."))["file"]
    assert stored == "guia-ejemplo.txt"
    rules_before = config_file("rules").read_bytes()
    impact = deletion.impact(demo, "guideline", stored)
    assert impact["blocked"] == [] and impact["needs_checkbox"] is False
    assert any("Total present" in text for text in impact["kept"])
    deletion.delete(demo, "guideline", stored, expected=impact["expected"])
    assert not (base_dir() / "guidelines" / stored).exists()
    assert stored not in api(f"/api/config?project={demo}")["guidelines"]
    assert config_file("rules").read_bytes() == rules_before
    entry, = deletion_entries("guideline deleted")
    assert entry["detail"]["item"] == stored
    assert entry["detail"]["before"] == {"file": stored}


def test_guideline_cannot_be_deleted_while_rule_detection_runs(demo, api, workspace, monkeypatch):
    api(f"/api/guidelines/upload?project={demo}", text_upload("guia-ejemplo.txt", "Las facturas llevan sello."))
    common.save_json(common.project_dir(demo) / "work" / "rule-detection.json", {"status": "running"})
    impact = deletion.impact(demo, "guideline", "guia-ejemplo.txt")
    assert impact["blocked"]
    before = snapshot(workspace)
    with pytest.raises(common.WorkspaceError):
        deletion.delete(demo, "guideline", "guia-ejemplo.txt", expected=impact["expected"], confirmed=True)
    assert snapshot(workspace) == before


# -- rules ------------------------------------------------------------------------------

PROPOSED_RULE = {"id": "P_NUM", "type_id": "DOC", "name": "Invoice number present", "check": "required",
                 "field": "invoice_number", "severity": "error", "status": "proposed", "proposed_by": "assistant",
                 "source": "guia-ejemplo.txt, page 3"}


def inbox_rule_count(api, slug=SLUG):
    project_row = next(p for p in api("/api/state")["projects"] if p["slug"] == slug)
    listed = api(f"/api/proposals?project={slug}")["rules"]
    assert project_row["rules_proposed"] == len(listed)
    return len(listed)


def test_deleting_a_proposed_rule_lowers_the_inbox_count(demo, api):
    common.save_json(config_file("rules"), RULES + [PROPOSED_RULE])
    assert inbox_rule_count(api) == 1
    impact = deletion.impact(demo, "rule", "P_NUM")
    assert impact["blocked"] == [] and impact["name"] == "Invoice number present"
    deletion.delete(demo, "rule", "P_NUM", expected=impact["expected"])
    assert inbox_rule_count(api) == 0
    assert ids("rules") == [rule["id"] for rule in RULES]
    entry, = deletion_entries("rule deleted")
    assert entry["detail"] == entry["detail"] | {"item": "Invoice number present", "before": PROPOSED_RULE}


@pytest.mark.parametrize("rule_id", ["R_STAMP", "R_OLD"])
def test_confirmed_and_rejected_rules_are_deleted_with_their_full_before_state(demo, rule_id):
    expected_before = item("rules", rule_id)
    remove("rule", rule_id)
    assert rule_id not in ids("rules")
    entry, = deletion_entries("rule deleted")
    assert entry["detail"]["item"] == expected_before["name"]
    assert entry["detail"]["before"] == expected_before


def test_deleting_a_rule_withdraws_its_pending_proposals(demo):
    own, = proposals.propose(demo, [{"kind": "rule", "target": "R_STAMP", "changes": {"hint": "Lower corner."},
                                     "reason": "Stamps were missed."}])
    other, = proposals.propose(demo, [{"kind": "rule", "target": "R_TOT", "changes": {"hint": "Bottom line."},
                                       "reason": "Totals were missed."}])
    remove("rule", "R_STAMP")
    stored = {p["id"]: p for p in common.load_json(proposals.path(demo))}
    assert stored[own]["status"] == "withdrawn"
    assert stored[other]["status"] == "pending"
    assert [p["id"] for p in proposals.pending(demo)] == [other]


def test_deleted_rule_leaves_saved_results_until_the_next_review_save(demo):
    check(stamp="fail")
    review("draft", rules={"R_STAMP": "passed"}, rule_reasons={"R_STAMP": "The stamp is on the back."})
    result_file = common.result_path(demo, "receipt-a")
    saved = result_file.read_bytes()
    remove("rule", "R_STAMP", confirmed=True)  # the review holds a decision on it
    assert result_file.read_bytes() == saved
    updated = review("draft", fields={"reference": "REF-8"})
    assert "R_STAMP" not in [finding["rule_id"] for finding in updated["rule_results"]]
    stored = common.load_json(result_file)
    assert "R_STAMP" not in [finding["rule_id"] for finding in stored["rule_results"]]
    assert "R_STAMP" not in (stored["review"].get("rules") or {})
    assert "R_STAMP" not in (stored["review"].get("rule_reasons") or {})


def test_rule_edited_after_impact_is_not_deleted(demo, api, workspace):
    impact = deletion.impact(demo, "rule", "R_STAMP")
    rules = items("rules")
    rules[1] = rules[1] | {"description": "The funder's stamp is on the first page."}
    api(f"/api/config/rules?project={demo}", {"value": rules}, method="PUT")
    before = snapshot(workspace)
    with pytest.raises(common.WorkspaceError):
        deletion.delete(demo, "rule", "R_STAMP", expected=impact["expected"], confirmed=True)
    assert snapshot(workspace) == before
    assert "R_STAMP" in ids("rules")


# -- fields ----------------------------------------------------------------------------

def test_field_checked_by_a_rule_is_blocked_and_offers_switching_off(demo, workspace):
    common.save_json(config_file("rules"), RULES + [PROPOSED_RULE])
    for field_id, rule_name, switchable in (("F_TOT", "Total present", False),  # the euro amounts need it
                                            ("F_NUM", "Invoice number present", True)):
        impact = deletion.impact(demo, "field", field_id)
        assert impact["blocked"] and impact["offer_switch_off"] is switchable
        assert any(rule_name in text for text in impact["blocked"])
        before = snapshot(workspace)
        with pytest.raises(common.WorkspaceError):
            deletion.delete(demo, "field", field_id, expected=impact["expected"], confirmed=True)
        assert snapshot(workspace) == before
    assert not deletion_entries("field deleted")


def test_field_only_checked_by_a_rejected_rule_is_not_blocked(demo):
    rejected = {"id": "R_NOTE", "type_id": "DOC", "name": "Internal note present", "check": "required",
                "field": "internal_note", "severity": "warning", "status": "rejected"}
    common.save_json(config_file("rules"), RULES + [rejected])
    assert deletion.impact(demo, "field", "F_NOTE")["blocked"] == []


def test_field_with_saved_values_is_blocked(demo, workspace):
    check_before_note_field()
    impact = deletion.impact(demo, "field", "F_REF")  # read by the assistant
    assert impact["blocked"] and impact["offer_switch_off"] is True
    review("draft", fields={"internal_note": "Pagado en efectivo"})
    impact = deletion.impact(demo, "field", "F_NOTE")  # only a review correction
    assert impact["blocked"] and impact["offer_switch_off"] is True
    before = snapshot(workspace)
    with pytest.raises(common.WorkspaceError):
        deletion.delete(demo, "field", "F_NOTE", expected=impact["expected"], confirmed=True)
    assert snapshot(workspace) == before


def test_unused_field_is_deleted_and_its_proposals_withdrawn(demo, api):
    own, = proposals.propose(demo, [{"kind": "field", "target": "F_NOTE", "changes": {"hint": "Top right."},
                                     "reason": "Notes were missed."}])
    other, = proposals.propose(demo, [{"kind": "field", "target": "F_SUP", "changes": {"hint": "Letterhead."},
                                       "reason": "Suppliers were missed."}])
    expected_before = item("fields", "F_NOTE")
    impact = deletion.impact(demo, "field", "F_NOTE")
    assert impact["blocked"] == [] and impact["needs_checkbox"] is False
    deletion.delete(demo, "field", "F_NOTE", expected=impact["expected"])
    assert "F_NOTE" not in ids("fields")
    assert "internal_note" not in [f["name"] for f in project.show(demo)["fields_by_type"]["DOC"]]
    stored = {p["id"]: p for p in common.load_json(proposals.path(demo))}
    assert (stored[own]["status"], stored[other]["status"]) == ("withdrawn", "pending")
    entry, = deletion_entries("field deleted")
    assert entry["detail"]["item"] == "Internal note"
    assert entry["detail"]["before"] == expected_before


# -- invoice types ---------------------------------------------------------------------

def test_invoice_type_used_by_a_result_is_blocked(demo, workspace):
    check()
    impact = deletion.impact(demo, "invoice_type", "DOC")
    assert impact["blocked"] and impact["offer_switch_off"] is True
    before = snapshot(workspace)
    with pytest.raises(common.WorkspaceError):
        deletion.delete(demo, "invoice_type", "DOC", expected=impact["expected"], confirmed=True)
    assert snapshot(workspace) == before


def test_invoice_type_without_dependents_is_deleted_without_checkbox(demo):
    impact = deletion.impact(demo, "invoice_type", "VACIO")
    assert impact["blocked"] == [] and impact["needs_checkbox"] is False and impact["also_deleted"] == []
    deletion.delete(demo, "invoice_type", "VACIO", expected=impact["expected"])
    assert ids("invoice_types") == ["DOC", "OTRO"]
    entry, = deletion_entries("invoice type deleted")
    assert entry["detail"]["item"] == "Tipo sin uso"
    assert entry["detail"]["before"] == INVOICE_TYPES[2]


def test_invoice_type_is_deleted_with_its_fields_rules_and_tips(demo, workspace):
    proposed = PROPOSED_RULE | {"id": "O_P1", "type_id": "OTRO", "field": "ticket_reference",
                                "name": "Ticket reference present"}
    common.save_json(config_file("rules"), RULES + [proposed])
    impact = deletion.impact(demo, "invoice_type", "OTRO")
    assert impact["blocked"] == [] and impact["needs_checkbox"] is True and impact["also_deleted"]
    before = snapshot(workspace)
    with pytest.raises(common.WorkspaceError):
        deletion.delete(demo, "invoice_type", "OTRO", expected=impact["expected"])
    assert snapshot(workspace) == before
    deletion.delete(demo, "invoice_type", "OTRO", expected=impact["expected"], confirmed=True)

    assert ids("invoice_types") == ["DOC", "VACIO"]
    assert ids("fields") == ["F_SUP", "F_NUM", "F_TOT", "F_CUR", "F_REF", "F_NOTE"]
    assert ids("rules") == ["R_TOT", "R_STAMP", "R_OLD", "R_ALL"]  # rules for ALL types stay
    assert ids("learnings") == ["L001"]
    entry, = deletion_entries("invoice type deleted")
    detail = entry["detail"]
    assert detail["item"] == "Otro gasto" and detail["before"] == INVOICE_TYPES[1]
    by_id = lambda rows: sorted(rows, key=lambda row: row["id"])  # noqa: E731
    assert by_id(detail["also_deleted"]["fields"]) == by_id([f for f in FIELDS if f["type_id"] == "OTRO"])
    assert by_id(detail["also_deleted"]["rules"]) == by_id([r for r in RULES if r["type_id"] == "OTRO"] + [proposed])
    assert detail["also_deleted"]["learnings"] == [LEARNINGS[1]]
    for action in ("field deleted", "rule deleted", "tip deleted"):
        assert not deletion_entries(action)

    setup = project.export_setup(demo)
    assert setup["format"] == SETUP_FORMAT
    text = json.dumps(setup, ensure_ascii=False)
    for gone in ('"OTRO"', '"O_TOT"', '"O_REF"', '"O_R1"', '"O_R2"', '"O_P1"', '"L002"'):
        assert gone not in text
    copy = project.import_setup("Copia Ejemplo", json.loads(text))
    copied = common.load_config(copy)
    for key in ("invoice_types", "fields", "rules", "learnings"):
        assert copied[key] == setup[key]


# -- tips --------------------------------------------------------------------------------

def test_tip_is_deleted_and_never_blocked(demo):
    check()
    review("confirmed")
    impact = deletion.impact(demo, "tip", "L001")
    assert impact["blocked"] == [] and impact["needs_checkbox"] is False
    deletion.delete(demo, "tip", "L001", expected=impact["expected"])
    assert ids("learnings") == ["L002"]
    entry, = deletion_entries("tip deleted")
    assert isinstance(entry["detail"]["item"], str) and entry["detail"]["item"]
    assert entry["detail"]["before"] == LEARNINGS[0]


# -- history -----------------------------------------------------------------------------

def test_history_is_append_only_across_deletions(demo, api):
    api(f"/api/guidelines/upload?project={demo}", text_upload("guia-ejemplo.txt", "Las facturas llevan sello."))
    check_before_note_field()
    earlier = history_path().read_text(encoding="utf-8")
    steps = [("tip", "L002", "tip deleted"), ("rule", "R_OLD", "rule deleted"),
             ("field", "F_NOTE", "field deleted"), ("guideline", "guia-ejemplo.txt", "guideline deleted"),
             ("invoice", "receipt-a", "invoice deleted"), ("invoice_type", "VACIO", "invoice type deleted")]
    for kind, item_id, action in steps:
        before = history_path().read_text(encoding="utf-8")
        remove(kind, item_id, confirmed=True)
        after = history_path().read_text(encoding="utf-8")
        assert after.startswith(before)
        added = after[len(before):].splitlines()
        assert [json.loads(line)["action"] for line in added] == [action]
    assert history_path().read_text(encoding="utf-8").startswith(earlier)


# -- HTTP --------------------------------------------------------------------------------

def test_page_asks_for_impact_then_deletes(demo, api):
    impact = api(f"/api/delete/impact?project={demo}&kind=rule&id=R_STAMP")
    assert IMPACT_KEYS <= set(impact)
    assert impact == deletion.impact(demo, "rule", "R_STAMP")
    api(f"/api/delete?project={demo}", {"kind": "rule", "id": "R_STAMP", "expected": impact["expected"],
                                        "confirmed": False})
    assert "R_STAMP" not in [rule["id"] for rule in api(f"/api/config?project={demo}")["rules"]]
    assert deletion_entries("rule deleted")


def test_page_deletes_a_confirmed_invoice_only_with_the_checkbox(demo, api):
    check()
    review("confirmed")
    impact = api(f"/api/delete/impact?project={demo}&kind=invoice&id=receipt-a")
    assert impact["needs_checkbox"] is True
    body = {"kind": "invoice", "id": "receipt-a", "expected": impact["expected"], "confirmed": False}
    api_error(lambda: api(f"/api/delete?project={demo}", body))
    assert [row["id"] for row in api(f"/api/invoices?project={demo}")] == ["receipt-a"]
    api(f"/api/delete?project={demo}", body | {"confirmed": True})
    assert api(f"/api/invoices?project={demo}") == []


def test_blocked_deletion_explains_itself_through_the_page(demo, api, workspace):
    check()  # the reference now has a saved value
    impact = api(f"/api/delete/impact?project={demo}&kind=field&id=F_REF")
    assert impact["blocked"] and impact["offer_switch_off"] is True
    before = snapshot(workspace)
    message = api_error(lambda: api(f"/api/delete?project={demo}", {
        "kind": "field", "id": "F_REF", "expected": impact["expected"], "confirmed": True}))
    assert message
    assert snapshot(workspace) == before


def test_deletion_routes_need_a_project(demo, api, workspace):
    before = snapshot(workspace)
    api_error(lambda: api("/api/delete/impact?kind=rule&id=R_STAMP"))
    api_error(lambda: api("/api/delete", {"kind": "rule", "id": "R_STAMP", "expected": None, "confirmed": True}))
    assert snapshot(workspace) == before


BAD_IDS = ["../x", "a/b.pdf", ".hidden", "unknown"]


@pytest.mark.parametrize("kind", ["invoice", "guideline", "rule", "field", "invoice_type", "tip"])
@pytest.mark.parametrize("bad_id", BAD_IDS)
def test_page_refuses_bad_ids(demo, api, workspace, kind, bad_id):
    base = base_dir()
    # Files a careless path join could reach.
    (base / "x").write_text("bait", encoding="utf-8")
    (base / "x.png").write_bytes(b"bait")
    (base / "guidelines" / "a").mkdir(parents=True, exist_ok=True)
    (base / "guidelines" / "a" / "b.pdf").write_bytes(b"bait")
    (base / "guidelines" / ".hidden").write_bytes(b"bait")
    (base / "invoices" / "a").mkdir(exist_ok=True)
    (base / "invoices" / "a" / "b.pdf").write_bytes(b"bait")
    check()
    before = snapshot(workspace)
    lines = len(history_lines())
    api_error(lambda: api(f"/api/delete/impact?project={demo}&kind={kind}&id={quote(bad_id, safe='')}"))
    api_error(lambda: api(f"/api/delete?project={demo}", {"kind": kind, "id": bad_id, "expected": None,
                                                          "confirmed": True}))
    assert snapshot(workspace) == before
    assert len(history_lines()) == lines


def test_page_refuses_unknown_kind(demo, api, workspace):
    before = snapshot(workspace)
    api_error(lambda: api(f"/api/delete/impact?project={demo}&kind=project&id=demo"))
    api_error(lambda: api(f"/api/delete?project={demo}", {"kind": "project", "id": "demo", "expected": None,
                                                          "confirmed": True}))
    assert snapshot(workspace) == before


def test_invoice_of_another_project_cannot_be_deleted(demo, api, workspace):
    other = project.create("Otro Ejemplo", None)
    upload("receipt-z.png", api, slug=other)
    before = snapshot(workspace)
    api_error(lambda: api(f"/api/delete/impact?project={demo}&kind=invoice&id=receipt-z"))
    api_error(lambda: api(f"/api/delete?project={demo}", {"kind": "invoice", "id": "receipt-z", "expected": None,
                                                          "confirmed": True}))
    assert snapshot(workspace) == before
    assert common.invoice_path(other, "receipt-z").exists()


# -- saving the whole setup list cannot delete -------------------------------------------

@pytest.mark.parametrize("part", ["invoice_types", "fields", "rules", "learnings"])
def test_setup_save_cannot_drop_an_item(demo, api, part):
    file = config_file(part)
    raw = file.read_bytes()
    current = items(part)
    api_error(lambda: api(f"/api/config/{part}?project={demo}", {"value": current[:-1]}, method="PUT"))
    api_error(lambda: api(f"/api/config/{part}?project={demo}", {"value": current[1:], "expected": current},
                          method="PUT"))
    assert file.read_bytes() == raw
    assert not any(entry["action"].endswith("deleted") for entry in map(json.loads, history_lines()))


NEW_ITEMS = {
    "invoice_types": {"id": "NUEVO", "name": "Tipo nuevo", "enabled": True},
    "fields": {"id": "F_NEW", "type_id": "DOC", "name": "project_code", "label": "Project code", "kind": "text",
               "required": False},
    "rules": {"id": "R_NEW", "type_id": "DOC", "name": "Signed", "check": "visual", "severity": "warning",
              "status": "confirmed", "enabled": True},
    "learnings": {"id": "L003", "text": "The date is next to the logo.", "type_id": "DOC", "active": True},
}


@pytest.mark.parametrize("part", ["invoice_types", "fields", "rules", "learnings"])
def test_setup_save_still_adds_and_edits(demo, api, part):
    current = items(part)
    edited = [current[0] | {"description": "Edited on the page."}] + current[1:]
    api(f"/api/config/{part}?project={demo}", {"value": edited, "expected": current}, method="PUT")
    assert items(part) == edited
    added = edited + [NEW_ITEMS[part]]
    api(f"/api/config/{part}?project={demo}", {"value": added}, method="PUT")
    assert items(part) == added


# -- switched-off fields ---------------------------------------------------------------

def test_switched_off_field_is_not_asked_for(demo, api):
    switch_field(api, "F_NOTE", False)
    assert item("fields", "F_NOTE")["enabled"] is False
    names = [field["name"] for field in project.show(demo)["fields_by_type"]["DOC"]]
    assert "internal_note" not in names
    assert {"supplier", "invoice_number", "total_amount", "currency", "reference"} <= set(names)
    switch_field(api, "F_NOTE", True)
    assert "internal_note" in [field["name"] for field in project.show(demo)["fields_by_type"]["DOC"]]


def test_rules_on_a_switched_off_field_are_not_applied(demo, api):
    assert "R_TOT" in [rule["id"] for rule in project.show(demo)["confirmed_rules"]]
    switch_field(api, "F_TOT", False, export_key="")  # not used for the amounts any more
    assert "R_TOT" not in [rule["id"] for rule in project.show(demo)["confirmed_rules"]]
    switch_field(api, "F_TOT", True)
    check()
    assert "R_TOT" in [finding["rule_id"] for finding in results.detail_state(demo, "receipt-a")["result"]["rule_results"]]
    switch_field(api, "F_TOT", False)
    recalculated = results.recalculate(demo, "receipt-a")
    assert "R_TOT" not in [finding["rule_id"] for finding in recalculated["rule_results"]]
    reviewed = review("draft", fields={"supplier": "Proveedor Ejemplo Dos SL"})
    assert "R_TOT" not in [finding["rule_id"] for finding in reviewed["rule_results"]]
    assert "R_STAMP" in [finding["rule_id"] for finding in reviewed["rule_results"]]


def export_cell(header, slug=SLUG):
    table = export.export_table(slug, export.default_layout(), {})
    column = table["headers"].index(header)
    row, = table["rows"]
    return row[column]


def test_export_leaves_a_switched_off_field_empty(demo, api):
    check()
    review("confirmed")
    assert export_cell("Supplier") == SUPPLIER
    switch_field(api, "F_SUP", False)
    assert export_cell("Supplier") is None
    assert export_cell("Total in local currency") not in (None, "", 0)
    switch_field(api, "F_SUP", True)
    assert export_cell("Supplier") == SUPPLIER


@pytest.mark.parametrize("field_id", ["F_TOT", "F_CUR"])
def test_fields_behind_the_euro_amounts_cannot_be_switched_off(demo, api, field_id):
    check()
    review("confirmed")
    raw = config_file("fields").read_bytes()
    fields = [f | {"enabled": False} if f["id"] == field_id else f for f in items("fields")]
    message = api_error(lambda: api(f"/api/config/fields?project={demo}", {"value": fields}, method="PUT"))
    assert "euro" in message
    assert config_file("fields").read_bytes() == raw
    assert deletion.impact(demo, "field", field_id)["offer_switch_off"] is False


def test_in_use_must_be_yes_or_no(demo, api):
    fields = [f | {"enabled": "false"} if f["id"] == "F_NOTE" else f for f in items("fields")]
    api_error(lambda: api(f"/api/config/fields?project={demo}", {"value": fields}, method="PUT"))


def test_switched_off_field_keeps_its_values_and_they_come_back(demo, api):
    check()
    review("draft", fields={"reference": "REF-8"})
    switch_field(api, "F_REF", False)
    saved = review("draft", fields={"supplier": "Proveedor Ejemplo Dos SL"})
    assert saved["review"]["fields"]["supplier"] == "Proveedor Ejemplo Dos SL"
    stored = common.load_json(common.result_path(demo, "receipt-a"))
    assert stored["fields"]["reference"]["value"] == REFERENCE
    assert stored["review"]["fields"]["reference"] == "REF-8"
    review("confirmed", fields={"supplier": "Proveedor Ejemplo Dos SL"})  # the page sends every field it shows
    switch_field(api, "F_REF", True)
    shown = api(f"/api/result/receipt-a?project={demo}")["result"]
    assert shown["fields"]["reference"]["value"] == REFERENCE
    assert shown["review"]["fields"]["reference"] == "REF-8"
    assert shown["review"]["fields"]["supplier"] == "Proveedor Ejemplo Dos SL"


# -- backwards compatibility -----------------------------------------------------------

def test_old_fields_without_enabled_key_load_unchanged_and_can_be_deleted(demo, api):
    assert not any("enabled" in field for field in items("fields"))
    raw = config_file("fields").read_bytes()
    shown = project.show(demo)["fields_by_type"]["DOC"]
    assert [f["name"] for f in shown][:6] == [f["name"] for f in FIELDS if f["type_id"] == "DOC"]
    assert api(f"/api/config?project={demo}")["fields"] == FIELDS
    assert config_file("fields").read_bytes() == raw
    remove("field", "F_NOTE")
    assert items("fields") == [f for f in FIELDS if f["id"] != "F_NOTE"]


def test_old_setup_file_without_new_keys_imports_unchanged(workspace):
    old_setup = {"format": SETUP_FORMAT, "exported_at": "2025-01-01T00:00:00+00:00",
                 "project": {"name": "Antiguo", "funder": "", "period_start": "", "period_end": "", "currency": ""},
                 "invoice_types": INVOICE_TYPES, "fields": FIELDS, "rules": RULES, "learnings": LEARNINGS}
    slug = project.import_setup("Copia Antigua", json.loads(json.dumps(old_setup)))
    config = common.load_config(slug)
    for key in ("invoice_types", "fields", "rules", "learnings"):
        assert config[key] == old_setup[key]
    assert project.export_setup(slug)["format"] == SETUP_FORMAT
    impact = deletion.impact(slug, "tip", "L001")
    deletion.delete(slug, "tip", "L001", expected=impact["expected"])
    assert ids("learnings", slug) == ["L002"]


def test_old_project_without_proposals_file_supports_deletion(demo):
    assert not proposals.path(demo).exists()
    for kind, item_id in (("rule", "R_STAMP"), ("field", "F_NOTE"), ("invoice_type", "VACIO")):
        remove(kind, item_id, confirmed=True)
    assert "R_STAMP" not in ids("rules") and "F_NOTE" not in ids("fields") and "VACIO" not in ids("invoice_types")
    assert proposals.pending(demo) == []


# -- audit follow-ups --------------------------------------------------------------------

def switch_rule(api, rule_id, enabled, slug=SLUG):
    rules = [r | {"enabled": enabled} if r["id"] == rule_id else r for r in items("rules", slug)]
    api(f"/api/config/rules?project={slug}", {"value": rules}, method="PUT")


def test_review_decisions_survive_switching_a_rule_off_and_on(demo, api):
    check(stamp="fail")
    review("draft", rules={"R_STAMP": "passed"}, rule_reasons={"R_STAMP": "The stamp is on the back."})
    switch_rule(api, "R_STAMP", False)
    review("draft", fields={"reference": "REF-8"}, rules={})
    switch_rule(api, "R_STAMP", True)
    stored = common.load_json(common.result_path(demo, "receipt-a"))
    assert stored["review"]["rules"]["R_STAMP"] == "passed"
    assert stored["review"]["rule_reasons"]["R_STAMP"] == "The stamp is on the back."


def test_rule_with_reviewer_decisions_needs_the_checkbox(demo):
    assert deletion.impact(demo, "rule", "R_STAMP")["needs_checkbox"] is False
    check(stamp="fail")
    review("confirmed", rules={"R_STAMP": "passed"}, rule_reasons={"R_STAMP": "The stamp is on the back."})
    impact = deletion.impact(demo, "rule", "R_STAMP")
    assert impact["blocked"] == [] and impact["needs_checkbox"] is True
    with pytest.raises(common.WorkspaceError):
        deletion.delete(demo, "rule", "R_STAMP", expected=impact["expected"])
    deletion.delete(demo, "rule", "R_STAMP", expected=impact["expected"], confirmed=True)
    assert "R_STAMP" not in ids("rules")


def test_stale_setup_save_reports_the_change_first(demo, api):
    stale = items("rules")
    rules = stale + [NEW_ITEMS["rules"]]
    api(f"/api/config/rules?project={demo}", {"value": rules, "expected": stale}, method="PUT")
    message = api_error(lambda: api(f"/api/config/rules?project={demo}", {"value": stale, "expected": stale},
                                    method="PUT"))
    assert "changed" in message


def test_deleting_an_invoice_keeps_its_pending_review_effects(demo):
    check()
    path = common.result_path(demo, "receipt-a")
    stored = common.load_json(path)
    stored["_pending_effects"] = [{"id": "effect-1", "who": "staff", "action": "review saved", "at": "2025-01-01T00:00:00+00:00",
                                   "type_id": "DOC", "tip": "", "detail": {"invoice": "receipt-a", "status": "draft"}}]
    common.save_json(path, stored)
    remove("invoice", "receipt-a")
    actions = [json.loads(line)["action"] for line in history_lines()]
    assert actions[-2:] == ["review saved", "invoice deleted"]


def test_deleting_a_duplicate_says_the_other_copy_still_shows_the_warning(demo, api):
    upload("receipt-b.png", api)
    check()
    check("receipt-b")
    impact = deletion.impact(demo, "invoice", "receipt-a")  # receipt-b, checked later, warns about receipt-a
    assert any("same invoice number" in text for text in impact["kept"])


# -- audit round 2 -----------------------------------------------------------------------

def test_a_new_rule_never_reuses_a_deleted_rule_id(demo):
    import rules as rule_tool
    common.save_json(config_file("rules"), RULES + [PROPOSED_RULE | {"id": "P001"}])
    remove("rule", "P001")
    draft = {k: PROPOSED_RULE[k] for k in ("type_id", "name", "check", "field", "severity", "source")}
    rule_tool.propose(demo, [draft | {"name": "Another rule", "description": "Invented.", "hint": "Top right.", "reason": "Required by the guideline."}])
    assert "P001" not in ids("rules")


def test_a_tip_saved_after_a_deletion_gets_its_own_id(demo):
    common.save_json(config_file("learnings"), LEARNINGS + [{"id": "L003", "text": "Third tip.", "type_id": "DOC",
                                                              "active": True}])
    remove("tip", "L002")
    check()
    review("draft", learning="The reference is under the logo.")
    tip_ids = ids("learnings")
    assert len(tip_ids) == len(set(tip_ids)) == 3 and "L002" not in tip_ids


def test_field_read_without_a_value_is_still_in_use(demo):
    check()
    path = common.result_path(demo, "receipt-a")
    stored = common.load_json(path)
    stored["fields"]["internal_note"] = {"value": None, "status": "not_found"}
    common.save_json(path, stored)
    impact = deletion.impact(demo, "field", "F_NOTE")
    assert impact["blocked"] and impact["offer_switch_off"] is True


def test_rule_decision_survives_switching_off_and_on_across_several_saves(demo, api):
    check(stamp="fail")
    review("draft", rules={"R_STAMP": "passed"}, rule_reasons={"R_STAMP": "The stamp is on the back."})
    switch_rule(api, "R_STAMP", False)
    review("draft", fields={"reference": "REF-8"}, rules={})
    switch_rule(api, "R_STAMP", True)
    saved = review("draft", fields={"reference": "REF-9"}, rules={})
    finding = next(f for f in saved["rule_results"] if f["rule_id"] == "R_STAMP")
    assert finding["outcome"] == "passed" and finding["review_reason"] == "The stamp is on the back."


def test_a_waiting_recheck_is_not_counted_twice(demo):
    check()
    review("confirmed")
    results.save(SLUG, "receipt-a", reading(reference="REF-9"), intent="recheck",
                 expected_revision=revision())  # waits to be compared
    assert "1 checked invoice is" in " ".join(deletion.impact(demo, "invoice_type", "DOC")["blocked"])


def test_rule_deletion_with_an_unreadable_result_asks_for_the_checkbox(demo):
    (base_dir() / "results" / "broken.json").write_text("{not json", encoding="utf-8")
    assert deletion.impact(demo, "rule", "R_STAMP")["needs_checkbox"] is True


def test_setup_import_checks_in_use_flags(workspace):
    for bad in ({"id": "F_TOT", "enabled": False}, {"id": "F_NOTE", "enabled": "no"}):
        fields = [f | bad if f["id"] == bad["id"] else f for f in FIELDS]
        setup = {"format": SETUP_FORMAT, "project": {"name": "Antiguo"}, "invoice_types": INVOICE_TYPES,
                 "fields": fields, "rules": RULES, "learnings": LEARNINGS}
        with pytest.raises(common.WorkspaceError):
            project.import_setup("Importado Ejemplo", setup)


# -- audit round 3 -----------------------------------------------------------------------

def test_the_page_cannot_reuse_a_deleted_id(demo, api):
    deleted = item("rules", "R_STAMP")
    remove("rule", "R_STAMP")
    assert "R_STAMP" in api(f"/api/config?project={demo}")["retired_ids"]
    rules = items("rules") + [deleted | {"name": "A new rule"}]
    api_error(lambda: api(f"/api/config/rules?project={demo}", {"value": rules}, method="PUT"))
    assert "R_STAMP" not in ids("rules")


def test_report_summary_leaves_switched_off_fields_empty(demo, api):
    check()
    stored = results.detail_state(demo, "receipt-a")["result"]
    assert report.summary_row(stored, {"DOC": "Documento"}, common.load_config(demo))[
        report.SUMMARY_COLUMNS.index("Currency")] == "XAF"
    fields = [f | {"export_key": ""} if f["id"] == "F_CUR" else f for f in items("fields")]
    api(f"/api/config/fields?project={demo}", {"value": fields}, method="PUT")
    switch_field(api, "F_CUR", False)
    row = report.summary_row(stored, {"DOC": "Documento"}, common.load_config(demo))
    assert row[report.SUMMARY_COLUMNS.index("Currency")] is None


def test_a_switched_off_invoice_number_warns_in_neither_direction(demo, api):
    upload("receipt-b.png", api)
    check()
    switch_field(api, "F_NUM", False)
    results.save(SLUG, "receipt-b", reading())
    stored = common.load_json(common.result_path(demo, "receipt-b"))
    assert "DUPLICATE_NUMBER" not in [f["rule_id"] for f in stored["rule_results"]]


@pytest.mark.parametrize("damaged", ["{broken", '"text"'])
def test_an_invoice_with_a_damaged_result_can_be_deleted(demo, damaged):
    check()
    common.result_path(demo, "receipt-a").write_text(damaged, encoding="utf-8")
    remove("invoice", "receipt-a")
    assert not common.invoice_files(demo)
    assert not common.result_path(demo, "receipt-a").exists()
    assert deletion_entries("invoice deleted")


def test_a_field_cannot_be_deleted_if_a_switched_off_field_would_then_fill_the_total(demo, api):
    fields = items("fields") + [{"id": "F_GRAND", "type_id": "DOC", "name": "grand_total", "label": "Grand total",
                                 "kind": "amount", "export_key": "total_local"}]
    fields = [f | {"enabled": False} if f["id"] == "F_TOT" else f for f in fields]
    api(f"/api/config/fields?project={demo}", {"value": fields}, method="PUT")
    impact = deletion.impact(demo, "field", "F_GRAND")
    assert any("switched off" in text for text in impact["blocked"])


def test_hidden_files_are_not_listed_as_guidelines(demo, api):
    (base_dir() / "guidelines").mkdir(exist_ok=True)
    (base_dir() / "guidelines" / ".DS_Store").write_bytes(b"system file")
    assert ".DS_Store" not in api(f"/api/config?project={demo}")["guidelines"]


def test_dialog_names_a_staff_draft_on_a_confirmed_invoice(demo):
    check()
    review("confirmed")
    review("draft", fields={"reference": "REF-8"})
    impact = deletion.impact(demo, "invoice", "receipt-a")
    assert any("draft" in text for text in impact["also_deleted"])


def test_interrupted_type_deletion_recovers_before_read(demo, api):
    base = common.project_dir(demo)
    original_types = (base / "invoice_types.json").read_bytes()
    original_fields = (base / "fields.json").read_bytes()
    journal = deletion._backup_deletion(demo, "invoice_type", "VACIO")
    common.save_json(base / "invoice_types.json", [
        item for item in common.load_json(base / "invoice_types.json") if item["id"] != "VACIO"
    ])
    config = api("/api/config?project=demo")
    assert any(item["id"] == "VACIO" for item in config["invoice_types"])
    assert (base / "invoice_types.json").read_bytes() == original_types
    assert (base / "fields.json").read_bytes() == original_fields
    assert not journal.exists()


def test_deletion_rolls_back_after_partial_failure(demo, monkeypatch):
    base = common.project_dir(demo)
    before = {name: (base / name).read_bytes() for name in ("invoice_types.json", "fields.json", "rules.json")}
    module = importlib.import_module("deletion")
    original = module.save_json
    def fail(path, data):
        if path.name == "fields.json":
            raise OSError("simulated disk error")
        original(path, data)
    monkeypatch.setattr(module, "save_json", fail)
    impact = deletion.impact(demo, "invoice_type", "OTRO")
    with pytest.raises(OSError):
        deletion.delete(demo, "invoice_type", "OTRO", expected=impact["expected"], confirmed=True)
    assert all((base / name).read_bytes() == content for name, content in before.items())


def test_rule_deletion_rejects_new_dependent_proposal(demo):
    impact = deletion.impact(demo, "rule", "R_STAMP")
    common.save_json(common.project_dir(demo) / "proposals.json", [
        {"id": "C999", "kind": "rule", "target": "R_STAMP", "status": "pending"}
    ])
    with pytest.raises(common.WorkspaceError, match="changed"):
        deletion.delete(demo, "rule", "R_STAMP", expected=impact["expected"], confirmed=True)


def test_published_marks_keep_numbers_when_hidden_or_reenabled(demo):
    result = {"type_id": "DOC", "fields": {
        "reference": {"value": "A", "page": 1, "box": [0.1, 0.1, 0.2, 0.2], "status": "uncertain"},
        "supplier": {"value": "B", "page": 1, "box": [0.3, 0.3, 0.4, 0.4], "status": "found"}
    }, "rule_results": []}
    marks = server.marks_for(result)
    result["published_marks"] = marks
    assert [mark["number"] for mark in marks] == [1, 2]
    base = common.project_dir(demo)
    fields = common.load_json(base / "fields.json")
    next(field for field in fields if field["name"] == "reference")["enabled"] = False
    common.save_json(base / "fields.json", fields)
    assert [mark["number"] for mark in server.visible_marks(demo, result)] == [2]
    result["published_marks"] = server.marks_for(result, {"reference"})
    next(field for field in fields if field["name"] == "reference")["enabled"] = True
    common.save_json(base / "fields.json", fields)
    assert [mark["label"] for mark in server.visible_marks(demo, result)] == ["supplier"]


def test_project_read_waits_for_in_progress_deletion(demo, api, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    module = importlib.import_module("deletion")
    original = module.save_json
    at_write, release = threading.Event(), threading.Event()

    def pause(path, data):
        original(path, data)
        if path.name == "invoice_types.json" and not at_write.is_set():
            at_write.set()
            assert release.wait(3)

    impact = deletion.impact(demo, "invoice_type", "OTRO")
    monkeypatch.setattr(module, "save_json", pause)
    with ThreadPoolExecutor(max_workers=2) as pool:
        delete_future = pool.submit(deletion.delete, demo, "invoice_type", "OTRO",
                                    expected=impact["expected"], confirmed=True)
        assert at_write.wait(3)
        read_future = pool.submit(api, "/api/config?project=demo")
        try:
            assert not read_future.done()
        finally:
            release.set()
        delete_future.result(timeout=3)
        config = read_future.result(timeout=3)
    assert all(item["id"] != "OTRO" for item in config["invoice_types"])
    assert all(item["type_id"] != "OTRO" for item in config["fields"])


def test_committed_delete_retries_history_without_restoring_item(demo, api, monkeypatch):
    module = importlib.import_module("deletion")
    original = module.log
    calls = 0

    def fail_once(*args):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise OSError("history temporarily unavailable")
        return original(*args)

    impact = deletion.impact(demo, "tip", "L002")
    monkeypatch.setattr(module, "log", fail_once)
    with pytest.raises(OSError):
        deletion.delete(demo, "tip", "L002", expected=impact["expected"])
    config = api("/api/config?project=demo")
    assert all(item["id"] != "L002" for item in config["learnings"])
    assert len(deletion_entries("tip deleted")) == 1
    api("/api/config?project=demo")
    assert len(deletion_entries("tip deleted")) == 1


def test_interrupted_deletion_recovers_before_project_show(demo):
    base = common.project_dir(demo)
    original = (base / "invoice_types.json").read_bytes()
    journal = deletion._backup_deletion(demo, "invoice_type", "VACIO")
    common.save_json(base / "invoice_types.json", [
        item for item in common.load_json(base / "invoice_types.json") if item["id"] != "VACIO"
    ])
    shown = project.show(demo)
    assert any(item["id"] == "VACIO" for item in shown["invoice_types"])
    assert (base / "invoice_types.json").read_bytes() == original
    assert not journal.exists()


def test_rule_deletion_rejects_review_changed_after_confirmation(demo):
    check()
    review("confirmed", rules={"R_STAMP": "passed"})
    impact = deletion.impact(demo, "rule", "R_STAMP")
    common.save_json(common.project_dir(demo) / "results" / "another.json", {
        "invoice": "another", "type_id": "DOC", "review": {"status": "confirmed", "rules": {"R_STAMP": "passed"}}
    })
    with pytest.raises(common.WorkspaceError, match="changed"):
        deletion.delete(demo, "rule", "R_STAMP", expected=impact["expected"], confirmed=True)


def test_process_exit_mid_deletion_recovers_before_cli_read(demo, workspace):
    import subprocess
    base = common.project_dir(demo)
    original = (base / "invoice_types.json").read_bytes()
    impact = deletion.impact(demo, "invoice_type", "OTRO")
    script = """
import json, os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import common, deletion
common.ROOT = Path(sys.argv[2])
common.PROJECTS = common.ROOT / "projects"
original = deletion.save_json
def crash(path, data):
    if path.name == "fields.json":
        os._exit(73)
    return original(path, data)
deletion.save_json = crash
deletion.delete("demo", "invoice_type", "OTRO", expected=json.loads(sys.argv[3]), confirmed=True)
"""
    completed = subprocess.run([sys.executable, "-c", script, str(ROOT / "tools"), str(workspace),
                                json.dumps(impact["expected"])], timeout=10)
    assert completed.returncode == 73
    assert (base / "invoice_types.json").read_bytes() != original
    shown = project.show(demo)
    assert any(item["id"] == "OTRO" for item in shown["invoice_types"])
    assert (base / "invoice_types.json").read_bytes() == original


def test_deletion_waits_for_render_and_leaves_no_page_cache(demo, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import pages

    impact = deletion.impact(demo, "invoice", "receipt-a")
    opened, release = threading.Event(), threading.Event()
    original_open = pages.Image.open

    def pause_after_source_read(*args, **kwargs):
        image = original_open(*args, **kwargs)
        opened.set()
        assert release.wait(5)
        return image

    monkeypatch.setattr(pages.Image, "open", pause_after_source_read)
    with ThreadPoolExecutor(max_workers=2) as pool:
        render_future = pool.submit(pages.render, demo, "receipt-a")
        assert opened.wait(5)
        delete_future = pool.submit(deletion.delete, demo, "invoice", "receipt-a",
                                    expected=impact["expected"])
        try:
            assert not delete_future.done()
        finally:
            release.set()
        assert render_future.result(timeout=10)
        delete_future.result(timeout=10)
    assert not common.work_dir(demo, "receipt-a").exists()
    assert not (common.project_dir(demo) / "invoices" / "receipt-a.png").exists()


def test_invoice_delete_removes_only_its_numbered_legacy_page_images(demo):
    marked = base_dir() / "results" / "marked"
    marked.mkdir(parents=True, exist_ok=True)
    owned = [marked / "receipt-a-page-1.png", marked / "receipt-a-page-23.png"]
    unrelated = [marked / "receipt-a-page-note.png", marked / "receipt-a-other-page-1.png"]
    for path in owned + unrelated:
        path.write_bytes(b"synthetic")
    impact = deletion.impact(demo, "invoice", "receipt-a")
    deletion.delete(demo, "invoice", "receipt-a", expected=impact["expected"])
    assert all(not path.exists() for path in owned)
    assert all(path.exists() for path in unrelated)


def test_shared_rule_blocks_removal_of_its_field_and_type(demo):
    shared = {
        "id": "SHARED", "name": "Shared reference", "type_id": "DOC", "type_ids": ["DOC", "OTRO"],
        "field": "reference", "check": "required", "status": "confirmed",
    }
    common.save_json(config_file("rules"), RULES + [shared])
    for kind, item_id in (("field", "F_REF"), ("invoice_type", "OTRO")):
        impact = deletion.impact(demo, kind, item_id)
        assert any("Shared reference" in reason for reason in impact["blocked"])
        with pytest.raises(common.WorkspaceError):
            deletion.delete(demo, kind, item_id, expected=impact["expected"], confirmed=True)
    assert "SHARED" in ids("rules")


@pytest.mark.parametrize("where", ["supplier", "review", "candidate"] )
def test_field_in_supplier_reading_or_correction_cannot_be_deleted(demo, where):
    check()
    path = common.result_path(demo, "receipt-a")
    stored = common.load_json(path)
    reading = stored
    if where == "candidate":
        reading = {"type_id": "DOC", "supplier_invoices": [{"fields": {"internal_note": {"value": "x"}}}]}
        stored["pending_recheck"] = {"result": reading}
    elif where == "supplier":
        reading["supplier_invoices"] = [{"fields": {"internal_note": {"value": "x"}}}]
    else:
        reading.setdefault("review", {})["supplier_fields"] = {"0": {"internal_note": "x"}}
    common.save_json(path, stored)
    impact = deletion.impact(demo, "field", "F_NOTE")
    assert impact["blocked"]
    with pytest.raises(common.WorkspaceError):
        deletion.delete(demo, "field", "F_NOTE", expected=impact["expected"], confirmed=True)


def test_supplier_fields_hide_and_reappear_without_renumbering(demo):
    import report
    result = {"type_id": "DOC", "fields": {"reference": {"value": "A", "page": 1, "box": [0.1, 0.1, 0.2, 0.2]}},
              "supplier_invoices": [{"fields": {"reference": {"value": "B", "page": 1, "box": [0.3, 0.3, 0.4, 0.4]},
                                                 "supplier": {"value": "C", "page": 1, "box": [0.5, 0.5, 0.6, 0.6]}}}],
              "rule_results": []}
    result["published_marks"] = server.marks_for(result)
    assert [mark["number"] for mark in result["published_marks"]] == [1, 2, 3]
    path = common.project_dir(demo) / "fields.json"
    fields = common.load_json(path)
    next(field for field in fields if field["name"] == "reference")["enabled"] = False
    common.save_json(path, fields)
    assert [mark["number"] for mark in server.visible_marks(demo, result)] == [3]
    assert "supplier_invoice_1.reference" not in [f["id"] for f in report.invoice_results(demo, "receipt-a", result)["fields"]]
    next(field for field in fields if field["name"] == "reference")["enabled"] = True
    common.save_json(path, fields)
    assert [mark["number"] for mark in server.visible_marks(demo, result)] == [1, 2, 3]
    assert "supplier_invoice_1.reference" in [f["id"] for f in report.invoice_results(demo, "receipt-a", result)["fields"]]


def test_field_deletion_rechecks_supplier_readings_after_impact(demo):
    check_before_note_field()
    impact = deletion.impact(demo, "field", "F_NOTE")
    assert not impact["blocked"]
    path = common.result_path(demo, "receipt-a")
    stored = common.load_json(path)
    stored["pending_recheck"] = {"result": {"type_id": "DOC", "supplier_invoices": [
        {"fields": {"internal_note": {"value": "new"}}}]}}
    common.save_json(path, stored)
    with pytest.raises(common.WorkspaceError):
        deletion.delete(demo, "field", "F_NOTE", expected=impact["expected"], confirmed=True)
    assert item("fields", "F_NOTE")
