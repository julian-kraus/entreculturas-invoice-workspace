"""Spreadsheet exports preserve data while preventing formula execution."""

import csv
import io
from decimal import Decimal

import pytest
from openpyxl import load_workbook

from test_export import add_invoice, http, layout, ok, setup_project, workspace  # noqa: F401
import common
import export
import report


TRIGGERS = ['=1+1', '+1', '-1+1', '@SUM(A1)', ' =1', '\t=1', '\n=1', '＝1', '＠x', '-5 cash']


def table(values):
    return {'headers': ['Value'], 'rows': [[v] for v in values], 'formats': ['text'], 'locale': 'en'}


@pytest.mark.parametrize('value', TRIGGERS)
@pytest.mark.parametrize('kind', ['csv', 'tsv', 'tsv_rows_only'])
def test_spreadsheet_text_is_neutralised_without_losing_characters(value, kind):
    data = table([value])
    if kind == 'csv':
        rows = list(csv.reader(io.StringIO(export.to_csv(data).decode('utf-8-sig'))))
    else:
        text = export.to_tsv(data, header=kind == 'tsv')
        rows = list(csv.reader(io.StringIO(text, newline=''), delimiter='\t'))
    cell = rows[-1][0]
    assert cell.startswith("'")
    # Tabs and line breaks may be replaced with spaces for a single-line paste.
    assert cell[1:].replace(' ', '') == value.replace('\t', '').replace('\n', '').replace(' ', '')
    assert all(len(row) == 1 for row in rows)


def test_numeric_values_and_numeric_text_are_not_neutralised():
    data = table([Decimal('-12.50'), '-12,50', 0, Decimal('0')])
    for content, delimiter in ((export.to_csv(data).decode('utf-8-sig'), ','), (export.to_tsv(data), '\t')):
        values = [row[0] for row in list(csv.reader(io.StringIO(content), delimiter=delimiter))[1:]]
        assert values == ['-12.50', '-12,50', '0', '0']
    data['formats'] = ['number']
    sheet = load_workbook(io.BytesIO(export.to_xlsx(data, 'Test'))).active
    assert sheet.cell(2, 1).value == -12.5
    assert sheet.cell(2, 1).data_type == 'n'


def test_export_xlsx_formula_like_values_are_text():
    sheet = load_workbook(io.BytesIO(export.to_xlsx(table(TRIGGERS), 'Test')), data_only=False).active
    for row, original in enumerate(TRIGGERS, 2):
        cell = sheet.cell(row, 1)
        assert cell.data_type == 's'
        assert cell.value.lstrip("'").replace(' ', '') == original.replace('\t', '').replace('\n', '').replace(' ', '')


def test_setup_workbook_never_creates_formula_cells(workspace):
    slug = setup_project()
    path = common.PROJECTS / slug / 'invoice_types.json'
    types = common.load_json(path)
    types[0]['name'] = '=1+1'
    common.save_json(path, types)
    book = load_workbook(common.ROOT / report.build_setup(slug), data_only=False)
    cell = book['Invoice types'].cell(2, 2)
    assert cell.data_type == 's'
    assert cell.value.lstrip("'") == '=1+1'


def test_edited_table_copy_uses_server_validation_and_serialization(http):
    slug = setup_project()
    add_invoice(slug, 'f-1', supplier='Normal')
    chosen = layout(('Supplier', 'field:supplier', 'text'))
    selection = {'invoices': ['f-1']}
    preview = ok(http(f'/api/exports/rows?project={slug}', {'layout': chosen, 'selection': selection}, method='POST')).json()
    payload = {'layout': chosen, 'selection': selection, 'original': preview['rows'], 'rows': [[' =1']],
               'row_ids': preview['row_ids'], 'layout_signature': preview['layout_signature']}
    for kind in ('tsv', 'tsv_rows_only'):
        response = ok(http(f'/api/exports/download?project={slug}', payload | {'format': kind}, method='POST'))
        rows = list(csv.reader(io.StringIO(response.body.decode('utf-8-sig')), delimiter='\t'))
        assert rows[-1] == ["' =1"]
        assert len(rows) == (2 if kind == 'tsv' else 1)
        assert http(f'/api/exports/download?project={slug}', payload | {'format': kind, 'row_ids': []}, method='POST').status == 400
