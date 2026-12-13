import json
import io
import os
import shutil
import re
import subprocess
import sys
import threading
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "app")]
import server


def test_http_errors_follow_language_and_preserve_dynamic_values():
    http = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    try:
        def post(path, body, language=None):
            headers = {'Content-Type': 'application/json', 'X-Workspace-Token': http.session_token, 'Origin': f'http://127.0.0.1:{http.server_port}'}
            if language:
                headers['X-Workspace-Language'] = language
            request = Request(f'http://127.0.0.1:{http.server_port}{path}',
                              json.dumps(body).encode(), headers, method='POST')
            try:
                urlopen(request)
            except HTTPError as error:
                return json.load(error)['error']
            raise AssertionError('Expected an error')

        assert post('/api/project/create', {'name': ''}) == 'Give the project a name.'
        assert post('/api/project/create', {'name': ''}, 'en') == 'Give the project a name.'
        assert post('/api/project/create', {'name': ''}, 'es') == 'Indica un nombre para el proyecto.'
        assert server.translate_server_error("Files of type '.xyz' can't be added here.", 'es') == "No se pueden añadir aquí archivos de tipo '.xyz'."
        assert server.translate_server_error('An unknown error.', 'es') == 'An unknown error.'
    finally:
        http.shutdown()
        thread.join()
        http.server_close()


def test_agreed_server_messages_have_matching_placeholders():
    en = json.loads((ROOT / 'app/locales/en.json').read_text())
    es = json.loads((ROOT / 'app/locales/es.json').read_text())
    keys = ('server_project_name', 'server_file_empty', 'server_file_large',
            'server_file_unreadable', 'server_setup_changed', 'server_review_pending',
            'server_invoice_unchecked', 'server_result_changed', 'server_review_action',
            'server_export_format', 'server_export_layout_changed', 'server_rule_changed',
            'server_select_review', 'server_delete_changed', 'server_delete_ack',
            'server_export_layouts_changed', 'server_starting_setup', 'server_file_type',
            'server_project_duplicate', 'server_project_information', 'server_finding_reason',
            'server_proposal_changed', 'server_proposal_decided', 'server_proposal_item_changed',
            'server_export_table_stale')
    assert set(keys) == set(server.SERVER_ERROR_KEYS)
    for key in keys:
        assert en[key] and es[key]
        assert sorted(re.findall(r'\{\w*\}', en[key])) == sorted(re.findall(r'\{\w*\}', es[key]))


def test_dynamic_server_catalog_placeholders_are_named():
    en = json.loads((ROOT / 'app/locales/en.json').read_text())
    for key in ('server_file_type', 'server_project_duplicate', 'server_finding_reason'):
        assert re.search(r'\{[a-z_]+\}', en[key])


def test_stale_export_table_message_is_translated():
    message = ('The invoice data or layout changed since this table was prepared. '
               'Refresh the table before downloading.')
    assert server.translate_server_error(message, 'es') == server._SERVER_CATALOGS['es']['server_export_table_stale']


def test_cli_errors_remain_english(tmp_path):
    shutil.copytree(ROOT / 'tools', tmp_path / 'tools', ignore=shutil.ignore_patterns('__pycache__'))
    env = os.environ.copy()
    env.pop('INVOICE_PROJECT', None)
    result = subprocess.run(['uv', 'run', '--locked', 'python', str(tmp_path / 'tools/guidelines.py'),
                             'text', 'missing.pdf'], cwd=ROOT, env=env, capture_output=True, text=True)
    assert result.returncode != 0
    assert 'No project is selected.' in result.stderr


def test_response_contains_only_translated_error():
    http = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    try:
        for language, expected in [(None, 'Give the project a name.'), ('es', 'Indica un nombre para el proyecto.'), ('fr', 'Give the project a name.')]:
            headers = {'Content-Type': 'application/json', 'X-Workspace-Token': http.session_token, 'Origin': f'http://127.0.0.1:{http.server_port}'}
            if language:
                headers['X-Workspace-Language'] = language
            request = Request(f'http://127.0.0.1:{http.server_port}/api/project/create',
                              b'{"name":""}', headers, method='POST')
            try:
                urlopen(request)
            except HTTPError as error:
                assert json.load(error) == {'error': expected}
            else:
                raise AssertionError('Expected an error')
    finally:
        http.shutdown()
        thread.join()
        http.server_close()


def test_additional_main_workflow_errors_are_translated():
    messages = [
        "A project called 'Example' already exists.",
        'Project information must be text.',
        'Explain why you changed the decision for Factura 123.',
        'This proposal changed since you opened it.',
        'This proposal is no longer waiting for a decision.',
        'Someone changed this item after the proposal was made. Reject it and ask for a new one.',
    ]
    for message in messages:
        assert server.translate_server_error(message, 'es') != message
    assert 'Example' in server.translate_server_error(messages[0], 'es')
    assert 'Factura 123' in server.translate_server_error(messages[2], 'es')


def test_inbox_item_errors_follow_request_language():
    handler = server.Handler.__new__(server.Handler)
    handler.headers = {'X-Workspace-Language': 'es'}
    handler.wfile = io.BytesIO()
    handler.send_response = lambda status: None
    handler.send_header = lambda name, value: None
    handler.end_headers = lambda: None
    handler.send_json({'results': [{'id': 'a', 'error': 'This proposal changed since you opened it.'},
                                   {'id': 'b', 'error': 'An unknown error.'}]})
    results = json.loads(handler.wfile.getvalue())['results']
    assert results == [{'id': 'a', 'error': 'Esta propuesta ha cambiado desde que la abriste.'},
                       {'id': 'b', 'error': 'An unknown error.'}]
