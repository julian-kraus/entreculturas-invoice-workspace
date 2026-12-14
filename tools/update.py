"""Update a Git installation while preserving local workspace data."""
import argparse
import errno
import shutil
import socket
import subprocess
import sys
from pathlib import Path

_bytecode_setting = sys.dont_write_bytecode
sys.dont_write_bytecode = True
try:
    import backup
finally:
    sys.dont_write_bytecode = _bytecode_setting

ROOT = Path(__file__).resolve().parents[1]
DETECTION_GUARD_PATHS = tuple('.tools/detection-guard.sqlite3' + suffix
                              for suffix in ('', '-journal', '-wal', '-shm'))


def git(root, *args, check=True):
    result = subprocess.run(['git', *args], cwd=root, text=True, capture_output=True)
    if check and result.returncode:
        raise RuntimeError(result.stderr.strip() or 'Git command failed')
    return result


def default_sync(root):
    uv = root / '.tools' / ('uv.exe' if sys.platform == 'win32' else 'uv')
    executable = str(uv) if uv.is_file() else 'uv'
    for command in ([executable, 'sync', '--locked'],
                    [executable, 'run', '--locked', 'tools/sync_skills.py']):
        subprocess.run(command, cwd=root, check=True)


def check_port(port):
    for host in ('127.0.0.1', '::1'):
        family = socket.AF_INET if host == '127.0.0.1' else socket.AF_INET6
        try:
            with socket.socket(family, socket.SOCK_STREAM) as sock:
                # On Windows SO_REUSEADDR can permit a second bind to a live
                # listener, so require exclusive use when the platform offers it.
                option = getattr(socket, 'SO_EXCLUSIVEADDRUSE', socket.SO_REUSEADDR)
                sock.setsockopt(socket.SOL_SOCKET, option, 1)
                sock.bind((host, port))
                sock.listen(1)
        except OSError as error:
            if family == socket.AF_INET6 and error.errno in {
                errno.EAFNOSUPPORT, errno.EPROTONOSUPPORT, errno.EADDRNOTAVAIL,
            }:
                continue
            raise RuntimeError(f'Port {port} is unavailable. Close the workspace server first.') from error


def _ignore_detection_guard(root):
    # Older installs and their upstream branches may not ignore .tools/.
    # Ignore only this runtime reservation and SQLite's sidecar files; never
    # hide other local tools or modify the repository's tracked .gitignore.
    if git(root, 'ls-files', '-z', '--', *DETECTION_GUARD_PATHS).stdout:
        raise RuntimeError('A detection reservation database file is tracked by Git; resolve this before updating.')
    exclude = Path(git(root, 'rev-parse', '--git-path', 'info/exclude').stdout.strip())
    if not exclude.is_absolute():
        exclude = root / exclude
    exclude.parent.mkdir(parents=True, exist_ok=True)
    existing = exclude.read_text(encoding='utf-8') if exclude.exists() else ''
    entries = [f'/{path}' for path in DETECTION_GUARD_PATHS]
    missing = [entry for entry in entries if entry not in existing.splitlines()]
    if missing:
        with exclude.open('a', encoding='utf-8') as file:
            file.write('\n' + '\n'.join(missing) + '\n')


def run_update(root, sync=default_sync, fetch=True, port=8790):
    root = Path(root).resolve()
    try:
        if shutil.which('git') is None:
            raise RuntimeError('Install Git before updating.')
        _ignore_detection_guard(root)
        # Keep new detection jobs out until code, data and recovery are done.
        # Backup and restore use the same guard and are reentrant in this thread.
        with backup.detection_guard(root):
            return _run_update(root, sync=sync, fetch=fetch, port=port)
    except ValueError as error:
        raise RuntimeError(str(error)) from error


def _run_update(root, sync, fetch, port):
    saved = None
    old = None
    migrated_settings = False
    try:
        if shutil.which('git') is None:
            raise RuntimeError('Install Git before updating.')
        branch = git(root, 'symbolic-ref', '--quiet', '--short', 'HEAD', check=False)
        if branch.returncode:
            raise RuntimeError('Check out a branch with an upstream before updating.')
        upstream = git(root, 'rev-parse', '--abbrev-ref', '--symbolic-full-name', '@{upstream}', check=False)
        if upstream.returncode:
            raise RuntimeError('Set an upstream branch before updating.')
        check_port(port)
        changed = git(root, 'status', '--porcelain=v1', '-z', '--untracked-files=no').stdout
        entries = [item for item in changed.split('\0') if item]
        if any(not entry[3:].startswith('projects/') and entry[3:] != 'assistant-settings.json' for entry in entries):
            raise RuntimeError('Save or discard local application changes before updating.')
        if fetch:
            git(root, 'fetch')
        old = git(root, 'rev-parse', 'HEAD').stdout.strip()
        # Pin the fetched commit: pull would fetch again after our check and
        # could replace the live reservation file with a newly tracked file.
        upstream_commit = git(root, 'rev-parse', '@{upstream}^{commit}').stdout.strip()
        tools_entry = git(root, 'ls-tree', '-z', upstream_commit, '--', '.tools').stdout
        if tools_entry and not tools_entry.startswith('040000 tree '):
            raise RuntimeError('The upstream replaces the local tools directory; resolve this before updating.')
        if git(root, 'ls-tree', '-r', '--name-only', '-z', upstream_commit,
               '--', *DETECTION_GUARD_PATHS).stdout:
            raise RuntimeError('The upstream tracks a detection reservation database file; resolve this before updating.')
        if git(root, 'merge-base', '--is-ancestor', 'HEAD', upstream_commit, check=False).returncode:
            raise RuntimeError('The branch has diverged from its upstream. Resolve it before updating.')
        settings_path = root / 'assistant-settings.json'
        original = git(root, 'show', 'HEAD:assistant-settings.json', check=False)
        customized = (original.returncode == 0 and settings_path.is_file()
                      and not backup.same_lines(settings_path.read_bytes(), original.stdout.encode()))
        local = root / 'assistant-settings.local.json'
        if customized and local.exists() and local.read_bytes() != settings_path.read_bytes():
            raise RuntimeError('Both assistant settings files contain different preferences. Resolve them before updating.')
        destination = root / 'backups'
        if git(root, 'check-ignore', '-q', '--', 'backups/update-probe', check=False).returncode:
            exclude = root / git(root, 'rev-parse', '--git-path', 'info/exclude').stdout.strip()
            exclude.parent.mkdir(parents=True, exist_ok=True)
            with exclude.open('a', encoding='utf-8') as file:
                file.write('\n/backups/\n')
        saved = backup.create(root, destination)
        # Git must see the old tracked staff files as clean before it can remove them.
        tracked = git(root, 'ls-files', '-z', '--', 'projects', 'assistant-settings.json').stdout.split('\0')
        tracked = [path for path in tracked if path]
        if tracked:
            git(root, 'restore', '--source=HEAD', '--staged', '--worktree', '--', *tracked)
        git(root, 'merge', '--ff-only', upstream_commit)
        # Restore the complete project snapshot, including formerly tracked files.
        tracked_settings = git(root, 'ls-files', '--error-unmatch', 'assistant-settings.json', check=False).returncode == 0
        backup.restore(root, saved, True, backup_current=False,
                       exclude=('assistant-settings.json',) if tracked_settings else ())
        settings = saved / 'assistant-settings.json'
        if settings.is_file():
            if customized and tracked_settings:
                if not local.exists():
                    shutil.copy2(settings, local)
                    migrated_settings = True
        sync(root)
        # Verify every original file and directory. A migrated local settings file may be extra.
        manifest = backup.verify(saved)
        for path in manifest['directories']:
            if not (root / path).is_dir():
                raise RuntimeError(f'Backup verification failed for {path}')
        for path, digest in manifest['files'].items():
            if path == 'assistant-settings.json' and tracked_settings:
                if customized and backup.digest(local) != digest:
                    raise RuntimeError('Backup verification failed for assistant settings')
                continue
            if not (root / path).is_file() or backup.digest(root / path) != digest:
                raise RuntimeError(f'Backup verification failed for {path}')
        print(f'Update complete. Backup: {saved}')
        return saved
    except Exception as error:
        if saved is not None:
            try:
                # Preflight required tracked application files to be clean, so any
                # tracked changes now were produced during this update. Staff data
                # is restored from the verified backup after resetting the code.
                git(root, 'restore', '--source=HEAD', '--staged', '--worktree', '--', '.')
                git(root, 'reset', '--keep', old)
                if migrated_settings:
                    (root / 'assistant-settings.local.json').unlink()
                backup.restore(root, saved, True, backup_current=False)
            except Exception as recovery_error:
                raise RuntimeError(f'Update failed: {error}. Automatic recovery failed: {recovery_error}. Keep backup at {saved}.') from error
            raise RuntimeError(f'Update failed: {error}. Previous code and data restored; backup: {saved}') from error
        raise RuntimeError(str(error)) from error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', type=Path, default=Path.cwd())
    parser.add_argument('--port', type=int, default=8790)
    args = parser.parse_args()
    try:
        run_update(args.workspace, port=args.port)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(f'Update error: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
