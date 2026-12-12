import json
import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import common  # noqa: E402
import grid  # noqa: E402
import results  # noqa: E402
from values import parse_amount, parse_date  # noqa: E402


@pytest.fixture()
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "PROJECTS", tmp_path / "projects")
    monkeypatch.setattr(common, "WORKSPACE_FILE", tmp_path / "workspace.json")
    base = tmp_path / "projects" / "demo"
    (base / "invoices").mkdir(parents=True)
    common.save_json(base / "project.json", {"name": "Demo", "period_start": "2025-01-01", "period_end": "2025-12-31"})
    common.save_json(base / "invoice_types.json", [{"id": "VOL", "name": "Volunteers", "enabled": True}])
    common.save_json(base / "fields.json", [
        {"id": "F1", "type_id": "VOL", "name": "total_amount", "label": "Amount", "kind": "amount", "required": True},
        {"id": "F2", "type_id": "VOL", "name": "invoice_date", "label": "Date", "kind": "date", "required": True},
        {"id": "F3", "type_id": "VOL", "name": "invoice_number", "label": "Number", "kind": "text", "required": False},
    ])
    common.save_json(base / "rules.json", [
        {"id": "R1", "type_id": "VOL", "name": "amount present", "check": "required", "field": "total_amount",
         "severity": "error", "status": "confirmed", "enabled": True},
        {"id": "R2", "type_id": "VOL", "name": "date in period", "check": "date_in_period", "field": "invoice_date",
         "severity": "error", "status": "confirmed", "enabled": True},
        {"id": "R3", "type_id": "VOL", "name": "stamp", "check": "visual", "severity": "error",
         "status": "confirmed", "enabled": True},
        {"id": "R4", "type_id": "VOL", "name": "not yet confirmed", "check": "visual", "severity": "error",
         "status": "rejected", "enabled": True},
    ])
    common.save_json(base / "learnings.json", [])
    Image.new("RGB", (600, 800), "white").save(base / "invoices" / "receipt-a.png")
    common.set_current_project("demo")
    return "demo"


def draft(date="28 août 2025", stamp="pass", number="A-1"):
    return {
        "type_id": "VOL",
        "fields": {
            "total_amount": {"value": "30.000", "status": "found", "page": 1, "box": [0.7, 0.4, 0.9, 0.45]},
            "invoice_date": {"value": date, "status": "found", "page": 1, "box": [0.6, 0.1, 0.9, 0.15]},
            "invoice_number": {"value": number, "status": "found"},
        },
        "visual": {"R3": {"verdict": stamp, "reason": "Stamp seen", "page": 1, "box": [0.2, 0.5, 0.6, 0.7]}},
        "questions": [],
        "summary": "Test",
    }


def test_values():
    assert parse_amount("30.000") == 30000
    assert parse_amount("1.234,56 EUR") == 1234.56
    assert parse_amount("1,234.56") == 1234.56
    assert parse_amount("30 000 FCFA") == 30000
    assert parse_date("28 août 2025").isoformat() == "2025-08-28"
    assert parse_date("12 de marzo de 2026").isoformat() == "2026-03-12"
    assert parse_date("03/04/2025").isoformat() == "2025-04-03"
    assert parse_date("Oct. 3, 2024").isoformat() == "2024-10-03"
    assert parse_date("October 3 2024").isoformat() == "2024-10-03"
    assert parse_date("31-Dec-2024").isoformat() == "2024-12-31"
    assert parse_date("18 Septembre 2025").isoformat() == "2025-09-18"
    assert parse_date("28-10-25").isoformat() == "2025-10-28"
    assert parse_date("Feb. 30, 2024") is None


def test_preview_and_visual_completeness(project):
    rules_path = common.project_dir(project) / "rules.json"
    rules = common.load_json(rules_path)
    rules.extend([
        {"id": "COMMON", "type_id": "ALL", "name": "Common", "check": "visual", "status": "confirmed"},
        {"id": "OTHER", "type_id": "OTHER", "name": "Other", "check": "visual", "status": "confirmed"},
    ])
    common.save_json(rules_path, rules)
    reading = draft()
    with pytest.raises(common.WorkspaceError, match="COMMON"):
        results.save(project, "receipt-a", reading, dry_run=True)
    assert not common.result_path(project, "receipt-a").exists()
    reading["visual"]["COMMON"] = {"verdict": "not_applicable", "reason": "This is not a flight."}
    preview = results.save(project, "receipt-a", reading, dry_run=True)
    assert not common.result_path(project, "receipt-a").exists()
    assert {r["rule_id"]: r["outcome"] for r in preview["rule_results"]}["COMMON"] == "not_applicable"
    reading["visual"]["COMMON"]["reason"] = ""
    with pytest.raises(common.WorkspaceError, match="reason for not_applicable"):
        results.save(project, "receipt-a", reading)
    assert not common.result_path(project, "receipt-a").exists()


def test_grid_boxes():
    assert grid.range_box("A1") == [0, 0, 1 / 12, 1 / 16]
    assert grid.refine_box("K9:J8", None) == [round(9 / 12, 4), round(7 / 16, 4), round(11 / 12, 4), round(9 / 16, 4)]
    box = grid.refine_box("A1:B2", "b2:c3")
    assert box == [round(2 / 12 * 1 / 4, 4), round(2 / 16 * 1 / 4, 4), round(2 / 12 * 3 / 4, 4), round(2 / 16 * 3 / 4, 4)]
    with pytest.raises(grid.GridError):
        grid.range_box("M1")


def test_save_checks_and_marks(project):
    summary = results.save(project, "receipt-a", draft())
    assert summary["status"] == "passes"
    saved = common.load_json(common.result_path(project, "receipt-a"))
    outcomes = {o["rule_id"]: o["outcome"] for o in saved["rule_results"]}
    assert outcomes == {"R1": "passed", "R2": "passed", "R3": "passed"}
    assert Path(summary["marked_pdf"]).exists()


def test_invalid_draft_is_rejected_and_not_kept(project):
    bad = draft()
    bad["fields"]["unknown_field"] = {"value": "x", "status": "found"}
    with pytest.raises(common.WorkspaceError):
        results.save(project, "receipt-a", bad)
    assert not common.result_path(project, "receipt-a").exists()


def test_date_outside_period_fails(project):
    summary = results.save(project, "receipt-a", draft(date="12/03/2026"))
    assert summary["status"] == "fails rules"
    assert "date in period" in summary["failed"]


def test_review_overrides(project):
    results.save(project, "receipt-a", draft(stamp="fail"))
    review = results.save_review(project, "receipt-a", {
        "revision": results.detail_state(project, "receipt-a")["revision"],
        "status": "confirmed", "fields": {"total_amount": "35.000"}, "rules": {"R3": "passed"},
        "rule_reasons": {"R3": "The stamp is visible."},
    })
    assert review["status"] == "passes"
    assert review["review"]["fields"]["total_amount"] == "35.000"
    assert next(rule for rule in review["rule_results"] if rule["rule_id"] == "R3")["outcome"] == "passed"


def test_duplicate_invoice_numbers(project):
    base = common.PROJECTS / project / "invoices"
    Image.new("RGB", (600, 800), "white").save(base / "receipt-b.png")
    results.save(project, "receipt-a", draft(number="A-1"))
    summary = results.save(project, "receipt-b", draft(number="a-1 "))
    assert "Invoice number used only once" in summary["failed"]


@pytest.mark.parametrize("label,first,second,expected", [
    ("Funds request number", "11878", "0011878", True),
    ("Funds request number", "0000", "0", True),
    ("Funds request number", "A-11878", "A-0011878", False),
    ("Supplier invoice number", "11878", "0011878", False),
])
def test_duplicate_number_normalization_respects_field_meaning(project, label, first, second, expected):
    folder = common.PROJECTS / project
    fields = common.load_json(folder / "fields.json")
    next(field for field in fields if field["name"] == "invoice_number")["label"] = label
    common.save_json(folder / "fields.json", fields)
    Image.new("RGB", (600, 800), "white").save(folder / "invoices" / "receipt-b.png")

    results.save(project, "receipt-a", draft(number=first))
    summary = results.save(project, "receipt-b", draft(number=second))

    assert ("Invoice number used only once" in summary["failed"]) is expected
    saved = common.load_json(common.result_path(project, "receipt-b"))
    assert saved["fields"]["invoice_number"]["value"] == second


def test_history_is_written(project):
    results.save(project, "receipt-a", draft())
    actions = [e["action"] for e in common.read_history(project)]
    assert "invoice checked" in actions


def test_skills_have_frontmatter():
    root = Path(__file__).resolve().parents[1] / "skills"
    for skill in root.iterdir():
        if skill.is_dir():
            text = (skill / "SKILL.md").read_text(encoding="utf-8")
            assert text.startswith("---\n")
            header = text.split("---")[1]
            assert f"name: {skill.name}" in header and "description:" in header


def test_proposals_apply_only_after_approval(project):
    import proposals
    common.save_json(common.result_path(project, "receipt-a"), {"review": {"status": "confirmed"}})
    ids = proposals.propose(project, [{"kind": "field", "target": "F3", "changes": {"hint": "Use the funds request number."},
                                       "reason": "Reviewers expected the funds request number.", "evidence": ["receipt-a"]}])
    fields = {f["id"]: f for f in common.load_json(common.PROJECTS / project / "fields.json")}
    assert "hint" not in fields["F3"]
    proposals.decide(project, ids[0], approve=True)
    fields = {f["id"]: f for f in common.load_json(common.PROJECTS / project / "fields.json")}
    assert fields["F3"]["hint"] == "Use the funds request number."
    assert proposals.pending(project) == []
    with pytest.raises(common.WorkspaceError):
        proposals.decide(project, ids[0], approve=True)


def test_proposal_rejected_when_item_changed_meanwhile(project):
    import proposals
    ids = proposals.propose(project, [{"kind": "rule", "target": "R3", "changes": {"hint": "Look at the stamp."},
                                       "reason": "Stamps were missed."}])
    rules = common.load_json(common.PROJECTS / project / "rules.json")
    next(r for r in rules if r["id"] == "R3")["hint"] = "Edited by a person"
    common.save_json(common.PROJECTS / project / "rules.json", rules)
    with pytest.raises(common.WorkspaceError):
        proposals.decide(project, ids[0], approve=True)


def test_setup_export_and_import(project):
    import project as project_tool
    setup = project_tool.export_setup(project)
    assert "invoices" not in json.dumps(setup)
    slug = project_tool.import_setup("Colleague copy", setup)
    assert common.load_json(common.PROJECTS / slug / "rules.json") == setup["rules"]
    assert common.load_json(common.PROJECTS / slug / "project.json")["name"] == "Colleague copy"
    with pytest.raises(common.WorkspaceError):
        project_tool.import_setup("Bad", {"format": "something else"})


def test_register_row_uses_supplier_invoice_details():
    from report import REGISTER_COLUMNS, register_row
    config = {"fields": [
        {"type_id": "T", "name": "invoice_number", "label": "Funds request number"},
        {"type_id": "T", "name": "invoice_date", "label": "Funds request date"},
    ]}
    result = {"invoice": "receipt-a", "type_id": "T", "file": "receipt.pdf", "fields": {
        "invoice_number": {"value": "request-1"},
        "invoice_date": {"value": "01/01/2025"},
        "supplier_invoice_number": {"value": "supplier-2"},
        "supplier_invoice_date": {"value": "02/01/2025"},
        "total_amount": {"value": "240000"},
    }}
    row = dict(zip(REGISTER_COLUMNS, register_row(result, config)))
    assert row["Invoice Number"] == "supplier-2"
    assert row["Date"] == "02/01/2025"
    assert row["Source file"] == "receipt.pdf"
    del result["fields"]["supplier_invoice_number"]
    del result["fields"]["supplier_invoice_date"]
    row = dict(zip(REGISTER_COLUMNS, register_row(result, config)))
    assert row["Invoice Number"] is None
    assert row["Date"] is None


def test_reviewer_can_adjust_field_evidence_and_pdf_has_summary(project):
    import pypdfium2
    results.save(project, "receipt-a", draft())
    location = {"page": 1, "box": [0.1, 0.2, 0.4, 0.3]}
    review = results.save_review(project, "receipt-a", {
        "revision": results.detail_state(project, "receipt-a")["revision"],
        "status": "draft", "fields": {}, "rules": {},
        "evidence": {"fields": {"total_amount": location}, "rules": {}},
    })
    assert review["review"]["evidence"]["fields"]["total_amount"] == location
    from marks import marks_for
    assert any(mark["box"] == location["box"] for mark in marks_for(review))
    pdf = common.PROJECTS / project / "results" / review["marked_file"]
    document = pypdfium2.PdfDocument(str(pdf))
    assert len(document) >= 2
    assert document[0].get_width() > 0


def test_reversed_rule_requires_reason(project):
    results.save(project, "receipt-a", draft(stamp="fail"))
    revision = results.detail_state(project, "receipt-a")["revision"]
    with pytest.raises(common.WorkspaceError, match="Explain why"):
        results.save_review(project, "receipt-a", {
            "revision": revision, "status": "draft", "fields": {}, "rules": {"R3": "passed"},
            "rule_reasons": {},
        })


def test_improvements_use_confirmed_reviews_only(project):
    import proposals

    base = common.PROJECTS / project / "results"
    common.save_json(base / "confirmed.json", {
        "type_id": "VOLUNTARIOS",
        "fields": {"total_amount": {"value": "10"}},
        "review": {"status": "confirmed", "fields": {"total_amount": "20"}},
        "pending_recheck": {"result": {"review": {"status": "draft", "fields": {"total_amount": "99"}}}},
    })
    common.save_json(base / "draft.json", {
        "type_id": "VOLUNTARIOS",
        "review": {"status": "draft", "fields": {"total_amount": "30"}},
    })
    corrections = proposals.corrections(project)["corrections"]
    assert [(item["invoice"], item["reviewer"]) for item in corrections] == [("confirmed", "20")]

    proposal = {"kind": "field", "target": "F3", "changes": {"hint": "Use the total."},
                "reason": "A reviewer corrected the total.", "evidence": ["draft"]}
    with pytest.raises(common.WorkspaceError, match="confirm the review"):
        proposals.propose(project, [proposal])
    assert proposals.pending(project) == []
    proposal["evidence"] = ["confirmed"]
    assert proposals.propose(project, [proposal])


# -- #2 project detail proposals ------------------------------------------------

PROJECT_INFO = "Project information"


def project_details(slug):
    return common.load_json(common.PROJECTS / slug / "project.json")


def set_project_details(slug, **values):
    details = project_details(slug)
    details.update(values)
    common.save_json(common.PROJECTS / slug / "project.json", details)
    return details


def project_draft(changes, target="project", reason="The project information states these values."):
    return {"kind": "project", "target": target, "changes": changes, "reason": reason, "evidence": [PROJECT_INFO]}


def test_project_detail_proposal_waits_for_approval_then_applies(project):
    import proposals
    before = set_project_details(project, period_start="", period_end="")
    raw = (common.PROJECTS / project / "project.json").read_bytes()
    changes = {"period_start": "2025-03-01", "period_end": "2026-02-28"}
    ids = proposals.propose(project, [project_draft(changes)])
    assert (common.PROJECTS / project / "project.json").read_bytes() == raw
    waiting = proposals.pending(project)
    assert len(waiting) == 1
    proposal = waiting[0]
    assert proposal["id"] == ids[0]
    assert proposal["kind"] == "project" and proposal["target"] == "project"
    assert proposal["target_name"] == "Project details"
    assert proposal["before"] == {"period_start": "", "period_end": ""}
    assert proposal["after"] == changes
    assert proposal["evidence"] == [PROJECT_INFO]
    assert proposal["status"] == "pending"

    proposals.decide(project, ids[0], approve=True)
    assert project_details(project) == before | changes
    assert proposals.pending(project) == []
    approved = [e for e in common.read_history(project) if e["action"] == "proposal approved"]
    assert approved
    assert approved[0]["detail"]["before"] == {"period_start": "", "period_end": ""}
    assert approved[0]["detail"]["after"] == changes


def test_project_proposal_before_is_none_for_missing_key(project):
    import proposals
    assert "currency" not in project_details(project)
    ids = proposals.propose(project, [project_draft({"currency": "EUR"})])
    assert proposals.pending(project)[0]["before"] == {"currency": None}
    assert "currency" not in project_details(project)
    proposals.decide(project, ids[0], approve=True)
    assert project_details(project)["currency"] == "EUR"


def test_rejected_project_proposal_leaves_project_unchanged(project):
    import proposals
    set_project_details(project, notes="Period: 1 March 2025 to 28 February 2026.")
    raw = (common.PROJECTS / project / "project.json").read_bytes()
    ids = proposals.propose(project, [project_draft({"period_start": "2025-03-01"})])
    decided = proposals.decide(project, ids[0], approve=False)
    assert decided["status"] == "rejected"
    assert (common.PROJECTS / project / "project.json").read_bytes() == raw
    assert proposals.pending(project) == []


def test_project_proposal_refused_when_staff_changed_value_meanwhile(project):
    import proposals
    set_project_details(project, period_start="")
    ids = proposals.propose(project, [project_draft({"period_start": "2025-03-01"})])
    set_project_details(project, period_start="2025-02-01")
    with pytest.raises(common.WorkspaceError):
        proposals.decide(project, ids[0], approve=True)
    assert project_details(project)["period_start"] == "2025-02-01"


@pytest.mark.parametrize("draft", [
    project_draft({"notes": "New notes"}),
    project_draft({"name": "Otro nombre"}),
    project_draft({"funder": "Fundación Ejemplo"}),
    project_draft({"exchange_rate": "0"}),                  # a rate must be above 0
    project_draft({"period_start": "01/03/2025"}),
    project_draft({"period_start": "2025-02-30"}),
    project_draft({"period_end": "28 February 2026"}),
    project_draft({"period_start": "2025-06-01", "period_end": "2025-03-01"}),
    project_draft({"period_end": "2024-06-30"}),            # before the existing start 2025-01-01
    project_draft({"period_start": "2026-03-01"}),          # after the existing end 2025-12-31
    project_draft({"period_start": "2025-01-01"}),          # already the current value
    project_draft({"currency": ""}),
    project_draft({"currency": "   "}),
    project_draft({}),
    project_draft({"period_start": "2025-03-01"}, target="rules"),
    project_draft({"period_start": "2025-03-01"}, target="R1"),
], ids=["notes", "name", "funder", "exchange_rate", "non_iso_start", "impossible_date", "text_end",
        "start_after_end", "end_before_existing_start", "start_after_existing_end", "same_as_current",
        "empty_currency", "blank_currency", "no_changes", "target_rules", "target_rule_id"])
def test_invalid_project_proposals_are_refused(project, draft):
    import proposals
    # A valid project proposal is accepted (and rejected again) so a refusal below is about the draft itself.
    baseline = proposals.propose(project, [project_draft({"currency": "EUR"})])
    proposals.decide(project, baseline[0], approve=False)
    details = project_details(project)
    with pytest.raises(common.WorkspaceError):
        proposals.propose(project, [draft])
    assert proposals.pending(project) == []
    assert project_details(project) == details


def test_second_pending_project_proposal_on_same_key_is_refused(project):
    import proposals
    proposals.propose(project, [project_draft({"period_end": "2026-02-28"})])
    with pytest.raises(common.WorkspaceError):
        proposals.propose(project, [project_draft({"period_end": "2026-03-31"})])
    with pytest.raises(common.WorkspaceError):
        proposals.propose(project, [project_draft({"period_start": "2025-03-01", "period_end": "2026-03-31"})])
    proposals.propose(project, [project_draft({"currency": "EUR"})])
    assert sorted(k for p in proposals.pending(project) for k in p["after"]) == ["currency", "period_end"]


def test_rules_propose_accepts_project_information_source(project):
    import rules
    added = rules.propose(project, [{
        "type_id": "ALL", "name": "Invoice dated within the project period", "check": "date_in_period",
        "field": "invoice_date", "severity": "error", "source": PROJECT_INFO,
        "description": "The invoice date falls between the project start and end dates.",
        "hint": "Look at the invoice date near the top of the page.",
        "reason": "The project information requires dates within the period.",
    }])
    stored = {r["id"]: r for r in common.load_json(common.PROJECTS / project / "rules.json")}
    assert stored[added[0]]["source"] == PROJECT_INFO
    assert stored[added[0]]["status"] == "proposed"


def test_old_proposals_and_project_files_without_new_keys_still_work(project):
    import project as project_tool
    import proposals
    old = [{"id": "C001", "kind": "field", "target": "F3", "target_name": "Number", "before": {"hint": None},
            "after": {"hint": "Use the funds request number."}, "reason": "Reviewers expected it.",
            "evidence": ["receipt-a"], "status": "pending", "proposed_by": "assistant", "created": "2025-05-01T10:00:00"}]
    common.save_json(proposals.path(project), old)
    raw = (common.PROJECTS / project / "project.json").read_bytes()
    assert "notes" not in project_details(project)
    assert project_tool.show(project)["project"]["notes"] == ""
    assert (common.PROJECTS / project / "project.json").read_bytes() == raw
    assert [p["id"] for p in proposals.pending(project)] == ["C001"]
    ids = proposals.propose(project, [project_draft({"currency": "EUR"})])
    assert ids[0] != "C001"
    proposals.decide(project, "C001", approve=True)
    fields = {f["id"]: f for f in common.load_json(common.PROJECTS / project / "fields.json")}
    assert fields["F3"]["hint"] == "Use the funds request number."
    assert [p["id"] for p in proposals.pending(project)] == ids


def test_two_project_proposals_cannot_leave_start_after_end(project):
    import proposals
    slug = project
    folder = common.PROJECTS / slug
    original = (folder / "project.json").read_bytes()
    proposals.propose(slug, [{"kind": "project", "target": "project", "changes": {"period_start": "2025-06-01"},
                              "reason": "The project information gives a later start."}])
    proposals.propose(slug, [{"kind": "project", "target": "project", "changes": {"period_end": "2025-03-01"},
                              "reason": "The project information gives an earlier end."}])
    first, second = proposals.pending(slug)
    proposals.decide(slug, first["id"], True)
    with pytest.raises(common.WorkspaceError):
        proposals.decide(slug, second["id"], True)
    saved = json.loads((folder / "project.json").read_text())
    assert saved["period_start"] == "2025-06-01" and saved["period_end"] != "2025-03-01"
    assert original != (folder / "project.json").read_bytes()


def test_page_orientation_reports_suggestions_without_rotating(monkeypatch):
    from types import SimpleNamespace
    import pages

    monkeypatch.setattr(pages.shutil, "which", lambda _: "/usr/bin/tesseract")
    observed = []

    def orientation(*args, **kwargs):
        observed.append(kwargs["input"])
        return SimpleNamespace(returncode=0, stdout=b"Rotate: 90\nOrientation confidence: 18.0\n")

    monkeypatch.setattr(pages.subprocess, "run", orientation)
    image = Image.new("RGB", (240, 360), "white")
    assert pages.detect_orientation(image) == {
        "status": "possibly_rotated", "suggested_clockwise_degrees": 90,
    }
    assert image.size == (240, 360)
    assert observed
    monkeypatch.setattr(pages.subprocess, "run", lambda *a, **k: SimpleNamespace(
        returncode=0, stdout=b"Rotate: 90\nOrientation confidence: 2.0\n"))
    assert pages.detect_orientation(image)["status"] == "uncertain"
    monkeypatch.setattr(pages.shutil, "which", lambda _: None)
    assert pages.detect_orientation(image)["status"] == "not_assessed"


def test_whole_region_and_explicit_coordinates_generate_verified_boxes(tmp_path, capsys):
    page = tmp_path / "page.png"
    Image.new("RGB", (120, 160), "white").save(page)
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"whole": "A1:B2", "precise": {"box": [0.1, 0.2, 0.6, 0.8]}}))
    assert grid.main(["finalize", str(page), str(spec)]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["boxes"]["whole"] == [0, 0, round(2 / 12, 4), round(2 / 16, 4)]
    assert data["boxes"]["precise"] == [0.1, 0.2, 0.6, 0.8]
    assert (tmp_path / "page-check.png").is_file()
    spec.write_text(json.dumps({"invalid": {"box": [0.1, 0.2, 1.2, 0.8]}}))
    assert grid.main(["finalize", str(page), str(spec)]) == 1
    assert "within the page" in capsys.readouterr().err


def test_scratch_directories_are_unique_and_live_under_invoice_work(project, monkeypatch, capsys):
    import pages

    monkeypatch.setattr(pages, "current_project", lambda: project)
    monkeypatch.setattr(sys, "argv", ["pages.py", "scratch", "receipt-a"])
    assert pages.main() == 0
    first = json.loads(capsys.readouterr().out)["scratch"]
    assert pages.main() == 0
    second = json.loads(capsys.readouterr().out)["scratch"]
    assert first != second
    assert (common.ROOT / first).is_dir()
    assert (common.ROOT / second).is_dir()
    assert (common.ROOT / first).parent == common.work_dir(project, "receipt-a")


def test_inspect_includes_project_snapshot_for_recorded_config_digest(project):
    snapshot = results.inspect(project, "receipt-a")
    assert snapshot["project_config"]["project"]["slug"] == project
    assert snapshot["config_digest"] == results.input_digests(project, "receipt-a")["config_digest"]
    assert snapshot["project_config"]["confirmed_rules"]


def test_proposal_snapshots_confirmed_correction_without_values(project):
    import proposals

    path = common.result_path(project, "receipt-a")
    common.save_json(path, {"type_id": "VOL", "fields": {"total_amount": {"value": "PERSONAL-OLD"}},
                            "review": {"status": "confirmed", "fields": {"total_amount": "PERSONAL-NEW"}}})
    proposal_id, = proposals.propose(project, [{"kind": "field", "target": "F1", "changes": {"hint": "Different instruction"},
                                               "reason": "A correction", "evidence": ["receipt-a"]}])
    created = next(p for p in proposals.pending(project) if p["id"] == proposal_id)
    snapshot = created["correction_snapshot"]
    assert snapshot == [{"invoice": "receipt-a", "field_corrections": ["F1"], "rule_corrections": []}]
    assert "PERSONAL-OLD" not in str(snapshot) and "PERSONAL-NEW" not in str(snapshot)
    common.save_json(path, {"type_id": "VOL", "review": {"status": "confirmed", "fields": {}}})
    assert proposals.pending(project)[0]["correction_snapshot"] == snapshot


def test_feedback_summary_omits_personal_and_unstructured_content(project):
    import proposals

    base = common.PROJECTS / project
    common.save_json(base / "results" / "private-name.json", {
        "type_id": "VOLUNTARIOS", "fields": {"total_amount": {"value": "PRIVATE-ORIGINAL"}},
        "review": {"status": "confirmed", "fields": {"total_amount": "PRIVATE-CORRECTED"},
                   "rules": {"PRIVATE-ID": "failed"}, "rule_reasons": {"PRIVATE-ID": "PRIVATE-REASON"}}})
    common.save_json(base / "results" / "draft.json", {"review": {"status": "draft", "fields": {"x": "PRIVATE-DRAFT"}}})
    common.save_json(base / "learnings.json", [{"tip": "PRIVATE-TIP"}])
    common.save_json(base / "proposals.json", [{"status": "approved", "reason": "PRIVATE-PROPOSAL"}])
    (base / "history.jsonl").write_text(json.dumps({"who": "PRIVATE-PERSON", "detail": "PRIVATE-HISTORY"}) + "\n")
    summary = proposals.feedback_summary(project)
    assert summary["confirmed_reviews"] == 1
    assert summary["corrected_fields"] == 1
    assert summary["corrected_or_explained_rules"] == 1
    assert summary["saved_tips"] == 1 and summary["proposals"]["approved"] == 1
    assert summary["recorded_history_entries"] == 1
    assert "PRIVATE" not in json.dumps(summary) and "private-name" not in json.dumps(summary)


def test_multi_type_rules_validate_scope_and_report_duplicates(project):
    import rules
    config = common.load_config(project)
    existing_type = config["invoice_types"][0]["id"]
    other = {"id": "SECOND", "name": "Second"}
    common.save_json(common.project_dir(project) / "invoice_types.json", config["invoice_types"] + [other])
    fields = config["fields"] + [{"id": "SECOND_DATE", "type_id": "SECOND", "name": "invoice_date", "label": "Date"}]
    common.save_json(common.project_dir(project) / "fields.json", fields)
    draft = {"type_ids": [existing_type, "SECOND"], "check": "required", "field": "invoice_date",
             "name": "Date present", "description": "Invoice date is required.", "hint": "Invoice",
             "source": "Guide, page 1", "reason": "The guide requires the date."}
    first = rules.propose(project, [draft])[0]
    saved = next(r for r in common.load_json(common.project_dir(project) / "rules.json") if r["id"] == first)
    assert rules.rule_applies(saved, existing_type) and rules.rule_applies(saved, "SECOND")
    warnings = []
    rules.propose(project, [draft | {"name": "Date is provided"}], warnings=warnings)
    assert any(item["matches"] == first for item in warnings)
    with pytest.raises(common.WorkspaceError, match="Missing for"):
        rules.propose(project, [draft | {"type_ids": ["ALL"], "field": "total_amount"}])
    with pytest.raises(common.WorkspaceError, match="explain"):
        rules.propose(project, [draft | {"reason": ""}])
    with pytest.raises(common.WorkspaceError, match="valid pattern"):
        rules.propose(project, [draft | {"check": "regex", "value": "["}])


def test_currency_range_converts_only_known_currencies():
    from checks import apply_rule
    rule = {"id": "MONEY", "check": "range", "field": "total_amount", "value": ",100",
            "currency": "EUR"}
    project = {"currency": "XAF", "reporting_currency": "EUR", "exchange_rate": "655.957"}
    fields = {"total_amount": {"status": "found", "value": "65595.7"},
              "currency": {"status": "found", "value": "XAF"}}
    assert apply_rule(rule, {}, fields, project)["outcome"] == "passed"
    fields["total_amount"]["value"] = "65596.7"
    assert apply_rule(rule, {}, fields, project)["outcome"] == "failed"
    assert apply_rule(rule, {}, fields, project | {"exchange_rate": ""})["outcome"] == "unclear"
    fields["currency"]["value"] = "USD"
    assert apply_rule(rule, {}, fields, project)["outcome"] == "unclear"
    fields["currency"]["value"] = "EUR"
    fields["total_amount"]["value"] = "99"
    assert apply_rule(rule, {}, fields, project | {"exchange_rate": ""})["outcome"] == "passed"
    assert apply_rule(rule | {"currency": ""}, {}, fields, {})["outcome"] == "passed"


def test_scoped_project_view_includes_shared_rule_metadata(project):
    import project as project_tool
    config = common.load_config(project)
    first = config["invoice_types"][0]["id"]
    common.save_json(common.project_dir(project) / "invoice_types.json",
                     config["invoice_types"] + [{"id": "SECOND", "name": "Second", "enabled": True}])
    rule = {"id": "SHARED", "type_id": first, "type_ids": [first, "SECOND"], "name": "Supplier stamp",
            "check": "visual", "document_scope": "supplier_invoice", "currency": "",
            "status": "confirmed"}
    common.save_json(common.project_dir(project) / "rules.json", [rule])
    shown = project_tool.show(project, type_id="SECOND")
    assert shown["visual_rules_to_judge"][0]["id"] == "SHARED"
    assert shown["visual_rules_to_judge"][0]["document_scope"] == "supplier_invoice"
    assert shown["visual_rules_to_judge"][0]["type_ids"] == [first, "SECOND"]


def test_uncertain_values_do_not_pass_structured_rules():
    from checks import apply_rule
    field = {"total_amount": {"status": "uncertain", "value": "50"},
             "currency": {"status": "found", "value": "EUR"}}
    rule = {"id": "MONEY", "check": "range", "field": "total_amount",
            "value": ",100", "currency": "EUR"}
    assert apply_rule(rule, {}, field, {})["outcome"] == "unclear"
    assert apply_rule(rule | {"check": "regex", "value": "50", "currency": ""}, {}, field, {})["outcome"] == "unclear"


def test_confirming_legacy_all_rule_checks_every_type(project):
    import rules
    config = common.load_config(project)
    common.save_json(common.project_dir(project) / "invoice_types.json",
                     config["invoice_types"] + [{"id": "SECOND", "name": "Second"}])
    pending = {"id": "OLD", "type_id": "ALL", "name": "Amount", "check": "required",
               "field": "total_amount", "status": "proposed"}
    common.save_json(common.project_dir(project) / "rules.json", [pending])
    with pytest.raises(common.WorkspaceError, match="Missing for: SECOND"):
        rules.set_rule_status(project, "OLD", "confirmed", "staff", expected=pending)
    assert common.load_config(project)["rules"][0]["status"] == "proposed"
    assert rules.set_rule_status(project, "OLD", "rejected", "staff", expected=pending)["status"] == "rejected"


def test_all_scope_accepts_implicit_standard_field(project):
    import rules
    config = common.load_config(project)
    common.save_json(common.project_dir(project) / "invoice_types.json",
                     config["invoice_types"] + [{"id": "SECOND", "name": "Second"}])
    rule = {"type_id": "ALL", "name": "Payment method", "check": "required", "field": "payment_method",
            "source": "Guide, page 1", "description": "Include payment method.", "hint": "Payment proof",
            "reason": "The guide requires proof of payment."}
    assert rules.propose(project, [rule])


def test_compact_inspection_and_scoped_configuration_are_digest_checked(project):
    snapshot = results.inspect(project, "receipt-a", compact=True)
    assert set(snapshot["project_config"]) == {"project", "invoice_types"}
    type_id = snapshot["project_config"]["invoice_types"][0]["id"]
    scoped = results.scoped_config(project, "receipt-a", type_id,
                                   snapshot["source_digest"], snapshot["config_digest"])
    assert type_id in scoped["fields_by_type"]
    assert scoped["visual_rules_to_judge"]
    config = common.load_json(common.project_dir(project) / "project.json")
    common.save_json(common.project_dir(project) / "project.json", config | {"notes": "Changed"})
    with pytest.raises(results.ReviewConflict, match="changed after inspection"):
        results.scoped_config(project, "receipt-a", type_id, snapshot["source_digest"], snapshot["config_digest"])


@pytest.mark.parametrize("check", ["required", "range", "regex", "enum", "date_in_period"])
@pytest.mark.parametrize("value", [None, "", "50"])
def test_uncertain_field_never_produces_a_definite_outcome(check, value):
    from checks import apply_rule
    field = {"total_amount": {"status": "uncertain", "value": value}}
    rule = {"id": "RULE", "check": check, "field": "total_amount", "value": ",100"}
    assert apply_rule(rule, {}, field, {})["outcome"] == "unclear"


def test_export_has_one_main_navigation_destination():
    html = (Path(__file__).resolve().parents[1] / 'app' / 'index.html').read_text()
    assert 'data-tab="export"' in html
    assert 'data-settings-sub="export"' not in html
    assert html.index('id="panel-export-layouts"') < html.index('id="export-body"')


def test_export_layout_response_from_previous_project_is_ignored(tmp_path):
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is needed to exercise the export view")
    app = Path(__file__).resolve().parents[1] / "app"
    (tmp_path / "package.json").write_text('{"type":"module"}')
    (tmp_path / "export-layouts.js").write_text((app / "export-layouts.js").read_text())
    (tmp_path / "workspace.js").write_text('''
export const state = {current: "first", tab: "export", exports: null};
export const pending = [];
export const api = (...args) => new Promise(resolve => pending.push(resolve));
export const askConfirm = null, button = null, clipboardTable = null, clone = x => x,
  confirmLeave = null, copyText = null, el = null, notify = null, projectUrl = null;
''')
    (tmp_path / "test.js").write_text('''
globalThis.window = {addEventListener() {}};
const {state, pending} = await import("./workspace.js");
const {loadExports} = await import("./export-layouts.js");
const loading = loadExports();
state.current = "second";
pending[0]({layouts: []}); pending[1]({invoice_types: []}); pending[2]([]);
await loading;
if (state.exports !== null) throw new Error("Previous project's exports were applied");
''')
    subprocess.run([node, str(tmp_path / "test.js")], check=True, capture_output=True, text=True)
