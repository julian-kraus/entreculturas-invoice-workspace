"""#41 'Invoice notes and findings' column: one spreadsheet cell per invoice row with the labelled summary,
the final rule findings (reviewer decisions win) and the assistant's questions.

Acceptance tests written before the implementation. They use the planned public names:
  - column source `computed:invoice_notes`, labelled 'Invoice notes and findings' in `available_sources`;
  - the existing `build_table`, `preview`, `formatted_rows`, `to_tsv`, `to_csv`, `to_xlsx`,
    `apply_export_edits`, `layout_file` and `read_layout_file` in tools/export.py;
  - English section labels containing 'Summary', 'Findings' and 'Questions' for an English layout,
    other labels for a Spanish one (owner: labels follow the layout's language);
  - one line per cell (owner), and at most 32,767 characters ending with '… (continues in the PDF)'.
Invented data only.
"""

import csv
import importlib
import io
import json
import re
import sys
import threading
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
from openpyxl import load_workbook
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "app")]

import checks  # noqa: E402
import common  # noqa: E402
import project  # noqa: E402
import results  # noqa: E402
import server  # noqa: E402

NOTES = "computed:invoice_notes"
NOTES_LABEL = "Invoice notes and findings"
EXCEL_CELL_LIMIT = 32767
CONTINUES = "(continues in the PDF)"
TRIGGERS = "=+-@＝＋－＠"
RATE = "655.957"
CATEGORY = "1.03.08 / 1.03.09"


class _LazyModule:
    """Import tools/export.py on first use, so a missing name fails each test body, not the whole run."""

    def __getattr__(self, name):
        return getattr(importlib.import_module("export"), name)


@pytest.fixture
def ex():
    return _LazyModule()


# -- in-memory config and displayed records -------------------------------------------

def config():
    fields = [{"id": f"SUM_{n}", "type_id": "SUM", "name": n, "label": n, "kind": k}
              for n, k in (("supplier", "text"), ("invoice_number", "text"), ("invoice_date", "date"),
                           ("total_amount", "amount"), ("currency", "text"))]
    return {"project": {"name": "Demo", "exchange_rate": RATE, "reporting_currency": "EUR"},
            "invoice_types": [{"id": "SUM", "name": "Suministros", "budget_line": "A.6"}],
            "fields": fields, "rules": [], "learnings": []}


def finding(rule_id, name, outcome, message):
    return {"rule_id": rule_id, "name": name, "severity": "error", "outcome": outcome, "message": message,
            "evidence": None}


def stored(invoice, *, number="F-001", lines=None, summary=None, questions=None, findings=None,
           decisions=None, reasons=None, review="confirmed", omit=()):
    """A stored result the way checks.py writes it, before record_for_display applies reviewer decisions."""
    values = {"supplier": "Proveedor Ejemplo SL", "invoice_number": number, "invoice_date": "15/03/2025",
              "total_amount": "1.311.914", "currency": "XAF"}
    out = {"invoice": invoice, "type_id": "SUM", "status": "passes",
           "fields": {k: {"value": v, "status": "found"} for k, v in values.items()},
           "summary": summary, "questions": questions, "rule_results": findings or []}
    for key in omit:
        out.pop(key, None)
    if findings is not None:
        out["ai_original"] = {"rule_results": [dict(f) for f in findings]}
    if review:
        out["review"] = {"status": review, "fields": {}, "rules": decisions or {}, "rule_reasons": reasons or {}}
        if lines:
            out["review"]["lines"] = lines
    return out


def displayed(*records):
    """What export.load_results hands to build_table: record_for_display plus the invoice id."""
    return [checks.record_for_display(r) | {"invoice": r["invoice"]} for r in records]


def layout(*columns, locale="en", layout_id="notes", name="Notes layout"):
    return {"id": layout_id, "name": name, "locale": locale,
            "columns": [dict(zip(("header", "source", "format"), c)) for c in columns]}


NOTES_LAYOUT = (("Invoice number", "field:invoice_number"), ("Line", "field:description"),
                ("Notes", NOTES), ("Charged", "computed:imputed_eur"))
NOTES_COLUMN = 2

SUMMARY = f'=SUM(A1:A2) Material de oficina; partida "{CATEGORY}", con comas,\tun tabulador\ny otra línea'
SUMMARY_PARTS = ["=SUM(A1:A2) Material de oficina;", f'partida "{CATEGORY}", con comas,', "un tabulador",
                 "y otra línea"]
QUESTIONS = ["+34 ¿Falta el justificante de pago?", "@Contabilidad; ¿quién firmó \"el acta\"?",
             "-5 ¿Es correcto el importe?\r\nSegunda parte"]
QUESTION_PARTS = ["+34 ¿Falta el justificante de pago?", "@Contabilidad; ¿quién firmó \"el acta\"?",
                  "-5 ¿Es correcto el importe?", "Segunda parte"]
ORIGINAL_MESSAGE = "MENSAJE ORIGINAL del asistente"
REVIEWER_REASON = "El sello está en el reverso, partida 1.03.08 / 1.03.09"
FINDINGS = [
    finding("R_ALFA", "Regla Alfa", "passed", "Sello visible; firma presente"),
    finding("R_BETA", "Regla Beta", "failed", '=HYPERLINK("x") importe "fuera" de rango, sin IVA'),
    finding("R_GAMMA", "Regla Gamma", "unclear", "Fecha ilegible,\tparcial\nsegunda línea"),
    finding("R_DELTA", "Regla Delta", "not_applicable", "No aplica a este tipo"),
    finding("R_OMEGA", "Regla Omega", "failed", ORIGINAL_MESSAGE),
]
FINDING_PARTS = ["Regla Alfa", "Sello visible; firma presente", "Regla Beta",
                 '=HYPERLINK("x") importe "fuera" de rango, sin IVA', "Regla Gamma", "Fecha ilegible,", "parcial",
                 "segunda línea", "Regla Omega", REVIEWER_REASON]
SPLIT = [{"description": "Parte A", "amount": None, "percent": "60", "funder_percent": "100"},
         {"description": "Parte B", "amount": None, "percent": "40", "funder_percent": "100"}]


def full_invoice(invoice="f-1", number="F-001"):
    """Summary, questions, every outcome, an override with a reviewer reason, split into two lines."""
    return stored(invoice, number=number, lines=SPLIT, summary=SUMMARY, questions=QUESTIONS,
                  findings=[dict(f) for f in FINDINGS], decisions={"R_OMEGA": "passed"},
                  reasons={"R_OMEGA": REVIEWER_REASON})


def other_invoice():
    return stored("f-2", number="F-002", summary="OTRA FACTURA resumen ajeno", questions=["Pregunta ajena XYZ"],
                  findings=[finding("R_ZETA", "Regla Zeta ajena", "failed", "Motivo ajeno QWE")])


def empty_invoice(invoice="f-empty", number="F-003", **kwargs):
    return stored(invoice, number=number, **kwargs)


def table_for(ex, records, lay=None, selection=None):
    return ex.build_table(config(), displayed(*records), lay or layout(*NOTES_LAYOUT), selection or {})


def decoded_outputs(ex, table):
    """The notes cell of every data row, decoded from every output, keyed by output name."""
    view = ex.preview(table)
    sep = "," if table["locale"] == "en" else ";"
    width = len(table["headers"])

    def parse(text, delimiter, header):
        rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
        assert all(len(row) == width for row in rows), rows
        if header:
            assert rows[0] == table["headers"]
            rows = rows[1:]
        assert len(rows) == len(table["rows"])
        return [row[NOTES_COLUMN] for row in rows]

    csv_bytes = ex.to_csv(table)
    csv_text = csv_bytes.decode("utf-8-sig") if isinstance(csv_bytes, (bytes, bytearray)) else csv_bytes
    sheet = load_workbook(io.BytesIO(ex.to_xlsx(table, "Notes"))).active
    xlsx_rows = list(sheet.iter_rows(min_row=2))
    assert len(xlsx_rows) == len(table["rows"])
    for row in xlsx_rows:
        assert row[NOTES_COLUMN].data_type == "s"
    return {
        "preview": [row[NOTES_COLUMN] for row in view["rows"]],
        "preview tsv": parse(view["tsv"], "\t", True),
        "preview tsv rows only": parse(view["tsv_rows_only"], "\t", False),
        "tsv with headings": parse(ex.to_tsv(table, header=True), "\t", True),
        "tsv without headings": parse(ex.to_tsv(table, header=False), "\t", False),
        "csv": parse(csv_text, sep, True),
        "xlsx": [row[NOTES_COLUMN].value for row in xlsx_rows],
    }


def same_everywhere(outputs):
    first = outputs["preview"]
    for name, cells in outputs.items():
        assert cells == first, f"{name} differs from the preview"
    return first


def notes_by_invoice(table, cells):
    found = {}
    for (invoice, _line), cell in zip(table["row_ids"], cells):
        found.setdefault(invoice, []).append(cell)
    return found


def sections(cell, labels):
    """Text between each label and the next one, found case-insensitively in order of appearance."""
    lower = cell.lower()
    positions = sorted((lower.find(label), label) for label in labels)
    assert all(position >= 0 for position, _ in positions), (labels, cell)
    out = {}
    for index, (position, label) in enumerate(positions):
        end = positions[index + 1][0] if index + 1 < len(positions) else len(cell)
        out[label] = cell[position + len(label):end]
    return out


# -- source list and layouts ------------------------------------------------------------

def test_notes_column_is_offered_in_the_source_list(ex):
    sources = {s["source"]: s for s in ex.available_sources(config())}
    assert NOTES in sources
    assert sources[NOTES]["label"] == NOTES_LABEL
    assert sources[NOTES]["available"] is True


def test_layout_with_notes_column_validates_and_round_trips_through_a_layout_file(ex):
    mine = layout(("Factura", "field:invoice_number"), ("Notas", NOTES), layout_id="mine", name="Mi lista")
    assert ex.validate_layout(mine) is mine
    file = json.loads(json.dumps(ex.layout_file(mine)))
    imported = ex.read_layout_file(file, [], config())
    assert [(c["header"], c["source"]) for c in imported["layout"]["columns"]] == [
        ("Factura", "field:invoice_number"), ("Notas", NOTES)]
    assert imported["unavailable"] == []


# -- one cell, the same final text in every output --------------------------------------

def test_notes_cell_is_identical_in_preview_both_copies_csv_and_xlsx(ex):
    for locale in ("en", "es"):
        table = table_for(ex, [full_invoice(), empty_invoice()], layout(*NOTES_LAYOUT, locale=locale))
        assert len(table["rows"]) == 3  # two split lines and one plain invoice
        cells = same_everywhere(decoded_outputs(ex, table))
        for cell in cells:
            assert isinstance(cell, str) and cell.strip()
            assert "\n" not in cell and "\r" not in cell, "the owner chose one line per cell"


def test_notes_cell_contains_summary_findings_and_questions_with_literal_text(ex):
    table = table_for(ex, [full_invoice()])
    cells = same_everywhere(decoded_outputs(ex, table))
    for cell in cells:
        for part in SUMMARY_PARTS + FINDING_PARTS + QUESTION_PARTS:
            assert part in cell, part
        assert CATEGORY in cell
        lower = cell.lower()
        for label in ("summary", "findings", "questions"):
            assert label in lower
        for outcome in ("pass", "fail", "unclear"):
            assert outcome in lower


def test_split_invoice_repeats_the_same_notes_on_every_line_row(ex):
    table = table_for(ex, [full_invoice()])
    assert [invoice for invoice, _line in table["row_ids"]] == ["f-1", "f-1"]
    for name, cells in decoded_outputs(ex, table).items():
        assert len(cells) == 2, name
        assert cells[0] == cells[1], name
        assert CATEGORY in cells[0], name


def test_notes_never_begin_a_formula_in_any_output(ex):
    records = [full_invoice(),
               empty_invoice(summary="=1+1 resumen", questions=["@x"]),
               stored("f-4", number="F-004", summary="  -2 resumen", questions=["=A1"],
                      findings=[finding("R_X", "=Regla", "failed", "+mensaje")]),
               stored("f-5", number="F-005", summary="\t=SUM(A1)", questions=None, omit=())]
    for locale in ("en", "es"):
        table = table_for(ex, records, layout(*NOTES_LAYOUT, locale=locale))
        for name, cells in decoded_outputs(ex, table).items():
            for cell in cells:
                first = cell.lstrip()[:1]
                assert first and first not in TRIGGERS and first != "'", (name, cell[:40])
                assert not cell.startswith(("\t", "\r", "\n")), (name, cell[:40])


def test_csv_xlsx_and_copies_keep_neighbouring_cells_intact(ex):
    table = table_for(ex, [full_invoice(), empty_invoice()])
    rows = list(csv.reader(io.StringIO(ex.to_tsv(table, header=False), newline=""), delimiter="\t"))
    assert [row[0] for row in rows] == ["F-001", "F-001", "F-003"]
    assert [row[1] for row in rows] == ["Parte A", "Parte B", ""]
    assert [row[3] for row in rows] == ["1200.00", "800.00", "2000.00"]
    sheet = load_workbook(io.BytesIO(ex.to_xlsx(table, "Notes"))).active
    charged = [row[3].value for row in sheet.iter_rows(min_row=2)]
    assert charged == [1200, 800, 2000]


# -- reviewer decisions win ---------------------------------------------------------------

def test_reviewer_outcome_and_reason_replace_the_assistants(ex):
    only = stored("f-o", number="F-010", summary="Resumen breve", questions=["¿Algo más?"],
                  findings=[finding("R_OMEGA", "Regla Omega", "failed", ORIGINAL_MESSAGE)],
                  decisions={"R_OMEGA": "passed"}, reasons={"R_OMEGA": REVIEWER_REASON})
    table = table_for(ex, [only])
    for cell in same_everywhere(decoded_outputs(ex, table)):
        assert REVIEWER_REASON in cell
        assert ORIGINAL_MESSAGE not in cell
        assert "pass" in cell.lower()
        assert "fail" not in cell.lower(), "the assistant's original outcome must not show"


def test_reviewer_changed_finding_is_marked(ex):
    changed = stored("f-o", number="F-010", summary="Resumen breve", questions=["¿Algo más?"],
                     findings=[finding("R_OMEGA", "Regla Omega", "failed", ORIGINAL_MESSAGE)],
                     decisions={"R_OMEGA": "passed"}, reasons={"R_OMEGA": REVIEWER_REASON})
    unchanged = stored("f-u", number="F-011", summary="Resumen breve", questions=["¿Algo más?"],
                       findings=[finding("R_OMEGA", "Regla Omega", "passed", REVIEWER_REASON)])
    table = table_for(ex, [changed, unchanged])
    by_invoice = notes_by_invoice(table, same_everywhere(decoded_outputs(ex, table)))
    assert REVIEWER_REASON in by_invoice["f-u"][0]
    assert by_invoice["f-o"][0] != by_invoice["f-u"][0], "a reviewer's change needs a visible marker"


def test_reviewer_decision_without_reason_drops_the_assistants_message(ex):
    record = stored("f-o", number="F-010", summary="Resumen", questions=["¿Algo?"],
                    findings=[finding("R_OMEGA", "Regla Omega", "failed", ORIGINAL_MESSAGE)],
                    decisions={"R_OMEGA": "passed"})
    table = table_for(ex, [record])
    for cell in same_everywhere(decoded_outputs(ex, table)):
        assert "Regla Omega" in cell
        assert ORIGINAL_MESSAGE not in cell
        assert "fail" not in cell.lower()


# -- missing sections -----------------------------------------------------------------------

@pytest.mark.parametrize("kwargs", [
    {"summary": None, "questions": None},
    {"summary": "", "questions": []},
    {"summary": "   ", "questions": ["", "  "]},
    {"omit": ("summary", "questions", "rule_results")},
], ids=["none", "empty", "blank", "absent"])
def test_missing_sections_show_a_defined_empty_value(ex, kwargs):
    table = table_for(ex, [empty_invoice(**kwargs)])
    [cell] = same_everywhere(decoded_outputs(ex, table))
    parts = sections(cell, ("summary", "findings", "questions"))
    for label, text in parts.items():
        assert re.search(r"\w", text), f"the {label} section is empty instead of showing the defined empty value"


def test_every_missing_section_uses_the_same_wording_across_invoices(ex):
    table = table_for(ex, [empty_invoice("f-a", "F-A", summary=None, questions=None),
                           empty_invoice("f-b", "F-B", omit=("summary", "questions", "rule_results"))])
    cells = same_everywhere(decoded_outputs(ex, table))
    assert cells[0] == cells[1]


def test_missing_summary_alone_keeps_findings_and_questions(ex):
    record = stored("f-s", number="F-020", summary=None, questions=["¿Falta el recibo?"],
                    findings=[finding("R_ALFA", "Regla Alfa", "failed", "Sin firma visible")])
    table = table_for(ex, [record])
    [cell] = same_everywhere(decoded_outputs(ex, table))
    assert "¿Falta el recibo?" in cell and "Regla Alfa" in cell and "Sin firma visible" in cell
    assert re.search(r"\w", sections(cell, ("summary", "findings", "questions"))["summary"])


# -- labels follow the layout's language -----------------------------------------------------

def test_section_labels_follow_the_layout_language(ex):
    record = empty_invoice(summary="Resumen breve", questions=["¿Algo?"])
    english = same_everywhere(decoded_outputs(ex, table_for(ex, [record], layout(*NOTES_LAYOUT, locale="en"))))[0]
    spanish = same_everywhere(decoded_outputs(ex, table_for(ex, [record], layout(*NOTES_LAYOUT, locale="es"))))[0]
    assert "summary" in english.lower() and "questions" in english.lower()
    assert "summary" not in spanish.lower() and "questions" not in spanish.lower()
    assert "Resumen breve" in spanish and "¿Algo?" in spanish


# -- other invoices -------------------------------------------------------------------------

def test_notes_hold_only_the_invoices_own_data(ex):
    table = table_for(ex, [full_invoice(), other_invoice()])
    by_invoice = notes_by_invoice(table, same_everywhere(decoded_outputs(ex, table)))
    foreign = ("OTRA FACTURA", "Pregunta ajena XYZ", "Regla Zeta ajena", "Motivo ajeno QWE")
    for cell in by_invoice["f-1"]:
        assert not any(text in cell for text in foreign)
    [other] = by_invoice["f-2"]
    assert all(text in other for text in foreign)
    assert not any(part in other for part in ("Regla Alfa", "Regla Omega", REVIEWER_REASON, "Material de oficina"))


# -- long notes -----------------------------------------------------------------------------

def test_notes_longer_than_an_excel_cell_end_with_a_visible_marker_everywhere(ex):
    long_summary = "Texto largo de resumen " * 2000  # about 46,000 characters
    record = stored("f-long", number="F-030", summary=long_summary, questions=["¿Pregunta final?"],
                    findings=[finding("R_ALFA", "Regla Alfa", "passed", "Bien")])
    table = table_for(ex, [record])
    [cell] = same_everywhere(decoded_outputs(ex, table))
    assert len(cell) <= EXCEL_CELL_LIMIT
    assert cell.rstrip().endswith(CONTINUES)
    assert "…" in cell[-len(CONTINUES) - 5:]
    assert "Texto largo de resumen" in cell


def test_long_notes_below_the_cell_limit_are_kept_whole_and_survive_the_edit_check(ex):
    long_summary = "Resumen extenso " * 900  # about 14,400 characters, over the old 10,000 edit limit
    record = stored("f-long", number="F-030", summary=long_summary, questions=["¿Pregunta final?"])
    table = table_for(ex, [record])
    original = ex.formatted_rows(table)
    [cell] = [row[NOTES_COLUMN] for row in original]
    assert len(cell) > 10000
    assert long_summary.strip() in cell and CONTINUES not in cell
    ex.apply_export_edits(table, original, [list(row) for row in original], table["row_ids"],
                          table["layout_signature"])
    assert same_everywhere(decoded_outputs(ex, table)) == [cell]


def test_edits_up_to_the_excel_cell_limit_are_accepted(ex):
    table = table_for(ex, [empty_invoice(summary="Resumen", questions=["¿Algo?"])])
    original = ex.formatted_rows(table)
    edited = [list(row) for row in original]
    edited[0][NOTES_COLUMN] = "Nota editada " + "x" * (EXCEL_CELL_LIMIT - len("Nota editada "))
    assert len(edited[0][NOTES_COLUMN]) == EXCEL_CELL_LIMIT
    ex.apply_export_edits(table, original, edited, table["row_ids"], table["layout_signature"])
    assert ex.formatted_rows(table)[0][NOTES_COLUMN] == edited[0][NOTES_COLUMN]
    sheet = load_workbook(io.BytesIO(ex.to_xlsx(table, "Notes"))).active
    assert sheet.cell(2, NOTES_COLUMN + 1).value == edited[0][NOTES_COLUMN]


def test_edits_over_the_excel_cell_limit_never_reach_the_workbook_whole(ex):
    table = table_for(ex, [empty_invoice(summary="Resumen", questions=["¿Algo?"])])
    original = ex.formatted_rows(table)
    edited = [list(row) for row in original]
    edited[0][NOTES_COLUMN] = "y" * (EXCEL_CELL_LIMIT + 1)
    try:
        ex.apply_export_edits(table, original, edited, table["row_ids"], table["layout_signature"])
    except common.WorkspaceError:
        return
    sheet = load_workbook(io.BytesIO(ex.to_xlsx(table, "Notes"))).active
    assert len(sheet.cell(2, NOTES_COLUMN + 1).value) <= EXCEL_CELL_LIMIT


# -- through the workspace page ----------------------------------------------------------------

@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.delenv("INVOICE_PROJECT", raising=False)
    monkeypatch.setattr(common, "ROOT", tmp_path)
    monkeypatch.setattr(common, "PROJECTS", tmp_path / "projects")
    monkeypatch.setattr(common, "WORKSPACE_FILE", tmp_path / "workspace.json")
    monkeypatch.setattr(server, "ROOT", tmp_path)
    monkeypatch.setattr(server, "PROJECTS", common.PROJECTS)
    return tmp_path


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

    def call(path, data=None, method=None):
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


STAMP_RULE = {"id": "R_SELLO", "type_id": "ALL", "name": "Sello del financiador", "check": "visual",
              "severity": "error", "status": "confirmed", "enabled": True}


def checked_project(name, summary, questions, verdict, reason):
    """A project with one visual rule and one checked invoice f-1 that a reviewer confirmed."""
    slug = project.create(name, None)
    base = common.PROJECTS / slug
    common.save_json(base / "project.json", common.load_json(base / "project.json") | {"exchange_rate": RATE})
    common.save_json(base / "rules.json", [STAMP_RULE])
    folder = common.project_dir(slug) / "invoices"
    folder.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (60, 80), "white").save(folder / "f-1.png")
    draft = {"type_id": "INVOICE",
             "fields": {"supplier": {"value": "Proveedor Ejemplo SL", "status": "found"},
                        "invoice_number": {"value": "F-1", "status": "found"},
                        "invoice_date": {"value": "15/03/2025", "status": "found"},
                        "total_amount": {"value": "1.311.914", "status": "found"},
                        "currency": {"value": "XAF", "status": "found"}},
             "visual": {"R_SELLO": {"verdict": verdict, "reason": reason}},
             "summary": summary, "questions": questions}
    results.save(slug, "f-1", draft)
    return slug


def confirm(slug, **review):
    body = {"status": "confirmed", "revision": results.detail_state(slug, "f-1")["revision"]} | review
    results.save_review(slug, "f-1", body)


def test_notes_column_through_the_page_saved_layout_preview_downloads_and_layout_file(http):
    slug = checked_project("Proyecto Notas", f"Compra de material, partida {CATEGORY}", ["¿Hay recibo de pago?"],
                           "fail", ORIGINAL_MESSAGE)
    confirm(slug, rules={"R_SELLO": "passed"}, rule_reasons={"R_SELLO": "Sello en el reverso"})
    other = checked_project("Proyecto Ajeno", "Resumen de otro proyecto ZZZ", ["Pregunta de otro proyecto ZZZ"],
                            "pass", "Motivo de otro proyecto ZZZ")
    confirm(other)

    sources = {s["source"]: s for s in ok(http(f"/api/exports?project={slug}")).json()["sources"]}
    assert sources[NOTES]["label"] == NOTES_LABEL
    mine = layout(("Factura", "field:invoice_number"), ("Notas", NOTES), layout_id="mine", name="Mi lista")
    ok(http(f"/api/exports?project={slug}", {"value": [mine]}, method="PUT"))
    saved = ok(http(f"/api/exports?project={slug}")).json()["layouts"]
    assert [c["source"] for c in saved[0]["columns"]] == ["field:invoice_number", NOTES]

    data = ok(http(f"/api/exports/rows?project={slug}&layout=mine&invoices=f-1")).json()
    [[number, cell]] = data["rows"]
    assert number == "F-1"
    for part in ("Compra de material", CATEGORY, "¿Hay recibo de pago?", "Sello del financiador",
                 "Sello en el reverso"):
        assert part in cell, part
    assert ORIGINAL_MESSAGE not in cell and "fail" not in cell.lower()
    assert "ZZZ" not in cell

    csv_reply = ok(http(f"/api/exports/download?project={slug}&layout=mine&invoices=f-1&format=csv"))
    parsed = list(csv.reader(io.StringIO(csv_reply.body.decode("utf-8-sig"), newline=""), delimiter=","))
    assert parsed == [["Factura", "Notas"], ["F-1", cell]]
    xlsx_reply = ok(http(f"/api/exports/download?project={slug}&layout=mine&invoices=f-1&format=xlsx"))
    rows = list(load_workbook(io.BytesIO(xlsx_reply.body)).active.iter_rows(values_only=True))
    assert [list(r) for r in rows] == [["Factura", "Notas"], ["F-1", cell]]

    payload = {"layout": mine, "selection": {"invoices": ["f-1"]}, "format": "csv", "original": data["rows"],
               "rows": data["rows"], "row_ids": data["row_ids"], "layout_signature": data["layout_signature"]}
    edited = ok(http(f"/api/exports/download?project={slug}", payload, method="POST"))
    assert list(csv.reader(io.StringIO(edited.body.decode("utf-8-sig"), newline="")))[1] == ["F-1", cell]

    file = ok(http(f"/api/exports/layout-file?project={slug}&layout=mine")).json()
    imported = ok(http(f"/api/exports/import?project={other}", {"file": file}, method="POST")).json()
    assert [c["source"] for c in imported["layout"]["columns"]] == ["field:invoice_number", NOTES]
    assert imported["unavailable"] == []
    ok(http(f"/api/exports?project={other}", {"value": [imported["layout"]]}, method="PUT"))
    theirs = ok(http(f"/api/exports/rows?project={other}&layout={imported['layout']['id']}")).json()
    [[_, other_cell]] = theirs["rows"]
    assert "ZZZ" in other_cell
    assert not any(part in other_cell for part in ("Compra de material", "Sello en el reverso", "recibo de pago"))


def test_long_notes_download_after_preview_through_the_page(http):
    long_summary = "Resumen extenso " * 900  # over the old 10,000 character edit limit
    slug = checked_project("Proyecto Largo", long_summary, ["¿Algo?"], "pass", "Sello visible")
    confirm(slug)
    mine = layout(("Notas", NOTES), layout_id="mine", name="Mi lista")
    data = ok(http(f"/api/exports/rows?project={slug}", {"layout": mine, "selection": {"invoices": ["f-1"]}},
                   method="POST")).json()
    [[cell]] = data["rows"]
    assert len(cell) > 10000
    payload = {"layout": mine, "selection": {"invoices": ["f-1"]}, "format": "xlsx", "original": data["rows"],
               "rows": data["rows"], "row_ids": data["row_ids"], "layout_signature": data["layout_signature"]}
    reply = ok(http(f"/api/exports/download?project={slug}", payload, method="POST"))
    rows = list(load_workbook(io.BytesIO(reply.body)).active.iter_rows(values_only=True))
    assert rows[1][0] == cell
