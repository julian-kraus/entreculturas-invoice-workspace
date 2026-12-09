import json
import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import common  # noqa: E402
import evaluate  # noqa: E402
import grid  # noqa: E402
import results  # noqa: E402
from checks import evaluate as evaluate_rules  # noqa: E402
from values import parse_amount, parse_date, same_value  # noqa: E402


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
         "status": "proposed", "enabled": True},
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
    assert same_value("30.000", "30000", "amount")
    assert same_value("Relais  Communautaire", "relais communautaire")


def test_grid_boxes():
    assert grid.range_box("A1") == [0, 0, 1 / 12, 1 / 16]
    assert grid.refine_box("K9:J8", None) == [round(9 / 12, 4), round(7 / 16, 4), round(11 / 12, 4), round(9 / 16, 4)]
    box = grid.refine_box("A1:B2", "b2:c3")
    assert box == [round(2 / 12 * 1 / 4, 4), round(2 / 16 * 1 / 4, 4), round(2 / 12 * 3 / 4, 4), round(2 / 16 * 3 / 4, 4)]
    with pytest.raises(grid.GridError):
        grid.range_box("M1")


def test_save_checks_and_marks(project):
    summary = results.save(project, "receipt-a", draft(), "invoices")
    assert summary["status"] == "passes"
    saved = common.load_json(common.result_path(project, "receipt-a"))
    outcomes = {o["rule_id"]: o["outcome"] for o in saved["rule_results"]}
    assert outcomes == {"R1": "passed", "R2": "passed", "R3": "passed"}
    assert Path(summary["marked_pdf"]).exists()


def test_invalid_draft_is_rejected_and_not_kept(project):
    bad = draft()
    bad["fields"]["unknown_field"] = {"value": "x", "status": "found"}
    with pytest.raises(common.WorkspaceError):
        results.save(project, "receipt-a", bad, "invoices")
    assert not common.result_path(project, "receipt-a").exists()


def test_date_outside_period_fails(project):
    summary = results.save(project, "receipt-a", draft(date="12/03/2026"), "invoices")
    assert summary["status"] == "fails rules"
    assert "date in period" in summary["failed"]


def test_review_overrides_and_evaluation(project):
    results.save(project, "receipt-a", draft(stamp="fail"), "invoices")
    path = common.result_path(project, "receipt-a")
    result = common.load_json(path)
    result["ai_original"] = {k: v for k, v in result.items() if k != "review"}
    result["review"] = {"fields": {"total_amount": "35.000"}, "rules": {"R3": "passed"}, "status": "confirmed"}
    config = common.load_config(project)
    result.update(evaluate_rules(result, config, {}))
    common.save_json(path, result)
    assert result["status"] == "passes"
    truth = evaluate.add(project, "receipt-a", aside=False)
    assert truth["fields"]["total_amount"] == "35.000"
    assert truth["rules"]["R3"] == "passed"
    run = evaluate.score(project)
    totals = run["groups"]["main"]["totals"]
    assert totals["false_alarm"] == 1  # the assistant failed the stamp; the reviewer passed it
    assert run["groups"]["main"]["fields_right"] == 2  # the amount was read wrongly


def test_duplicate_invoice_numbers(project):
    base = common.PROJECTS / project / "invoices"
    Image.new("RGB", (600, 800), "white").save(base / "receipt-b.png")
    results.save(project, "receipt-a", draft(number="A-1"), "invoices")
    summary = results.save(project, "receipt-b", draft(number="a-1 "), "invoices")
    assert "Invoice number used only once" in summary["failed"]


def test_history_is_written(project):
    results.save(project, "receipt-a", draft(), "invoices")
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


def test_project_notes_do_not_change_evaluation_scores(project):
    results.save(project, "receipt-a", draft(stamp="fail"), "invoices")
    path = common.result_path(project, "receipt-a")
    result = common.load_json(path)
    result["ai_original"] = {k: v for k, v in result.items() if k != "review"}
    result["review"] = {"fields": {"total_amount": "35.000"}, "rules": {"R3": "passed"}, "status": "confirmed"}
    common.save_json(path, result)
    evaluate.add(project, "receipt-a", aside=False)
    plain = evaluate.score(project)["groups"]
    set_project_details(project, notes="Period: 1 March 2025 to 28 February 2026. 1 EUR = 650 XAF.")
    with_notes = evaluate.score(project)["groups"]
    assert with_notes == plain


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
