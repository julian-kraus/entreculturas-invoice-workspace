import importlib.util
import errno
import socket
import sqlite3
import sys

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

spec = importlib.util.spec_from_file_location('update', ROOT / 'tools/update.py')
update = importlib.util.module_from_spec(spec)
spec.loader.exec_module(update)


def git(root, *args):
    return subprocess.run(['git', *args], cwd=root, check=True, capture_output=True, text=True).stdout.strip()


def free_port():
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


def run_update(root, **options):
    # The default port belongs to a workspace server that may be running.
    options.setdefault('port', free_port())
    return update.run_update(root, **options)


@pytest.fixture
def repositories(tmp_path):
    remote = tmp_path / 'remote.git'
    subprocess.run(['git', 'init', '--bare', str(remote)], check=True, capture_output=True)
    source = tmp_path / 'source'
    subprocess.run(['git', 'clone', str(remote), str(source)], check=True, capture_output=True)
    git(source, 'config', 'user.email', 'test@example.invalid')
    git(source, 'config', 'user.name', 'Test')
    (source / 'projects/example').mkdir(parents=True)
    (source / 'projects/example/rules.json').write_text('old rules')
    (source / '.gitignore').write_text('projects/example/invoices/\n')
    (source / 'app.txt').write_text('old code')
    git(source, 'add', '.')
    git(source, 'commit', '-m', 'old')
    git(source, 'push', '-u', 'origin', 'HEAD')
    install = tmp_path / 'install'
    subprocess.run(['git', 'clone', str(remote), str(install)], check=True, capture_output=True)
    git(source, 'rm', 'projects/example/rules.json')
    (source / '.gitignore').write_text('/projects/\n/backups/\n')
    (source / 'app.txt').write_text('new code')
    git(source, 'add', '.')
    git(source, 'commit', '-m', 'new')
    git(source, 'push')
    project = install / 'projects/example'
    (project / 'rules.json').write_text('custom rules')
    (project / 'invoices').mkdir()
    (project / 'invoices/invoice.pdf').write_bytes(b'invoice')
    (project / 'guidelines').mkdir()
    (project / 'guidelines/guide.pdf').write_bytes(b'guideline')
    (project / 'results').mkdir()
    (project / 'results/invoice.json').write_text('{"review":{"status":"confirmed"}}')
    (project / '.hidden').write_text('hidden')
    (project / 'history.jsonl').write_text('{"action":"review confirmed"}\n')
    return install


def test_legacy_update_preserves_staff_data(repositories):
    root = repositories
    before = {p.relative_to(root): p.read_bytes() for p in (root / 'projects').rglob('*') if p.is_file()}
    run_update(root, sync=lambda root: None)
    assert (root / 'app.txt').read_text() == 'new code'
    assert {p.relative_to(root): p.read_bytes() for p in (root / 'projects').rglob('*') if p.is_file()} == before


def test_failure_rolls_back(repositories):
    root = repositories
    old = git(root, 'rev-parse', 'HEAD')
    status = git(root, 'status', '--porcelain', '--untracked-files=all')
    def fail(root):
        raise RuntimeError('sync failed')
    with pytest.raises(RuntimeError, match='sync failed.*backup'):
        run_update(root, sync=fail)
    assert git(root, 'rev-parse', 'HEAD') == old
    assert (root / 'projects/example/rules.json').read_text() == 'custom rules'
    assert git(root, 'status', '--porcelain', '--untracked-files=all') == status
    backups = [path for path in (root / 'backups').iterdir() if path.is_dir()]
    assert len(backups) == 1
    assert update.backup.verify(backups[0])


def test_update_reserves_workspace_during_merge_and_sync(repositories, monkeypatch):
    original_git = update.git
    observed = []

    def assert_detection_blocked(phase):
        with pytest.raises(sqlite3.OperationalError):
            connection = update.backup.detection_guard_connection(repositories, exclusive=False)
            connection.close()
        observed.append(phase)

    def checked_git(root, *args, **kwargs):
        if args and args[0] == 'merge':
            assert_detection_blocked('merge')
        return original_git(root, *args, **kwargs)

    monkeypatch.setattr(update, 'git', checked_git)
    run_update(repositories, sync=lambda root: assert_detection_blocked('sync'))
    assert observed == ['merge', 'sync']
    connection = update.backup.detection_guard_connection(repositories, exclusive=False)
    connection.close()


def test_update_refuses_active_detection_and_releases_guard_on_failure(repositories):
    connection = update.backup.detection_guard_connection(repositories, exclusive=False)
    try:
        with pytest.raises(RuntimeError, match='Rule detection is running'):
            run_update(repositories, sync=lambda root: None)
        assert (repositories / 'app.txt').read_text() == 'old code'
    finally:
        connection.close()

    def fail(root):
        raise RuntimeError('sync failed')

    with pytest.raises(RuntimeError, match='sync failed'):
        run_update(repositories, sync=fail)
    connection = update.backup.detection_guard_connection(repositories, exclusive=False)
    connection.close()


def test_legacy_update_ignores_only_its_detection_reservation(repositories):
    tools = repositories / '.tools'
    tools.mkdir()
    (tools / 'unrelated.txt').write_text('keep visible')
    run_update(repositories, sync=lambda root: None)
    run_update(repositories, sync=lambda root: None)

    status = git(repositories, 'status', '--porcelain', '--untracked-files=all')
    assert '?? .tools/unrelated.txt' in status
    assert 'detection-guard.sqlite3' not in status
    assert git(repositories, 'check-ignore', '--', '.tools/detection-guard.sqlite3') == '.tools/detection-guard.sqlite3'
    exclude = repositories / git(repositories, 'rev-parse', '--git-path', 'info/exclude')
    assert exclude.read_text().splitlines().count('/.tools/detection-guard.sqlite3') == 1


@pytest.mark.parametrize('suffix', ['', '-journal', '-wal', '-shm'])
def test_update_refuses_upstream_tracking_detection_reservation(repositories, suffix):
    source = repositories.parent / 'source'
    guard = source / ('.tools/detection-guard.sqlite3' + suffix)
    guard.parent.mkdir(exist_ok=True)
    guard.write_bytes(b'upstream must not overwrite live detection lock')
    git(source, 'add', '--', guard.relative_to(source).as_posix())
    git(source, 'commit', '-m', 'Track a runtime file')
    git(source, 'push')
    before = git(repositories, 'rev-parse', 'HEAD')
    rules = (repositories / 'projects/example/rules.json').read_bytes()

    with pytest.raises(RuntimeError, match='upstream tracks a detection reservation'):
        run_update(repositories, sync=lambda root: None)

    assert git(repositories, 'rev-parse', 'HEAD') == before
    assert (repositories / 'projects/example/rules.json').read_bytes() == rules
    assert not (repositories / 'backups').exists()


def test_update_merges_only_the_validated_upstream_commit(repositories, monkeypatch):
    source = repositories.parent / 'source'
    safe_head = git(source, 'rev-parse', 'HEAD')
    original_git = update.git

    def update_remote_before_merge(root, *args, **kwargs):
        if args and args[0] == 'merge':
            path = source / '.tools/detection-guard.sqlite3'
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b'changed upstream after validation')
            git(source, 'add', '--', '.tools/detection-guard.sqlite3')
            git(source, 'commit', '-m', 'Track a runtime file')
            git(source, 'push')
            git(repositories, 'fetch')
        return original_git(root, *args, **kwargs)

    monkeypatch.setattr(update, 'git', update_remote_before_merge)
    run_update(repositories, sync=lambda root: None)
    assert git(repositories, 'rev-parse', 'HEAD') == safe_head
    assert git(repositories, 'rev-parse', '@{upstream}') != safe_head
    assert (repositories / '.tools/detection-guard.sqlite3').read_bytes() != b'changed upstream after validation'


def test_update_refuses_upstream_replacement_of_tools_directory(repositories):
    source = repositories.parent / 'source'
    try:
        (source / '.tools').symlink_to('other-directory')
    except OSError as error:
        pytest.skip(f'Symlinks unavailable: {error}')
    git(source, 'add', '--', '.tools')
    git(source, 'commit', '-m', 'Replace tools directory')
    git(source, 'push')
    before = git(repositories, 'rev-parse', 'HEAD')
    with pytest.raises(RuntimeError, match='upstream replaces the local tools directory'):
        run_update(repositories, sync=lambda root: None)
    assert git(repositories, 'rev-parse', 'HEAD') == before
    assert not (repositories / 'backups').exists()


def test_port_check_accepts_recently_closed_server():
    import socket
    from http.server import HTTPServer, BaseHTTPRequestHandler
    from threading import Thread

    server = HTTPServer(('127.0.0.1', 0), BaseHTTPRequestHandler)
    port = server.server_port
    thread = Thread(target=server.handle_request)
    thread.start()
    with socket.create_connection(('127.0.0.1', port)) as client:
        client.sendall(b'GET / HTTP/1.0\r\n\r\n')
        while client.recv(4096):
            pass
    thread.join()
    server.server_close()
    update.check_port(port)


@pytest.mark.parametrize('number', [errno.EAFNOSUPPORT, errno.EPROTONOSUPPORT, errno.EADDRNOTAVAIL])
def test_port_check_allows_unavailable_ipv6(monkeypatch, number):
    actual_socket = socket.socket
    families = []

    def create(family, *args, **kwargs):
        families.append(family)
        if family == socket.AF_INET6:
            raise OSError(number, 'IPv6 unavailable')
        return actual_socket(family, *args, **kwargs)

    monkeypatch.setattr(update.socket, 'socket', create)
    update.check_port(0)
    assert families == [socket.AF_INET, socket.AF_INET6]


@pytest.mark.parametrize('family,number', [
    (socket.AF_INET, errno.EADDRNOTAVAIL),
    (socket.AF_INET6, errno.EADDRINUSE),
    (socket.AF_INET6, errno.EACCES),
])
def test_port_check_rejects_other_socket_errors(monkeypatch, family, number):
    actual_socket = socket.socket

    def create(selected_family, *args, **kwargs):
        if selected_family == family:
            raise OSError(number, 'Port check failed')
        return actual_socket(selected_family, *args, **kwargs)

    monkeypatch.setattr(update.socket, 'socket', create)
    with pytest.raises(RuntimeError, match='Close the workspace server'):
        update.check_port(0)


def test_port_check_allows_ipv6_loopback_absent_at_bind(monkeypatch):
    actual_socket = socket.socket

    class UnavailableLoopback:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def setsockopt(self, *args):
            pass

        def bind(self, address):
            raise OSError(errno.EADDRNOTAVAIL, 'IPv6 loopback unavailable')

    monkeypatch.setattr(update.socket, 'socket', lambda family, *args, **kwargs:
                        UnavailableLoopback() if family == socket.AF_INET6
                        else actual_socket(family, *args, **kwargs))
    update.check_port(0)


def test_port_check_uses_exclusive_bind_when_available(monkeypatch):
    class FakeSocket:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def setsockopt(self, level, option, value):
            options.append(option)

        def bind(self, address):
            pass

        def listen(self, backlog):
            pass

    options = []
    exclusive = object()
    monkeypatch.setattr(update.socket, 'SO_EXCLUSIVEADDRUSE', exclusive, raising=False)
    monkeypatch.setattr(update.socket, 'socket', lambda *args, **kwargs: FakeSocket())
    update.check_port(0)
    assert options == [exclusive, exclusive]


def test_local_application_edit_refused(repositories):
    root = repositories
    (root / 'app.txt').write_text('local edit')
    old = git(root, 'rev-parse', 'HEAD')
    with pytest.raises(RuntimeError, match='local'):
        run_update(root, sync=lambda root: None)
    assert git(root, 'rev-parse', 'HEAD') == old
    assert (root / 'app.txt').read_text() == 'local edit'


def test_running_server_refused(repositories):
    import socket
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        listener.listen()
        old = git(repositories, 'rev-parse', 'HEAD')
        with pytest.raises(RuntimeError, match='Close the workspace server'):
            run_update(repositories, sync=lambda root: None, port=listener.getsockname()[1])
        assert git(repositories, 'rev-parse', 'HEAD') == old


def test_current_layout_update(repositories):
    root = repositories
    run_update(root, sync=lambda root: None)
    before = {p.relative_to(root): p.read_bytes() for p in (root / 'projects').rglob('*') if p.is_file()}
    run_update(root, sync=lambda root: None)
    assert {p.relative_to(root): p.read_bytes() for p in (root / 'projects').rglob('*') if p.is_file()} == before


def test_diverged_branch_refused(repositories):
    root = repositories
    git(root, 'config', 'user.email', 'test@example.invalid')
    git(root, 'config', 'user.name', 'Test')
    (root / 'app.txt').write_text('local commit')
    git(root, 'add', 'app.txt')
    git(root, 'commit', '-m', 'local')
    old = git(root, 'rev-parse', 'HEAD')
    with pytest.raises(RuntimeError, match='diverged'):
        run_update(root, sync=lambda root: None)
    assert git(root, 'rev-parse', 'HEAD') == old
    assert (root / 'projects/example/rules.json').read_text() == 'custom rules'


def test_failure_after_sync_changes_tracked_file_rolls_back(repositories):
    root = repositories
    old = git(root, 'rev-parse', 'HEAD')
    before = {p.relative_to(root): p.read_bytes() for p in (root / 'projects').rglob('*') if p.is_file()}

    def fail(root):
        (root / 'app.txt').write_text('sync-generated change')
        raise RuntimeError('sync failed')

    with pytest.raises(RuntimeError, match='sync failed.*backup'):
        run_update(root, sync=fail)
    assert git(root, 'rev-parse', 'HEAD') == old
    assert (root / 'app.txt').read_text() == 'old code'
    assert {p.relative_to(root): p.read_bytes() for p in (root / 'projects').rglob('*') if p.is_file()} == before


def test_updated_server_serves_synthetic_review(tmp_path):
    import json
    import re
    from http.client import HTTPConnection

    source = tmp_path / 'source'
    install = tmp_path / 'install'
    subprocess.run(['git', 'clone', '--quiet', '--no-hardlinks', str(ROOT), str(source)], check=True)
    subprocess.run(['git', 'clone', '--quiet', str(source), str(install)], check=True)
    git(source, 'config', 'user.email', 'test@example.invalid')
    git(source, 'config', 'user.name', 'Test')
    (source / 'README.md').write_text((source / 'README.md').read_text() + '\n')
    git(source, 'add', 'README.md')
    git(source, 'commit', '-m', 'update')
    project = install / 'projects' / 'demo'
    for folder in ('invoices', 'results', 'guidelines'):
        (project / folder).mkdir(parents=True, exist_ok=True)
    (project / 'project.json').write_text('{"name":"Demo"}')
    (project / 'invoice_types.json').write_text('[]')
    (project / 'fields.json').write_text('[]')
    (project / 'rules.json').write_text('[]')
    (project / 'invoices' / 'receipt.pdf').write_bytes(b'synthetic')
    (project / 'guidelines' / 'guide.pdf').write_bytes(b'synthetic guideline')
    (project / 'results' / 'receipt.json').write_text(json.dumps({'review': {'status': 'confirmed'}, 'fields': {}}))
    (project / 'history.jsonl').write_text('{"action":"synthetic review"}\n')
    (project / '.hidden').write_text('hidden')
    before = {p.relative_to(install): p.read_bytes() for p in project.rglob('*') if p.is_file()}
    run_update(install, sync=lambda root: None)
    assert {p.relative_to(install): p.read_bytes() for p in project.rglob('*') if p.is_file()} == before
    code = ("import sys; sys.path[:0]=['app','tools']; import server; "
            "s=server.ThreadingHTTPServer(('127.0.0.1',0),server.Handler); "
            "print(s.server_port,flush=True); s.serve_forever()")
    process = subprocess.Popen([sys.executable, '-c', code], cwd=install, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        port = int(process.stdout.readline())
        def request(path, token=None):
            conn = HTTPConnection('127.0.0.1', port, timeout=5)
            headers = {'Host': f'localhost:{port}'}
            if token:
                headers.update({'Origin': f'http://localhost:{port}', 'X-Workspace-Token': token})
            conn.request('GET', path, headers=headers)
            response = conn.getresponse()
            body = response.read().decode()
            assert response.status == 200, body
            conn.close()
            return body
        token = re.search(r'name="workspace-token" content="([^"]+)"', request('/')).group(1)
        invoices = json.loads(request('/api/invoices?project=demo', token))
        assert invoices[0]['id'] == 'receipt' and invoices[0]['reviewed']
        history = json.loads(request('/api/history?project=demo', token))
        assert history[0]['action'] == 'synthetic review'
    finally:
        process.terminate()
        process.wait(timeout=5)


def test_update_migrates_custom_settings_without_extra_backup(repositories):
    root = repositories
    git(root, 'config', 'user.email', 'test@example.invalid')
    git(root, 'config', 'user.name', 'Test')
    # Add a tracked default to both the installation and its upstream history.
    source = root.parent / 'source'
    (source / 'assistant-settings.json').write_text('default')
    with (source / '.gitignore').open('a') as ignore:
        ignore.write('/assistant-settings.local.json\n')
    git(source, 'add', 'assistant-settings.json', '.gitignore')
    git(source, 'commit', '-m', 'settings')
    git(source, 'push')
    run_update(root, sync=lambda root: None)
    (root / 'assistant-settings.json').write_text('custom')
    run_update(root, sync=lambda root: None)
    assert (root / 'assistant-settings.json').read_text() == 'default'
    assert (root / 'assistant-settings.local.json').read_text() == 'custom'
    assert git(root, 'status', '--porcelain') == ''
    assert len(list((root / 'backups').iterdir())) == 2


def test_standalone_preflight_does_not_create_bytecode(tmp_path):
    import shutil

    tool_dir = tmp_path / 'tools'
    tool_dir.mkdir()
    for name in ('update.py', 'backup.py'):
        shutil.copy2(ROOT / 'tools' / name, tool_dir / name)
    result = subprocess.run([sys.executable, str(tool_dir / 'update.py'), '--workspace', str(tmp_path)],
                            capture_output=True, text=True)
    assert result.returncode != 0
    assert not (tool_dir / '__pycache__').exists()


def test_update_treats_crlf_copy_of_shipped_settings_as_unmodified(repositories):
    # Git for Windows may check the shipped file out with CRLF line endings.
    root = repositories
    source = root.parent / 'source'
    (source / 'assistant-settings.json').write_bytes(b'{\n  "default": true\n}\n')
    with (source / '.gitignore').open('a') as ignore:
        ignore.write('/assistant-settings.local.json\n')
    git(source, 'add', 'assistant-settings.json', '.gitignore')
    git(source, 'commit', '-m', 'settings')
    git(source, 'push')
    run_update(root, sync=lambda root: None)
    (root / 'assistant-settings.json').write_bytes(b'{\r\n  "default": true\r\n}\r\n')
    run_update(root, sync=lambda root: None)
    assert not (root / 'assistant-settings.local.json').exists()
    assert (root / 'assistant-settings.json').read_bytes() == b'{\n  "default": true\n}\n'
