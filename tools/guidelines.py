"""Read funder guidelines so rules can cite the page they come from.

Usage:
  ./.tools/uv run tools/guidelines.py list
  ./.tools/uv run tools/guidelines.py text <file name> [--pages 3-7]
"""

from __future__ import annotations

import argparse
from collections import OrderedDict
import hashlib
import sys
from threading import Lock

import pypdfium2

from common import PDFIUM_LOCK, WorkspaceError, current_project, print_json, project_dir

_inspection_cache = OrderedDict()
_inspection_lock = Lock()
_INSPECTION_CACHE_LIMIT = 256
_INSPECTION_PROJECT_LIMIT = 16


def folder(slug: str):
    return project_dir(slug) / "guidelines"


def parse_pages(text: str | None, count: int) -> list[int]:
    if not text:
        return list(range(1, count + 1))
    pages: list[int] = []
    for part in text.split(","):
        start, _, end = part.partition("-")
        first, last = int(start), int(end or start)
        pages.extend(range(max(1, first), min(count, last) + 1))
    return pages


def read_text(slug: str, name: str, pages: str | None) -> list[dict]:
    path = folder(slug) / name
    if path.parent != folder(slug) or not path.exists():
        raise WorkspaceError(f"There is no guideline file called '{name}'.")
    if path.suffix.lower() in (".txt", ".md"):
        return [{"page": 1, "text": path.read_text(encoding="utf-8")}]
    if path.suffix.lower() != ".pdf":
        raise WorkspaceError("Guidelines can be PDF or plain text files.")
    with PDFIUM_LOCK:
        document = pypdfium2.PdfDocument(str(path))
        try:
            out = []
            for number in parse_pages(pages, len(document)):
                textpage = document[number - 1].get_textpage()
                out.append({"page": number, "text": textpage.get_text_range().strip()})
                textpage.close()
            return out
        finally:
            document.close()


def analysis_status(slug: str, name: str) -> str:
    """Only complete, readable documents can be included in rule detection."""
    try:
        pages = read_text(slug, name, None)
        if pages and all(page["text"].strip() for page in pages):
            return "analyzed"
    except (ValueError, UnicodeError, OSError, RuntimeError):
        pass
    return "stored_only"


def retain_inspections(slug: str, names: set[str]) -> None:
    """Free cached slots for documents no longer in this project's inventory."""
    prefix = folder(slug)
    valid = {str(prefix / name) for name in names}
    with _inspection_lock:
        cache = _inspection_cache.get(str(prefix))
        if cache is not None:
            for key in list(cache):
                if key not in valid:
                    del cache[key]


def inspect_document(slug: str, name: str, *, allow_overflow: bool = True) -> dict:
    """Cache stable file inspections so status polling does not reparse PDFs."""
    path = folder(slug) / name
    if path.parent != folder(slug):
        raise WorkspaceError("Invalid project document name.")

    def signature():
        info = path.stat()
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)

    project_key = str(folder(slug))
    key = str(path)
    for _ in range(3):
        before = signature()
        with _inspection_lock:
            project_cache = _inspection_cache.get(project_key)
            if project_cache is None:
                project_cache = OrderedDict()
                _inspection_cache[project_key] = project_cache
                if len(_inspection_cache) > _INSPECTION_PROJECT_LIMIT:
                    _inspection_cache.popitem(last=False)
            _inspection_cache.move_to_end(project_key)
            cached = project_cache.get(key)
            if cached and cached[0] == before:
                project_cache.move_to_end(key)
                result = dict(cached[1])
            else:
                result = None
                if key not in project_cache and len(project_cache) >= _INSPECTION_CACHE_LIMIT and not allow_overflow:
                    # Do not parse an uncacheable document on every status poll.
                    # The caller must report its current status as unverified.
                    return {"analysis": "unverified", "digest": None}
        if result is not None:
            if before == signature():
                return result
            continue
        status = analysis_status(slug, name)
        digest = hashlib.sha256()
        if status == "analyzed":
            with path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
        result = {"analysis": status, "digest": digest.hexdigest() if status == "analyzed" else None}
        if before == signature():
            with _inspection_lock:
                project_cache = _inspection_cache.get(project_key)
                if project_cache is None:
                    project_cache = OrderedDict()
                    _inspection_cache[project_key] = project_cache
                    if len(_inspection_cache) > _INSPECTION_PROJECT_LIMIT:
                        _inspection_cache.popitem(last=False)
                _inspection_cache.move_to_end(project_key)
                # Do not evict healthy entries for every file beyond the limit:
                # sequential polling of a larger project would otherwise reparse
                # every file on every pass. Status polls reclaim deleted slots.
                if key in project_cache or len(project_cache) < _INSPECTION_CACHE_LIMIT:
                    project_cache[key] = (before, result)
                    project_cache.move_to_end(key)
            return dict(result)
    raise WorkspaceError("The project document changed while it was being read. Try again.")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["list", "text"])
    parser.add_argument("name", nargs="?")
    parser.add_argument("--pages")
    args = parser.parse_args()
    try:
        slug = current_project()
        if args.command == "list":
            files = sorted(p.name for p in folder(slug).glob("*") if p.is_file()) if folder(slug).exists() else []
            print_json({"guidelines": files})
        else:
            if not args.name:
                raise WorkspaceError("Say which guideline file to read.")
            pages = read_text(slug, args.name, args.pages)
            if pages and not any(p["text"] for p in pages):
                raise WorkspaceError("This PDF has no text layer (it is a scan). Render its pages as images and read them instead.")
            print_json({"file": args.name, "pages": pages})
    except (WorkspaceError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
