"""Create, verify and restore local workspace data using only Python's standard library."""
import argparse
import hashlib
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ITEMS = ('projects', 'workspace.json', 'assistant-settings.local.json', 'assistant-settings.json')
MANIFEST = 'manifest.json'
# Recognize the shipped defaults even when this standalone tool is copied to
# an installation without Git metadata. Unknown versions remain conflicts.
# The checksum is of the file with LF line endings (see same_lines).
SHIPPED_SETTINGS_SHA256 = '65331fd0879cb4265d333c0fd7dd98ad5fad5f857afe69569ad61231478a5196'
_held = threading.local()


def detection_guard_connection(root, *, exclusive):
    """Reserve the workspace against detection or a backup operation."""
    directory = root / '.tools'
    directory.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(directory / 'detection-guard.sqlite3', timeout=0, check_same_thread=False)
    try:
        connection.execute('BEGIN EXCLUSIVE' if exclusive else 'BEGIN')
        if not exclusive:
            # BEGIN alone does not acquire a shared SQLite lock.
            connection.execute('SELECT name FROM sqlite_master LIMIT 1').fetchone()
        return connection
    except Exception:
        connection.close()
        raise


@contextmanager
def detection_guard(root):
    """Hold the workspace reservation through a complete data operation."""
    key = str(root.resolve())
    held = getattr(_held, 'roots', set())
    if key in held:
        yield
        return
    try:
        connection = detection_guard_connection(root, exclusive=True)
    except sqlite3.Error as error:
        raise ValueError('Rule detection is running or its state cannot be checked. Finish it before backing up or restoring.') from error
    _held.roots = held | {key}
    try:
        check_detection(root)
        yield
    finally:
        _held.roots = held
        connection.close()


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def inventory(folder):
    files, directories = {}, []
    for path in sorted(folder.rglob('*')):
        rel = path.relative_to(folder).as_posix()
        if rel == MANIFEST:
            continue
        if path.is_symlink():
            raise ValueError(f'Symbolic links cannot be backed up: {rel}')
        if path.is_dir():
            directories.append(rel)
        elif path.is_file():
            files[rel] = digest(path)
        else:
            raise ValueError(f'Unsupported file: {rel}')
    return {'version': 1, 'directories': directories, 'files': files}


def check_detection(root):
    for state in (root / 'projects').glob('*/work/rule-detection.json'):
        try:
            data = json.loads(state.read_text(encoding='utf-8'))
        except (OSError, ValueError) as error:
            raise ValueError(f'Cannot check rule detection state: {state}') from error
    # Check every existing reservation, even when the JSON has not yet been
    # updated or still says complete. This also catches older detector versions.
    for lock_path in (root / 'projects').glob('*/work/rule-detection-lock.sqlite3'):
        try:
            connection = sqlite3.connect(lock_path.as_uri() + '?mode=rw', uri=True, timeout=0)
            try:
                connection.execute('BEGIN IMMEDIATE')
            finally:
                connection.close()
        except sqlite3.Error as error:
            raise ValueError('Rule detection is running or its state cannot be checked. Finish it before backing up or restoring.') from error


def create(root, destination):
    with detection_guard(root):
        return _create(root, destination)


def _create(root, destination):
    destination = destination.resolve()
    for item in ITEMS:
        if destination == (root / item).resolve() or (root / item).resolve() in destination.parents:
            raise ValueError('Backup destination cannot be inside workspace data.')
    destination.mkdir(parents=True, exist_ok=True)
    name = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
    backup = Path(tempfile.mkdtemp(prefix=name + '-', dir=destination))
    try:
        for item in ITEMS:
            src = root / item
            if src.is_symlink():
                raise ValueError(f'Symbolic links cannot be backed up: {item}')
            if src.is_dir():
                shutil.copytree(src, backup / item, symlinks=True)
            elif src.is_file():
                shutil.copy2(src, backup / item)
        manifest = inventory(backup)
        (backup / MANIFEST).write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
        verify(backup)
        return backup
    except Exception:
        shutil.rmtree(backup)
        raise


def verify(backup):
    expected = json.loads((backup / MANIFEST).read_text(encoding='utf-8'))
    actual = inventory(backup)
    if expected != actual:
        raise ValueError('Backup does not match its checksum manifest.')
    if any(p.split('/')[0] not in ITEMS for p in list(actual['files']) + actual['directories']):
        raise ValueError('Backup contains an unexpected path.')
    return actual


def lf(data):
    """Text bytes with CRLF line endings normalized to LF."""
    return data.replace(b'\r\n', b'\n')


def same_lines(data, other):
    # Git for Windows can check text out with CRLF line endings, which does
    # not make the shipped settings a customized copy.
    return other is not None and lf(data) == lf(other)


def shipped_settings():
    # A modified checkout must not turn its own settings into the baseline.
    # A copied tool can also use its invoking checkout if it is the same tool.
    roots = [ROOT]
    invoking = Path.cwd()
    try:
        if (invoking / 'tools' / 'backup.py').read_bytes() == Path(__file__).read_bytes():
            roots.append(invoking)
    except OSError:
        pass
    for root in roots:
        try:
            result = subprocess.run(
                ['git', 'show', 'HEAD:assistant-settings.json'], cwd=root,
                capture_output=True, check=True,
            )
            return result.stdout
        except (OSError, subprocess.SubprocessError):
            continue
    return None


def restore(root, backup, replace, *, backup_current=True, exclude=()):
    with detection_guard(root):
        return _restore(root, backup, replace, backup_current=backup_current, exclude=exclude)


def _restore(root, backup, replace, *, backup_current=True, exclude=()):
    manifest = verify(backup)
    present = [item for item in ITEMS if (backup / item).exists()]
    for item in present:
        target = (root / item).resolve()
        if backup == target or target in backup.parents:
            raise ValueError('Move the backup outside the paths being restored first.')
    paths = [item for item in present if item != 'projects']
    if 'projects' in present:
        projects = root / 'projects'
        if not projects.is_dir() or projects.is_symlink():
            paths.insert(0, 'projects')
        else:
            paths[0:0] = [p.relative_to(backup).as_posix() for p in sorted((backup / 'projects').iterdir())]
    paths = [item for item in paths if item not in exclude]
    conflicts = [item for item in paths if (root / item).exists() or (root / item).is_symlink()]
    settings = root / 'assistant-settings.json'
    if ('assistant-settings.json' in conflicts and not settings.is_symlink()
            and settings.is_file()
            and (hashlib.sha256(lf(settings.read_bytes())).hexdigest() == SHIPPED_SETTINGS_SHA256
                 or same_lines(settings.read_bytes(), shipped_settings()))):
        conflicts.remove('assistant-settings.json')
    if conflicts and not replace:
        print(json.dumps({'conflicts': conflicts, 'message': 'Nothing restored. Use --replace to save current data and replace these paths.'}, ensure_ascii=False))
        return False
    # Even an unmodified shipped settings file needs rollback protection when replaced.
    existing = [item for item in paths if (root / item).exists() or (root / item).is_symlink()]
    previous = create(root, root / 'backups') if existing and backup_current else None
    root.mkdir(parents=True, exist_ok=True)
    # Stage all copies before moving any existing data.
    temp = tempfile.mkdtemp(prefix='.restore-', dir=root)
    cleanup = True
    try:
        stage = Path(temp) / 'new'
        stage.mkdir()
        for item in present:
            src = backup / item
            if src.is_dir():
                shutil.copytree(src, stage / item)
            else:
                shutil.copy2(src, stage / item)
        if inventory(stage) != manifest:
            raise ValueError('Staged files do not match the backup manifest.')
        old = Path(temp) / 'old'
        old.mkdir()
        moved, installed = [], []
        try:
            for item in paths:
                target = root / item
                target.parent.mkdir(parents=True, exist_ok=True)
                if item in existing:
                    (old / item).parent.mkdir(parents=True, exist_ok=True)
                    target.rename(old / item)
                    moved.append(item)
                (stage / item).rename(target)
                installed.append(item)
        except Exception:
            try:
                for item in reversed(installed):
                    (root / item).rename(stage / item)
                for item in reversed(moved):
                    (old / item).rename(root / item)
            except OSError as error:
                cleanup = False
                raise ValueError(f'Restore rollback failed. Preserve recovery files in {temp}: {error}') from error
            raise
    finally:
        if cleanup:
            shutil.rmtree(temp)
    print(json.dumps({'restored': present, 'previous_backup': str(previous) if previous else None}, ensure_ascii=False))
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', type=Path, default=ROOT)
    sub = parser.add_subparsers(dest='command', required=True)
    new = sub.add_parser('create')
    new.add_argument('--destination', type=Path)
    check = sub.add_parser('verify')
    check.add_argument('backup', type=Path)
    recover = sub.add_parser('restore')
    recover.add_argument('backup', type=Path)
    recover.add_argument('--replace', action='store_true')
    args = parser.parse_args()
    root = args.workspace.resolve()
    try:
        if args.command == 'create':
            print(json.dumps({'backup': str(create(root, args.destination or root / 'backups'))}))
        elif args.command == 'verify':
            print(json.dumps(verify(args.backup.resolve()), ensure_ascii=False))
        elif not restore(root, args.backup.resolve(), args.replace):
            return 1
    except (OSError, ValueError, TypeError) as error:
        print(f'Backup error: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
