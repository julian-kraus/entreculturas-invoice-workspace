import copy

import pytest

from test_workspace import draft, project

import checks
import common
import results

def test_missing_fields_rejected_without_writing_and_coverage_tracks_review(project):
    reading = draft()
    del reading['fields']['payment_date']
    for preview in (True, False):
        with pytest.raises(common.WorkspaceError, match='payment_date'):
            results.save(project, 'receipt-a', reading, dry_run=preview)
        assert not common.result_path(project, 'receipt-a').exists()
    config = common.load_config(project)
    checked = checks.evaluate(reading | {'coverage_marker': 1}, config, {})
    assert checked['coverage']['state'] == 'incomplete'
    assert checked['status'] == 'needs a look'
    corrected = reading | {'coverage_marker': 1, 'review': {'fields': {'payment_date': '2025-01-01'}}}
    assert checks.evaluate(corrected, config, {})['coverage']['state'] == 'complete'
    assert checks.evaluate(reading, config, {})['coverage']['state'] == 'unknown'


@pytest.mark.parametrize('verdict', ['pass', 'fail', 'unclear', 'not_applicable'])
@pytest.mark.parametrize('supplier', [False, True])
def test_all_visual_verdicts_require_meaningful_reasons(project, verdict, supplier):
    config = common.load_config(project)
    reading = draft()
    if supplier:
        config['rules'][-2]['document_scope'] = 'supplier_invoice'
        reading['visual'] = {}
        reading['supplier_invoices'] = [{'fields': {}, 'visual': {'R3': {'verdict': verdict, 'reason': ' - '}}}]
    else:
        reading['visual']['R3'] = {'verdict': verdict, 'reason': ' - '}
    problems = checks.validate(reading, config, require_visual=True, strict=True)
    assert any('R3' in problem and 'reason' in problem and (not supplier or 'invoice 1' in problem) for problem in problems)


def test_statuses_types_and_supplier_scope(project):
    config = common.load_config(project)
    config['invoice_types'].append({'id': 'OTHER'})
    config['fields'].append({'id': 'other', 'type_id': 'OTHER', 'name': 'other_field'})
    config['rules'].append({'id': 'SUP', 'type_id': 'VOL', 'status': 'confirmed', 'check': 'required',
                            'field': 'total_amount', 'document_scope': 'supplier_invoice'})
    reading = draft() | {'coverage_marker': 1, 'supplier_invoices': [{'fields': {}}]}
    assert any('total_amount' in p and 'invoice 1' in p for p in checks.validate(reading, config, strict=True))
    assert checks.evaluate(reading, config, {})['coverage']['state'] == 'incomplete'
    reading['supplier_invoices'][0]['fields']['total_amount'] = {'status': 'not_found'}
    assert checks.evaluate(reading, config, {})['status'] == 'fails rules'
    reading['supplier_invoices'][0]['fields']['total_amount']['status'] = 'uncertain'
    assert checks.evaluate(reading, config, {})['status'] == 'needs a look'
    reading['supplier_invoices'][0]['fields']['total_amount'] = {'status': 'found', 'value': '1'}
    assert checks.evaluate(reading, config, {})['coverage']['state'] == 'complete'
    other = {'type_id': 'OTHER', 'fields': {}, 'coverage_marker': 1}
    assert any('other_field' in p for p in checks.validate(other, config, strict=True))
    assert checks.evaluate(other, config, {})['status'] == 'no applicable rules'


def test_legacy_display_and_revision_are_not_changed(project):
    legacy = draft() | {'invoice': 'receipt-a', 'status': 'passes', 'rule_results': []}
    original = copy.deepcopy(legacy)
    revision = results.revision(legacy)
    checks.record_for_display(legacy)
    assert legacy == original
    assert results.revision(legacy) == revision


def test_invalid_supplier_visual_is_rejected_without_crashing(project):
    config = common.load_config(project)
    config['rules'][-2]['document_scope'] = 'supplier_invoice'
    reading = draft() | {'supplier_invoices': [{'fields': {}, 'visual': 42}]}
    problems = checks.validate(reading, config, require_visual=True, strict=True)
    assert any('visual verdicts must be an object' in problem for problem in problems)
    assert any('R3' in problem and 'invoice 1' in problem for problem in problems)


def test_invoice_export_reports_current_coverage_without_mutation(project):
    import report
    config = common.load_config(project)
    result = draft() | {'invoice': 'receipt-a', 'coverage_marker': 1}
    result.update(checks.evaluate(result, config, {}))
    original = copy.deepcopy(result)
    fields_path = common.project_dir(project) / 'fields.json'
    fields = common.load_json(fields_path)
    fields.append({'id': 'NEW', 'type_id': 'VOL', 'name': 'new_value', 'label': 'New value'})
    common.save_json(fields_path, fields)
    selected = report.invoice_results(project, 'receipt-a', result)
    assert selected['coverage']['state'] == 'incomplete'
    assert selected['status'] == 'needs a look'
    assert next(f for f in selected['fields'] if f['id'] == 'new_value')['status'] == 'not checked'
    assert result == original


def test_workbook_rows_include_coverage_and_unchecked(project):
    import report
    config = common.load_config(project)
    legacy = draft() | {'invoice': 'receipt-a', 'status': 'passes'}
    del legacy['fields']['invoice_number']
    displayed = checks.current_display(legacy, config)
    assert report.summary_row(displayed, {'VOL': 'Volunteers'}, config)[-1] == 'unknown'
    assert report.fields_with_unchecked(displayed, config)['invoice_number']['status'] == 'not checked'
    assert 'invoice_number' not in legacy['fields']


def test_workbook_exports_legacy_coverage_without_rewriting_result(project, monkeypatch):
    import report
    from openpyxl import load_workbook
    path = common.result_path(project, 'receipt-a')
    legacy = draft() | {'invoice': 'receipt-a', 'status': 'passes'}
    del legacy['fields']['invoice_number']
    common.save_json(path, legacy)
    before = path.read_bytes()
    monkeypatch.setattr(report, 'rel', str)
    book = load_workbook(report.build(project))
    headers = [cell.value for cell in book['Invoices'][1]]
    assert book['Invoices'].cell(2, headers.index('Coverage') + 1).value == 'unknown'
    rows = list(book['Fields'].values)
    assert ('receipt-a', 'invoice_number', None, 'not checked', None) in rows
    assert path.read_bytes() == before


def _as_legacy(project, invoice_id):
    """Strip the fields that only results saved by the current version carry."""
    path = common.result_path(project, invoice_id)
    stored = common.load_json(path)
    for key in ('coverage_marker', 'checked_rule_fingerprints', 'coverage'):
        stored.pop(key, None)
    common.save_json(path, stored)
    return path


def test_legacy_passing_result_keeps_passes_after_recalculate_and_review(project):
    results.save(project, 'receipt-a', draft())
    path = common.result_path(project, 'receipt-a')
    assert common.load_json(path)['status'] == 'passes'
    _as_legacy(project, 'receipt-a')

    results.recalculate(project, 'receipt-a')
    assert common.load_json(path)['status'] == 'passes'

    _as_legacy(project, 'receipt-a')
    revision = results.detail_state(project, 'receipt-a')['revision']
    results.save_review(project, 'receipt-a', {'status': 'confirmed', 'revision': revision,
                                               'fields': {}, 'rules': {}, 'rule_reasons': {}})
    assert common.load_json(path)['status'] == 'passes'


def test_missing_field_needs_a_look_only_when_coverage_is_tracked(project):
    reading = draft()
    del reading['fields']['payment_date']
    checked = checks.evaluate(reading | {'coverage_marker': 1}, common.load_config(project), {})
    assert checked['status'] == 'needs a look'
    assert checks.evaluate(reading, common.load_config(project), {})['status'] == 'passes'
