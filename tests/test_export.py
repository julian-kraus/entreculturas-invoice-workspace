"""#4-#6 configurable export layouts: table building, formats, TSV/CSV/xlsx, layouts, server, setup sharing, CLI.

Acceptance tests written against the planned shapes (tools/export.py does not exist yet). Invented data only.
"""

import csv
import importlib
import io
import json
import re
import sys
import threading
from datetime import date, datetime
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
import report  # noqa: E402
import results  # noqa: E402
import server  # noqa: E402

RATE = "655.957"  # XAF per 1 EUR
SETUP_FORMAT = "invoice-workspace-setup/1"
LAYOUT_FORMAT = "invoice-workspace-export/1"
WRONG_FILE = "This file is not an export layout from the invoice workspace."
COMPUTED = ("order_number", "total_eur", "imputed_eur", "share_percent", "funder_amount", "other_amount",
            "payment", "budget_line", "type_name", "status")
DEFAULT_COLUMNS = [
    ("Budget line", "computed:budget_line"), ("Invoice date", "field:invoice_date"),
    ("Invoice number", "field:invoice_number"), ("Supplier", "field:supplier"),
    ("Description", "field:description"), ("Total in local currency", "field:total_local"),
    ("Total in EUR", "computed:total_eur"), ("Share charged", "computed:share_percent"),
    ("Charged amount in EUR", "computed:imputed_eur"), ("Payment date and method", "computed:payment"),
    ("Charged to funder", "computed:funder_amount"), ("Charged to other entities", "computed:other_amount"),
]


class _LazyModule:
    """Import tools/export.py on first use, so a missing module fails each test body, not the whole run."""

    def __getattr__(self, name):
        return getattr(importlib.import_module("export"), name)


@pytest.fixture
def ex():
    return _LazyModule()


# -- in-memory config and results ----------------------------------------------------

def config():
    """Two invoice types whose fields have different names, mapped to the same export keys."""
    sum_fields = [{"id": f"SUM_{n}", "type_id": "SUM", "name": n, "label": n, "kind": k}
                  for n, k in (("supplier", "text"), ("invoice_number", "text"), ("invoice_date", "date"),
                               ("total_amount", "amount"), ("currency", "text"))]
    via_fields = [
        {"id": "VIA_1", "type_id": "VIA", "name": "vendor_name", "label": "Proveedor", "kind": "text",
         "export_key": "supplier"},
        {"id": "VIA_2", "type_id": "VIA", "name": "ticket_number", "label": "Nº billete", "kind": "text",
         "export_key": "invoice_number"},
        {"id": "VIA_3", "type_id": "VIA", "name": "travel_date", "label": "Fecha", "kind": "date",
         "export_key": "invoice_date"},
        {"id": "VIA_4", "type_id": "VIA", "name": "ticket_price", "label": "Importe", "kind": "amount",
         "export_key": "total_local"},
        {"id": "VIA_5", "type_id": "VIA", "name": "ticket_currency", "label": "Moneda", "kind": "text",
         "export_key": "currency"},
    ]
    return {"project": {"name": "Demo", "exchange_rate": RATE, "reporting_currency": "EUR"},
            "invoice_types": [{"id": "SUM", "name": "Suministros", "budget_line": "A.6"},
                              {"id": "VIA", "name": "Viajes", "budget_line": "A.10"}],
            "fields": sum_fields + via_fields, "rules": [], "learnings": []}


VIA_NAMES = {"supplier": "vendor_name", "invoice_number": "ticket_number", "invoice_date": "travel_date",
             "total_amount": "ticket_price", "currency": "ticket_currency"}


def res(invoice, type_id="SUM", review="confirmed", lines=None, paid=None, supplier="Proveedor Ejemplo SL",
        number="F-001", day="15/03/2025", total="1.311.914", currency="XAF", **extra):
    """A checked result. review: "confirmed", "draft" or None (checked, never reviewed)."""
    values = {"supplier": supplier, "invoice_number": number, "invoice_date": day, "total_amount": total,
              "currency": currency}
    if type_id == "VIA":
        values = {VIA_NAMES[k]: v for k, v in values.items()}
    values |= extra
    out = {"invoice": invoice, "type_id": type_id, "status": "passes",
           "fields": {k: ({"value": v, "status": "found"} if v is not None else {"value": None, "status": "not_found"})
                      for k, v in values.items()}}
    if review:
        out["review"] = {"status": review, "fields": {}, "rules": {}}
        if lines:
            out["review"]["lines"] = lines
        if paid is not None:
            out["review"]["paid_in_reporting_currency"] = paid
    return out


def layout(*columns, locale="es", sort=None, layout_id="test", name="Test layout"):
    data = {"id": layout_id, "name": name, "locale": locale,
            "columns": [dict(zip(("header", "source", "format"), c)) for c in columns]}
    if sort is not None:
        data["sort"] = sort
    return data


def tsv_rows(ex, table, header=True):
    text = ex.to_tsv(table, header=header)
    assert isinstance(text, str)
    body = text[:-2] if text.endswith("\r\n") else text
    return [line.split("\t") for line in body.split("\r\n")] if body else []


def cells(ex, cfg, items, lay, selection=None):
    """Formatted data rows (no header) as lists of strings."""
    table = ex.build_table(cfg, items, lay, selection or {})
    return tsv_rows(ex, table, header=False)


# -- default layout ------------------------------------------------------------------

def test_default_layout_is_the_general_expense_list(ex):
    default = ex.default_layout()
    assert default["id"] == "expense-list"
    assert default["name"] == "Expense list"
    assert [(c["header"], c["source"]) for c in default["columns"]] == DEFAULT_COLUMNS
    assert not any(c["source"] == "computed:order_number" for c in default["columns"])
    assert default.get("locale", "es") == "es"
    assert default.get("sort", ["budget_line", "invoice_date"]) == ["budget_line", "invoice_date"]


# -- column sources ------------------------------------------------------------------

def test_field_source_uses_export_key_across_types_with_different_field_names(ex):
    items = [res("f-sum", "SUM", supplier="Proveedor Ejemplo SL", number="F-001", day="15/03/2025"),
             res("f-via", "VIA", supplier="Transportes Ejemplo SA", number="B-777", day="20/03/2025",
                 total="655.957")]
    lay = layout(("Proveedor", "field:supplier"), ("Número", "field:invoice_number"),
                 ("Fecha", "field:invoice_date"), ("Total local", "field:total_local", "number"),
                 ("Moneda", "field:currency"))
    rows = cells(ex, config(), items, lay)
    assert rows == [["Proveedor Ejemplo SL", "F-001", "15/03/2025", "1311914,00", "XAF"],
                    ["Transportes Ejemplo SA", "B-777", "20/03/2025", "655957,00", "XAF"]]


def test_each_computed_source(ex):
    lines = [{"description": None, "amount": None, "percent": "50", "funder_percent": "75"}]
    item = res("f-1", lines=lines, payment_date="2025-03-05", payment_method="transferencia")
    lay = layout(*[(name, f"computed:{name}") for name in COMPUTED])
    table = ex.build_table(config(), [item], lay, {})
    assert table["headers"] == list(COMPUTED)
    [row] = tsv_rows(ex, table, header=False)
    got = dict(zip(COMPUTED, row))
    assert got == {"order_number": "1", "total_eur": "2000,00", "imputed_eur": "1000,00", "share_percent": "50%",
                   "funder_amount": "750,00", "other_amount": "250,00", "payment": "05/03/2025, transferencia",
                   "budget_line": "A.6", "type_name": "Suministros", "status": "passes"}


def test_blank_and_constant_sources(ex):
    lay = layout(("Proveedor", "field:supplier"), ("Observaciones", "blank"), ("Financiador", "constant:AEXCID 2025"),
                 ("Vacía", "constant:"))
    table = ex.build_table(config(), [res("f-1")], lay, {})
    assert tsv_rows(ex, table) == [["Proveedor", "Observaciones", "Financiador", "Vacía"],
                                   ["Proveedor Ejemplo SL", "", "AEXCID 2025", ""]]


# -- missing values and zero ---------------------------------------------------------

MONEY_LAYOUT = (("Número", "field:invoice_number"), ("Total local", "field:total_local", "number"),
                ("Total EUR", "computed:total_eur"), ("Imputado", "computed:imputed_eur"),
                ("Financiador", "computed:funder_amount"), ("Otros", "computed:other_amount"),
                ("Pago", "computed:payment"), ("Fecha", "field:invoice_date"))


def test_missing_values_give_empty_cells_never_zero(ex):
    lines = [{"description": None, "amount": None, "percent": "100", "funder_percent": "100"}]
    item = res("f-1", number=None, total=None, day=None, lines=lines)
    [row] = cells(ex, config(), [item], layout(*MONEY_LAYOUT))
    assert row == ["", "", "", "", "", "", "", ""]
    no_split = res("f-2", number=None)  # no funder % -> funder and other amounts stay empty
    [row] = cells(ex, config(), [no_split], layout(*MONEY_LAYOUT))
    assert row[4:6] == ["", ""]
    assert row[2] == "2000,00"


def test_real_zero_gives_zero_with_decimals(ex):
    lines = [{"description": None, "amount": None, "percent": "100", "funder_percent": "100"}]
    [row] = cells(ex, config(), [res("f-1", total="0", lines=lines)], layout(*MONEY_LAYOUT))
    assert row[1:6] == ["0,00", "0,00", "0,00", "0,00", "0,00"]


def test_eur_only_line_has_empty_local_amount_and_filled_eur_amount(ex):
    lay = layout(("Total local", "field:total_local", "number"), ("Total EUR", "computed:total_eur"),
                 ("Moneda", "field:currency"))
    assert cells(ex, config(), [res("f-1", total="1.250,00", currency="EUR")], lay) == [["", "1250,00", "EUR"]]
    forced = res("f-2", total="1.250,00", currency="XAF", paid=True)
    assert cells(ex, config(), [forced], lay) == [["", "1250,00", "XAF"]]


# -- several lines and several invoices -------------------------------------------------

def test_invoice_split_into_several_lines_gives_several_rows(ex):
    lines = [{"description": "Salario coordinadora", "amount": None, "percent": "40", "funder_percent": "100"},
             {"description": "Salario técnico", "amount": "655957", "percent": "100", "funder_percent": "75"}]
    lay = layout(("Nº", "computed:order_number"), ("Factura", "field:invoice_number"),
                 ("Concepto", "field:description"), ("Total EUR", "computed:total_eur"),
                 ("Imputado", "computed:imputed_eur"), ("Financiador", "computed:funder_amount"),
                 ("Otros", "computed:other_amount"))
    table = ex.build_table(config(), [res("f-1", lines=lines)], lay, {})
    assert table["invoices"] == ["f-1"]
    assert len(table["rows"]) == 2
    assert tsv_rows(ex, table, header=False) == [
        ["1", "F-001", "Salario coordinadora", "2000,00", "800,00", "800,00", "0,00"],
        ["2", "F-001", "Salario técnico", "1000,00", "1000,00", "750,00", "250,00"]]


def several_invoices():
    return [res("inv-a", "VIA", number="A", day="01/01/2025"),
            res("inv-b", "SUM", number="B", day="15/03/2025"),
            res("inv-c", "SUM", number="C", day="02/02/2025"),
            res("inv-d", "VIA", number="D", day="20/12/2024"),
            res("inv-e", "SUM", number="E", day="10/01/2026")]


def test_rows_sorted_by_partida_naturally_then_invoice_date(ex):
    lay = layout(("Nº", "computed:order_number"), ("Partida", "computed:budget_line"),
                 ("Factura", "field:invoice_number"), ("Fecha", "field:invoice_date"))
    rows = cells(ex, config(), several_invoices(), lay)
    assert rows == [["1", "A.6", "C", "02/02/2025"], ["2", "A.6", "B", "15/03/2025"],
                    ["3", "A.6", "E", "10/01/2026"], ["4", "A.10", "D", "20/12/2024"],
                    ["5", "A.10", "A", "01/01/2025"]]


def test_order_number_runs_after_sorting_across_split_lines(ex):
    lines = [{"description": "Parte 1", "amount": None, "percent": "50", "funder_percent": None},
             {"description": "Parte 2", "amount": None, "percent": "50", "funder_percent": None}]
    items = [res("z-late", number="LATE", day="30/06/2025"), res("a-split", number="SPLIT", day="01/04/2025",
                                                                 lines=lines),
             res("m-early", number="EARLY", day="01/02/2025")]
    lay = layout(("Nº", "computed:order_number"), ("Factura", "field:invoice_number"))
    assert cells(ex, config(), items, lay) == [["1", "EARLY"], ["2", "SPLIT"], ["3", "SPLIT"], ["4", "LATE"]]


# -- confirmed only -----------------------------------------------------------------

def test_unconfirmed_invoices_are_excluded_even_when_hand_picked(ex):
    items = [res("ok-1", number="OK1"), res("draft-1", review="draft", number="DR"),
             res("never-1", review=None, number="NV"), res("ok-2", number="OK2", day="16/03/2025")]
    lay = layout(("Factura", "field:invoice_number"))
    everything = ex.build_table(config(), items, lay, {})
    assert tsv_rows(ex, everything, header=False) == [["OK1"], ["OK2"]]
    assert sorted(everything["invoices"]) == ["ok-1", "ok-2"]
    picked = ex.build_table(config(), items, lay, {"invoices": ["ok-1", "draft-1", "never-1"]})
    assert tsv_rows(ex, picked, header=False) == [["OK1"]]
    assert picked["invoices"] == ["ok-1"]
    assert picked["left_out"] == 2


# -- formats ----------------------------------------------------------------------

def test_spanish_formats_dates_decimal_comma_and_percent(ex):
    lines = [{"description": None, "amount": "655957", "percent": "33.33", "funder_percent": None}]
    item = res("f-1", day="5/3/2025", lines=lines, payment_date="5 de marzo de 2025", payment_method="efectivo")
    lay = layout(("Fecha", "field:invoice_date"), ("Fecha pago", "field:payment_date"),
                 ("Total EUR", "computed:total_eur"), ("%", "computed:share_percent"),
                 ("Imputado", "computed:imputed_eur"), ("Total EUR como número", "computed:total_eur", "number"),
                 ("Imputado como texto %", "computed:share_percent", "percent"))
    [row] = cells(ex, config(), [item], lay)
    assert row == ["05/03/2025", "05/03/2025", "1000,00", "33,33%", "333,30", "1000,00", "33,33%"]
    iso = res("f-2", day="2025-11-07")
    assert cells(ex, config(), [iso], layout(("Fecha", "field:invoice_date")))[0] == ["07/11/2025"]


def test_large_numbers_have_no_thousands_separator(ex):
    item = res("f-1", total="1.250.000,50", currency="EUR")
    assert cells(ex, config(), [item], layout(("Total EUR", "computed:total_eur")))[0] == ["1250000,50"]


def test_english_locale_uses_decimal_point(ex):
    lines = [{"description": None, "amount": "655957", "percent": "33.33", "funder_percent": None}]
    lay = layout(("Total EUR", "computed:total_eur"), ("%", "computed:share_percent"),
                 ("Imputado", "computed:imputed_eur"), ("Fecha", "field:invoice_date"), locale="en")
    [row] = cells(ex, config(), [res("f-1", lines=lines)], lay)
    assert row[:3] == ["1000.00", "33.33%", "333.30"]
    assert row[3] == "15/03/2025"


# -- selection ---------------------------------------------------------------------

NUMBER_ONLY = (("Factura", "field:invoice_number"),)


def test_selection_by_list(ex):
    table = ex.build_table(config(), several_invoices(), layout(*NUMBER_ONLY), {"invoices": ["inv-e", "inv-a"]})
    assert tsv_rows(ex, table, header=False) == [["E"], ["A"]]
    assert sorted(table["invoices"]) == ["inv-a", "inv-e"]
    assert table["left_out"] == 0


def test_selection_by_type(ex):
    table = ex.build_table(config(), several_invoices(), layout(*NUMBER_ONLY), {"type_id": "VIA"})
    assert tsv_rows(ex, table, header=False) == [["D"], ["A"]]


def test_selection_by_date_range_is_inclusive(ex):
    selection = {"date_from": "2025-01-01", "date_to": "2025-03-15"}
    table = ex.build_table(config(), several_invoices(), layout(*NUMBER_ONLY), selection)
    assert tsv_rows(ex, table, header=False) == [["C"], ["B"], ["A"]]
    both = ex.build_table(config(), several_invoices(), layout(*NUMBER_ONLY), selection | {"type_id": "SUM"})
    assert tsv_rows(ex, both, header=False) == [["C"], ["B"]]


def test_ids_together_with_a_filter_is_an_error(ex):
    with pytest.raises(common.WorkspaceError):
        ex.build_table(config(), several_invoices(), layout(*NUMBER_ONLY), {"invoices": ["inv-a"], "type_id": "SUM"})
    with pytest.raises(common.WorkspaceError):
        ex.build_table(config(), several_invoices(), layout(*NUMBER_ONLY),
                       {"invoices": ["inv-a"], "date_from": "2025-01-01"})


def test_unknown_invoice_id_is_an_error(ex):
    with pytest.raises(common.WorkspaceError):
        ex.build_table(config(), several_invoices(), layout(*NUMBER_ONLY), {"invoices": ["inv-a", "no-such-invoice"]})


# -- TSV, CSV and Excel ------------------------------------------------------------

def test_tsv_has_header_crlf_and_preserves_cell_contents(ex):
    item = res("f-1", expense_description="Material\tde oficina\nsegunda línea")
    lay = layout(("Proveedor", "field:supplier"), ("Concepto", "field:description"),
                 ("Total EUR", "computed:total_eur"))
    table = ex.build_table(config(), [item], lay, {})
    text = ex.to_tsv(table, header=True)
    assert text.endswith("\r\n")
    rows = list(csv.reader(io.StringIO(text, newline=""), delimiter="\t"))
    assert rows[0] == ["Proveedor", "Concepto", "Total EUR"]
    assert len(rows) == 2
    supplier, description, total = rows[1]
    assert supplier == "Proveedor Ejemplo SL" and total == "2000,00"
    assert description == "Material\tde oficina\nsegunda línea"
    rows_only = ex.to_tsv(table, header=False)
    assert rows_only.endswith("\r\n")
    assert list(csv.reader(io.StringIO(rows_only, newline=""), delimiter="\t")) == rows[1:]


def test_issue5_scenario_three_confirmed_one_split_plus_one_unconfirmed(ex):
    lines = [{"description": "Parte A", "amount": None, "percent": "60", "funder_percent": "100"},
             {"description": "Parte B", "amount": None, "percent": "40", "funder_percent": "100"}]
    items = [res("f-1", number="F-1", day="10/02/2025"), res("f-2", number="F-2", day="05/01/2025", lines=lines),
             res("v-1", "VIA", number="V-1", day="01/01/2025"),
             res("pend", review="draft", number="P-1", day="01/01/2025"), res("other", number="X-9")]
    lay = layout(*[(header, source) for header, source in DEFAULT_COLUMNS[:4]], ("Observaciones", "blank"),
                 ("Nº", "computed:order_number"), ("Concepto", "field:description"),
                 ("Imputado", "computed:imputed_eur"))
    table = ex.build_table(config(), items, lay, {"invoices": ["f-1", "f-2", "v-1", "pend"]})
    assert table["left_out"] == 1
    assert sorted(table["invoices"]) == ["f-1", "f-2", "v-1"]
    rows = tsv_rows(ex, table)
    assert rows[0] == ["Budget line", "Invoice date", "Invoice number", "Supplier", "Observaciones", "Nº",
                       "Concepto", "Imputado"]
    assert [r[2] for r in rows[1:]] == ["F-2", "F-2", "F-1", "V-1"]
    assert [r[5] for r in rows[1:]] == ["1", "2", "3", "4"]
    assert [r[6] for r in rows[1:3]] == ["Parte A", "Parte B"]
    assert [r[7] for r in rows[1:3]] == ["1200,00", "800,00"]
    assert all(len(r) == 8 for r in rows)
    assert len(tsv_rows(ex, table, header=False)) == 4


def test_xlsx_keeps_numbers_dates_and_formula_like_text(ex):
    item = res("f-1", expense_description="=SUM(A1:A2)")
    lay = layout(("Fecha", "field:invoice_date"), ("Concepto", "field:description"),
                 ("Total EUR", "computed:total_eur"), ("Factura", "field:invoice_number"),
                 ("Vacía", "blank"), ("Pago", "field:payment_date"))
    data = ex.to_xlsx(ex.build_table(config(), [item], lay, {}), "Expense list")
    assert isinstance(data, (bytes, bytearray))
    sheet = load_workbook(io.BytesIO(data)).active
    assert [c.value for c in sheet[1]] == ["Fecha", "Concepto", "Total EUR", "Factura", "Vacía", "Pago"]
    when, text, total, number, empty, missing = sheet[2]
    assert isinstance(when.value, (datetime, date)) and (when.value.year, when.value.month, when.value.day) == (2025, 3, 15)
    assert text.value == "=SUM(A1:A2)" and text.data_type == "s"
    assert isinstance(total.value, (int, float)) and not isinstance(total.value, bool) and total.value == 2000
    assert number.value == "F-001"
    assert empty.value in (None, "") and missing.value in (None, "")


def test_csv_uses_semicolon_for_spanish(ex):
    item = res("f-1", supplier="Proveedor; Ejemplo SL")
    lay = layout(("Proveedor", "field:supplier"), ("Total EUR", "computed:total_eur"), ("Fecha", "field:invoice_date"))
    out = ex.to_csv(ex.build_table(config(), [item], lay, {}))
    text = out.decode("utf-8-sig") if isinstance(out, (bytes, bytearray)) else out
    rows = list(csv.reader(io.StringIO(text), delimiter=";"))
    assert rows[0] == ["Proveedor", "Total EUR", "Fecha"]
    assert rows[1] == ["Proveedor; Ejemplo SL", "2000,00", "15/03/2025"]


# -- layouts on disk ------------------------------------------------------------------

@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.delenv("INVOICE_PROJECT", raising=False)
    monkeypatch.setattr(common, "ROOT", tmp_path)
    monkeypatch.setattr(common, "PROJECTS", tmp_path / "projects")
    monkeypatch.setattr(common, "WORKSPACE_FILE", tmp_path / "workspace.json")
    monkeypatch.setattr(server, "ROOT", tmp_path)
    monkeypatch.setattr(server, "PROJECTS", common.PROJECTS)
    return tmp_path


def exports_file(slug):
    return common.PROJECTS / slug / "exports.json"


def history(slug, action):
    return [e for e in common.read_history(slug) if e["action"] == action]


def bare_project(name="Asociación Ejemplo Sur"):
    """A project with no exports.json, as projects made before #4."""
    slug = project.create(name, None)
    exports_file(slug).unlink(missing_ok=True)
    return slug


def test_missing_exports_file_gives_default_without_writing(workspace, ex):
    slug = bare_project()
    assert ex.load_layouts(slug) == [ex.default_layout()]
    assert not exports_file(slug).exists()
    common.save_json(exports_file(slug), [])
    assert ex.load_layouts(slug) == []


@pytest.mark.parametrize("bad", [
    [layout(("A", "computed:nope"))],
    [layout(("A", "formula:SUM"))],
    [layout(("A", "computed:total_eur", "currency"))],
    [layout(("A", "blank"), layout_id="same"), layout(("B", "blank"), layout_id="same")],
    [layout(("A", "blank"), layout_id="../x")],
    [layout(("A", "blank"), layout_id="")],
    [layout(("A", "blank"), name="")],
    [layout(("A", "blank"), name="   ")],
    [layout(("A", "blank"), locale="fr")],
    [layout(("A", "blank"), sort=["amount"])],
])
def test_invalid_layouts_are_refused_and_file_unchanged(workspace, ex, bad):
    slug = bare_project()
    good = [layout(("A", "blank"), layout_id="good")]
    ex.save_layouts(slug, good, "staff")
    raw = exports_file(slug).read_bytes()
    entries = len(common.read_history(slug))
    with pytest.raises(common.WorkspaceError):
        ex.save_layouts(slug, bad, "staff")
    assert exports_file(slug).read_bytes() == raw
    assert len(common.read_history(slug)) == entries


def test_save_logs_before_after_and_deletion_keeps_whole_layout_in_history(workspace, ex):
    slug = bare_project()
    first = layout(("Proveedor", "field:supplier"), ("Total", "computed:total_eur"), layout_id="first", name="Primera")
    second = layout(("Partida", "computed:budget_line"), layout_id="second", name="Segunda")
    ex.save_layouts(slug, [first, second], "Ana")
    saved = ex.load_layouts(slug)
    assert [l["id"] for l in saved] == ["first", "second"]
    stored_second = next(l for l in saved if l["id"] == "second")
    edited = json.loads(json.dumps(saved[0]))
    edited["columns"][0]["header"] = "Proveedor/a"
    ex.save_layouts(slug, [edited], "Ana")
    assert [l["id"] for l in ex.load_layouts(slug)] == ["first"]
    entries = history(slug, "export layouts edited")
    assert len(entries) == 2
    latest = entries[0]
    assert latest["who"] == "Ana"
    changed = {c["what"]: c for c in latest["detail"]["changed"]}
    assert changed["second"]["change"] == "removed"
    assert changed["second"]["before"] == stored_second
    assert changed["first"]["change"] == "edited"
    assert "Proveedor" in json.dumps(changed["first"]["before"]) and "Proveedor/a" in json.dumps(changed["first"]["after"])
    added = {c["what"]: c for c in entries[1]["detail"]["changed"]}
    assert added["second"]["change"] == "added"
    unchanged = len(common.read_history(slug))
    ex.save_layouts(slug, ex.load_layouts(slug), "Ana")
    assert len(common.read_history(slug)) == unchanged


# -- real projects: invoices checked and reviewed through the result store ----------------

def setup_project(name="Asociación Ejemplo Sur"):
    """A project with the exchange rate set and two invoice types (A.6 and A.10) with different field names."""
    slug = project.create(name, None)
    base = common.PROJECTS / slug
    common.save_json(base / "project.json", common.load_json(base / "project.json") | {"exchange_rate": RATE})
    types = common.load_json(base / "invoice_types.json")
    types[0]["budget_line"] = "A.6"
    types.append({"id": "VIA", "name": "Viajes", "budget_line": "A.10", "enabled": True})
    common.save_json(base / "invoice_types.json", types)
    via = [{**f, "id": f"VIA_{f['name']}", "type_id": "VIA", "hint": "", "required": False}
           for f in config()["fields"] if f["type_id"] == "VIA"]
    common.save_json(base / "fields.json", common.load_json(base / "fields.json") + via)
    return slug


def add_invoice(slug, invoice_id, type_id="INVOICE", confirm=True, lines=None, number="F-001", day="15/03/2025",
                total="1.311.914", currency="XAF", supplier="Proveedor Ejemplo SL", **extra):
    folder = common.project_dir(slug) / "invoices"
    folder.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (60, 80), "white").save(folder / f"{invoice_id}.png")
    values = {"supplier": supplier, "invoice_number": number, "invoice_date": day, "total_amount": total,
              "currency": currency}
    if type_id == "VIA":
        values = {VIA_NAMES[k]: v for k, v in values.items()}
    values |= extra
    draft = {"type_id": type_id, "fields": {k: {"value": v, "status": "found"} for k, v in values.items() if v is not None}}
    results.save(slug, invoice_id, draft)
    if confirm:
        body = {"status": "confirmed", "revision": results.detail_state(slug, invoice_id)["revision"]}
        if lines:
            body["lines"] = lines
        results.save_review(slug, invoice_id, body)
    return invoice_id


SPLIT = [{"description": "Parte A", "amount": None, "percent": "60", "funder_percent": "100"},
         {"description": "Parte B", "amount": None, "percent": "40", "funder_percent": "100"}]


def scenario(slug):
    """Three confirmed invoices (one split into two lines), one unconfirmed, one confirmed but not picked."""
    add_invoice(slug, "f-1", number="F-1", day="10/02/2025")
    add_invoice(slug, "f-2", number="F-2", day="05/01/2025", lines=SPLIT)
    add_invoice(slug, "v-1", "VIA", number="V-1", day="01/01/2025", supplier="Transportes Ejemplo SA")
    add_invoice(slug, "pend", confirm=False, number="P-1", day="01/01/2025")
    add_invoice(slug, "other", number="X-9", day="01/06/2025")


# -- server ---------------------------------------------------------------------------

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


def test_get_layouts_gives_default_and_sources_without_writing(http, ex):
    slug = bare_project()
    data = ok(http(f"/api/exports?project={slug}")).json()
    assert data["default"] is True
    assert data["layouts"] == [ex.default_layout()]
    assert not exports_file(slug).exists()
    sources = {s["source"]: s for s in data["sources"]}
    for name in COMPUTED:
        assert f"computed:{name}" in sources
    assert "blank" in sources
    assert sources["field:supplier"]["available"] is True
    assert all(s.get("label") for s in data["sources"])
    assert not any(re.fullmatch(r"[a-z_]+", s["label"]) for s in data["sources"])  # plain-language labels


def test_put_layouts_saves_and_logs(http, ex):
    slug = bare_project()
    mine = layout(("Proveedor", "field:supplier"), ("Observaciones", "blank"), layout_id="mine", name="Mi lista")
    reply = ok(http(f"/api/exports?project={slug}", {"value": [mine], "by": "Ana"}, method="PUT")).json()
    assert reply["changes"] >= 1
    assert exports_file(slug).exists()
    data = ok(http(f"/api/exports?project={slug}")).json()
    assert data["default"] is False
    assert [l["id"] for l in data["layouts"]] == ["mine"]
    assert [c["header"] for c in data["layouts"][0]["columns"]] == ["Proveedor", "Observaciones"]
    entries = history(slug, "export layouts edited")
    assert entries and entries[0]["who"] == "Ana"
    raw = exports_file(slug).read_bytes()
    bad = http(f"/api/exports?project={slug}", {"value": [layout(("A", "computed:nope"))]}, method="PUT")
    assert bad.status == 400
    assert exports_file(slug).read_bytes() == raw


def test_put_layouts_rejects_stale_changes(http, ex):
    slug = bare_project()
    initial = ok(http(f"/api/exports?project={slug}")).json()["layouts"]
    first = [layout(("First", "blank"), layout_id="first")]
    second = [layout(("Second", "blank"), layout_id="second")]
    ok(http(f"/api/exports?project={slug}", {"value": first, "expected": initial}, method="PUT"))
    conflict = http(f"/api/exports?project={slug}", {"value": second, "expected": initial}, method="PUT")
    assert conflict.status == 400
    assert ok(http(f"/api/exports?project={slug}")).json()["layouts"] == first


def test_rows_preview_for_saved_layout_and_hand_picked_invoices(http):
    slug = setup_project()
    scenario(slug)
    data = ok(http(f"/api/exports/rows?project={slug}&layout=expense-list&invoices=f-1,f-2,v-1,pend")).json()
    assert data["headers"] == [h for h, _ in DEFAULT_COLUMNS]
    assert data["row_count"] == 4 and len(data["rows"]) == 4
    assert data["invoice_count"] == 3
    assert data["left_out"] == 1
    assert all(isinstance(cell, str) for row in data["rows"] for cell in row)
    assert [row[2] for row in data["rows"]] == ["F-2", "F-2", "F-1", "V-1"]
    assert data["rows"][3][3] == "Transportes Ejemplo SA"
    assert data["rows"][0][8] == "1200,00"
    tsv = data["tsv"].rstrip("\r\n").split("\r\n")
    assert tsv[0].split("\t") == data["headers"]
    assert [line.split("\t") for line in tsv[1:]] == data["rows"]
    assert data["tsv_rows_only"].rstrip("\r\n").split("\r\n") == tsv[1:]


def test_rows_by_type_and_date_range(http):
    slug = setup_project()
    scenario(slug)
    by_type = ok(http(f"/api/exports/rows?project={slug}&layout=expense-list&type=VIA")).json()
    assert [row[2] for row in by_type["rows"]] == ["V-1"]
    dated = ok(http(f"/api/exports/rows?project={slug}&layout=expense-list&from=2025-01-02&to=2025-03-31")).json()
    assert [row[2] for row in dated["rows"]] == ["F-2", "F-2", "F-1"]
    everything = ok(http(f"/api/exports/rows?project={slug}&layout=expense-list")).json()
    assert [row[2] for row in everything["rows"]] == ["F-2", "F-2", "F-1", "X-9", "V-1"]


def test_draft_layout_preview_by_post_writes_nothing(http):
    slug = setup_project()
    scenario(slug)
    raw_history = (common.PROJECTS / slug / "history.jsonl").read_bytes()
    exports_before = exports_file(slug).read_bytes() if exports_file(slug).exists() else None
    draft = layout(("Nº", "computed:order_number"), ("Factura", "field:invoice_number"), ("Vacía", "blank"),
                   ("Fuente", "constant:AEXCID"), layout_id="draft", name="Borrador")
    data = ok(http(f"/api/exports/rows?project={slug}",
                   {"layout": draft, "selection": {"invoices": ["f-1", "f-2", "pend"]}}, method="POST")).json()
    assert data["headers"] == ["Nº", "Factura", "Vacía", "Fuente"]
    assert data["rows"] == [["1", "F-2", "", "AEXCID"], ["2", "F-2", "", "AEXCID"], ["3", "F-1", "", "AEXCID"]]
    assert data["left_out"] == 1
    assert (common.PROJECTS / slug / "history.jsonl").read_bytes() == raw_history
    assert (exports_file(slug).read_bytes() if exports_file(slug).exists() else None) == exports_before
    bad = http(f"/api/exports/rows?project={slug}", {"layout": layout(("A", "computed:nope")), "selection": {}},
               method="POST")
    assert bad.status == 400


def test_unchecked_invoice_picked_by_id_is_left_out(http):
    slug = setup_project()
    add_invoice(slug, "f-1", number="F-1")
    folder = common.project_dir(slug) / "invoices"
    Image.new("RGB", (60, 80), "white").save(folder / "sin-revisar.png")
    data = ok(http(f"/api/exports/rows?project={slug}&layout=expense-list&invoices=f-1,sin-revisar")).json()
    assert data["row_count"] == 1 and data["left_out"] == 1


def test_download_xlsx_and_csv(http):
    slug = setup_project()
    scenario(slug)
    query = f"project={slug}&layout=expense-list&invoices=f-1,f-2,v-1,pend"
    xlsx = ok(http(f"/api/exports/download?{query}&format=xlsx"))
    assert xlsx.headers.get_content_type() == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    assert "attachment" in xlsx.headers.get("Content-Disposition", "")
    sheet = load_workbook(io.BytesIO(xlsx.body)).active
    rows = list(sheet.iter_rows(values_only=True))
    assert list(rows[0]) == [h for h, _ in DEFAULT_COLUMNS]
    assert len(rows) == 5
    assert isinstance(rows[1][8], (int, float)) and rows[1][8] == 1200
    assert isinstance(rows[1][1], (datetime, date))
    csv_reply = ok(http(f"/api/exports/download?{query}&format=csv"))
    assert csv_reply.headers.get_content_type() == "text/csv"
    assert "attachment" in csv_reply.headers.get("Content-Disposition", "")
    parsed = list(csv.reader(io.StringIO(csv_reply.body.decode("utf-8-sig")), delimiter=";"))
    assert parsed[0] == [h for h, _ in DEFAULT_COLUMNS]
    assert len(parsed) == 5 and parsed[1][8] == "1200,00"


@pytest.mark.parametrize("query", [
    "layout=no-such-layout",
    "layout=../x",
    "layout=",
    "layout=expense-list&invoices=../x",
    "layout=expense-list&invoices=no-such-invoice",
    "layout=expense-list&from=31/12/2025",
    "layout=expense-list&to=2025-13-01",
    "layout=expense-list&from=2025-06-01&to=yesterday",
    "layout=expense-list&invoices=f-1&type=INVOICE",
    "layout=expense-list&type=NOPE",
])
def test_bad_parameters_are_refused(http, query):
    slug = setup_project()
    add_invoice(slug, "f-1", number="F-1")
    for route in ("/api/exports/rows", "/api/exports/download"):
        extra = "&format=xlsx" if route.endswith("download") else ""
        reply = http(f"{route}?project={slug}&{query}{extra}")
        assert reply.status == 400, (route, query, reply.status)
        assert reply.json().get("error")


def test_bad_download_format_and_bad_layout_file_id(http):
    slug = setup_project()
    add_invoice(slug, "f-1")
    assert http(f"/api/exports/download?project={slug}&layout=expense-list&format=pdf").status == 400
    assert http(f"/api/exports/layout-file?project={slug}&layout=../x").status == 400
    assert http(f"/api/exports/layout-file?project={slug}&layout=no-such-layout").status == 400


def test_layout_file_download(http):
    slug = bare_project()
    mine = layout(("Proveedor", "field:supplier"), ("Vacía", "blank"), ("Fuente", "constant:AEXCID"),
                  layout_id="mine", name="Mi lista", locale="en", sort=["supplier"])
    ok(http(f"/api/exports?project={slug}", {"value": [mine]}, method="PUT"))
    reply = ok(http(f"/api/exports/layout-file?project={slug}&layout=mine"))
    assert "attachment" in reply.headers.get("Content-Disposition", "")
    data = reply.json()
    assert data["format"] == LAYOUT_FORMAT
    assert data["layout"]["name"] == "Mi lista"
    assert data["layout"]["locale"] == "en"
    assert data["layout"]["sort"] == ["supplier"]
    assert [(c["header"], c["source"]) for c in data["layout"]["columns"]] == [
        ("Proveedor", "field:supplier"), ("Vacía", "blank"), ("Fuente", "constant:AEXCID")]


def test_import_layout_wrong_format_gives_clear_message(http):
    slug = bare_project()
    for wrong in ({"format": SETUP_FORMAT, "rules": []}, {"layout": {"name": "x", "columns": []}}, ["not", "an", "object"],
                  {"format": LAYOUT_FORMAT, "layout": "nope"}):
        reply = http(f"/api/exports/import?project={slug}", {"file": wrong}, method="POST")
        assert reply.status == 400
        if wrong in ({"format": SETUP_FORMAT, "rules": []}, {"layout": {"name": "x", "columns": []}}):
            assert reply.json()["error"] == WRONG_FILE
    assert not exports_file(slug).exists()


def test_import_layout_gives_fresh_id_and_does_not_save(http, ex):
    slug = bare_project()
    ok(http(f"/api/exports?project={slug}", {"value": [ex.default_layout()]}, method="PUT"))
    raw = exports_file(slug).read_bytes()
    file = ok(http(f"/api/exports/layout-file?project={slug}&layout=expense-list")).json()
    reply = ok(http(f"/api/exports/import?project={slug}", {"file": file}, method="POST")).json()
    imported = reply["layout"]
    assert imported["id"] != "expense-list"
    assert common.ID_PATTERN.fullmatch(imported["id"])
    assert [(c["header"], c["source"]) for c in imported["columns"]] == DEFAULT_COLUMNS
    assert reply["unavailable"] == []
    assert exports_file(slug).read_bytes() == raw


def test_layout_imported_into_project_missing_a_field_gives_empty_cells(http):
    source = setup_project("Proyecto Origen")
    target = setup_project("Proyecto Destino")
    fields_path = common.PROJECTS / target / "fields.json"
    common.save_json(fields_path, [f for f in common.load_json(fields_path)
                                   if f["name"] not in ("invoice_number", "ticket_number")])
    mine = layout(("Factura", "field:invoice_number"), ("Proveedor", "field:supplier"),
                  ("Total EUR", "computed:total_eur"), layout_id="mine", name="Mi lista")
    ok(http(f"/api/exports?project={source}", {"value": [mine]}, method="PUT"))
    file = ok(http(f"/api/exports/layout-file?project={source}&layout=mine")).json()
    reply = ok(http(f"/api/exports/import?project={target}", {"file": file}, method="POST")).json()
    assert reply["unavailable"] == ["Factura"]
    imported = reply["layout"]
    assert [c["source"] for c in imported["columns"]] == ["field:invoice_number", "field:supplier", "computed:total_eur"]
    sources = {s["source"]: s for s in ok(http(f"/api/exports?project={target}")).json()["sources"]}
    assert sources["field:invoice_number"]["available"] is False
    ok(http(f"/api/exports?project={target}", {"value": [imported]}, method="PUT"))
    add_invoice(target, "f-1", number=None)
    data = ok(http(f"/api/exports/rows?project={target}&layout={imported['id']}")).json()
    assert data["rows"] == [["", "Proveedor Ejemplo SL", "2000,00"]]


# -- #6 setup sharing ---------------------------------------------------------------

def test_new_project_gets_default_layout_file(workspace, ex):
    slug = project.create("Asociación Ejemplo Sur", None)
    assert exports_file(slug).exists()
    assert common.load_json(exports_file(slug)) == [ex.default_layout()]


def test_create_with_copy_from_copies_layouts(workspace, ex):
    source = project.create("Proyecto Origen", None)
    mine = layout(("Proveedor", "field:supplier"), ("Vacía", "blank"), layout_id="mine", name="Mi lista")
    ex.save_layouts(source, [mine], "staff")
    copy = project.create("Proyecto Copia", source)
    assert ex.load_layouts(copy) == ex.load_layouts(source)
    assert [l["id"] for l in ex.load_layouts(copy)] == ["mine"]


def test_setup_export_includes_exports_and_round_trips(workspace, ex):
    slug = project.create("Asociación Ejemplo Sur", None)
    mine = layout(("Proveedor", "field:supplier"), ("Fuente", "constant:AEXCID"), layout_id="mine", name="Mi lista")
    ex.save_layouts(slug, [ex.default_layout(), mine], "staff")
    setup = json.loads(json.dumps(project.export_setup(slug)))
    assert setup["format"] == SETUP_FORMAT
    assert setup["exports"] == ex.load_layouts(slug)
    copy = project.import_setup("Copia Ejemplo", setup)
    assert ex.load_layouts(copy) == ex.load_layouts(slug)


def test_old_setup_without_exports_imports_with_default_layout(workspace, ex):
    setup = project.export_setup(project.create("Asociación Ejemplo Sur", None))
    setup.pop("exports", None)
    copy = project.import_setup("Copia Antigua", setup)
    assert ex.load_layouts(copy) == [ex.default_layout()]


def test_example_template_imports_with_default_layout(workspace, ex):
    setup = json.loads((ROOT / "templates" / "example-aexcid.json").read_text(encoding="utf-8"))
    assert "exports" not in setup
    slug = project.import_setup("Plantilla Ejemplo", setup)
    assert ex.load_layouts(slug) == [ex.default_layout()]


@pytest.mark.parametrize("exports", ["not a list", [{"id": "x"}], [layout(("A", "computed:nope"))],
                                     [layout(("A", "blank"), layout_id="d"), layout(("B", "blank"), layout_id="d")]])
def test_invalid_exports_part_in_setup_is_refused(workspace, ex, exports):
    setup = project.export_setup(project.create("Asociación Ejemplo Sur", None))
    setup["exports"] = exports
    with pytest.raises(common.WorkspaceError):
        project.import_setup("Copia Rota", setup)
    assert not (common.PROJECTS / "copia-rota").exists()


def test_setup_endpoint_includes_exports(http, ex):
    slug = project.create("Asociación Ejemplo Sur", None)
    reply = ok(http(f"/api/export/setup.json?project={slug}")).json()
    assert reply["format"] == SETUP_FORMAT
    assert reply["exports"] == [ex.default_layout()]


# -- CLI -------------------------------------------------------------------------------

def run_cli(ex, monkeypatch, capsys, *args):
    monkeypatch.setattr(sys, "argv", ["export.py", *args])
    code = ex.main()
    out = capsys.readouterr()
    return code, out.out, out.err


def test_cli_list_rows_tsv_and_xlsx(workspace, ex, monkeypatch, capsys):
    slug = setup_project()
    scenario(slug)
    monkeypatch.setenv("INVOICE_PROJECT", slug)

    code, out, _ = run_cli(ex, monkeypatch, capsys, "list")
    assert code == 0 and "expense-list" in out and "Expense list" in out

    code, out, _ = run_cli(ex, monkeypatch, capsys, "rows", "expense-list", "--invoices", "f-1,f-2,v-1,pend")
    assert code == 0
    data = json.loads(out)
    text = json.dumps(data, ensure_ascii=False)
    assert "Proveedor Ejemplo SL" in text and "Transportes Ejemplo SA" in text and "P-1" not in text
    assert data["left_out"] == 1

    code, out, _ = run_cli(ex, monkeypatch, capsys, "tsv", "expense-list", "--invoices", "f-1,f-2,v-1,pend")
    assert code == 0
    lines = [l for l in out.replace("\r\n", "\n").split("\n") if l]
    assert lines[0].split("\t") == [h for h, _ in DEFAULT_COLUMNS]
    assert [l.split("\t")[2] for l in lines[1:]] == ["F-2", "F-2", "F-1", "V-1"]

    code, out, _ = run_cli(ex, monkeypatch, capsys, "tsv", "expense-list", "--type", "VIA", "--no-header")
    assert code == 0
    lines = [l for l in out.replace("\r\n", "\n").split("\n") if l]
    assert [l.split("\t")[2] for l in lines] == ["V-1"]

    code, out, _ = run_cli(ex, monkeypatch, capsys, "tsv", "expense-list", "--from", "2025-01-02", "--to", "2025-03-31",
                           "--no-header")
    assert code == 0
    assert [l.split("\t")[2] for l in out.replace("\r\n", "\n").split("\n") if l] == ["F-2", "F-2", "F-1"]

    code, out, _ = run_cli(ex, monkeypatch, capsys, "xlsx", "expense-list")
    assert code == 0
    found = re.findall(r"[^\s\"']+\.xlsx", out)
    assert found
    path = Path(found[-1])
    path = path if path.is_absolute() else common.ROOT / path
    assert path.is_file()
    assert path.resolve().is_relative_to((common.PROJECTS / slug / "results").resolve())
    assert load_workbook(path).active.max_row == 6

    code, _, err = run_cli(ex, monkeypatch, capsys, "tsv", "expense-list", "--invoices", "no-such-invoice")
    assert code != 0 and err.strip()
    code, _, err = run_cli(ex, monkeypatch, capsys, "tsv", "expense-list", "--invoices", "f-1", "--type", "VIA")
    assert code != 0 and err.strip()


# -- existing behaviour kept ------------------------------------------------------------

def test_detail_state_confirmed_row_is_unchanged(workspace):
    slug = setup_project()
    add_invoice(slug, "f-1", number="F-1")
    stored = results.record_for_display(common.load_json(common.result_path(slug, "f-1")))
    types = {t["id"]: t.get("name", t["id"]) for t in common.load_config(slug)["invoice_types"]}
    row = results.detail_state(slug, "f-1")["confirmed_row"]
    assert row == report.summary_row(stored, types)
    assert row[0] == "f-1" and row[5] == "1.311.914" and row[8] == "yes"
    add_invoice(slug, "pend", confirm=False)
    assert results.detail_state(slug, "pend")["confirmed_row"] is None


def test_export_only_edits_match_outputs_and_reject_stale_source(ex):
    layout_data = layout(("Supplier", "field:supplier", "text"), ("Total", "field:total_local", "number"))
    table = ex.build_table(config(), [res("test-invoice")], layout_data, {})
    original = ex.formatted_rows(table)
    original_ids = table["row_ids"]
    signature = table["layout_signature"]
    edited = [["=café", "250,50"]]
    ex.apply_export_edits(table, original, edited, original_ids, signature)
    assert ex.formatted_rows(table) == edited
    csv_text = ex.to_csv(table).decode("utf-8-sig")
    assert "'=café" in csv_text and "250,50" in csv_text
    sheet = load_workbook(io.BytesIO(ex.to_xlsx(table, "Test")), data_only=False).active
    assert sheet.cell(2, 1).value == "=café"
    assert sheet.cell(2, 1).data_type == "s"
    assert sheet.cell(2, 2).value == 250.5
    with pytest.raises(common.WorkspaceError):
        ex.apply_export_edits(table, original, edited, original_ids, signature)
    fresh = ex.build_table(config(), [res("test-invoice")], layout_data, {})
    with pytest.raises(common.WorkspaceError):
        ex.apply_export_edits(fresh, original, edited, [["different-invoice", 0]], signature)
    remapped = layout(("Supplier", "constant:Proveedor Ejemplo SL", "text"), ("Total", "field:total_local", "number"))
    remapped_table = ex.build_table(config(), [res("test-invoice")], remapped, {})
    assert ex.formatted_rows(remapped_table) == original
    with pytest.raises(common.WorkspaceError, match="layout changed"):
        ex.apply_export_edits(remapped_table, original, edited, original_ids, signature)
    reformatted = layout(("Supplier", "field:supplier"), ("Total", "field:total_local", "number"))
    reformatted_table = ex.build_table(config(), [res("test-invoice")], reformatted, {})
    assert ex.formatted_rows(reformatted_table) == original
    with pytest.raises(common.WorkspaceError, match="layout changed"):
        ex.apply_export_edits(reformatted_table, original, edited, original_ids, signature)


def test_edited_download_requires_matching_layout_and_limits_cells(http):
    slug = setup_project()
    add_invoice(slug, "f-1", supplier="Equal")
    chosen = layout(("Supplier", "field:supplier", "text"))
    selection = {"invoices": ["f-1"]}
    preview_data = ok(http(f"/api/exports/rows?project={slug}",
                           {"layout": chosen, "selection": selection}, method="POST")).json()
    payload = {"layout": chosen, "selection": selection, "format": "csv",
               "original": preview_data["rows"], "rows": [["Changed"]],
               "row_ids": preview_data["row_ids"], "layout_signature": preview_data["layout_signature"]}
    response = ok(http(f"/api/exports/download?project={slug}", payload, method="POST"))
    assert "Changed" in response.body.decode("utf-8-sig")
    changed = layout(("Supplier", "constant:Equal", "text"))
    assert http(f"/api/exports/download?project={slug}", payload | {"layout": changed}, method="POST").status == 400
    longest = ok(http(f"/api/exports/download?project={slug}", payload | {"rows": [["a" * 32767]]}, method="POST"))
    assert "a" * 32767 in longest.body.decode("utf-8-sig")
    assert http(f"/api/exports/download?project={slug}", payload | {"rows": [["a" * 32768]]}, method="POST").status == 400


def test_export_detects_concurrent_layout_changes_and_allows_drafts(http):
    slug = setup_project()
    add_invoice(slug, "f-1", supplier="Equal")
    saved = ok(http(f"/api/exports?project={slug}")).json()["layouts"][0]
    draft = dict(saved, name="Draft name")
    payload = {"layout": draft, "saved_layout": saved, "selection": {"invoices": ["f-1"]}}
    preview_data = ok(http(f"/api/exports/rows?project={slug}", payload, method="POST")).json()
    download = payload | {"format": "csv", "original": preview_data["rows"], "rows": preview_data["rows"],
                          "row_ids": preview_data["row_ids"], "layout_signature": preview_data["layout_signature"]}
    ok(http(f"/api/exports/download?project={slug}", download, method="POST"))
    ok(http(f"/api/exports?project={slug}", {"value": [dict(saved, name="Changed elsewhere")]}, method="PUT"))
    for route, data in (("rows", payload), ("download", download)):
        reply = http(f"/api/exports/{route}?project={slug}", data, method="POST")
        assert reply.status == 400
        assert "changed elsewhere" in reply.json()["error"]
    new = dict(draft, id="new-draft")
    ok(http(f"/api/exports/rows?project={slug}", payload | {"layout": new, "saved_layout": None}, method="POST"))


def test_draft_selection_marks_all_formats_and_lists_exclusions(ex):
    items = [res("ok", number="OK"), res("draft", review=None, number="D"),
             {"invoice": "unchecked", "filename": "unchecked.png"}]
    lay = layout(("Number", "field:invoice_number"), locale="en", sort=["selection"])
    excluded = ex.preview(ex.build_table(config(), items, lay, {}))
    assert excluded["left_out_invoices"] == [
        {"id": "draft", "filename": "draft", "reason": "review not confirmed"},
        {"id": "unchecked", "filename": "unchecked.png", "reason": "not checked yet"}]
    table = ex.build_table(config(), items, lay, {"include_drafts": True})
    p = ex.preview(table)
    assert p["headers"] == ["Review status", "Number"]
    assert p["rows"] == [["", "OK"], ["Draft", "D"]]
    assert p["left_out_invoices"] == [{"id": "unchecked", "filename": "unchecked.png", "reason": "not checked yet"}]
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
    assert data["left_out_invoices"] == [{"id": "unchecked", "filename": "unchecked.png", "reason": "not checked yet"}]
    assert ok(http(f"/api/exports/download?{query}&format=csv"))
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
    assert http(f"/api/exports/rows?project={slug}", payload | {"selection": {"include_drafts": "yes"}}, method="POST").status == 400


def test_draft_download_limits_edited_cells(http):
    slug = setup_project()
    add_invoice(slug, "draft", confirm=False, number="D")
    payload = {"layout": layout(("Number", "field:invoice_number"), locale="en"),
               "selection": {"include_drafts": True}}
    posted = ok(http(f"/api/exports/rows?project={slug}", payload, method="POST")).json()
    download = payload | {"format": "csv", "original": posted["rows"], "rows": posted["rows"],
                          "row_ids": posted["row_ids"], "layout_signature": posted["layout_signature"]}
    longest = [row[:] for row in posted["rows"]]
    longest[0][1] = "a" * 32767
    response = ok(http(f"/api/exports/download?project={slug}", download | {"rows": longest}, method="POST"))
    assert "a" * 32767 in response.body.decode("utf-8-sig")
    longest[0][1] += "a"
    assert http(f"/api/exports/download?project={slug}", download | {"rows": longest}, method="POST").status == 400
