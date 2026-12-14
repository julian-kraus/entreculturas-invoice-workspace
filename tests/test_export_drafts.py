"""#40 draft exports and left-out invoices. Reuses the helpers of test_export.py."""

import csv
import io

import pytest
from openpyxl import load_workbook
from PIL import Image

from test_export import (  # noqa: F401
    add_invoice, common, config, ex, history, http, layout, ok, res, setup_project, tsv_rows, workspace,
)


def test_draft_selection_marks_all_formats_and_lists_exclusions(ex):
    items = [res("ok", number="OK"), res("draft", review=None, number="D"),
             {"invoice": "unchecked", "filename": "unchecked.png"}]
    lay = layout(("Number", "field:invoice_number"), locale="en", sort=["selection"])
    excluded = ex.preview(ex.build_table(config(), items, lay, {}))
    assert excluded["left_out_invoices"] == [
        {"id": "draft", "invoice": "draft", "filename": "draft", "file": "draft", "reason": "review not confirmed"},
        {"id": "unchecked", "invoice": "unchecked", "filename": "unchecked.png", "file": "unchecked.png", "reason": "not checked yet"}]
    table = ex.build_table(config(), items, lay, {"include_drafts": True})
    p = ex.preview(table)
    assert p["headers"] == ["Review status", "Number"]
    assert p["rows"] == [["", "OK"], ["Draft", "D"]]
    assert p["left_out_invoices"] == [{"id": "unchecked", "invoice": "unchecked", "filename": "unchecked.png", "file": "unchecked.png", "reason": "not checked yet"}]
    assert tsv_rows(ex, table) == [p["headers"]] + p["rows"]
    assert tsv_rows(ex, table, False) == p["rows"]
    assert list(csv.reader(io.StringIO(ex.to_csv(table).decode("utf-8-sig")))) == [p["headers"]] + p["rows"]
    assert [[v or "" for v in row] for row in load_workbook(io.BytesIO(ex.to_xlsx(table, "test"))).active.values] == [p["headers"]] + p["rows"]
    edited = [row[:] for row in p["rows"]]
    edited[1][0] = ""
    with pytest.raises(common.WorkspaceError):
        ex.apply_export_edits(table, p["rows"], edited, p["row_ids"], p["layout_signature"])
    for selection in ({"include_drafts": "true"}, {"unknown": True}):
        with pytest.raises(common.WorkspaceError):
            ex.build_table(config(), items, lay, selection)


def test_draft_option_api_and_history(http):
    slug = setup_project()
    add_invoice(slug, "f-1", number="OK")
    add_invoice(slug, "draft", confirm=False, number="D")
    Image.new("RGB", (60, 80), "white").save(common.project_dir(slug) / "invoices" / "unchecked.png")
    query = f"project={slug}&layout=expense-list&invoices=f-1,draft,unchecked&include_drafts=true"
    data = ok(http(f"/api/exports/rows?{query}")).json()
    assert data["row_count"] == 2
    assert data["left_out_invoices"] == [{"id": "unchecked", "invoice": "unchecked", "filename": "unchecked.png", "file": "unchecked.png", "reason": "not checked yet"}]
    assert ok(http(f"/api/exports/download?{query}&format=csv", send_origin=True))
    assert history(slug, "export downloaded")[-1]["detail"]["include_drafts"] is True
    assert http(f"/api/exports/rows?{query[:-4]}wrong").status == 400
    lay = layout(("Number", "field:invoice_number"), locale="en")
    payload = {"layout": lay, "selection": {"include_drafts": True}}
    posted = ok(http(f"/api/exports/rows?project={slug}", payload, method="POST")).json()
    assert posted["row_count"] == 2
    download = payload | {"format": "csv", "original": posted["rows"], "rows": posted["rows"],
                          "row_ids": posted["row_ids"], "layout_signature": posted["layout_signature"]}
    ok(http(f"/api/exports/download?project={slug}", download, method="POST"))
    assert history(slug, "export downloaded")[-1]["detail"]["include_drafts"] is True
    longest = [row[:] for row in posted["rows"]]
    longest[0][1] = "a" * 32767
    response = ok(http(f"/api/exports/download?project={slug}", download | {"rows": longest}, method="POST"))
    assert "a" * 32767 in response.body.decode("utf-8-sig")
    longest[0][1] += "a"
    assert http(f"/api/exports/download?project={slug}", download | {"rows": longest}, method="POST").status == 400
    assert http(f"/api/exports/rows?project={slug}", payload | {"selection": {"include_drafts": "yes"}}, method="POST").status == 400
