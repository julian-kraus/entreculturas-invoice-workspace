"""Serialize writes from local web requests and separate assistant processes."""

import sqlite3
import threading
from contextlib import contextmanager

from common import WorkspaceError, project_dir


_held = threading.local()


@contextmanager
def review_lock(slug: str):
    # SQLite's OS-backed write reservation releases automatically if the writer
    # exits. The workspace records themselves remain portable JSON files.
    held = getattr(_held, "projects", set())
    key = str(project_dir(slug).resolve())
    if key in held:
        yield
        return
    folder = project_dir(slug) / "work"
    folder.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(folder / "review-lock.sqlite3", timeout=30)
    try:
        try:
            connection.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as error:
            raise WorkspaceError("Another change to this project is in progress. Try again shortly.") from error
        # A process may have exited midway through a multi-file deletion.
        from deletion import recover_pending_deletions
        recover_pending_deletions(slug)
        _held.projects = held | {key}
        try:
            yield
        finally:
            _held.projects = held
    finally:
        connection.close()
