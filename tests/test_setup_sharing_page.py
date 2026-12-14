import json
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import common
import project


def test_merge_routes_require_token_and_reviewed_snapshot(tmp_path, monkeypatch):
    from http.client import HTTPConnection
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
    import server

    monkeypatch.setattr(common, 'PROJECTS', tmp_path / 'projects')
    monkeypatch.setattr(server, 'PROJECTS', common.PROJECTS)
    slug = project.create('Target', None)
    rule = {'id': 'R1', 'type_id': 'INVOICE', 'name': 'Total', 'check': 'required',
            'field': 'total_amount', 'status': 'confirmed'}
    common.save_json(common.project_dir(slug) / 'rules.json', [rule])
    setup = project.export_setup(slug)
    setup['rules'][0]['name'] = 'Changed total'
    setup['fields'].append({'id': 'INVOICE_extra', 'type_id': 'INVOICE', 'name': 'extra'})
    http = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()

    def post(route, body, authorized=True):
        conn = HTTPConnection('127.0.0.1', http.server_port)
        headers = {'Content-Type': 'application/json', 'Origin': f'http://127.0.0.1:{http.server_port}'}
        if authorized:
            headers['X-Workspace-Token'] = http.session_token
        conn.request('POST', f'/api/project/setup-merge/{route}?project={slug}', json.dumps(body), headers)
        response = conn.getresponse()
        result = response.status, json.loads(response.read())
        conn.close()
        return result

    try:
        before = {p.relative_to(tmp_path): p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
        for route in ('preview', 'apply'):
            assert post(route, {'setup': setup}, False)[0] == 403
        status, preview = post('preview', {'setup': setup})
        assert status == 200
        assert {p.relative_to(tmp_path): p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()} == before
        assert preview['parts']['rules']['conflicts']
        assert preview['parts']['fields']['added']
        assert preview['omissions']
        assert post('apply', {'setup': setup, 'snapshot': preview['snapshot']})[0] == 200
        assert common.load_config(slug)['rules'][0] == rule
        assert post('apply', {'setup': setup, 'snapshot': preview['snapshot']})[0] == 400
    finally:
        http.shutdown()
        thread.join()
        http.server_close()
