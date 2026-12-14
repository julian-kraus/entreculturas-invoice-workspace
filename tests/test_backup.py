import json
import sqlite3
import subprocess
import sys
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / 'tools' / 'backup.py'


def run(root, *args):
    return subprocess.run([sys.executable, str(TOOL), '--workspace', str(root), *map(str, args)], capture_output=True, text=True)


def seed(root):
    for name in ['projects/p/rules.json', 'projects/p/guidelines/a.pdf', 'projects/p/invoices/i.pdf', 'projects/p/results/archive/r.json', 'projects/p/results/review.json', 'projects/p/history.jsonl', 'projects/p/.upload-names', 'projects/p/.guidelines-required', 'projects/p/work/feedback-key', 'workspace.json', 'assistant-settings.json', 'assistant-settings.local.json']:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(name.encode())


def test_backup_restore_and_conflicts(tmp_path):
    source, target = tmp_path / 'source', tmp_path / 'target'
    source.mkdir(); target.mkdir(); seed(source)
    created = run(source, 'create')
    assert created.returncode == 0, created.stderr
    backup = Path(json.loads(created.stdout)['backup'])
    verified = run(source, 'verify', backup)
    assert verified.returncode == 0, verified.stderr
    assert len(json.loads(verified.stdout)['files']) == 12
    assert run(target, 'restore', backup).returncode == 0
    for p in source.rglob('*'):
        if p.is_file() and 'backups' not in p.parts:
            assert (target / p.relative_to(source)).read_bytes() == p.read_bytes()
    (target / 'projects/p/rules.json').write_text('changed')
    rejected = run(target, 'restore', backup)
    assert rejected.returncode != 0 and 'projects' in rejected.stdout
    assert (target / 'projects/p/rules.json').read_text() == 'changed'
    restored = run(target, 'restore', backup, '--replace')
    assert restored.returncode == 0, restored.stderr
    saved = Path(json.loads(restored.stdout)['previous_backup'])
    assert (saved / 'projects/p/rules.json').read_text() == 'changed'
    assert (target / 'projects/p/rules.json').read_text() == 'projects/p/rules.json'
    (backup / 'projects/p/rules.json').write_text('corrupt')
    assert run(target, 'verify', backup).returncode != 0
    assert run(target, 'restore', backup, '--replace').returncode != 0
    assert (target / 'projects/p/rules.json').read_text() == 'projects/p/rules.json'


def test_refuses_running_detection(tmp_path):
    seed(tmp_path)
    (tmp_path / 'projects/p/work/rule-detection.json').write_text('{"status":"running"}')
    connection = sqlite3.connect(tmp_path / 'projects/p/work/rule-detection-lock.sqlite3')
    connection.execute('BEGIN IMMEDIATE')
    try:
        result = run(tmp_path, 'create')
        assert result.returncode != 0
        assert 'Rule detection is running' in result.stderr
    finally:
        connection.close()


def test_stale_running_detection_does_not_block_backup_or_restore(tmp_path):
    source, target = tmp_path / 'source', tmp_path / 'target'
    source.mkdir(); target.mkdir(); seed(source); seed(target)
    for root in (source, target):
        work = root / 'projects/p/work'
        (work / 'rule-detection.json').write_text('{"status":"running"}')
        connection = sqlite3.connect(work / 'rule-detection-lock.sqlite3')
        connection.execute('BEGIN IMMEDIATE')
        connection.close()  # Simulate the detector process exiting unexpectedly.
    result = run(source, 'create')
    assert result.returncode == 0, result.stderr
    backup = Path(json.loads(result.stdout)['backup'])
    restored = run(target, 'restore', backup, '--replace')
    assert restored.returncode == 0, restored.stderr
    assert (target / 'projects/p/rules.json').read_text() == 'projects/p/rules.json'


def test_unknown_detection_lock_state_fails_closed(tmp_path):
    seed(tmp_path)
    work = tmp_path / 'projects/p/work'
    (work / 'rule-detection.json').write_text('{"status":"running"}')
    (work / 'rule-detection-lock.sqlite3').write_bytes(b'not a database')
    result = run(tmp_path, 'create')
    assert result.returncode != 0
    assert 'state cannot be checked' in result.stderr


def test_live_reservation_blocks_backup_even_if_state_is_complete(tmp_path):
    seed(tmp_path)
    work = tmp_path / 'projects/p/work'
    (work / 'rule-detection.json').write_text('{"status":"complete"}')
    connection = sqlite3.connect(work / 'rule-detection-lock.sqlite3')
    connection.execute('BEGIN IMMEDIATE')
    try:
        result = run(tmp_path, 'create')
        assert result.returncode != 0
        assert 'Rule detection is running' in result.stderr
    finally:
        connection.close()


def test_backup_guard_prevents_new_detection_in_another_process(tmp_path):
    sys.path.insert(0, str(TOOL.parent))
    import backup

    seed(tmp_path)
    # A new project can appear after a backup starts. Detection for that project
    # must still observe the workspace-wide reservation.
    with backup.detection_guard(tmp_path):
        script = (
            'import sys; from pathlib import Path; '
            f'sys.path.insert(0, {str(TOOL.parent)!r}); '
            'import common, detect_rules; '
            f'common.PROJECTS = Path({str(tmp_path / "projects")!r}); '
            '(common.PROJECTS / "new").mkdir(); '
            'detect_rules._reservation("new")'
        )
        result = subprocess.run([sys.executable, '-c', script], capture_output=True, text=True)
        assert result.returncode != 0
        assert 'maintenance is in progress' in result.stderr.lower()
    # The reservation is released when backup/restore completes.
    script = (
        'import sys; from pathlib import Path; '
        f'sys.path.insert(0, {str(TOOL.parent)!r}); '
        'import common, detect_rules; '
        f'common.PROJECTS = Path({str(tmp_path / "projects")!r}); '
        'detect_rules._reservation("new").close()'
    )
    assert subprocess.run([sys.executable, '-c', script], capture_output=True).returncode == 0


def test_create_and_restore_hold_guard_during_copy(tmp_path, monkeypatch):
    sys.path.insert(0, str(TOOL.parent))
    import backup

    source, target = tmp_path / 'source', tmp_path / 'target'
    source.mkdir(); target.mkdir(); seed(source); seed(target)
    original = backup.shutil.copytree
    observed = []

    def checked_copy(src, dst, *args, **kwargs):
        path = Path(src)
        root = source if path == source / 'projects' else target if path == target / 'projects' else None
        if root is not None:
            script = (
                'import sys; from pathlib import Path; '
                f'sys.path.insert(0, {str(TOOL.parent)!r}); '
                'import common, detect_rules; '
                f'common.PROJECTS = Path({str(root / "projects")!r}); '
                'detect_rules._reservation("p")'
            )
            result = subprocess.run([sys.executable, '-c', script], capture_output=True, text=True)
            assert result.returncode != 0 and 'maintenance is in progress' in result.stderr.lower()
            observed.append(root)
        return original(src, dst, *args, **kwargs)

    monkeypatch.setattr(backup.shutil, 'copytree', checked_copy)
    saved = backup.create(source, source / 'backups')
    assert backup.restore(target, saved, True)
    assert source in observed and target in observed


def test_unicode_verify_and_restore_beside_existing_project(tmp_path):
    source, target = tmp_path / 'source', tmp_path / 'target'
    source.mkdir(); target.mkdir(); seed(source)
    name = 'projects/p/guidelines/Convocatoria ñ.txt'
    (source / name).write_text('guideline', encoding='utf-8')
    (target / 'projects/other').mkdir(parents=True)
    (target / 'projects/other/rules.json').write_text('keep')
    shipped = TOOL.parent.parent / 'assistant-settings.json'
    (target / 'assistant-settings.json').write_bytes(shipped.read_bytes())
    backup = Path(json.loads(run(source, 'create').stdout)['backup'])
    verified = run(source, 'verify', backup)
    assert name in verified.stdout
    restored = run(target, 'restore', backup)
    assert restored.returncode == 0, restored.stdout + restored.stderr
    assert (target / name).read_text(encoding='utf-8') == 'guideline'
    assert (target / 'projects/other/rules.json').read_text() == 'keep'
    assert (target / 'assistant-settings.json').read_bytes() == (source / 'assistant-settings.json').read_bytes()
    conflict = run(target, 'restore', backup)
    assert 'projects/p' in conflict.stdout


def test_copied_tool_recognizes_shipped_settings_without_installation_git(tmp_path):
    source, target = tmp_path / 'source', tmp_path / 'target'
    source.mkdir(); target.mkdir(); seed(source)
    backup = Path(json.loads(run(source, 'create').stdout)['backup'])
    (target / 'tools').mkdir()
    copied_tool = target / 'tools/backup.py'
    copied_tool.write_bytes(TOOL.read_bytes())
    settings = target / 'assistant-settings.json'
    settings.write_bytes((TOOL.parent.parent / 'assistant-settings.json').read_bytes())
    result = subprocess.run([sys.executable, str(copied_tool), 'restore', str(backup)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert settings.read_bytes() == (source / 'assistant-settings.json').read_bytes()


def test_copied_tool_preserves_modified_settings_without_installation_git(tmp_path):
    source, target = tmp_path / 'source', tmp_path / 'target'
    source.mkdir(); target.mkdir(); seed(source)
    backup = Path(json.loads(run(source, 'create').stdout)['backup'])
    (target / 'tools').mkdir()
    copied_tool = target / 'tools/backup.py'
    copied_tool.write_bytes(TOOL.read_bytes())
    settings = target / 'assistant-settings.json'
    settings.write_text('local changes')
    result = subprocess.run([sys.executable, str(copied_tool), 'restore', str(backup)], capture_output=True, text=True)
    assert result.returncode != 0 and 'assistant-settings.json' in result.stdout
    assert settings.read_text() == 'local changes'


def test_copied_tool_recognizes_defaults_from_installation_without_git(tmp_path):
    source, target = tmp_path / 'source', tmp_path / 'target'
    source.mkdir(); target.mkdir(); seed(source)
    backup = Path(json.loads(run(source, 'create').stdout)['backup'])
    (target / 'tools').mkdir()
    copied_tool = target / 'tools/backup.py'
    copied_tool.write_bytes(TOOL.read_bytes())
    settings = target / 'assistant-settings.json'
    settings.write_bytes((TOOL.parent.parent / 'assistant-settings.json').read_bytes())
    result = subprocess.run([sys.executable, str(copied_tool), 'restore', str(backup)], cwd=target, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert settings.read_bytes() == (source / 'assistant-settings.json').read_bytes()


def crlf(data):
    return data.replace(b'\r\n', b'\n').replace(b'\n', b'\r\n')


def test_copied_tool_treats_crlf_shipped_settings_as_unmodified(tmp_path):
    # Git for Windows may check the shipped file out with CRLF line endings.
    source, target = tmp_path / 'source', tmp_path / 'target'
    source.mkdir(); target.mkdir(); seed(source)
    backup = Path(json.loads(run(source, 'create').stdout)['backup'])
    (target / 'tools').mkdir()
    copied_tool = target / 'tools/backup.py'
    copied_tool.write_bytes(TOOL.read_bytes())
    settings = target / 'assistant-settings.json'
    settings.write_bytes(crlf((TOOL.parent.parent / 'assistant-settings.json').read_bytes()))
    assert b'\r\n' in settings.read_bytes()
    result = subprocess.run([sys.executable, str(copied_tool), 'restore', str(backup)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert settings.read_bytes() == (source / 'assistant-settings.json').read_bytes()


def test_crlf_copy_of_checkout_settings_is_unmodified(tmp_path, monkeypatch):
    sys.path.insert(0, str(TOOL.parent))
    import backup
    source, target = tmp_path / 'source', tmp_path / 'target'
    source.mkdir(); target.mkdir(); seed(source)
    saved = backup.create(source, source / 'backups')
    # Compare with the checkout's own copy rather than the pinned checksum.
    monkeypatch.setattr(backup, 'SHIPPED_SETTINGS_SHA256', '0' * 64)
    settings = target / 'assistant-settings.json'
    settings.write_bytes(crlf(backup.shipped_settings()))
    assert backup.restore(target, saved, False, backup_current=False)
    assert settings.read_bytes() == (source / 'assistant-settings.json').read_bytes()
