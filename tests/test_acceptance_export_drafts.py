"""#40 decision: unconfirmed invoices exported as marked drafts, and left-out invoices listed with reasons.

Acceptance tests written from the task's criteria before the implementation. Invented data only.

Interface assumptions (the names do not exist yet; these are the most likely ones):
- The invoice selection takes a boolean key `include_drafts` (off unless chosen). GET addresses use
  `include_drafts=1` / `include_drafts=0`.
- When drafts are included, every table gets a leading 'Review status' column (owner decision); a draft row's
  cell in it says 'Draft' (English layout) and a confirmed row's cell does not.
- `preview()["left_out"]` becomes a list of {"invoice", "file", "reason"}; an implementation that keeps the
  count in `left_out` and adds the list as `left_out_invoices` is also accepted.
- The 'export downloaded' history entry records `include_drafts` as true or false.
"""

import csv
import importlib
import io
import json
import sys
import threading
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import pytest
from openpyxl import load_workbook
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "app")]

import common  # noqa: E402
import project  # noqa: E402
import results  # noqa: E402
import server  # noqa: E402

RATE = "655.957"


class _LazyModule:
    def __getattr__(self, name):
        return getattr(importlib.import_module("export"), name)


@pytest.fixture
def ex():
    return _LazyModule()


# -- in-memory data -------------------------------------------------------------------

def config():
    fields = [{"id": f"SUM_{n}", "type_id": "SUM", "name": n, "label": n, "kind": k}
              for n, k in (("supplier", "text"), ("invoice_number", "text"), ("invoice_date", "date"),
                           ("total_amount", "amount"), ("currency", "text"))]
    return {"project": {"name": "Demo", "exchange_rate": RATE, "reporting_currency": "EUR"},
            "invoice_types": [{"id": "SUM", "name": "Suministros", "budget_line": "A.6"}],
            "fields": fields, "rules": [], "learnings": []}


def res(invoice, review="confirmed", number="F-001", day="15/03/2025", supplier="Proveedor Ejemplo SL"):
    """A checked result. review: "confirmed", "draft" or None (checked, never reviewed)."""
    values = {"supplier": supplier, "invoice_number": number, "invoice_date": day, "total_amount": "1.311.914",
              "currency": "XAF"}
    out = {"invoice": invoice, "type_id": "SUM", "status": "passes",
           "fields": {k: {"value": v, "status": "found"} for k, v in values.items()}}
    if review:
        out["review"] = {"status": review, "fields": {}, "rules": {}}
    return out


def unchecked(invoice):
    """An invoice file with no result, as load_results gives it."""
    return {"invoice": invoice}


def layout(*columns, locale="en"):
    return {"id": "test", "name": "Test layout", "locale": locale,
            "columns": [dict(zip(("header", "source", "format"), c)) for c in columns]}


LAYOUT = layout(("Invoice number", "field:invoice_number"), ("Supplier", "field:supplier"),
                ("Total EUR", "computed:total_eur"))
ITEMS = [res("ok-1", number="OK1"), res("draft-1", review="draft", number="DR1", day="16/03/2025"),
         res("never-1", review=None, number="NV1", day="17/03/2025"), unchecked("blank-1")]
ALL_IDS = ["ok-1", "draft-1", "never-1", "blank-1"]


def left_out_entries(data):
    """The left-out list, whichever of the two accepted shapes the preview uses; checks the count is derivable."""
    value = data["left_out"]
    if isinstance(value, list):
        return value
    assert isinstance(value, int)
    entries = data["left_out_invoices"]
    assert isinstance(entries, list) and len(entries) == value
    return entries


def reasons(entries):
    by_id = {}
    for entry in entries:
        assert isinstance(entry, dict), entry
        assert entry["invoice"] not in by_id, "each left-out invoice is listed once"
        assert isinstance(entry.get("reason"), str) and entry["reason"].strip(), entry
        by_id[entry["invoice"]] = entry["reason"]
    return by_id


def is_draft_mark(text):
    return isinstance(text, str) and "draft" in text.casefold()


def parse_tsv(text):
    return list(csv.reader(io.StringIO(text, newline=""), delimiter="\t"))


# -- selection option -------------------------------------------------------------------

def test_drafts_excluded_by_default_and_when_explicitly_off(ex):
    for selection in ({"invoices": ALL_IDS}, {"invoices": ALL_IDS, "include_drafts": False}):
        table = ex.build_table(config(), ITEMS, LAYOUT, selection)
        assert table["invoices"] == ["ok-1"]
        data = ex.preview(table)
        assert data["headers"] == ["Invoice number", "Supplier", "Total EUR"]
        assert [row[0] for row in data["rows"]] == ["OK1"]
        assert not any(is_draft_mark(cell) for row in data["rows"] for cell in row)
        why = reasons(left_out_entries(data))
        assert set(why) == {"draft-1", "never-1", "blank-1"}
        assert "confirm" in why["draft-1"].casefold() and "confirm" in why["never-1"].casefold()
        assert "check" in why["blank-1"].casefold()
        assert why["blank-1"] != why["draft-1"]


def test_filter_selection_without_drafts_lists_unconfirmed_as_left_out(ex):
    data = ex.preview(ex.build_table(config(), ITEMS, LAYOUT, {}))
    assert [row[0] for row in data["rows"]] == ["OK1"]
    why = reasons(left_out_entries(data))
    assert {"draft-1", "never-1"} <= set(why)
    assert "ok-1" not in why


def test_included_drafts_are_exported_and_unchecked_still_left_out(ex):
    table = ex.build_table(config(), ITEMS, LAYOUT, {"invoices": ALL_IDS, "include_drafts": True})
    assert sorted(table["invoices"]) == ["draft-1", "never-1", "ok-1"]
    data = ex.preview(table)
    why = reasons(left_out_entries(data))
    assert set(why) == {"blank-1"}
    assert "check" in why["blank-1"].casefold()
    assert data["invoice_count"] == 3 and data["row_count"] == 3


def test_include_drafts_combines_with_a_filter(ex):
    table = ex.build_table(config(), ITEMS, LAYOUT,
                           {"type_id": "SUM", "date_from": "2025-03-16", "include_drafts": True})
    assert sorted(table["invoices"]) == ["draft-1", "never-1"]


def test_unchecked_invoice_is_never_exported_in_either_mode(ex):
    for drafts in (False, True):
        table = ex.build_table(config(), [unchecked("blank-1")], LAYOUT,
                               {"invoices": ["blank-1"], "include_drafts": drafts})
        data = ex.preview(table)
        assert table["invoices"] == [] and data["rows"] == [] and data["row_count"] == 0
        assert set(reasons(left_out_entries(data))) == {"blank-1"}


@pytest.mark.parametrize("value", ["yes", "true", 1, 0, [], {}])
def test_include_drafts_with_wrong_type_is_refused(ex, value):
    for good in (True, False):
        ex.build_table(config(), ITEMS, LAYOUT, {"invoices": ["ok-1"], "include_drafts": good})
    with pytest.raises(common.WorkspaceError):
        ex.build_table(config(), ITEMS, LAYOUT, {"invoices": ["ok-1"], "include_drafts": value})


@pytest.mark.parametrize("selection", [{"include_draft": True}, {"drafts": True}, {"include_drafts": True, "x": 1}])
def test_unknown_selection_keys_are_still_refused(ex, selection):
    ex.build_table(config(), ITEMS, LAYOUT, {"include_drafts": True})
    with pytest.raises(common.WorkspaceError):
        ex.build_table(config(), ITEMS, LAYOUT, selection)


# -- draft mark in every table output ------------------------------------------------------

def drafts_table(ex):
    return ex.build_table(config(), ITEMS, LAYOUT, {"invoices": ALL_IDS, "include_drafts": True})


def check_marked(rows, number_column):
    """rows: data rows whose first cell is the review status. Drafts marked, the confirmed one not."""
    by_number = {row[number_column]: row for row in rows}
    assert set(by_number) == {"OK1", "DR1", "NV1"}
    assert is_draft_mark(by_number["DR1"][0])
    assert is_draft_mark(by_number["NV1"][0])
    assert not is_draft_mark(by_number["OK1"][0] or "")
    return by_number


def test_preview_rows_lead_with_review_status_and_mark_drafts(ex):
    data = ex.preview(drafts_table(ex))
    assert "review status" in data["headers"][0].casefold()
    assert data["headers"][1:] == ["Invoice number", "Supplier", "Total EUR"]
    assert all(len(row) == 4 for row in data["rows"])
    by_number = check_marked(data["rows"], 1)
    assert by_number["DR1"][1:] == ["DR1", "Proveedor Ejemplo SL", "2000.00"]
    assert by_number["OK1"][1:] == ["OK1", "Proveedor Ejemplo SL", "2000.00"]


def test_both_clipboard_copies_mark_drafts(ex):
    table = drafts_table(ex)
    with_headings = parse_tsv(ex.to_tsv(table, header=True))
    assert "review status" in with_headings[0][0].casefold()
    assert with_headings[0][1:] == ["Invoice number", "Supplier", "Total EUR"]
    check_marked(with_headings[1:], 1)
    rows_only = parse_tsv(ex.to_tsv(table, header=False))
    assert rows_only == with_headings[1:]
    data = ex.preview(table)
    assert parse_tsv(data["tsv"]) == with_headings
    assert parse_tsv(data["tsv_rows_only"]) == rows_only


def test_csv_marks_drafts(ex):
    text = ex.to_csv(drafts_table(ex)).decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=","))
    assert "review status" in rows[0][0].casefold()
    assert rows[0][1:] == ["Invoice number", "Supplier", "Total EUR"]
    assert len(rows) == 4
    check_marked(rows[1:], 1)


def test_xlsx_marks_drafts(ex):
    sheet = load_workbook(io.BytesIO(ex.to_xlsx(drafts_table(ex), "Test layout"))).active
    rows = [list(row) for row in sheet.iter_rows(values_only=True)]
    assert "review status" in str(rows[0][0]).casefold()
    assert rows[0][1:] == ["Invoice number", "Supplier", "Total EUR"]
    assert len(rows) == 4
    by_number = check_marked(rows[1:], 1)
    assert by_number["DR1"][3] == 2000 and not isinstance(by_number["DR1"][3], str)


def test_all_confirmed_table_with_drafts_on_marks_nothing_as_draft(ex):
    table = ex.build_table(config(), [res("ok-1", number="OK1"), res("ok-2", number="OK2")], LAYOUT,
                           {"include_drafts": True})
    data = ex.preview(table)
    assert not any(is_draft_mark(cell) for row in data["rows"] for cell in row)
    assert not is_draft_mark(ex.to_tsv(table, header=False))
    assert reasons(left_out_entries(data)) == {}


# -- real projects: server and CLI ----------------------------------------------------------

@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.delenv("INVOICE_PROJECT", raising=False)
    monkeypatch.setattr(common, "ROOT", tmp_path)
    monkeypatch.setattr(common, "PROJECTS", tmp_path / "projects")
    monkeypatch.setattr(common, "WORKSPACE_FILE", tmp_path / "workspace.json")
    monkeypatch.setattr(server, "ROOT", tmp_path)
    monkeypatch.setattr(server, "PROJECTS", common.PROJECTS)
    return tmp_path


def setup_project(name="Asociación Ejemplo Sur"):
    slug = project.create(name, None)
    base = common.PROJECTS / slug
    common.save_json(base / "project.json", common.load_json(base / "project.json") | {"exchange_rate": RATE})
    return slug


def add_file(slug, invoice_id):
    folder = common.project_dir(slug) / "invoices"
    folder.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (60, 80), "white").save(folder / f"{invoice_id}.png")


def add_invoice(slug, invoice_id, review="confirmed", number="F-001"):
    """review: "confirmed", "draft" (saved but unconfirmed review) or None (checked, never reviewed)."""
    add_file(slug, invoice_id)
    values = {"supplier": "Proveedor Ejemplo SL", "invoice_number": number, "invoice_date": "15/03/2025",
              "total_amount": "1.311.914", "currency": "XAF"}
    results.save(slug, invoice_id, {"type_id": "INVOICE",
                                    "fields": {k: {"value": v, "status": "found"} for k, v in values.items()}})
    if review:
        results.save_review(slug, invoice_id, {"status": review,
                                               "revision": results.detail_state(slug, invoice_id)["revision"]})


def scenario(slug):
    add_invoice(slug, "ok-1", number="OK1")
    add_invoice(slug, "draft-1", review="draft", number="DR1")
    add_invoice(slug, "never-1", review=None, number="NV1")
    add_file(slug, "blank-1")


PICKED = "ok-1,draft-1,never-1,blank-1"
EN_LAYOUT = {"id": "en-list", "name": "English list", "locale": "en",
             "columns": [{"header": "Invoice number", "source": "field:invoice_number"},
                         {"header": "Supplier", "source": "field:supplier"}]}


class Response:
    def __init__(self, status, headers, body):
        self.status, self.headers, self.body = status, headers, body

    def json(self):
        return json.loads(self.body)


@pytest.fixture
def http(workspace):
    httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()

    def call(path, data=None, method=None, query=None):
        if query:
            path += ("&" if "?" in path else "?") + urlencode(query)
        raw = json.dumps(data).encode() if data is not None else None
        request = Request(f"http://127.0.0.1:{httpd.server_port}{path}", data=raw, method=method,
                          headers={"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=10) as response:
                return Response(response.status, response.headers, response.read())
        except HTTPError as error:
            return Response(error.code, error.headers, error.read())

    try:
        yield call
    finally:
        httpd.shutdown()
        thread.join(timeout=3)
        httpd.server_close()


def ok(response):
    assert response.status == 200, (response.status, response.body[:300])
    return response


def save_en_layout(http, slug):
    ok(http(f"/api/exports?project={slug}", {"value": [EN_LAYOUT], "by": "Ana"}, method="PUT"))


def downloads(slug):
    return [e for e in common.read_history(slug) if e["action"] == "export downloaded"]


def check_left_out_with_files(data, expected):
    entries = left_out_entries(data)
    assert {e["invoice"] for e in entries} == set(expected)
    for entry in entries:
        assert Path(entry["file"]).name == f"{entry['invoice']}.png", entry
        word = expected[entry["invoice"]]
        assert word in entry["reason"].casefold(), entry


def test_get_rows_without_drafts_lists_left_out_with_files_and_reasons(http):
    slug = setup_project()
    scenario(slug)
    data = ok(http(f"/api/exports/rows?project={slug}&layout=expense-list&invoices={PICKED}")).json()
    assert data["invoice_count"] == 1 and data["row_count"] == 1
    check_left_out_with_files(data, {"draft-1": "confirm", "never-1": "confirm", "blank-1": "check"})
    explicit = ok(http(f"/api/exports/rows?project={slug}&layout=expense-list&invoices={PICKED}"
                       "&include_drafts=0")).json()
    assert explicit["rows"] == data["rows"]


def test_get_rows_with_drafts_exports_and_marks_them(http):
    slug = setup_project()
    scenario(slug)
    save_en_layout(http, slug)
    data = ok(http(f"/api/exports/rows?project={slug}&layout=en-list&invoices={PICKED}&include_drafts=1")).json()
    assert data["invoice_count"] == 3
    assert "review status" in data["headers"][0].casefold()
    check_marked(data["rows"], 1)
    check_left_out_with_files(data, {"blank-1": "check"})


def test_post_rows_accepts_and_validates_include_drafts(http):
    slug = setup_project()
    scenario(slug)
    selection = {"invoices": PICKED.split(","), "include_drafts": True}
    data = ok(http(f"/api/exports/rows?project={slug}", {"layout": EN_LAYOUT, "selection": selection},
                   method="POST")).json()
    check_marked(data["rows"], 1)
    check_left_out_with_files(data, {"blank-1": "check"})
    for bad in ({"include_drafts": "yes"}, {"include_drafts": 1}, {"include_draft": True}):
        reply = http(f"/api/exports/rows?project={slug}", {"layout": EN_LAYOUT, "selection": bad}, method="POST")
        assert reply.status == 400, bad
        assert reply.json().get("error")


@pytest.mark.parametrize("route", ["/api/exports/rows", "/api/exports/download"])
def test_get_with_unreadable_include_drafts_is_refused(http, route):
    slug = setup_project()
    scenario(slug)
    extra = "&format=csv" if route.endswith("download") else ""
    reply = http(f"{route}?project={slug}&layout=expense-list&include_drafts=maybe{extra}")
    assert reply.status == 400
    assert reply.json().get("error")
    assert not downloads(slug)


def test_get_download_with_drafts_marks_them_and_logs_the_choice(http):
    slug = setup_project()
    scenario(slug)
    save_en_layout(http, slug)
    query = f"project={slug}&layout=en-list&invoices={PICKED}"
    xlsx = ok(http(f"/api/exports/download?{query}&include_drafts=1&format=xlsx"))
    rows = [list(r) for r in load_workbook(io.BytesIO(xlsx.body)).active.iter_rows(values_only=True)]
    assert "review status" in str(rows[0][0]).casefold()
    check_marked(rows[1:], 1)
    latest = downloads(slug)[0]
    assert latest["detail"]["include_drafts"] is True
    assert sorted(latest["detail"]["invoices"]) == ["draft-1", "never-1", "ok-1"]

    csv_reply = ok(http(f"/api/exports/download?{query}&include_drafts=1&format=csv"))
    parsed = list(csv.reader(io.StringIO(csv_reply.body.decode("utf-8-sig"), newline=""), delimiter=","))
    check_marked(parsed[1:], 1)
    assert downloads(slug)[0]["detail"]["include_drafts"] is True

    plain = ok(http(f"/api/exports/download?{query}&format=csv"))
    parsed = list(csv.reader(io.StringIO(plain.body.decode("utf-8-sig"), newline=""), delimiter=","))
    assert parsed[0] == ["Invoice number", "Supplier"]
    assert [r[0] for r in parsed[1:]] == ["OK1"]
    entry = downloads(slug)[0]
    assert entry["detail"]["include_drafts"] is False
    assert entry["detail"]["invoices"] == ["ok-1"]


def test_post_download_with_drafts_marks_them_and_logs_the_choice(http):
    slug = setup_project()
    scenario(slug)
    selection = {"invoices": PICKED.split(","), "include_drafts": True}
    data = ok(http(f"/api/exports/rows?project={slug}", {"layout": EN_LAYOUT, "selection": selection},
                   method="POST")).json()
    payload = {"layout": EN_LAYOUT, "selection": selection, "format": "csv", "original": data["rows"],
               "rows": data["rows"], "row_ids": data["row_ids"], "layout_signature": data["layout_signature"]}
    reply = ok(http(f"/api/exports/download?project={slug}", payload, method="POST"))
    parsed = list(csv.reader(io.StringIO(reply.body.decode("utf-8-sig"), newline=""), delimiter=","))
    assert "review status" in parsed[0][0].casefold()
    check_marked(parsed[1:], 1)
    assert downloads(slug)[0]["detail"]["include_drafts"] is True

    xlsx = ok(http(f"/api/exports/download?project={slug}", payload | {"format": "xlsx"}, method="POST"))
    rows = [list(r) for r in load_workbook(io.BytesIO(xlsx.body)).active.iter_rows(values_only=True)]
    check_marked(rows[1:], 1)

    tsv = ok(http(f"/api/exports/download?project={slug}", payload | {"format": "tsv_rows_only"}, method="POST"))
    check_marked(parse_tsv(tsv.body.decode("utf-8")), 1)

    bad = http(f"/api/exports/download?project={slug}",
               payload | {"selection": {"invoices": ["ok-1"], "include_drafts": "yes"}}, method="POST")
    assert bad.status == 400

    without = {"invoices": PICKED.split(",")}
    data = ok(http(f"/api/exports/rows?project={slug}", {"layout": EN_LAYOUT, "selection": without},
                   method="POST")).json()
    ok(http(f"/api/exports/download?project={slug}",
            {"layout": EN_LAYOUT, "selection": without, "format": "csv", "original": data["rows"],
             "rows": data["rows"], "row_ids": data["row_ids"], "layout_signature": data["layout_signature"]},
            method="POST"))
    assert downloads(slug)[0]["detail"]["include_drafts"] is False


def test_cli_rows_lists_left_out_invoices_with_files_and_reasons(workspace, ex, monkeypatch, capsys):
    slug = setup_project()
    scenario(slug)
    monkeypatch.setenv("INVOICE_PROJECT", slug)
    monkeypatch.setattr(sys, "argv", ["export.py", "rows", "expense-list", "--invoices", PICKED])
    code = ex.main()
    out = capsys.readouterr().out
    assert code == 0
    data = json.loads(out)
    assert data["invoices"] == ["ok-1"]
    check_left_out_with_files(data, {"draft-1": "confirm", "never-1": "confirm", "blank-1": "check"})
