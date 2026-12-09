"""Exercise review persistence with synthetic documents, independent of user projects."""
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from openpyxl import load_workbook
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import checks
import common
import report
import results


@pytest.fixture
def project(tmp_path, monkeypatch):
    base = tmp_path / "projects"
    monkeypatch.setattr(common, "PROJECTS", base)
    slug = "demo"
    root = base / slug
    (root / "invoices").mkdir(parents=True)
    Image.new("RGB", (72, 72), "white").save(root / "invoices" / "receipt.png")
    common.save_json(root / "project.json", {"name": "Demo"})
    common.save_json(root / "invoice_types.json", [{"id": "DOC", "name": "Document"}])
    common.save_json(root / "fields.json", [{"id": "TOTAL", "name": "total_amount", "label": "Total", "type_id": "DOC"}])
    common.save_json(root / "rules.json", [{"id": "R1", "type_id": "DOC", "status": "confirmed",
                                           "name": "Total present", "field": "total_amount", "check": "required"}])
    return slug


def reading(amount="100"):
    return {"type_id": "DOC", "fields": {"total_amount": {"status": "found", "value": amount, "page": 1,
                                                          "box": [0.1, 0.2, 0.3, 0.4]}}}


def check(slug, amount="100"):
    return results.save(slug, "receipt", reading(amount), "invoices")


def detail(slug):
    return results.detail_state(slug, "receipt")


def confirm(slug):
    return results.save_review(slug, "receipt", {"status": "confirmed", "revision": detail(slug)["revision"],
                                                 "fields": {"total_amount": "125"}})


def workbook_row(slug):
    book = load_workbook(report.build(slug), read_only=True)
    try:
        return next(book["Invoices"].iter_rows(min_row=2, values_only=True))
    finally:
        book.close()


def test_repeated_rechecks_preserve_confirmed_export_and_artifact(project):
    check(project)
    confirm(project)
    before = detail(project)
    pdf = Path(before["marked_pdf"]).read_bytes()
    original_row = workbook_row(project)
    assert (original_row[5], original_row[8], original_row[9]) == ("125", "yes", 1)
    assert check(project, "120")["staged"]
    first_proposal = detail(project)["candidate"]
    assert check(project, "130")["staged"]
    pending = detail(project)
    assert pending["revision"] == before["revision"]
    assert pending["confirmed_row"][5] == "125" and workbook_row(project) == original_row
    assert Path(pending["marked_pdf"]).read_bytes() == pdf
    with pytest.raises(common.WorkspaceError, match="proposed result changed"):
        results.accept_recheck(project, "receipt", {"revision": before["revision"],
                                                    "candidate_revision": first_proposal["revision"]})
    results.accept_recheck(project, "receipt", {"revision": before["revision"],
                                                "candidate_revision": pending["candidate"]["revision"]})
    accepted = detail(project)
    assert accepted["candidate"] is None
    assert accepted["confirmed_row"][5] == "130" and workbook_row(project)[5] == "130"
    assert Path(accepted["marked_pdf"]).exists()
    assert Path(before["marked_pdf"]).read_bytes() == pdf
    archive = common.result_path(project, "receipt").parent / "archive" / "receipt" / (before["revision"] + ".json")
    assert common.load_json(archive)["review"]["fields"]["total_amount"] == "125"


def test_concurrent_confirmations_accept_only_one_visible_revision(project):
    check(project)
    viewed = detail(project)["revision"]

    def confirm_as(by):
        try:
            results.save_review(project, "receipt", {"revision": viewed, "status": "confirmed", "by": by})
            return "saved"
        except common.WorkspaceError as error:
            assert "invoice changed" in str(error)
            return "stale"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(confirm_as, ["one", "two"])) == ["saved", "stale"]


def test_no_applicable_rules_new_and_legacy(project):
    root = common.project_dir(project)
    rules = common.load_json(root / "rules.json")
    for status in ("proposed", "confirmed"):
        rules[0]["status"] = status
        common.save_json(root / "rules.json", rules)
        result = check(project)
        assert (result["rules_checked"], result["status"]) == (
            (1, "passes") if status == "confirmed" else (0, "no applicable rules"))
    path = common.result_path(project, "receipt")
    old = {"invoice": "receipt", "type_id": "DOC", "fields": {}, "visual": {},
           "review": {"status": "confirmed"}, "rule_results": [], "status": "passes"}
    common.save_json(path, old)
    view = detail(project)
    assert view["result"]["status"] == "no applicable rules"
    assert view["confirmed_row"][-1] == 0 and workbook_row(project)[3] == "no applicable rules"
    assert common.load_json(path) == old
    candidate = check(project, "150")
    assert candidate["staged"] and detail(project)["revision"] == view["revision"]


def test_failure_keeps_original_and_pending_candidate(project, monkeypatch):
    check(project)
    confirm(project)
    check(project, "120")
    before = detail(project)
    with pytest.raises(common.WorkspaceError):
        results.save(project, "receipt", {"type_id": "unknown", "fields": {}}, "invoices")
    def fail(*args, **kwargs):
        raise OSError("out of space")
    monkeypatch.setattr(results, "draw", fail)
    with pytest.raises(OSError):
        check(project, "140")
    assert detail(project) == before


def test_rerunning_rules_or_saving_draft_keeps_confirmed_outcome(project):
    check(project)
    confirm(project)
    before = detail(project)
    common.save_json(common.project_dir(project) / "rules.json", [])
    assert checks.run(project, "receipt")["status"] == "no applicable rules"
    assert detail(project)["result"]["rules_checked"] == 1
    results.save_review(project, "receipt", {"status": "draft", "fields": {"total_amount": "127"},
                                             "revision": before["revision"]})
    assert workbook_row(project)[5] == "125"
    assert detail(project)["candidate"]["result"]["review"]["fields"]["total_amount"] == "127"


# -- #3 expense lines in the review -----------------------------------------------

LINES = [
    {"description": "Salario coordinadora", "amount": None, "percent": "40,5", "funder_percent": "100"},
    {"description": "Salario técnico", "amount": "1.000,50", "percent": "100", "funder_percent": None},
]
STORED_LINES = [
    {"description": "Salario coordinadora", "amount": None, "percent": "40.5", "funder_percent": "100"},
    {"description": "Salario técnico", "amount": "1000.50", "percent": "100", "funder_percent": None},
]


def review_with(slug, **extra):
    return results.save_review(slug, "receipt", {"status": "confirmed", "revision": detail(slug)["revision"]} | extra)


def stored_review(slug):
    return common.load_json(common.result_path(slug, "receipt"))["review"]


def before_after_pairs(value):
    """Every nested {"before": ..., "after": ...} in a history entry."""
    found = []
    if isinstance(value, dict):
        if "before" in value and "after" in value:
            found.append((value["before"], value["after"]))
        for item in value.values():
            found.extend(before_after_pairs(item))
    elif isinstance(value, list):
        for item in value:
            found.extend(before_after_pairs(item))
    return found


def test_save_review_stores_normalized_lines_and_logs_them(project):
    import json

    check(project, "2000")  # the split amount (1.000,50) must fit in the invoice total
    review_with(project, lines=LINES, paid_in_reporting_currency=True)
    review = stored_review(project)
    assert review["lines"] == STORED_LINES
    assert review["paid_in_reporting_currency"] is True
    entry = next(e for e in common.read_history(project) if e["action"] == "review saved")
    pairs = before_after_pairs(entry["detail"])
    assert any("Salario coordinadora" in json.dumps(after, ensure_ascii=False)
               and "Salario coordinadora" not in json.dumps(before, ensure_ascii=False) for before, after in pairs)
    view = detail(project)
    assert len(view["expense_lines"]) == 2
    assert [line["line"] for line in view["expense_lines"]] == [1, 2]
    json.dumps(view["expense_lines"])


def test_default_line_is_stored_as_no_lines_key(project):
    check(project)
    review_with(project, lines=[{"description": None, "amount": None, "percent": "100", "funder_percent": None}])
    assert "lines" not in stored_review(project)
    lines = detail(project)["expense_lines"]
    assert len(lines) == 1 and lines[0]["line"] == 1
    check(project, "120")
    results.accept_recheck(project, "receipt", {"revision": detail(project)["revision"],
                                                "candidate_revision": detail(project)["candidate"]["revision"]})
    assert "lines" not in stored_review(project)


def test_unchanged_lines_are_not_logged_as_changed(project):
    import json

    check(project, "2000")
    review_with(project, lines=LINES)
    first = next(e for e in common.read_history(project) if e["action"] == "review saved")
    assert any("Salario" in json.dumps(after, ensure_ascii=False) for _, after in before_after_pairs(first["detail"]))
    review_with(project, lines=STORED_LINES)
    assert stored_review(project)["lines"] == STORED_LINES
    entry = next(e for e in common.read_history(project) if e["action"] == "review saved")
    pairs = before_after_pairs(entry["detail"])
    assert not any("Salario" in json.dumps(after, ensure_ascii=False) for _, after in pairs)


@pytest.mark.parametrize("bad_line", [
    {"percent": "150"},
    {"percent": "100,01"},
    {"percent": "-10"},
    {"percent": "0"},
    {"percent": "mucho"},
    {"percent": "50", "funder_percent": "101"},
    {"percent": "50", "funder_percent": "-1"},
    {"percent": "50", "funder_percent": "abc"},
    {"percent": "50", "amount": "-100"},
    {"percent": "50", "amount": "cien"},
])
def test_invalid_lines_are_rejected_and_file_unchanged(project, bad_line):
    check(project)
    path = common.result_path(project, "receipt")
    raw = path.read_bytes()
    line = {"description": None, "amount": None, "funder_percent": None} | bad_line
    with pytest.raises(common.WorkspaceError):
        review_with(project, lines=[line])
    assert path.read_bytes() == raw


def test_accept_recheck_keeps_lines_and_paid_in_eur_flag(project):
    check(project, "2000")
    review_with(project, lines=LINES, paid_in_reporting_currency=False, fields={"total_amount": "1250"})
    before = detail(project)
    assert check(project, "1300")["staged"]
    pending = detail(project)
    results.accept_recheck(project, "receipt", {"revision": before["revision"],
                                                "candidate_revision": pending["candidate"]["revision"]})
    review = stored_review(project)
    assert review["status"] == "confirmed"
    assert review["lines"] == STORED_LINES
    assert review["paid_in_reporting_currency"] is False
    assert len(detail(project)["expense_lines"]) == 2


def test_old_result_without_lines_shows_one_full_line(project):
    import json

    check(project)
    path = common.result_path(project, "receipt")
    old = {"invoice": "receipt", "type_id": "DOC", "status": "passes", "rule_results": [],
           "fields": {"total_amount": {"value": "100", "status": "found"}}, "visual": {},
           "review": {"status": "confirmed", "fields": {}, "rules": {}}}
    common.save_json(path, old)
    raw = path.read_bytes()
    lines = detail(project)["expense_lines"]
    assert len(lines) == 1
    line = lines[0]
    assert line["line"] == 1 and line["lines_total"] == 1
    assert "100" in json.dumps(line["share_percent"])
    assert path.read_bytes() == raw


def test_standard_fields_are_accepted_in_checks_and_reviews(project):
    draft = reading()
    draft["fields"] |= {"expense_description": {"value": "Material de oficina", "status": "found"},
                        "payment_date": {"value": "31/03/2025", "status": "found"},
                        "payment_method": {"value": "Transferencia bancaria", "status": "found"}}
    results.save(project, "receipt", draft, "invoices")
    saved = common.load_json(common.result_path(project, "receipt"))
    assert saved["fields"]["payment_method"]["value"] == "Transferencia bancaria"
    assert detail(project)["expense_lines"][0]["fields"]["description"] == "Material de oficina"
    review_with(project, fields={"expense_description": "Material de limpieza"})
    assert stored_review(project)["fields"]["expense_description"] == "Material de limpieza"
    assert detail(project)["expense_lines"][0]["fields"]["description"] == "Material de limpieza"
    draft["fields"]["unknown_field"] = {"value": "x", "status": "found"}
    with pytest.raises(common.WorkspaceError):
        results.save(project, "receipt", draft, "invoices")
