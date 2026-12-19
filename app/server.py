"""The workspace page: a small local web server for reviewing invoices and editing the setup.

It only listens on this computer (127.0.0.1). It never calls an AI: checking invoices and
proposing rules happen in the chat. Everything is saved in projects/<project>/.

Usage:
  ./.tools/uv run app/server.py [--port 8790]
"""

from __future__ import annotations

import argparse
import base64
import binascii
import errno
import json
import mimetypes
import os
import re
import tempfile
import webbrowser
from copy import deepcopy
from contextlib import ExitStack
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import RLock
from urllib.error import URLError
from urllib.parse import parse_qs, quote, unquote, urlencode, urlparse
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import results as result_store  # noqa: E402
import deletion  # noqa: E402
import detect_rules  # noqa: E402
import feedback  # noqa: E402
from common import (  # noqa: E402
    INVOICE_SUFFIXES, PROJECTS, WorkspaceError, ambiguous_invoice_ids, check_id, describe_changes, selected_project, existing_project, invoice_display_name, invoice_files, list_projects,
    load_config, load_json, log, now_iso, project_dir, read_history, result_path, retired_ids, retired_invoice_ids, save_json,
    set_current_project, slugify, storage_slug, work_dir,
)
from export import (  # noqa: E402
    apply_export_edits, available_sources, export_table, find_layout, layout_file, layouts_path, load_layouts, make_selection, preview,
    read_layout_file, save_layouts, spreadsheet_row, to_csv, to_tsv, to_xlsx, validate_layout,
)
from expenses import (  # noqa: E402
    DEFAULT_EXPORT_KEYS, EXPORT_KEYS, STANDARD_FIELDS, normalize_project, switched_off, validate_fields,
)
from marks import mark_is_hidden, marks_for  # noqa: E402
from pages import render  # noqa: E402
from project import create, export_setup, import_setup, project_summary  # noqa: E402
from proposals import decide as decide_proposal, feedback_summary, pending as pending_proposals  # noqa: E402
from report import build as build_report, build_setup, invoice_results, register_row  # noqa: E402
from review_lock import review_lock  # noqa: E402
from share_rules import export_bytes as export_rule_archive
from rules import CHECKS, set_rule_status, validate_edited_check  # noqa: E402
from values import parse_amount  # noqa: E402
from sync_skills import CLAUDE_MODELS, EFFORTS, SETTINGS_FILE, load_settings, sync, validate  # noqa: E402

APP = Path(__file__).resolve().parent
MAX_BODY = 40 * 1024 * 1024
CONFIG_PARTS = {
    "project": ("project.json", dict),
    "invoice_types": ("invoice_types.json", list),
    "fields": ("fields.json", list),
    "rules": ("rules.json", list),
    "learnings": ("learnings.json", list),
}
SETUP_WRITE_LOCK = RLock()
GUIDELINE_SUFFIXES = {".pdf", ".txt", ".md"}


def checked_export_layout(slug: str, body: dict) -> dict:
    layout = validate_layout(body.get("layout"))
    if "saved_layout" in body:
        persisted = next((item for item in load_layouts(slug) if item["id"] == layout["id"]), None)
        if body["saved_layout"] != persisted:
            raise WorkspaceError("The export layout changed elsewhere. Reload the layouts before continuing. Your table edits remain in this browser tab.")
    return layout


def invoice_list(slug: str) -> list[dict]:
    items = []
    ambiguous = ambiguous_invoice_ids(slug)
    for invoice_id, path in invoice_files(slug).items():
        result_file = result_path(slug, invoice_id)
        try:
            stored = load_json(result_file)
            if result_file.exists() and not isinstance(stored, dict):
                raise ValueError("Invalid result")
            result_error = False
        except (ValueError, OSError):
            stored = None
            result_error = True
        result = result_store.record_for_display(stored) if stored else None
        review = (result or {}).get("review") or {}
        candidate = (stored or {}).get("pending_recheck") or {}
        items.append({
            "id": invoice_id, "file": invoice_display_name(slug, invoice_id, source=path),
            "revision": result_store.revision(result) if result else None,
            "pending_recheck": candidate.get("revision"),
            "candidate_origin": candidate.get("origin"),
            "has_result": result_file.exists(),
            "result_error": result_error or invoice_id in ambiguous,
            "identity_error": invoice_id in ambiguous,
            "review_status": review.get("status"),
            "status": (result or {}).get("status", "not checked"),
            "checked_at": (result or {}).get("checked_at"),
            "summary": (result or {}).get("summary", ""),
            "reviewed": review.get("status") == "confirmed",
        })
    return items


def hidden_fields(slug: str, result: dict) -> set[str]:
    return switched_off(load_config(slug), result.get("type_id"))


def visible_marks(slug: str, result: dict) -> list[dict]:
    hidden = hidden_fields(slug, result)
    published = result.get("published_marks")
    if not isinstance(published, list):
        return marks_for(result, hidden)
    return [mark for mark in published if not mark_is_hidden(mark, hidden)]


def page_images(slug: str, invoice_id: str, result: dict | None = None) -> tuple[list[str], str | None]:
    try:
        pages = render(slug, invoice_id, (result or {}).get("source_digest"))
        return [file_url(p["path"], slug) for p in pages], None
    except WorkspaceError as error:
        return [], str(error)


def file_url(path: Path | str, slug: str, *, download: bool = False) -> str:
    relative = (ROOT / path).resolve().relative_to(ROOT.resolve()).as_posix()
    query = {"project": slug}
    if download:
        query["download"] = "1"
    return "/files/" + quote(relative) + "?" + urlencode(query)


def save_settings(body: dict) -> dict:
    """Save which model and effort each job uses, and write them into the Claude Code and Codex files."""
    before = load_settings()
    wanted = body.get("value")
    if not isinstance(wanted, dict):
        raise WorkspaceError("Expected the assistant settings.")
    settings = deepcopy(before)
    for provider, value in wanted.items():
        if provider not in settings or not isinstance(value, dict):
            raise WorkspaceError("Unknown assistant settings.")
        groups = [(settings["codex"], value)] if provider == "codex" else [
            (settings["claude"].get(job), options) for job, options in value.items()
        ]
        for target, options in groups:
            if (target is None or not isinstance(options, dict) or not options.keys() <= target.keys()
                    or any(not isinstance(v, str) for v in options.values())):
                raise WorkspaceError("Invalid model or effort setting.")
            target.update(options)
    problems = validate(settings)
    if problems:
        raise WorkspaceError(" ".join(problems))
    # Sync parses all configuration and constructs every destination before writing.
    sync(settings)
    save_json(SETTINGS_FILE, settings)
    changes = describe_changes(
        {f"Claude {job}": f"{v['model']}, {v['effort']}" for job, v in before["claude"].items()}
        | {"Codex": f"{before['codex']['model'] or 'default'}, {before['codex']['effort']}"},
        {f"Claude {job}": f"{v['model']}, {v['effort']}" for job, v in settings["claude"].items()}
        | {"Codex": f"{settings['codex']['model'] or 'default'}, {settings['codex']['effort']}"})
    try:
        if changes["changed"]:
            log(selected_project(), body.get("by") or "staff", "assistant settings changed", changes)
    except WorkspaceError:
        pass
    return {"settings": settings, "changes": len(changes["changed"])}


def decide_inbox(slug: str, body: dict) -> dict:
    """Apply only explicitly reviewed snapshots. Report each decision independently."""
    approve, entries = body.get("approve"), body.get("items")
    if not isinstance(approve, bool) or not isinstance(entries, list) or not entries:
        raise WorkspaceError("Select the items to review.")
    results = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise WorkspaceError("Invalid Inbox item.")
        kind, expected, edits = entry.get("kind"), entry.get("expected"), entry.get("edits", {})
        if (kind not in ("rule", "change") or not isinstance(expected, dict) or not isinstance(edits, dict)
                or not isinstance(expected.get("id"), str) or (edits and not approve)
                or expected.get("status") != ("proposed" if kind == "rule" else "pending")):
            raise WorkspaceError("Review the pending item before deciding.")
    for entry in entries:
        kind, expected, edits = entry["kind"], entry["expected"], entry.get("edits", {})
        item_id = expected["id"]
        result = {"kind": kind, "id": item_id}
        try:
            if kind == "rule":
                result["item"] = set_rule_status(slug, item_id, "confirmed" if approve else "rejected", "staff", expected, edits)
            else:
                result["item"] = decide_proposal(slug, item_id, approve, expected=expected, edits=edits)
        except WorkspaceError as error:
            result["error"] = str(error)
            records = load_json(project_dir(slug) / ("rules.json" if kind == "rule" else "proposals.json"), [])
            result["current"] = next((item for item in records if item["id"] == item_id), None)
        results.append(result)
    return {"results": results}


def save_upload(folder: Path, body: dict, allowed: set[str], slug: str | None = None) -> dict:
    name = Path(str(body.get("name", "")).replace("\\", "/")).name
    suffix = Path(name).suffix.lower()
    if suffix not in allowed:
        raise WorkspaceError(f"Files of type '{suffix or 'unknown'}' can't be added here.")
    try:
        data = base64.b64decode(str(body.get("data", "")).split(",")[-1], validate=True)
    except (ValueError, binascii.Error) as error:
        raise WorkspaceError("The uploaded file could not be read.") from error
    if not data:
        raise WorkspaceError("The file is empty.")
    folder.mkdir(parents=True, exist_ok=True)
    taken = (set(invoice_files(slug)) | retired_invoice_ids(slug)) if slug else set()
    if slug:
        records = project_dir(slug) / "results"
        taken.update(p.stem for p in records.glob("*.json"))
    stem = storage_slug(Path(name).stem)
    # The reservation is shared across file formats and server processes. The
    # original filename is kept here while the stored filename is safe to use on Windows.
    names = folder / ".upload-names"
    names.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=folder, prefix=".upload-", delete=False) as temp:
        staged = Path(temp.name)
    try:
        staged.write_bytes(data)
        for index in range(1, 10000):
            tail = "" if index == 1 else f"-{index}"
            key = stem[:80 - len(tail)] + tail
            target = folder / (key + suffix)
            if key in taken or target.exists():
                continue
            reservation = names / f"{key}.json"
            try:
                marker = reservation.open("x", encoding="utf-8")
            except FileExistsError:
                continue
            try:
                with marker:
                    json.dump({"file": target.name, "original": name}, marker, ensure_ascii=False)
                os.replace(staged, target)
            except BaseException:
                reservation.unlink(missing_ok=True)
                raise
            return {"id": key, "file": name, "stored_file": target.name}
        raise WorkspaceError("Too many files with this name.")
    finally:
        staged.unlink(missing_ok=True)


class Handler(BaseHTTPRequestHandler):
    server_version = "InvoiceWorkspace/1"

    def log_message(self, fmt, *args):  # keep the terminal quiet
        return

    # -- responses ---------------------------------------------------------
    def send_json(self, data, status=HTTPStatus.OK):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path: Path, download: bool = False):
        if not path.is_file():
            return self.send_json({"error": "File not found."}, HTTPStatus.NOT_FOUND)
        data = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if download:
            self.send_header("Content-Disposition", f'attachment; filename="{path.name}"')
        self.end_headers()
        self.wfile.write(data)

    def send_bytes(self, data: bytes, content_type: str, filename: str):
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def query_value(self, name: str) -> str | None:
        values = parse_qs(urlparse(self.path).query, keep_blank_values=True).get(name)
        if values is not None and len(values) != 1:
            raise WorkspaceError(f"Give '{name}' only once.")
        return values[0] if values else None

    def export_request(self, slug: str) -> tuple[dict, dict]:
        """The saved layout and the invoice selection named in the address."""
        layout = find_layout(slug, self.query_value("layout") or "")
        selection = make_selection(self.query_value("invoices"), self.query_value("type"),
                                   self.query_value("from"), self.query_value("to"), self.query_value("include_drafts"))
        return layout, selection

    def read_body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            raise WorkspaceError("The file is too large (40 MB at most).")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw or b"{}")
        except json.JSONDecodeError as error:
            raise WorkspaceError("The request was not valid JSON.") from error
        if not isinstance(data, dict):
            raise WorkspaceError("The request must be a JSON object.")
        return data

    def guard(self, action):
        try:
            path = urlparse(self.path).path
            if (self.command == "GET" and path != "/api/rule-detection/status"
                    and (path.startswith("/api/") or path.startswith("/files/"))):
                values = parse_qs(urlparse(self.path).query).get("project")
                if path == "/api/state":
                    slugs = sorted(project["slug"] for project in list_projects())
                else:
                    try:
                        slugs = [existing_project(values[0]) if values and len(values) == 1 else selected_project()]
                    except WorkspaceError:
                        slugs = []
                # Keep readers from observing a partially applied deletion. Setup writers
                # take these locks in the same order.
                with SETUP_WRITE_LOCK, ExitStack() as locks:
                    for slug in slugs:
                        locks.enter_context(review_lock(slug))
                    action()
            else:
                action()
        except WorkspaceError as error:
            self.send_json({"error": str(error)}, HTTPStatus.BAD_REQUEST)
        except Exception as error:  # report unexpected failures to the page instead of hanging
            self.send_json({"error": f"Something went wrong: {error}"}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def scoped_project(self, *, required: bool = False) -> str:
        query = parse_qs(urlparse(self.path).query, keep_blank_values=True)
        values = query.get("project")
        if values is None and not required:
            return selected_project()
        if not values or len(values) != 1 or not values[0]:
            raise WorkspaceError("Select the project for this action and try again.")
        return existing_project(values[0])

    # -- routing -----------------------------------------------------------
    def do_GET(self):
        self.guard(self._get)

    def do_POST(self):
        self.guard(self._post)

    def do_PUT(self):
        self.guard(self._put)

    def _get(self):
        url = urlparse(self.path)
        path = unquote(url.path)
        query = parse_qs(url.query)
        if path in ("/", "/index.html"):
            return self.send_file(APP / "index.html")
        if path in ("/app.js", "/app.css", "/workspace.js", "/invoice-review.js", "/project-setup.js",
                    "/workspace-tools.js", "/workspace-exports.js", "/invoice-rules-status.js", "/export-layouts.js"):
            return self.send_file(APP / path.lstrip("/"))
        if path.startswith("/files/"):
            target = (ROOT / path[len("/files/"):]).resolve()
            if not target.is_relative_to(PROJECTS.resolve()):
                return self.send_json({"error": "Not allowed."}, HTTPStatus.FORBIDDEN)
            if "project" in query and not target.is_relative_to(project_dir(self.scoped_project()).resolve()):
                return self.send_json({"error": "File belongs to another project."}, HTTPStatus.FORBIDDEN)
            return self.send_file(target, download="download" in query)
        if path == "/api/state":
            try:
                current = selected_project()
            except WorkspaceError:
                current = None
            return self.send_json({"current": current,
                                   "projects": [project_summary(p["slug"]) for p in list_projects()]})
        if path == "/api/settings":
            return self.send_json({"settings": load_settings(), "claude_models": list(CLAUDE_MODELS),
                                   "efforts": list(EFFORTS)})
        invoice_export = "/api/export/invoice/"
        invoice_pdf_export = "/api/export/invoice-pdf/"
        slug = self.scoped_project(required=path.startswith((invoice_export, invoice_pdf_export)) or path in {
            "/api/rule-detection/status", "/api/delete/impact", "/api/export/feedback",
            "/api/export/feedback.json", "/api/feedback/summary"})
        if path == "/api/rule-detection/status":
            return self.send_json(detect_rules.status(slug))
        if path == "/api/delete/impact":
            kind, item_id = (query.get(key) or [None] for key in ("kind", "id"))
            if len(kind) != 1 or len(item_id) != 1:
                raise WorkspaceError("Choose one item to delete.")
            with SETUP_WRITE_LOCK:
                return self.send_json(deletion.impact(slug, kind[0], item_id[0]))
        if path == "/api/config":
            with SETUP_WRITE_LOCK:
                config = load_config(slug)
                if "inbox" in query:
                    config["pending_changes"] = pending_proposals(slug)
            config["guidelines"] = sorted(p.name for p in (project_dir(slug) / "guidelines").glob("*")
                                          if p.is_file() and not p.name.startswith("."))
            config["retired_ids"] = sorted(retired_ids(slug))
            config["export_keys"] = [{"key": key, "label": label} for key, label in EXPORT_KEYS.items()]
            config["standard_fields"] = STANDARD_FIELDS
            config["default_export_keys"] = DEFAULT_EXPORT_KEYS
            return self.send_json(config)
        if path == "/api/invoices":
            return self.send_json(invoice_list(slug))
        if path.startswith("/api/result/"):
            invoice_id = check_id(path.rsplit("/", 1)[1], "invoice")
            detail = result_store.detail_state(slug, invoice_id)
            result = detail["result"]
            candidate = detail.get("candidate")
            if candidate:
                candidate["marks"] = visible_marks(slug, candidate["result"])
                candidate["pages"], candidate["pages_error"] = page_images(slug, invoice_id, candidate["result"])
            pdf = detail.get("marked_pdf")
            url = file_url(pdf, slug, download=True) if pdf else None
            pages, pages_error = page_images(slug, invoice_id, result)
            return self.send_json({**detail, "marked_pdf": url, "marked_pdf_url": url,
                                   "pages": pages, "pages_error": pages_error,
                                   "marks": visible_marks(slug, result) if result else []})
        if path == "/api/proposals":
            rules = [r for r in load_config(slug)["rules"] if r.get("status") == "proposed"]
            return self.send_json({"changes": pending_proposals(slug), "rules": rules})
        if path == "/api/export/feedback":
            return self.send_json(feedback_summary(slug))
        if path.startswith(invoice_pdf_export) or (path.startswith(invoice_export) and path.endswith("/pdf")):
            from marks import draw
            invoice_path = (path.removeprefix(invoice_pdf_export) if path.startswith(invoice_pdf_export)
                            else path.removeprefix(invoice_export).removesuffix("/pdf"))
            invoice_id = check_id(invoice_path, "invoice")
            # A private folder per request: concurrent downloads must not share one file.
            with tempfile.TemporaryDirectory(prefix="invoice-pdf-") as folder:
                rendered = draw(slug, invoice_id, save_pages=False, out_dir=Path(folder))
                return self.send_file(ROOT / rendered["pdf"], download=True)
        if path.startswith(invoice_export):
            invoice_id = check_id(path.removeprefix(invoice_export), "invoice")
            detail = result_store.detail_state(slug, invoice_id)
            result = detail["result"]
            pdf = detail["marked_pdf"]
            target = (ROOT / pdf).resolve() if pdf else None
            has_marked_pdf = target is not None and target.is_relative_to(project_dir(slug).resolve()) and target.is_file()
            return self.send_json({
                "marked_pdf_url": file_url(target, slug, download=True) if has_marked_pdf else None,
                "confirmed_row": detail["confirmed_row"],
                "confirmed_row_tsv": spreadsheet_row(detail["confirmed_row"]) if detail["confirmed_row"] is not None else None,
                "register_row": spreadsheet_row(register_row(result, load_config(slug))) if detail["confirmed_row"] is not None else None,
                "results": invoice_results(slug, invoice_id, result) if result else None,
            })
        if path == "/api/export/rules.zip":
            data = export_rule_archive(slug)
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Disposition", f'attachment; filename="{slug}-rules.zip"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            log(slug, "staff", "rules exported", {"format": "zip"})
            return None
        if path == "/api/export/setup.json":
            data = json.dumps(export_setup(slug), ensure_ascii=False, indent=2).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="{slug}-setup.json"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            log(slug, "staff", "setup exported", {"format": "json"})
            return None
        if path == "/api/export/feedback.json":
            name, data = feedback.export(slug, "staff")
            self.send_bytes(data, "application/json; charset=utf-8", name)
            return None
        if path == "/api/feedback/summary":
            return self.send_json(feedback.summary(slug))
        if path == "/api/exports":
            return self.send_json({"layouts": load_layouts(slug), "sources": available_sources(load_config(slug)),
                                   "default": not layouts_path(slug).exists()})
        if path == "/api/exports/rows":
            layout, selection = self.export_request(slug)
            return self.send_json(preview(export_table(slug, layout, selection)))
        if path == "/api/exports/download":
            kind = self.query_value("format")
            if kind not in ("xlsx", "csv", "tsv", "tsv_rows_only"):
                raise WorkspaceError("Choose Excel or CSV.")
            layout, selection = self.export_request(slug)
            table = export_table(slug, layout, selection)
            if kind in ("tsv", "tsv_rows_only"):
                log(slug, "staff", "export downloaded", {"layout": layout["id"], "format": kind,
                    "rows": len(table["rows"]), "invoices": table["invoices"], "include_drafts": table["include_drafts"]})
                return self.send_bytes(to_tsv(table, header=kind == "tsv").encode("utf-8"),
                                       "text/tab-separated-values; charset=utf-8", "export.tsv")
            name = f"{slugify(layout['name'])}-{now_iso()[:10].replace('-', '')}.{kind}"
            if kind == "xlsx":
                self.send_bytes(to_xlsx(table, layout["name"]),
                                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", name)
            else:
                self.send_bytes(to_csv(table), "text/csv; charset=utf-8", name)
            log(slug, "staff", "export downloaded", {"layout": layout["id"], "format": kind, "rows": len(table["rows"]),
                                                     "invoices": table["invoices"], "include_drafts": table["include_drafts"]})
            return None
        if path == "/api/exports/layout-file":
            layout = find_layout(slug, self.query_value("layout") or "")
            data = json.dumps(layout_file(layout), ensure_ascii=False, indent=2).encode("utf-8")
            self.send_bytes(data, "application/json; charset=utf-8", f"{slugify(layout['name'])}-layout.json")
            log(slug, "staff", "export layout downloaded", {"layout": layout["id"]})
            return None
        if path == "/api/history":
            limit = int((query.get("limit") or ["200"])[0])
            return self.send_json(read_history(slug, max(1, min(limit, 1000))))
        return self.send_json({"error": "Not found."}, HTTPStatus.NOT_FOUND)

    def _post(self):
        path = unquote(urlparse(self.path).path)
        body = self.read_body()
        if path == "/api/rule-detection/start":
            return self.send_json(detect_rules.start(self.scoped_project(required=True)))
        if path == "/api/rule-detection/dismiss":
            return self.send_json(detect_rules.dismiss_failure(self.scoped_project(required=True)))
        if path == "/api/project/switch":
            set_current_project(check_id(str(body.get("slug", "")), "project"))
            log(body["slug"], "staff", "project selected", {})
            return self.send_json({"current": body["slug"]})
        if path == "/api/project/create":
            name = str(body.get("name", "")).strip()
            if not name:
                raise WorkspaceError("Give the project a name.")
            copy_from = body.get("copy_rules_from") or None
            slug = create(name, check_id(copy_from, "project") if copy_from else None, body.get("notes"),
                          template=body.get("template") is True,
                          require_guidelines=body.get("require_guidelines") is True)
            set_current_project(slug)
            return self.send_json({"current": slug})
        if path == "/api/project/import":
            name = str(body.get("name", "")).strip()
            if not name:
                raise WorkspaceError("Give the project a name.")
            slug = import_setup(name, body.get("setup"), body.get("notes"),
                                require_guidelines=body.get("require_guidelines") is True)
            set_current_project(slug)
            return self.send_json({"current": slug})
        slug = self.scoped_project(required=True)
        if path == "/api/delete":
            with SETUP_WRITE_LOCK:
                return self.send_json(deletion.delete(slug, body.get("kind"), body.get("id"),
                                                      expected=body.get("expected"), confirmed=body.get("confirmed"),
                                                      who=body.get("by") or "staff"))
        if path == "/api/inbox/decide":
            with SETUP_WRITE_LOCK, review_lock(slug):
                decisions = decide_inbox(slug, body)
            return self.send_json(decisions)
        if path.startswith("/api/proposals/"):
            proposal_id = path.rsplit("/", 1)[1]
            with SETUP_WRITE_LOCK, review_lock(slug):
                decided = decide_proposal(slug, proposal_id, bool(body.get("approve")), body.get("by") or "staff")
            return self.send_json(decided)
        if path.startswith("/api/rules/") and path.endswith("/status"):
            with SETUP_WRITE_LOCK, review_lock(slug):
                decided = set_rule_status(slug, path[len("/api/rules/"):-len("/status")], str(body.get("status", "")),
                                          body.get("by") or "staff", body.get("expected"))
            return self.send_json(decided)
        if path == "/api/exports/rows":
            with SETUP_WRITE_LOCK, review_lock(slug):
                layout = checked_export_layout(slug, body)
                table = preview(export_table(slug, layout, body.get("selection", {})))
            return self.send_json(table)
        if path == "/api/exports/download":
            kind = body.get("format")
            if kind not in ("xlsx", "csv", "tsv", "tsv_rows_only"):
                raise WorkspaceError("Choose Excel or CSV.")
            with SETUP_WRITE_LOCK, review_lock(slug):
                layout = checked_export_layout(slug, body)
                table = export_table(slug, layout, body.get("selection", {}))
                apply_export_edits(table, body.get("original"), body.get("rows"), body.get("row_ids"), body.get("layout_signature"))
            if kind in ("tsv", "tsv_rows_only"):
                log(slug, "staff", "export downloaded", {"layout": layout["id"], "format": kind,
                    "rows": len(table["rows"]), "invoices": table["invoices"], "include_drafts": table["include_drafts"]})
                return self.send_bytes(to_tsv(table, header=kind == "tsv").encode("utf-8"),
                                       "text/tab-separated-values; charset=utf-8", "export.tsv")
            name = f"{slugify(layout['name'])}-{now_iso()[:10].replace('-', '')}.{kind}"
            data = to_xlsx(table, layout["name"]) if kind == "xlsx" else to_csv(table)
            mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" if kind == "xlsx" else "text/csv; charset=utf-8"
            self.send_bytes(data, mime, name)
            log(slug, "staff", "export downloaded", {"layout": layout["id"], "format": kind,
                                                       "rows": len(table["rows"]), "invoices": table["invoices"],
                                                       "include_drafts": table["include_drafts"]})
            return None
        if path == "/api/exports/import":
            return self.send_json(read_layout_file(body.get("file"), load_layouts(slug), load_config(slug)))
        if path == "/api/export/setup.xlsx":
            report = build_setup(slug)
            return self.send_json({"report": report, "url": file_url(report, slug, download=True)})
        if path == "/api/invoices/upload":
            folder = project_dir(slug) / "invoices"
            with review_lock(slug):
                upload = save_upload(folder, body, INVOICE_SUFFIXES, slug)
                log(slug, "staff", "invoice added", upload)
            return self.send_json(upload)
        if path == "/api/guidelines/upload":
            with review_lock(slug):
                upload = save_upload(project_dir(slug) / "guidelines", body, GUIDELINE_SUFFIXES)
                (project_dir(slug) / ".guidelines-required").unlink(missing_ok=True)
                log(slug, "staff", "guideline added", {"file": upload["stored_file"]})
            return self.send_json({"file": upload["stored_file"]})
        if path.startswith("/api/result/") and path.endswith("/review"):
            invoice_id = check_id(path.split("/")[3], "invoice")
            return self.send_json({"result": result_store.save_review(slug, invoice_id, body)})
        if path.startswith("/api/result/") and path.endswith("/lines-preview"):
            invoice_id = check_id(path.split("/")[3], "invoice")
            return self.send_json(result_store.preview_lines(slug, invoice_id, body))
        if path.startswith("/api/result/") and path.endswith("/accept-recheck"):
            invoice_id = check_id(path.split("/")[3], "invoice")
            return self.send_json({"result": result_store.accept_recheck(slug, invoice_id, body)})
        if path.startswith("/api/result/") and path.endswith("/discard-candidate"):
            invoice_id = check_id(path.split("/")[3], "invoice")
            return self.send_json({"result": result_store.discard_candidate(slug, invoice_id, body)})
        if path == "/api/report":
            report = build_report(slug, who="staff")
            return self.send_json({"report": report, "url": file_url(report, slug, download=True)})
        return self.send_json({"error": "Not found."}, HTTPStatus.NOT_FOUND)

    def _put(self):
        path = unquote(urlparse(self.path).path)
        if path == "/api/settings":
            return self.send_json(save_settings(self.read_body()))
        slug = self.scoped_project(required=True)
        if path == "/api/exports":
            body = self.read_body()
            with SETUP_WRITE_LOCK, review_lock(slug):
                if "expected" in body and body["expected"] != load_layouts(slug):
                    raise WorkspaceError("The export layouts changed elsewhere. Discard and reload before saving again.")
                return self.send_json({"changes": save_layouts(slug, body.get("value"), body.get("by") or "staff")})
        if not path.startswith("/api/config/"):
            return self.send_json({"error": "Not found."}, HTTPStatus.NOT_FOUND)
        part = path.rsplit("/", 1)[1]
        if part not in CONFIG_PARTS:
            raise WorkspaceError(f"Unknown part '{part}'.")
        filename, kind = CONFIG_PARTS[part]
        body = self.read_body()
        value = body.get("value")
        if not isinstance(value, kind):
            raise WorkspaceError(f"Expected a {'list' if kind is list else 'set of values'} for {part}.")
        if kind is list:
            ids = [item.get("id") for item in value if isinstance(item, dict)]
            if len(ids) != len(value) or any(not i for i in ids) or len(set(ids)) != len(ids):
                raise WorkspaceError("Every item needs its own id.")
        if part == "project" and not isinstance(value.get("notes", ""), str):
            raise WorkspaceError("Project information must be text.")
        if part == "project":
            value = normalize_project(value)
        if part == "fields":
            validate_fields(value)
        file = project_dir(slug) / filename
        with SETUP_WRITE_LOCK, review_lock(slug):
            before = load_json(file, [] if kind is list else {})
            if "expected" in body and before != body["expected"]:
                raise WorkspaceError("Someone changed this setup. Reopen Project setup to review the latest version.")
            old_ids = {i.get("id") for i in before if isinstance(i, dict)} if kind is list else set()
            if kind is list and old_ids - set(ids):
                raise WorkspaceError("Saving can't remove items. Use Delete on the item instead.")
            if kind is list and (set(ids) - old_ids) & retired_ids(slug):
                raise WorkspaceError("A deleted item used the same name before. Reload the page and add it again.")
            if part == "rules":
                previous = {item["id"]: item for item in before}
                for item in value:
                    old = previous.get(item["id"], {})
                    changed = {key: item[key] for key in item if item.get(key) != old.get(key)}
                    validate_edited_check(slug, item, changed)
            save_json(file, value)
            changes = describe_changes(before, value)
            if changes["changed"]:
                log(slug, body.get("by") or "staff", f"{part.replace('_', ' ')} edited", changes)
        return self.send_json({"saved": part, "changes": len(changes["changed"])})


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8790)
    parser.add_argument("--open-browser", action="store_true", help="Open the page in your default browser.")
    args = parser.parse_args()
    url = f"http://localhost:{args.port}"
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    except OSError as error:
        if error.errno == errno.EADDRINUSE:
            try:
                with urlopen(url + "/api/state", timeout=2) as response:
                    is_workspace = (response.headers.get("Server", "").startswith(Handler.server_version)
                                    and "projects" in json.load(response))
            except (URLError, ValueError, OSError):
                is_workspace = False
            if not is_workspace:
                print(f"Another application is using port {args.port}.", file=sys.stderr)
                return 1
            if args.open_browser:
                webbrowser.open(url)
            print(f"The workspace is already running at {url}")
            return 0
        raise
    if args.open_browser:
        webbrowser.open(url)
    print(f"Invoice workspace running at {url}  (stop with Ctrl+C)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
