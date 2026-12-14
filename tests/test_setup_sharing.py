import copy
import json
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import common
import project


def test_setup_roundtrip_preview_apply_and_stale(tmp_path, monkeypatch):
    monkeypatch.setattr(common, 'PROJECTS', tmp_path / 'a' / 'projects')
    source = project.create('Shared', None)
    common.save_json(common.project_dir(source) / 'rules.json', [
        {'id': 'R1', 'type_id': 'INVOICE', 'name': 'Total', 'check': 'required',
         'field': 'total_amount', 'status': 'confirmed'}])
    original = project.export_setup(source)
    monkeypatch.setattr(common, 'PROJECTS', tmp_path / 'b' / 'projects')
    target = project.import_setup('Shared', original)
    copied = project.export_setup(target)
    for key in ('project', 'invoice_types', 'fields', 'rules', 'learnings', 'exports'):
        assert copied[key] == original[key]
    before = common.load_config(target)
    changed = copy.deepcopy(original)
    changed['rules'][0]['name'] = 'Changed total'
    changed['rules'].append({'id': 'R2', 'type_id': 'INVOICE', 'name': 'Supplier',
                             'check': 'required', 'field': 'supplier', 'status': 'confirmed'})
    changed['fields'].append({'id': 'INVOICE_extra', 'type_id': 'INVOICE', 'name': 'extra'})
    changed['learnings'].append({'id': 'L1', 'text': 'A tip'})
    monkeypatch.setattr(common, 'PROJECTS', tmp_path / 'a' / 'projects')
    for key in ('rules', 'fields', 'learnings'):
        common.save_json(common.project_dir(source) / f'{key}.json', changed[key])
    changed = project.export_setup(source)
    monkeypatch.setattr(common, 'PROJECTS', tmp_path / 'b' / 'projects')
    (common.project_dir(target) / 'work' / 'review-lock.sqlite3').unlink(missing_ok=True)
    files_before = {p.relative_to(tmp_path / 'b'): p.read_bytes() for p in (tmp_path / 'b').rglob('*') if p.is_file()}
    preview = project.preview_setup_merge(target, changed)
    assert {p.relative_to(tmp_path / 'b'): p.read_bytes() for p in (tmp_path / 'b').rglob('*') if p.is_file()} == files_before
    assert common.load_config(target) == before
    assert preview['parts']['rules']['conflicts'][0]['incoming']['id'] == 'R1'
    assert len(preview['parts']['rules']['added']) == 2
    assert preview['parts']['fields']['added'][0]['id'] == 'INVOICE_extra'
    assert preview['parts']['learnings']['added'][0]['id'] == 'L1'
    result = project.apply_setup_merge(target, changed, preview['snapshot'])
    after = common.load_config(target)
    assert after['rules'][0] == before['rules'][0]
    assert all(r['status'] == 'proposed' for r in after['rules'][1:])
    assert result['parts']['rules']['conflicts']
    history = [json.loads(line) for line in (common.project_dir(target) / 'history.jsonl').read_text().splitlines()]
    assert history[-1]['detail']['parts']['rules']['conflicts']
    with pytest.raises(common.WorkspaceError, match='changed'):
        project.apply_setup_merge(target, changed, preview['snapshot'])
    assert common.load_config(target) == after


@pytest.mark.parametrize('bad', ['format', 'duplicate', 'field', 'kind'])
def test_invalid_setup_does_not_change_project(tmp_path, monkeypatch, bad):
    monkeypatch.setattr(common, 'PROJECTS', tmp_path / 'projects')
    target = project.create('Target', None)
    setup = project.export_setup(target)
    if bad == 'format':
        setup['format'] = 'wrong'
    elif bad == 'duplicate':
        setup['rules'] = [{'id': 'x'}, {'id': 'x'}]
    elif bad == 'field':
        setup['fields'][0]['name'] = None
    else:
        setup['fields'][0]['kind'] = 'not-a-field-kind'
    before = common.load_config(target)
    (common.project_dir(target) / 'work' / 'review-lock.sqlite3').unlink(missing_ok=True)
    files_before = {p.relative_to(tmp_path): p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
    with pytest.raises(common.WorkspaceError):
        project.preview_setup_merge(target, setup)
    assert {p.relative_to(tmp_path): p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()} == files_before
    assert common.load_config(target) == before


def test_stale_preview_does_not_create_lock_file(tmp_path, monkeypatch):
    monkeypatch.setattr(common, 'PROJECTS', tmp_path / 'projects')
    target = project.create('Target', None)
    setup = project.export_setup(target)
    preview = project.preview_setup_merge(target, setup)
    path = common.project_dir(target) / 'project.json'
    details = common.load_json(path)
    details['notes'] = 'Changed after preview'
    common.save_json(path, details)
    (common.project_dir(target) / 'work' / 'review-lock.sqlite3').unlink(missing_ok=True)
    before = {p.relative_to(tmp_path): p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
    with pytest.raises(common.WorkspaceError, match='changed'):
        project.apply_setup_merge(target, setup, preview['snapshot'])
    assert {p.relative_to(tmp_path): p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()} == before


def test_merge_rejects_unknown_invoice_type(tmp_path, monkeypatch):
    monkeypatch.setattr(common, 'PROJECTS', tmp_path / 'projects')
    target = project.create('Target', None)
    setup = project.export_setup(target)
    setup['fields'].append({'id': 'missing_field', 'type_id': 'MISSING', 'name': 'extra'})
    before = common.load_config(target)
    with pytest.raises(common.WorkspaceError, match='invoice type'):
        project.preview_setup_merge(target, setup)
    assert common.load_config(target) == before


@pytest.mark.parametrize(('key', 'value'), [
    ('export_key', []), ('export_key', {}), ('export_key', 'unknown'),
    ('required', 'yes'), ('enabled', 1), ('label', []), ('hint', {}),
    ('type_id', []), ('name', {}), ('kind', []), ('kind', 'unknown'),
])
def test_invalid_field_properties_are_rejected_without_changes(tmp_path, monkeypatch, key, value):
    monkeypatch.setattr(common, 'PROJECTS', tmp_path / 'projects')
    target = project.create('Target', None)
    setup = project.export_setup(target)
    setup['fields'][0][key] = value
    before = {p.relative_to(tmp_path): p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
    with pytest.raises(common.WorkspaceError):
        project.preview_setup_merge(target, setup)
    with pytest.raises(common.WorkspaceError):
        project.import_setup('Invalid', setup)
    assert {p.relative_to(tmp_path): p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()} == before

def test_same_id_conflict_is_proposed_even_if_another_rule_matches(tmp_path, monkeypatch):
    monkeypatch.setattr(common, 'PROJECTS', tmp_path / 'projects')
    target = project.create('Target', None)
    rules = [
        {'id': 'R1', 'type_id': 'INVOICE', 'name': 'Total', 'check': 'required',
         'field': 'total_amount', 'status': 'confirmed'},
        {'id': 'R2', 'type_id': 'INVOICE', 'name': 'Supplier', 'check': 'required',
         'field': 'supplier', 'status': 'confirmed'},
    ]
    path = common.project_dir(target) / 'rules.json'
    common.save_json(path, rules)
    before = path.read_bytes()
    setup = project.export_setup(target)
    setup['rules'] = [dict(rules[1], id='R1')]
    preview = project.preview_setup_merge(target, setup)
    assert len(preview['parts']['rules']['conflicts']) == 1
    assert len(preview['parts']['rules']['added']) == 1
    assert not preview['parts']['rules']['unchanged']
    result = project.apply_setup_merge(target, setup, preview['snapshot'])
    after = common.load_json(path)
    assert after[:2] == rules
    assert after[2]['id'] not in {'R1', 'R2'}
    assert after[2]['status'] == 'proposed'
    assert before != path.read_bytes()
    history = [json.loads(line) for line in (common.project_dir(target) / 'history.jsonl').read_text().splitlines()]
    assert history[-1]['detail']['parts']['rules'] == result['parts']['rules']


@pytest.mark.parametrize('failure', ['write', 'publish', 'history'])
def test_merge_rolls_back_after_write_failure(tmp_path, monkeypatch, failure):
    monkeypatch.setattr(common, 'PROJECTS', tmp_path / 'projects')
    target = project.create('Target', None)
    setup = project.export_setup(target)
    setup['fields'].append({'id': 'INVOICE_extra', 'type_id': 'INVOICE', 'name': 'extra'})
    setup['learnings'].append({'id': 'L1', 'text': 'A tip'})
    preview = project.preview_setup_merge(target, setup)
    base = common.project_dir(target)
    before = {p.name: p.read_bytes() for p in base.glob('*.json*')}
    if failure == 'write':
        original = project.save_json
        def fail_second(path, data):
            if path.name == 'learnings.json':
                raise OSError('injected write failure')
            return original(path, data)
        monkeypatch.setattr(project, 'save_json', fail_second)
    elif failure == 'publish':
        original_replace = project.os.replace
        def fail_publish(source, destination):
            if Path(destination) == base / 'learnings.json':
                raise OSError('injected publish failure')
            return original_replace(source, destination)
        monkeypatch.setattr(project.os, 'replace', fail_publish)
    else:
        def fail_history(*args, **kwargs):
            with (base / 'history.jsonl').open('ab') as stream:
                stream.write(b'partial')
            raise OSError('injected history failure')
        monkeypatch.setattr(project, 'log', fail_history)
    with pytest.raises(OSError, match='injected'):
        project.apply_setup_merge(target, setup, preview['snapshot'])
    assert {p.name: p.read_bytes() for p in base.glob('*.json*')} == before


def test_failed_merge_preserves_concurrent_export_history(tmp_path, monkeypatch):
    monkeypatch.setattr(common, 'PROJECTS', tmp_path / 'projects')
    target = project.create('Target', None)
    setup = project.export_setup(target)
    setup['fields'].append({'id': 'INVOICE_extra', 'type_id': 'INVOICE', 'name': 'extra'})
    setup['learnings'].append({'id': 'L1', 'text': 'A tip'})
    preview = project.preview_setup_merge(target, setup)
    before = common.load_config(target)
    original_replace = project.os.replace

    def fail_after_export(source, destination):
        if Path(destination) == common.project_dir(target) / 'learnings.json':
            export = threading.Thread(target=common.log, args=(target, 'staff', 'setup exported', {}))
            export.start()
            export.join(timeout=5)
            assert not export.is_alive()
            raise OSError('injected publish failure')
        return original_replace(source, destination)

    monkeypatch.setattr(project.os, 'replace', fail_after_export)
    with pytest.raises(OSError, match='injected'):
        project.apply_setup_merge(target, setup, preview['snapshot'])
    assert common.load_config(target) == before
    entries = common.read_history(target)
    assert any(entry['action'] == 'setup exported' for entry in entries)
    assert not any(entry['action'] == 'shared setup merged' for entry in entries)


def test_renamed_field_conflict_blocks_unusable_rule(tmp_path, monkeypatch):
    monkeypatch.setattr(common, 'PROJECTS', tmp_path / 'projects')
    target = project.create('Target', None)
    setup = project.export_setup(target)
    field = setup['fields'][0]
    old_name = field['name']
    field['name'] = 'renamed_field'
    setup['rules'] = [{'id': 'R1', 'type_id': field['type_id'], 'name': 'Renamed',
                       'check': 'required', 'field': field['name'], 'status': 'confirmed'}]
    before = common.load_config(target)
    preview = project.preview_setup_merge(target, setup)
    assert preview['parts']['fields']['conflicts'][0]['existing']['name'] == old_name
    assert preview['parts']['rules']['conflicts'][0]['incoming']['field'] == 'renamed_field'
    assert not preview['parts']['rules']['added']
    assert common.load_config(target) == before
    project.apply_setup_merge(target, setup, preview['snapshot'])
    after = common.load_config(target)
    assert after['fields'] == before['fields']
    assert after['rules'] == before['rules']


def test_conflicting_invoice_type_blocks_dependent_fields_and_rules(tmp_path, monkeypatch):
    monkeypatch.setattr(common, 'PROJECTS', tmp_path / 'projects')
    target = project.create('Target', None)
    setup = project.export_setup(target)
    setup['invoice_types'][0]['name'] = 'Different type'
    setup['fields'].append({'id': 'INVOICE_extra', 'type_id': 'INVOICE', 'name': 'extra'})
    setup['rules'].append({'id': 'R1', 'type_id': 'INVOICE', 'name': 'Extra',
                           'check': 'required', 'field': 'extra', 'status': 'confirmed'})
    setup['learnings'].append({'id': 'L1', 'type_id': 'INVOICE', 'text': 'A tip'})
    before = common.load_config(target)
    preview = project.preview_setup_merge(target, setup)
    assert preview['parts']['invoice_types']['conflicts']
    assert any(item['incoming']['id'] == 'INVOICE_extra' for item in preview['parts']['fields']['conflicts'])
    assert not preview['parts']['fields']['added']
    assert preview['parts']['rules']['conflicts'][0]['incoming']['id'] == 'R1'
    assert not preview['parts']['rules']['added']
    assert preview['parts']['learnings']['conflicts'][0]['incoming']['id'] == 'L1'
    assert not preview['parts']['learnings']['added']
    assert common.load_config(target) == before
    result = project.apply_setup_merge(target, setup, preview['snapshot'])
    assert common.load_config(target) == before
    history = [json.loads(line) for line in (common.project_dir(target) / 'history.jsonl').read_text().splitlines()]
    assert history[-1]['detail']['parts'] == result['parts']


def test_repeated_conflict_does_not_duplicate_proposal(tmp_path, monkeypatch):
    monkeypatch.setattr(common, 'PROJECTS', tmp_path / 'projects')
    target = project.create('Target', None)
    rule = {'id': 'R1', 'type_id': 'INVOICE', 'name': 'Total', 'check': 'required',
            'field': 'total_amount', 'status': 'confirmed'}
    common.save_json(common.project_dir(target) / 'rules.json', [rule])
    setup = project.export_setup(target)
    setup['rules'][0]['name'] = 'Changed'
    preview = project.preview_setup_merge(target, setup)
    project.apply_setup_merge(target, setup, preview['snapshot'])
    preview = project.preview_setup_merge(target, setup)
    assert preview['parts']['rules']['conflicts']
    assert not preview['parts']['rules']['added']


@pytest.mark.parametrize('bad', ['unknown_type', 'bad_scope', 'bad_check'])
def test_invalid_references_rejected_before_new_project(tmp_path, monkeypatch, bad):
    monkeypatch.setattr(common, 'PROJECTS', tmp_path / 'projects')
    target = project.create('Target', None)
    setup = project.export_setup(target)
    if bad == 'unknown_type':
        setup['fields'][0]['type_id'] = 'MISSING'
    else:
        setup['rules'] = [{'id': 'R1', 'type_id': 'MISSING' if bad == 'bad_scope' else 'INVOICE',
                           'check': 'invalid' if bad == 'bad_check' else 'required', 'field': 'supplier'}]
    before = {p.relative_to(tmp_path): p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
    with pytest.raises(common.WorkspaceError):
        project.import_setup('Invalid', setup)
    assert {p.relative_to(tmp_path): p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()} == before


def test_preview_lists_unchanged_project_details(tmp_path, monkeypatch):
    monkeypatch.setattr(common, 'PROJECTS', tmp_path / 'projects')
    target = project.create('Target', None)
    setup = project.export_setup(target)
    preview = project.preview_setup_merge(target, setup)
    assert {item['key'] for item in preview['parts']['project']['unchanged']} == set(setup['project'])


def test_invalid_rule_status_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(common, 'PROJECTS', tmp_path / 'projects')
    target = project.create('Target', None)
    setup = project.export_setup(target)
    setup['rules'] = [{'id': 'R1', 'type_id': 'INVOICE', 'name': 'Total',
                       'check': 'required', 'field': 'total_amount', 'status': 'invalid'}]
    before = {p.relative_to(tmp_path): p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
    with pytest.raises(common.WorkspaceError):
        project.preview_setup_merge(target, setup)
    with pytest.raises(common.WorkspaceError):
        project.import_setup('Invalid', setup)
    assert {p.relative_to(tmp_path): p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()} == before


def test_retired_invoice_type_and_its_fields_are_not_merged(tmp_path, monkeypatch):
    monkeypatch.setattr(common, 'PROJECTS', tmp_path / 'projects')
    target = project.create('Target', None)
    setup = project.export_setup(target)
    setup['invoice_types'].append({'id': 'RETIRED', 'name': 'Old type'})
    setup['fields'].append({'id': 'RETIRED_extra', 'type_id': 'RETIRED', 'name': 'extra'})
    setup['fields'].append({'id': 'INVOICE_extra', 'type_id': 'INVOICE', 'name': 'extra'})
    setup['rules'].append({'id': 'R_OLD', 'type_id': 'RETIRED', 'name': 'Old rule',
                           'check': 'required', 'field': 'extra', 'status': 'confirmed'})
    setup['learnings'].append({'id': 'L_OLD', 'type_id': 'RETIRED', 'text': 'Old tip'})
    common.log(target, 'staff', 'invoice type deleted', {'before': {'id': 'RETIRED', 'name': 'Old type'}})
    before = common.load_config(target)
    preview = project.preview_setup_merge(target, setup)
    assert preview['parts']['invoice_types']['conflicts'][0]['incoming']['id'] == 'RETIRED'
    assert preview['parts']['fields']['conflicts'][0]['incoming']['id'] == 'RETIRED_extra'
    assert [field['id'] for field in preview['parts']['fields']['added']] == ['INVOICE_extra']
    assert preview['parts']['rules']['conflicts'][0]['incoming']['id'] == 'R_OLD'
    assert not preview['parts']['rules']['added']
    assert preview['parts']['learnings']['conflicts'][0]['incoming']['id'] == 'L_OLD'
    assert not preview['parts']['learnings']['added']
    assert common.load_config(target) == before
    result = project.apply_setup_merge(target, setup, preview['snapshot'])
    after = common.load_config(target)
    assert all(row['id'] != 'RETIRED' for row in after['invoice_types'])
    assert all(row['type_id'] != 'RETIRED' for row in after['fields'])
    assert any(row['id'] == 'INVOICE_extra' for row in after['fields'])
    assert not after['rules']
    assert not after['learnings']
    history = [json.loads(line) for line in (common.project_dir(target) / 'history.jsonl').read_text().splitlines()]
    assert history[-1]['detail']['parts'] == result['parts']


def test_export_column_collision_is_previewed_and_other_additions_merge(tmp_path, monkeypatch):
    monkeypatch.setattr(common, 'PROJECTS', tmp_path / 'projects')
    target = project.create('Target', None)
    setup = project.export_setup(target)
    target_field = {'id': 'target_field', 'type_id': 'INVOICE', 'name': 'target_value',
                    'export_key': 'description'}
    incoming_field = {'id': 'incoming_field', 'type_id': 'INVOICE', 'name': 'incoming_value',
                      'export_key': 'description'}
    common.save_json(common.project_dir(target) / 'fields.json', setup['fields'] + [target_field])
    setup['fields'] += [incoming_field, {'id': 'extra', 'type_id': 'INVOICE', 'name': 'extra'}]
    setup['rules'] = [{'id': 'R1', 'type_id': 'INVOICE', 'name': 'Incoming',
                       'check': 'required', 'field': 'incoming_value', 'status': 'confirmed'}]
    before = {p.relative_to(tmp_path): p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
    preview = project.preview_setup_merge(target, setup)
    assert {p.relative_to(tmp_path): p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()} == before
    assert preview['parts']['fields']['conflicts'][0]['incoming'] == incoming_field
    assert preview['parts']['fields']['conflicts'][0]['existing'] == target_field
    assert [row['id'] for row in preview['parts']['fields']['added']] == ['extra']
    assert preview['parts']['rules']['conflicts'][0]['incoming']['id'] == 'R1'
    assert not preview['parts']['rules']['added']
    history_path = common.project_dir(target) / 'history.jsonl'
    history_before = history_path.read_text().splitlines()
    result = project.apply_setup_merge(target, setup, preview['snapshot'])
    after = common.load_config(target)
    assert target_field in after['fields']
    assert incoming_field not in after['fields']
    assert any(row['id'] == 'extra' for row in after['fields'])
    assert not after['rules']
    history_after = history_path.read_text().splitlines()
    assert len(history_after) == len(history_before) + 1
    assert json.loads(history_after[-1])['detail']['parts'] == result['parts']
