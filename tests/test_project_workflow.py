"""Cross-project workflows run against a disposable local server and generated pages."""

import base64
import hashlib
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import sys
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from PIL import Image
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "app")]

import common
import guidelines
import expenses
import project
import results
import server


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.delenv("INVOICE_PROJECT", raising=False)
    monkeypatch.setattr(common, "ROOT", tmp_path)
    monkeypatch.setattr(common, "PROJECTS", tmp_path / "projects")
    monkeypatch.setattr(common, "WORKSPACE_FILE", tmp_path / "workspace.json")
    monkeypatch.setattr(server, "ROOT", tmp_path)
    monkeypatch.setattr(server, "PROJECTS", common.PROJECTS)
    return tmp_path


@pytest.fixture
def api(workspace):
    http = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()

    class TokenParser(HTMLParser):
        token = None

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag == "meta" and attrs.get("name") == "workspace-token":
                self.token = attrs.get("content")

    origin = f"http://127.0.0.1:{http.server_port}"
    parser = TokenParser()

    def call(path, data=None, method=None):
        raw = json.dumps(data).encode() if data is not None else None
        request = Request(f"{origin}{path}", data=raw, method=method,
                          headers={"Content-Type": "application/json", "Origin": origin,
                                   "X-Workspace-Token": parser.token})
        with urlopen(request, timeout=5) as response:
            if response.headers.get_content_type() == "application/json":
                return json.load(response)
            return response.read()

    try:
        with urlopen(origin + "/", timeout=5) as response:
            parser.feed(response.read().decode("utf-8"))
        assert parser.token, "The workspace page must supply a session token"
        yield call
    finally:
        http.shutdown()
        thread.join(timeout=3)
        http.server_close()


def image_upload(name, fmt="PNG"):
    buf = BytesIO()
    Image.new("RGB", (90, 120), "white").save(buf, fmt)
    return {"name": name, "data": base64.b64encode(buf.getvalue()).decode()}


def test_project_documents_report_readability_and_are_scoped(api, workspace):
    api("/api/project/create", {"name": "First"})
    api("/api/project/create", {"name": "Second"})
    stream = b"BT /F1 12 Tf 10 50 Td (Invoices need a date) Tj ET"
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
               b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream"]
    text_pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, obj in enumerate(objects, 1):
        offsets.append(len(text_pdf))
        text_pdf.extend(f"{number} 0 obj\n".encode() + obj + b"\nendobj\n")
    start = len(text_pdf)
    text_pdf.extend(b"xref\n0 6\n0000000000 65535 f \n")
    text_pdf.extend(b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets))
    text_pdf.extend(f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{start}\n%%EOF".encode())
    def upload(name, data):
        return api("/api/guidelines/upload?project=first", {
            "name": name, "data": base64.b64encode(data).decode()})
    assert upload("source.pdf", text_pdf)["analysis"] == "analyzed"
    assert upload("notes.txt", b"Dates are required")["analysis"] == "analyzed"
    digests = {"source.pdf": hashlib.sha256(text_pdf).hexdigest(), "notes.txt": hashlib.sha256(b"Dates are required").hexdigest()}
    common.save_json(workspace / "projects/first/work/rule-detection.json", {"status": "completed", "count": 0, "analyzed_digests": digests})
    assert api("/api/rule-detection/status?project=first")["pending_files"] == []
    upload("update.txt", b"New context")
    assert api("/api/rule-detection/status?project=first")["pending_files"] == ["update.txt"]
    assert api("/api/guidelines/upload?project=first", image_upload("scan.pdf", "PDF"))["analysis"] == "stored_only"
    assert api("/api/rule-detection/status?project=first")["excluded_files"] == ["scan.pdf"]
    assert api("/api/rule-detection/status?project=second")["excluded_files"] == []
    with pytest.raises(HTTPError):
        upload("script.exe", b"not allowed")
    assert sorted(p.name for p in (workspace / "projects/first/guidelines").iterdir() if p.is_file()) == ["notes.txt", "scan.pdf", "source.pdf", "update.txt"]
    assert not list((workspace / "projects/second/guidelines").glob("*"))
    common.save_json(workspace / "projects/first/work/rule-detection.json", {"status": "completed", "count": 0, "excluded_files": ["scan.pdf"]})
    (workspace / "projects/first/guidelines/scan.pdf").write_bytes(text_pdf)
    assert api("/api/rule-detection/status?project=first")["excluded_files"] == ["scan.pdf"]
    (workspace / "projects/first/guidelines/scan.pdf").unlink()
    assert api("/api/rule-detection/status?project=first")["excluded_files"] == []


def test_document_based_setup_proposal_waits_for_review(api, workspace):
    import proposals

    api("/api/project/create", {"name": "Proposal"})
    rule = {"id": "R1", "name": "Receipt", "type_id": "ALL", "check": "visual", "status": "confirmed"}
    api("/api/config/rules?project=proposal", {"value": [rule]}, method="PUT")
    project_dir = workspace / "projects/proposal"
    before_rules = (project_dir / "rules.json").read_bytes()
    before_project = (project_dir / "project.json").read_bytes()
    api("/api/guidelines/upload?project=proposal", {
        "name": "request.txt", "data": base64.b64encode(b"Show the complete receipt.").decode()})
    ids = proposals.propose("proposal", [{"kind": "rule", "target": "R1",
        "changes": {"description": "Check the complete receipt."},
        "reason": "Requested in request.txt, page 1.", "evidence": []}])
    assert ids and len(api("/api/proposals?project=proposal")["changes"]) == 1
    assert (project_dir / "rules.json").read_bytes() == before_rules
    assert (project_dir / "project.json").read_bytes() == before_project


def test_document_inspection_cache_reuses_poll_and_invalidates_changed_files(api, workspace, monkeypatch):
    api("/api/project/create", {"name": "Cache"})
    path = workspace / "projects/cache/guidelines/source.pdf"
    path.write_bytes(b"old")
    reads = []
    def read_text(slug, name, pages):
        reads.append(name)
        return [{"page": 1, "text": "Readable"}]
    monkeypatch.setattr(guidelines, "read_text", read_text)
    first = guidelines.inspect_document("cache", "source.pdf")
    assert guidelines.inspect_document("cache", "source.pdf") == first
    assert reads == ["source.pdf"]
    original = path.stat()
    path.write_bytes(b"new")
    os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns))
    second = guidelines.inspect_document("cache", "source.pdf")
    assert second["digest"] != first["digest"]
    assert len(reads) == 2
    replacement = path.with_suffix(".tmp")
    replacement.write_bytes(b"new")
    os.utime(replacement, ns=(original.st_atime_ns, original.st_mtime_ns))
    os.replace(replacement, path)
    assert guidelines.inspect_document("cache", "source.pdf") == second
    assert len(reads) == 3
    path.write_bytes(b"first")
    def changing_text(slug, name, pages):
        reads.append(name)
        if path.read_bytes() == b"first":
            path.write_bytes(b"second")
        return [{"page": 1, "text": "Readable"}]
    monkeypatch.setattr(guidelines, "read_text", changing_text)
    stable = guidelines.inspect_document("cache", "source.pdf")
    assert stable["digest"] == hashlib.sha256(b"second").hexdigest()
    assert len(reads) == 5
    api("/api/rule-detection/status?project=cache")
    api("/api/rule-detection/status?project=cache")
    assert len(reads) == 5


def test_large_project_poll_does_not_evict_every_cached_document(api, workspace, monkeypatch):
    api("/api/project/create", {"name": "Large"})
    folder = workspace / "projects/large/guidelines"
    for index in range(257):
        (folder / f"document-{index:03}.pdf").write_bytes(b"synthetic")
    guidelines._inspection_cache.clear()
    reads = []
    def read_text(slug, name, pages):
        reads.append(name)
        return [{"page": 1, "text": "Readable"}]
    monkeypatch.setattr(guidelines, "read_text", read_text)
    first = api("/api/rule-detection/status?project=large")
    assert len(reads) == 256
    assert first["uninspected_files"] == ["document-256.pdf"]
    second = api("/api/rule-detection/status?project=large")
    assert len(reads) == 256
    assert second["uninspected_files"] == ["document-256.pdf"]
    (folder / "document-000.pdf").unlink()
    third = api("/api/rule-detection/status?project=large")
    assert len(reads) == 257
    assert third["uninspected_files"] == []
    api("/api/rule-detection/status?project=large")
    assert len(reads) == 257

def complete_reading(slug, fields=None):
    fields = {name: (value | {"unmarked_reason": "Synthetic reading"}
                     if value.get("status") in {"found", "uncertain"} and not value.get("box") else value)
              for name, value in (fields or {}).items()}
    for field in expenses.active_fields(common.load_config(slug), "INVOICE"):
        fields.setdefault(field["name"], {"value": None, "status": "not_found"})
    return {"type_id": "INVOICE", "fields": fields}


def test_new_project_guideline_requirement_survives_reload_and_upload(api, workspace):
    api("/api/project/create", {"name": "Needs guidelines", "require_guidelines": True})
    api("/api/project/create", {"name": "Existing"})

    def states():
        return {p["slug"]: p["guidelines_required"] for p in api("/api/state")["projects"]}

    assert states() == {"needs-guidelines": True, "existing": False}
    api("/api/project/switch", {"slug": "needs-guidelines"})
    with pytest.raises(HTTPError, match="400"):
        api("/api/guidelines/upload?project=needs-guidelines", {"name": "invalid.txt", "data": ""})
    assert states()["needs-guidelines"] is True

    api("/api/guidelines/upload?project=needs-guidelines", {
        "name": "rules.txt", "data": base64.b64encode(b"Guideline text").decode(),
    })
    assert states()["needs-guidelines"] is False
    assert not (workspace / "projects/needs-guidelines/.guidelines-required").exists()


def test_import_and_interrupted_upload_recover_guideline_requirement(api, workspace):
    setup = {"format": project.SETUP_FORMAT, "rules": []}
    api("/api/project/import", {"name": "Imported", "setup": setup, "require_guidelines": True})
    marker = workspace / "projects/imported/.guidelines-required"
    assert marker.exists()
    assert api("/api/state")["projects"][0]["guidelines_required"] is True

    # Simulate a process stopping after the file was published but before it
    # cleared the marker. Reading state recovers without requiring a reupload.
    (workspace / "projects/imported/guidelines/rules.txt").write_text("Guideline text")
    assert api("/api/state")["projects"][0]["guidelines_required"] is False
    assert not marker.exists()


def test_incomplete_website_project_blocks_check_until_guideline_added(api):
    api("/api/project/create", {"name": "Needs guidelines", "require_guidelines": True})
    api("/api/invoices/upload?project=needs-guidelines", image_upload("receipt.png"))
    draft = complete_reading("needs-guidelines")
    for action in (
        lambda: results.inspect("needs-guidelines", "receipt"),
        lambda: results.save("needs-guidelines", "receipt", draft),
        lambda: results.save("needs-guidelines", "receipt", draft, dry_run=True),
        lambda: results.recalculate("needs-guidelines", "receipt"),
    ):
        with pytest.raises(common.WorkspaceError, match="Add the funder guidelines"):
            action()
    assert not common.result_path("needs-guidelines", "receipt").exists()

    api("/api/guidelines/upload?project=needs-guidelines", {
        "name": "rules.txt", "data": base64.b64encode(b"Guideline text").decode(),
    })
    assert results.inspect("needs-guidelines", "receipt")["revision"] is None
    results.save("needs-guidelines", "receipt", draft)
    assert results.detail_state("needs-guidelines", "receipt")["result"]


def test_guideline_requirement_is_rechecked_before_save(api):
    api("/api/project/create", {"name": "Alpha"})
    api("/api/invoices/upload?project=alpha", image_upload("receipt.png"))
    inspected = results.inspect("alpha", "receipt")
    (common.project_dir("alpha") / ".guidelines-required").touch()
    with pytest.raises(common.WorkspaceError, match="Add the funder guidelines"):
        results.save("alpha", "receipt", {"type_id": "INVOICE", "fields": {}},
                     source_digest=inspected["source_digest"], config_digest=inspected["config_digest"])
    assert not common.result_path("alpha", "receipt").exists()


def test_result_view_uses_separate_page_sets_for_recheck(api):
    api("/api/project/create", {"name": "Alpha"})
    api("/api/invoices/upload?project=alpha", image_upload("Receipt.png"))
    draft = complete_reading("alpha")
    results.save("alpha", "receipt", draft)
    before = api("/api/result/receipt?project=alpha")
    results.save_review("alpha", "receipt", {"revision": before["revision"], "status": "confirmed"})
    confirmed = api("/api/result/receipt?project=alpha")
    source = common.project_dir("alpha") / "invoices" / "receipt.png"
    Image.new("RGB", (90, 120), "red").save(source)
    results.save("alpha", "receipt", draft, intent="recheck", expected_revision=confirmed["revision"])
    detail = api("/api/result/receipt?project=alpha")
    assert detail["pages"] == confirmed["pages"]
    assert detail["candidate"]["pages"] != detail["pages"]
    assert Image.open(BytesIO(api(detail["pages"][0]))).getpixel((0, 0)) == (255, 255, 255)
    assert Image.open(BytesIO(api(detail["candidate"]["pages"][0]))).getpixel((0, 0)) == (255, 0, 0)


def test_review_targets_project_screen_was_opened_in(api):
    for slug in ("alpha", "beta"):
        api("/api/project/create", {"name": slug})
        config = api(f"/api/config?project={slug}")
        assert config["invoice_types"] and config["fields"] and config["rules"] == []
        api(f"/api/invoices/upload?project={slug}", image_upload("Receipt.png"))
        results.save(slug, "receipt", complete_reading(slug, {"total_amount": {"value": "15", "status": "found"}}))
    api("/api/project/switch", {"slug": "alpha"})
    detail = api("/api/result/receipt?project=alpha")
    api("/api/project/switch", {"slug": "beta"})
    body = {"status": "confirmed", "fields": {"total_amount": "18"}, "revision": detail["revision"]}
    with pytest.raises(HTTPError, match="400"):
        api("/api/result/receipt/review", body)
    api("/api/result/receipt/review?project=alpha", body)
    approved = api("/api/result/receipt?project=alpha")
    assert approved["result"]["review"]["fields"] == {"total_amount": "18"}
    assert not api("/api/result/receipt?project=beta")["result"].get("review")
    assert api(approved["marked_pdf_url"], {}, method="POST").startswith(b"%PDF")
    with pytest.raises(HTTPError, match="403"):
        api(approved["marked_pdf_url"].replace("project=alpha", "project=beta"), {}, method="POST")
    alpha = api("/api/export/invoice/receipt?project=alpha")
    beta = api("/api/export/invoice/receipt?project=beta")
    assert alpha["confirmed_row"] == approved["confirmed_row"]
    assert alpha["marked_pdf_url"] == approved["marked_pdf_url"]
    assert alpha["results"]["fields"][0]["value"] == "18"
    assert beta["confirmed_row"] is None
    assert beta["results"]["fields"][0]["value"] == "15"
    assert beta["results"]["review_status"] is None
    assert beta["results"]["rules_checked"] == 0 and beta["results"]["findings"] == []
    with pytest.raises(HTTPError, match="400"):
        api("/api/export/invoice/receipt")


def test_downloaded_pdf_reflects_current_coverage_without_replacing_confirmed_artifact(api, workspace, monkeypatch):
    import invoice_pdf
    api('/api/project/create', {'name': 'PDF coverage'})
    slug = 'pdf-coverage'
    api(f'/api/invoices/upload?project={slug}', image_upload('Receipt.png'))
    results.save(slug, 'receipt', complete_reading(slug))
    result_path = common.result_path(slug, 'receipt')
    before_result = result_path.read_bytes()
    detail = api(f'/api/export/invoice/receipt?project={slug}')
    saved = Path(results.detail_state(slug, 'receipt')['marked_pdf'])
    if not saved.is_absolute():
        saved = workspace / saved
    before_pdf = saved.read_bytes()
    captured = []
    original = invoice_pdf.create_invoice_pdf
    def capture(result, items, images, target):
        captured.append(result)
        return original(result, items, images, target)
    monkeypatch.setattr(invoice_pdf, 'create_invoice_pdf', capture)
    assert api(detail['marked_pdf_url'], {}, method='POST').startswith(b'%PDF')
    assert captured[-1]['coverage']['state'] == 'complete'
    fields_path = common.project_dir(slug) / 'fields.json'
    fields = common.load_json(fields_path)
    fields.append({'id': 'NEW', 'type_id': 'INVOICE', 'name': 'extra', 'label': 'Extra'})
    common.save_json(fields_path, fields)
    rules_path = common.project_dir(slug) / 'rules.json'
    rules = common.load_json(rules_path)
    rules.append({'id': 'RNEW', 'type_id': 'INVOICE', 'name': 'New rule', 'status': 'confirmed',
                  'check': 'visual', 'severity': 'error'})
    common.save_json(rules_path, rules)
    assert api(detail['marked_pdf_url'], {}, method='POST').startswith(b'%PDF')
    assert captured[-1]['coverage']['state'] == 'incomplete'
    assert 'extra' in captured[-1]['coverage']['unchecked_fields']
    assert captured[-1]['status'] == 'needs a look'
    assert captured[-1]['current_rule_count'] == 1
    assert api(f'/api/export/invoice/receipt?project={slug}')['results']['has_applicable_rules'] is True
    assert result_path.read_bytes() == before_result
    assert saved.read_bytes() == before_pdf


def test_historical_pdf_remains_available_when_source_is_missing(api):
    api('/api/project/create', {'name': 'PDF fallback'})
    slug = 'pdf-fallback'
    api(f'/api/invoices/upload?project={slug}', image_upload('Receipt.png'))
    results.save(slug, 'receipt', complete_reading(slug))
    export = api(f'/api/export/invoice/receipt?project={slug}')
    original_pdf = api(export['historical_marked_pdf_url'])
    (common.project_dir(slug) / 'invoices' / 'receipt.png').unlink()
    with pytest.raises(HTTPError, match='400') as error:
        api(export['marked_pdf_url'], {}, method='POST')
    assert 'Cannot create an up-to-date PDF' in json.load(error.value)['error']
    assert api(export['historical_marked_pdf_url']) == original_pdf


def test_missing_source_is_discoverable_and_historical_pdf_can_be_downloaded_in_browser(api):
    playwright = pytest.importorskip('playwright.sync_api')
    api('/api/project/create', {'name': 'PDF recovery'})
    slug = 'pdf-recovery'
    api(f'/api/invoices/upload?project={slug}', image_upload('Receipt.png'))
    results.save(slug, 'receipt', complete_reading(slug))
    before = results.detail_state(slug, 'receipt')
    results.save_review(slug, 'receipt', {'status': 'confirmed', 'revision': before['revision']})
    confirmed = results.detail_state(slug, 'receipt')
    results.save(slug, 'receipt', complete_reading(slug, {'total_amount': {'value': '12', 'status': 'found'}}),
                 intent='recheck', expected_revision=confirmed['revision'])
    saved_result = common.result_path(slug, 'receipt').read_bytes()
    historical = api(f'/api/export/invoice/receipt?project={slug}')['historical_marked_pdf_url']
    original_pdf = api(historical)
    (common.project_dir(slug) / 'invoices' / 'receipt.png').unlink()
    rows = api(f'/api/invoices?project={slug}')
    assert len(rows) == 1 and rows[0]['source_missing'] is True
    http = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    try:
        with playwright.sync_playwright() as browser_api:
            try:
                browser = browser_api.chromium.launch()
            except playwright.Error as error:
                if "Executable doesn't exist" in str(error):
                    pytest.skip('Playwright Chromium is not installed')
                raise
            page = browser.new_page(accept_downloads=True)
            page.add_init_script("localStorage.setItem('workspace-language', 'en')")
            page.goto(f'http://127.0.0.1:{http.server_port}/', wait_until='networkidle')
            page.get_by_text('Original invoice missing; saved result available').click()
            page.get_by_text('The original invoice is missing.', exact=False).wait_for()
            page.get_by_text('Recheck awaiting review').wait_for()
            page.get_by_text('Inspect pending evidence and explanations').click()
            page.get_by_text('Restore the original invoice before accepting', exact=False).wait_for()
            assert page.get_by_role('button', name='Accept and confirm').count() == 0
            assert page.get_by_role('button', name='Discard pending change').count() == 0
            assert page.get_by_role('button', name='Continue draft').count() == 0
            assert page.get_by_role('button', name='Confirm review').count() == 0
            page.get_by_role('button', name='Expense allocation', exact=True).click()
            assert page.get_by_role('button', name='Add line', exact=True).is_disabled()
            page.locator('#invoice-detail').get_by_role('button', name='Export').click()
            page.get_by_text('This previous PDF is historical', exact=False).wait_for()
            with page.expect_download() as downloaded:
                page.get_by_role('link', name='Download previous PDF').click()
            assert Path(downloaded.value.path()).read_bytes() == original_pdf
            page.reload(wait_until='networkidle')
            page.get_by_text('Original invoice missing; saved result available').wait_for()
            assert common.result_path(slug, 'receipt').read_bytes() == saved_result
            browser.close()
    finally:
        http.shutdown()
        thread.join(timeout=3)
        http.server_close()


def test_invoice_export_publishes_effective_findings_and_saved_values(api):
    api("/api/project/create", {"name": "Alpha"})
    common.save_json(common.project_dir("alpha") / "rules.json", [
        {"id": "R1", "name": "Supplier present", "type_id": "INVOICE", "status": "confirmed",
         "check": "required", "field": "supplier"},
    ])
    api("/api/invoices/upload?project=alpha", image_upload("Receipt.png"))
    initial = complete_reading("alpha", {"supplier": {"value": "Original", "status": "found"}})
    results.save("alpha", "receipt", initial)
    review_url = "/api/result/receipt/review?project=alpha"
    export_url = "/api/export/invoice/receipt?project=alpha"
    value = 'Supplier, "A"\nSecond line'
    reason = 'Needs "proof", which is missing.\nAsk the supplier.'
    review = {"fields": {"supplier": value}, "rules": {"R1": "failed"}, "rule_reasons": {"R1": reason},
              "revision": results.detail_state("alpha", "receipt")["revision"]}
    api(review_url, review | {"status": "draft"})
    draft = api(export_url)
    assert draft["confirmed_row"] is None
    assert draft["results"]["review_status"] == "draft"
    assert draft["results"]["findings"] == [{"id": "R1", "name": "Supplier present", "outcome": "failed", "reason": reason}]
    assert next(f for f in draft["results"]["fields"] if f["id"] == "supplier") == {
        "id": "supplier", "name": "Supplier", "value": value, "status": "found", "corrected": True}

    api(review_url, review | {"status": "confirmed", "revision": results.detail_state("alpha", "receipt")["revision"]})
    confirmed = api(export_url)
    assert confirmed["results"]["review_status"] == "confirmed"
    assert results.save("alpha", "receipt", initial, intent="recheck",
                        expected_revision=results.detail_state("alpha", "receipt")["revision"])["staged"]
    assert api(export_url) == confirmed


def test_uploads_preserve_display_names_and_distinct_ids(api):
    api("/api/project/create", {"name": "A"})
    payloads = [image_upload("Quarterly Receipt.PNG"), image_upload("Quarterly Receipt.JPG", "JPEG"),
                image_upload("Quarterly Receipt.PNG")]
    with ThreadPoolExecutor(max_workers=3) as pool:
        saved = list(pool.map(lambda upload: api("/api/invoices/upload?project=a", upload), payloads))
    ids = {row["id"] for row in saved}
    assert len(ids) == 3
    rows = api("/api/invoices?project=a")
    assert {row["id"] for row in rows} == ids
    assert sorted(row["file"] for row in rows) == sorted(item["name"] for item in payloads)
    for row in saved:
        assert common.invoice_path("a", row["id"]).suffix.lower() == Path(row["file"]).suffix.lower()


def test_legacy_same_stem_uses_evidence_in_saved_result(workspace):
    slug = project.create("Example", None)
    base = common.project_dir(slug)
    folder, records = base / "invoices", base / "results"
    (folder / "receipt.jpg").write_bytes(b"jpeg")
    (folder / "receipt.png").write_bytes(b"png")
    common.save_json(records / "receipt.json", {"file": "receipt.jpg"})
    files = common.invoice_files(slug)
    assert files["receipt"].name == "receipt.jpg"
    other_id = next(key for key, value in files.items() if value.name.endswith(".png"))
    assert common.invoice_path(slug, other_id) == folder / "receipt.png"


def test_environment_pin_wins_over_selection_and_bad_pin_fails(workspace, monkeypatch):
    project.create("A", None)
    project.create("B", None)
    common.set_current_project("b")
    monkeypatch.setenv("INVOICE_PROJECT", "a")
    assert common.current_project() == "a" and common.selected_project() == "b"
    monkeypatch.setenv("INVOICE_PROJECT", "missing")
    with pytest.raises(common.WorkspaceError, match="no project"):
        common.current_project()


def test_failed_setup_preparation_leaves_project_name_available(workspace):
    with pytest.raises(common.WorkspaceError, match="no project"):
        project.create("New desk", "missing-source")
    assert not (common.PROJECTS / "new-desk").exists()
    with pytest.raises(common.WorkspaceError, match="own id"):
        project.import_setup("New desk", {"format": project.SETUP_FORMAT, "rules": [{"id": "r"}, {"id": "r"}]})
    slug = project.create("New desk", None)
    assert common.load_config(slug)["fields"]


def test_invalid_desktop_config_preserves_local_preference_file(workspace, monkeypatch):
    import sync_skills

    config = workspace / "config.toml"
    config.write_text("unclosed = [")
    local = workspace / "assistant-settings.local.json"
    monkeypatch.setattr(sync_skills, "CODEX_CONFIG", config)
    monkeypatch.setattr(sync_skills, "SETTINGS_FILE", local)
    monkeypatch.setattr(server, "SETTINGS_FILE", local)
    with pytest.raises(ValueError):
        server.save_settings({"value": {"codex": {"effort": "high"}}})
    assert not local.exists()
    assert config.read_text() == "unclosed = ["


def test_setup_inbox_uses_stored_status_and_preserves_decisions(api):
    import proposals

    rules = [{"id": rid, "name": rid, "type_id": "ALL", "check": "visual", "status": status, **extra}
             for rid, status, extra in [
                 ("Legacy", "proposed", {}), ("Assistant", "proposed", {"proposed_by": "assistant"}),
                 ("Manual", "proposed", {"proposed_by": "staff"}), ("Active", "confirmed", {}),
                 ("Declined", "rejected", {})]]
    api("/api/project/import", {"name": "Alpha", "setup": {"format": project.SETUP_FORMAT, "rules": rules}})
    api("/api/project/create", {"name": "Beta", "copy_rules_from": "alpha"})
    change, = proposals.propose("alpha", [{"kind": "rule", "target": "Active",
                                           "changes": {"description": "Check the date."}, "reason": "Clarify timing."}])

    def pending(slug):
        data = api(f"/api/proposals?project={slug}")
        return {r["id"] for r in data["rules"]}, {c["id"] for c in data["changes"]}

    assert pending("alpha") == ({"Legacy", "Assistant", "Manual"}, {change})
    assert pending("beta") == ({"Legacy", "Assistant", "Manual", "Active"}, set())
    setup = api("/api/config?inbox=1&project=alpha")
    assert setup["pending_changes"][0]["id"] == change
    assert "description" not in setup["rules"][3]
    for rule, status in zip(rules[:3], ("confirmed", "rejected", "rejected")):
        api(f"/api/rules/{rule['id']}/status?project=alpha", {"status": status, "expected": rule})
    # A second open page cannot reverse a decision or overwrite it from an old editor.
    with pytest.raises(HTTPError, match="400"):
        api("/api/rules/Legacy/status?project=alpha", {"status": "rejected", "expected": rules[0]})
    with pytest.raises(HTTPError, match="400"):
        api("/api/config/rules?project=alpha", {"value": rules, "expected": rules}, method="PUT")
    api(f"/api/proposals/{change}?project=alpha", {"approve": True})
    assert pending("alpha") == (set(), set())
    assert pending("beta") == ({"Legacy", "Assistant", "Manual", "Active"}, set())
    after = api("/api/config?inbox=1&project=alpha")
    assert {r["id"] for r in after["rules"] if r["status"] == "confirmed"} == {"Legacy", "Active"}
    assert {r["id"] for r in after["rules"] if r["status"] == "rejected"} == {"Declined", "Assistant", "Manual"}
    assert after["rules"][3]["description"] == "Check the date."
    assert after["pending_changes"] == []
    history = common.read_history("alpha")
    assert any(e["action"] == "proposal approved" for e in history)
    decisions = [c for e in history if e["action"] == "rules edited" for c in e["detail"]["changed"]]
    assert any(c["what"] == "Assistant" and c["after"] == {"status": "rejected"} for c in decisions)


def test_bundled_template_creates_named_project_with_extraction_fields(api):
    template = json.loads((ROOT / "templates" / "example-aexcid.json").read_text(encoding="utf-8"))
    assert api("/api/state")["projects"] == []
    assert template["project"]["name"] == "Template project"
    result = api("/api/project/create", {"name": "Our grant", "template": True})
    config = api(f"/api/config?project={result['current']}")
    assert config["project"] == {"notes": ""} | template["project"] | {"name": "Our grant"}
    assert config["fields"] == template["fields"]
    assert config["invoice_types"] == template["invoice_types"]
    assert config["rules"] == template["rules"]
    assert all(rule["status"] == "proposed" for rule in config["rules"])


def test_inbox_confirms_reviewed_snapshots_and_returns_partial_results(api):
    import proposals

    rules = [{"id": name, "name": name, "type_id": "T", "status": "proposed", "check": "visual"}
             for name in ("First", "Stale", "Hidden")]
    setup = {"format": project.SETUP_FORMAT, "rules": rules, "invoice_types": [{"id": "T", "name": "Type"}],
             "fields": [{"id": "F", "name": "amount", "type_id": "T", "hint": "Before", "required": False}]}
    for slug in ("alpha", "beta"):
        api("/api/project/import", {"name": slug, "setup": setup})
    change_id, = proposals.propose("alpha", [{"kind": "field", "target": "F", "changes": {"hint": "Proposed", "required": True},
                                               "reason": "Clarify the source."}])
    change = api("/api/config?project=alpha&inbox=1")["pending_changes"][0]
    entries = [{"kind": "rule", "expected": rules[0], "edits": {"name": "Reviewed"}},
               {"kind": "rule", "expected": rules[1]}, {"kind": "change", "expected": change, "edits": {"hint": "Reviewed hint"}}]
    updated = [dict(rule) for rule in rules]
    updated[1]["description"] = "Another reviewer’s text"
    api("/api/config/rules?project=alpha", {"value": updated, "expected": rules}, method="PUT")

    def decide(items, approve=True):
        return api("/api/inbox/decide?project=alpha", {"items": items, "approve": approve})["results"]

    # Invalid UI-independent submissions leave a pending rule intact.
    invalid, = decide([{"kind": "rule", "expected": rules[0], "edits": {"check": "required", "field": ""}}])
    assert "Choose a field" in invalid["error"] and invalid["current"] == rules[0]
    first, stale, applied = decide(entries)
    assert first["item"]["name"] == "Reviewed" and first["item"]["status"] == "confirmed"
    assert "changed" in stale["error"] and stale["current"] == updated[1]
    assert applied["item"]["after"]["hint"] == "Proposed" and applied["item"]["reviewed_after"]["hint"] == "Reviewed hint"
    assert applied["item"]["id"] == change_id
    before_retry = common.read_history("alpha")
    assert all("error" in result for result in decide(entries))
    assert common.read_history("alpha") == before_retry
    declined, = decide([{"kind": "rule", "expected": stale["current"]}], approve=False)
    assert declined["item"]["status"] == "rejected" and declined["item"]["description"] == updated[1]["description"]
    after = api("/api/config?project=alpha&inbox=1")
    assert after["fields"][0]["required"] is True and after["fields"][0]["hint"] == "Reviewed hint"
    assert after["rules"][2] == rules[2]
    assert api("/api/config?project=beta")["rules"] == rules
    assert not after["pending_changes"]
    detail = next(e["detail"] for e in before_retry if e["action"] == "proposal approved")
    assert (detail["before"]["hint"], detail["proposed"]["hint"], detail["after"]["hint"]) == ("Before", "Proposed", "Reviewed hint")


def test_cli_addition_survives_an_in_flight_inbox_decision(api, workspace, monkeypatch):
    import subprocess

    api("/api/project/create", {"name": "Alpha"})
    rule = {"id": "R1", "name": "Existing", "type_id": "ALL", "check": "visual", "status": "proposed"}
    api("/api/config/rules?project=alpha", {"value": [rule]}, method="PUT")
    import rules

    at_save, release = threading.Event(), threading.Event()
    save = rules.save_json

    def pause_at_save(path, value):
        if path.name == "rules.json":
            at_save.set()
            assert release.wait(5)
        return save(path, value)

    monkeypatch.setattr(rules, "save_json", pause_at_save)
    candidate = {"name": "New proposal", "type_id": "ALL", "check": "visual",
                 "source": "Guide", "description": "Check payment.", "hint": "Read the receipt.", "reason": "The guide requires proof."}
    draft = workspace / "draft.json"
    draft.write_text(json.dumps([candidate]))
    # Trace the child reaching SQLite's write reservation while the web handler
    # is paused between its expected-value check and its atomic replacement.
    child = """
import os, sqlite3, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import common, rules
common.PROJECTS = Path(sys.argv[2]) / "projects"
os.environ["INVOICE_PROJECT"] = "alpha"
connect = sqlite3.connect
def traced(*args, **kwargs):
    db = connect(*args, **kwargs)
    db.set_trace_callback(lambda sql: print("taking lock", flush=True) if sql == "BEGIN IMMEDIATE" else None)
    return db
sqlite3.connect = traced
sys.argv = ["rules.py", "propose", sys.argv[3]]
sys.exit(rules.main())
"""
    with ThreadPoolExecutor(max_workers=2) as pool:
        decision = pool.submit(api, "/api/inbox/decide?project=alpha",
                               {"approve": True, "items": [{"kind": "rule", "expected": rule}]})
        assert at_save.wait(3)
        with subprocess.Popen([sys.executable, "-c", child, str(ROOT / "tools"), str(workspace), str(draft)],
                              stdout=subprocess.PIPE, text=True) as process:
            try:
                assert pool.submit(process.stdout.readline).result(timeout=3).strip() == "taking lock"
            finally:
                release.set()
            assert process.wait(timeout=4) == 0
        assert decision.result()["results"][0]["item"]["status"] == "confirmed"
    rules = api("/api/config?project=alpha")["rules"]
    assert [(r["name"], r["status"]) for r in rules] == [("Existing", "confirmed"), ("New proposal", "proposed")]


# -- #1 project information (free-text notes) ----------------------------------

NOTES = ("Project runs from 1 March 2025 to 28 February 2026.\n"
         "Exchange rate agreed with the funder: 1 EUR = 650 XAF.\n"
         "Implementing partner: Proveedor Ejemplo SL.")


def history_entries(slug, action):
    return [entry for entry in common.read_history(slug) if entry["action"] == action]


def project_file(slug):
    return common.PROJECTS / slug / "project.json"


def test_create_with_notes_stores_shows_and_logs_them(workspace):
    slug = project.create("Asociación Ejemplo Sur", None, notes=f"  {NOTES}\n\n")
    assert common.load_json(project_file(slug))["notes"] == NOTES
    assert project.show(slug)["project"]["notes"] == NOTES
    created = history_entries(slug, "project created")
    assert created and created[0]["detail"]["notes"] == NOTES


def test_create_without_notes_defaults_to_empty_text(workspace):
    slug = project.create("Asociación Ejemplo Sur", None)
    assert common.load_json(project_file(slug))["notes"] == ""
    assert project.show(slug)["project"]["notes"] == ""


def test_cli_create_accepts_notes(workspace, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["project.py", "create", "Asociación Ejemplo Sur", "--notes", NOTES])
    assert project.main() == 0
    slug = json.loads(capsys.readouterr().out)["created"]
    assert common.load_json(project_file(slug))["notes"] == NOTES
    monkeypatch.setattr(sys, "argv", ["project.py", "show"])
    assert project.main() == 0
    assert json.loads(capsys.readouterr().out)["project"]["notes"] == NOTES


def test_api_create_and_import_store_notes(api):
    created = api("/api/project/create", {"name": "Asociación Ejemplo Sur", "notes": NOTES})["current"]
    assert api(f"/api/config?project={created}")["project"]["notes"] == NOTES
    setup = api(f"/api/export/setup.json?project={created}")
    assert setup["format"] == "invoice-workspace-setup/1"
    assert setup["project"]["notes"] == NOTES
    copy = api("/api/project/import", {"name": "Copia Ejemplo", "setup": setup})["current"]
    assert api(f"/api/config?project={copy}")["project"]["notes"] == NOTES
    override = api("/api/project/import", {"name": "Copia Nueva", "setup": setup, "notes": "Budget: 10000 EUR."})["current"]
    assert api(f"/api/config?project={override}")["project"]["notes"] == "Budget: 10000 EUR."
    blank = api("/api/project/import", {"name": "Copia Vacia", "setup": setup, "notes": "   "})["current"]
    assert api(f"/api/config?project={blank}")["project"]["notes"] == NOTES


@pytest.mark.parametrize("notes", [123, ["a list"], {"text": "x"}, True])
def test_api_rejects_non_string_notes(api, notes):
    with pytest.raises(HTTPError, match="400"):
        api("/api/project/create", {"name": "Asociación Ejemplo Sur", "notes": notes})
    assert not (common.PROJECTS / "asociacion-ejemplo-sur").exists()
    slug = project.create("Base Ejemplo", None)
    setup = project.export_setup(slug)
    with pytest.raises(HTTPError, match="400"):
        api("/api/project/import", {"name": "Copia Ejemplo", "setup": setup, "notes": notes})
    assert not (common.PROJECTS / "copia-ejemplo").exists()
    current = common.load_json(project_file(slug))
    with pytest.raises(HTTPError, match="400"):
        api(f"/api/config/project?project={slug}", {"value": current | {"notes": notes}}, method="PUT")
    assert common.load_json(project_file(slug)) == current


def test_project_setup_notes_edit_is_logged_with_before_and_after(api):
    slug = api("/api/project/create", {"name": "Asociación Ejemplo Sur", "notes": NOTES})["current"]
    details = api(f"/api/config?project={slug}")["project"]
    edited = NOTES + "\nPartner budget: 5000 EUR."
    api(f"/api/config/project?project={slug}", {"value": details | {"notes": edited}}, method="PUT")
    assert api(f"/api/config?project={slug}")["project"]["notes"] == edited
    entries = history_entries(slug, "project edited")
    assert entries
    assert {"what": "notes", "before": NOTES, "after": edited} in entries[0]["detail"]["changed"]


def test_setup_export_import_round_trip_keeps_notes(workspace):
    slug = project.create("Asociación Ejemplo Sur", None, notes=NOTES)
    setup = project.export_setup(slug)
    assert project.SETUP_FORMAT == "invoice-workspace-setup/1"
    assert setup["format"] == project.SETUP_FORMAT
    assert setup["project"]["notes"] == NOTES
    setup = json.loads(json.dumps(setup))  # as written to and read from a file
    copy = project.import_setup("Copia Ejemplo", setup)
    assert project.show(copy)["project"]["notes"] == NOTES
    assert project.export_setup(copy)["project"]["notes"] == NOTES


def test_import_notes_argument_overrides_file_notes_and_blank_keeps_them(workspace):
    setup = project.export_setup(project.create("Asociación Ejemplo Sur", None, notes=NOTES))
    replaced = project.import_setup("Copia Nueva", setup, notes="  Period: 2025-04-01 to 2026-03-31.  ")
    assert project.show(replaced)["project"]["notes"] == "Period: 2025-04-01 to 2026-03-31."
    kept = project.import_setup("Copia Vacia", setup, notes="  ")
    assert project.show(kept)["project"]["notes"] == NOTES
    default = project.import_setup("Copia Normal", setup)
    assert project.show(default)["project"]["notes"] == NOTES


def test_import_refuses_non_string_notes_in_setup_file(workspace):
    setup = project.export_setup(project.create("Asociación Ejemplo Sur", None))
    setup["project"]["notes"] = ["not", "text"]
    with pytest.raises(common.WorkspaceError):
        project.import_setup("Copia Ejemplo", setup)
    assert not (common.PROJECTS / "copia-ejemplo").exists()


def test_old_project_without_notes_is_read_as_empty_and_not_rewritten(api):
    slug = project.create("Asociación Ejemplo Sur", None)
    old = {"name": "Asociación Ejemplo Sur", "funder": "Fundación Ejemplo", "period_start": "2025-01-01",
           "period_end": "2025-12-31", "currency": "EUR"}
    common.save_json(project_file(slug), old)
    raw = project_file(slug).read_bytes()
    assert project.show(slug)["project"]["notes"] == ""
    assert project.export_setup(slug)["project"]["notes"] == ""
    assert project.project_summary(slug)["name"] == "Asociación Ejemplo Sur"
    api(f"/api/config?project={slug}")
    api("/api/state")
    assert project_file(slug).read_bytes() == raw


def test_old_setup_file_without_notes_still_imports(workspace):
    setup = project.export_setup(project.create("Asociación Ejemplo Sur", None))
    setup["project"].pop("notes", None)
    slug = project.import_setup("Copia Antigua", setup)
    assert project.show(slug)["project"]["notes"] == ""
    assert common.load_json(common.PROJECTS / slug / "rules.json") == setup["rules"]


def test_example_template_still_imports(workspace):
    setup = json.loads((ROOT / "templates" / "example-aexcid.json").read_text(encoding="utf-8"))
    assert setup["format"] == project.SETUP_FORMAT
    slug = project.import_setup("Plantilla Ejemplo", setup)
    config = common.load_config(slug)
    for key in ("invoice_types", "fields", "rules", "learnings"):
        assert config[key] == setup.get(key, [])
    assert config["project"]["period_start"] == setup["project"]["period_start"]
    assert project.show(slug)["project"]["notes"] == setup["project"].get("notes", "")


# -- #2 project detail proposals through the API --------------------------------

def test_api_lists_and_approves_project_detail_proposals(api):
    import proposals

    slug = api("/api/project/create", {"name": "Asociación Ejemplo Sur", "notes": NOTES})["current"]
    ids = proposals.propose(slug, [{"kind": "project", "target": "project",
                                    "changes": {"period_start": "2025-03-01", "period_end": "2026-02-28"},
                                    "reason": "The project information states the project period.",
                                    "evidence": ["Project information"]}])
    waiting = api(f"/api/proposals?project={slug}")["changes"]
    assert [p["id"] for p in waiting] == ids
    assert waiting[0]["kind"] == "project" and waiting[0]["target_name"] == "Project details"
    assert waiting[0]["before"] == {"period_start": "", "period_end": ""}
    assert api(f"/api/config?project={slug}")["project"]["period_start"] == ""
    decided = api(f"/api/proposals/{ids[0]}?project={slug}", {"approve": True})
    assert decided["status"] == "approved"
    details = api(f"/api/config?project={slug}")["project"]
    assert (details["period_start"], details["period_end"]) == ("2025-03-01", "2026-02-28")
    assert details["notes"] == NOTES
    assert api(f"/api/proposals?project={slug}")["changes"] == []


def test_api_rejects_project_detail_proposal_without_changing_project(api):
    import proposals

    slug = api("/api/project/create", {"name": "Asociación Ejemplo Sur", "notes": NOTES})["current"]
    before = common.load_json(project_file(slug))
    ids = proposals.propose(slug, [{"kind": "project", "target": "project", "changes": {"currency": "XAF"},
                                    "reason": "The project information names the currency.",
                                    "evidence": ["Project information"]}])
    decided = api(f"/api/proposals/{ids[0]}?project={slug}", {"approve": False})
    assert decided["status"] == "rejected"
    assert common.load_json(project_file(slug)) == before


# -- #3 exchange rate, export keys and expense lines -----------------------------

RATE = "655.957"


def fields_file(slug):
    return common.PROJECTS / slug / "fields.json"


def keys_of(listing, key):
    """Names from either a {name: label} mapping or a list of {key: ..., label: ...} items."""
    if isinstance(listing, dict):
        return set(listing)
    return {item[key] if isinstance(item, dict) else item for item in listing}


def test_new_project_has_reporting_currency_and_empty_rate(workspace):
    slug = project.create("Asociación Ejemplo Sur", None)
    details = common.load_json(project_file(slug))
    assert details["reporting_currency"] == "EUR"
    assert details["exchange_rate"] == ""
    assert not any("export_key" in f and f["export_key"] not in ("", None) and f["export_key"] != f["name"]
                   and f["name"] != "total_amount" for f in common.load_json(fields_file(slug)))


def test_project_rate_is_normalized_and_logged(api):
    slug = api("/api/project/create", {"name": "Asociación Ejemplo Sur"})["current"]
    details = api(f"/api/config?project={slug}")["project"]
    api(f"/api/config/project?project={slug}",
        {"value": details | {"exchange_rate": "655,957", "reporting_currency": "eur"}}, method="PUT")
    saved = common.load_json(project_file(slug))
    assert saved["exchange_rate"] == RATE
    assert saved["reporting_currency"] == "EUR"
    entries = history_entries(slug, "project edited")
    assert entries
    assert {"what": "exchange_rate", "before": "", "after": RATE} in entries[0]["detail"]["changed"]


@pytest.mark.parametrize("rate", ["0", "0,000", "-655,957", "abc"])
def test_bad_project_rate_is_refused_and_file_unchanged(api, rate):
    slug = api("/api/project/create", {"name": "Asociación Ejemplo Sur"})["current"]
    current = common.load_json(project_file(slug))
    raw = project_file(slug).read_bytes()
    with pytest.raises(HTTPError, match="400"):
        api(f"/api/config/project?project={slug}", {"value": current | {"exchange_rate": rate}}, method="PUT")
    assert project_file(slug).read_bytes() == raw
    assert not history_entries(slug, "project edited")


def test_duplicate_export_key_in_one_type_is_refused(api):
    slug = api("/api/project/create", {"name": "Asociación Ejemplo Sur"})["current"]
    fields = api(f"/api/config?project={slug}")["fields"]
    raw = fields_file(slug).read_bytes()
    duplicated = [f | {"export_key": "supplier"} if f["name"] in ("supplier", "invoice_number") else f for f in fields]
    with pytest.raises(HTTPError, match="400"):
        api(f"/api/config/fields?project={slug}", {"value": duplicated}, method="PUT")
    assert fields_file(slug).read_bytes() == raw
    other_type = fields + [{"id": "OTHER_vendor", "type_id": "OTHER", "name": "vendor_name", "label": "Proveedor",
                            "kind": "text", "hint": "", "required": False, "export_key": "supplier"},
                           {"id": "OTHER_total", "type_id": "OTHER", "name": "total_amount", "label": "Total",
                            "kind": "amount", "hint": "", "required": False, "export_key": ""}]
    api(f"/api/config/fields?project={slug}", {"value": other_type}, method="PUT")
    saved = {f["id"]: f for f in common.load_json(fields_file(slug))}
    assert saved["OTHER_vendor"]["export_key"] == "supplier"
    assert saved["OTHER_total"]["export_key"] == ""


def test_config_lists_export_keys_and_standard_fields_without_writing_them(api):
    slug = api("/api/project/create", {"name": "Asociación Ejemplo Sur"})["current"]
    raw = fields_file(slug).read_bytes()
    config = api(f"/api/config?project={slug}")
    assert keys_of(config["export_keys"], "key") == {
        "supplier", "invoice_number", "invoice_date", "total_local", "currency", "description",
        "payment_date", "payment_method"}
    if isinstance(config["export_keys"], list):
        assert all(isinstance(item, dict) and item.get("label") for item in config["export_keys"])
    assert {"expense_description", "payment_date", "payment_method"} <= keys_of(config["standard_fields"], "name")
    assert fields_file(slug).read_bytes() == raw


def checked_invoice(api, slug, total="1.311.914", currency="XAF"):
    api(f"/api/invoices/upload?project={slug}", image_upload("Factura.png"))
    draft = complete_reading(slug, {
        "supplier": {"value": "Proveedor Ejemplo SL", "status": "found"},
        "total_amount": {"value": total, "status": "found"},
        "currency": {"value": currency, "status": "found"}})
    results.save(slug, "factura", draft)


def test_lines_preview_computes_and_writes_nothing(api):
    slug = api("/api/project/create", {"name": "Asociación Ejemplo Sur"})["current"]
    details = api(f"/api/config?project={slug}")["project"]
    api(f"/api/config/project?project={slug}", {"value": details | {"exchange_rate": RATE}}, method="PUT")
    checked_invoice(api, slug)
    path = common.result_path(slug, "factura")
    raw = path.read_bytes()
    history = (common.PROJECTS / slug / "history.jsonl").read_bytes()
    body = {"lines": [{"description": "Salario coordinadora", "amount": None, "percent": "50", "funder_percent": "100"},
                      {"description": "Salario técnico", "amount": "655.957", "percent": "100", "funder_percent": "75"}],
            "paid_in_reporting_currency": False}
    preview = api(f"/api/result/factura/lines-preview?project={slug}", body)
    lines = preview["lines"]
    assert [line["line"] for line in lines] == [1, 2]
    text = json.dumps(preview)
    assert "1000.00" in text and "750.00" in text and "250.00" in text
    assert path.read_bytes() == raw
    assert (common.PROJECTS / slug / "history.jsonl").read_bytes() == history
    with pytest.raises(HTTPError, match="400"):
        api(f"/api/result/factura/lines-preview?project={slug}",
            {"lines": [{"description": None, "amount": None, "percent": "150", "funder_percent": None}]})
    assert path.read_bytes() == raw


def api_error(call):
    with pytest.raises(HTTPError) as caught:
        call()
    assert caught.value.code == 400
    return json.loads(caught.value.read())["error"]


def test_split_that_counts_the_invoice_twice_is_refused_on_save_and_preview(api):
    slug = api("/api/project/create", {"name": "Asociación Ejemplo Sur"})["current"]
    details = api(f"/api/config?project={slug}")["project"]
    api(f"/api/config/project?project={slug}", {"value": details | {"exchange_rate": RATE}}, method="PUT")
    checked_invoice(api, slug)
    path = common.result_path(slug, "factura")
    raw = path.read_bytes()
    view = api(f"/api/result/factura?project={slug}")
    no_amounts = [{"description": "Salario coordinadora", "amount": None, "percent": "60", "funder_percent": None},
                  {"description": "Salario técnico", "amount": None, "percent": "50", "funder_percent": None}]
    too_much = [{"description": "Salario coordinadora", "amount": "800.000", "percent": "100", "funder_percent": None},
                {"description": "Salario técnico", "amount": "600.000", "percent": "100", "funder_percent": None}]
    for lines, wording in ((no_amounts, "more than 100%"), (too_much, "more than the invoice total")):
        preview_error = api_error(lambda: api(f"/api/result/factura/lines-preview?project={slug}", {"lines": lines}))
        save_error = api_error(lambda: api(f"/api/result/factura/review?project={slug}",
                                           {"status": "draft", "revision": view["revision"], "lines": lines}))
        assert wording in preview_error
        assert save_error == preview_error
    assert path.read_bytes() == raw
    # A reviewer correction of the invoice total is taken into account.
    api(f"/api/result/factura/review?project={slug}", {"status": "draft", "revision": view["revision"],
                                                       "fields": {"total_amount": "1.400.000"}, "lines": too_much})
    assert len(api(f"/api/result/factura?project={slug}")["expense_lines"]) == 2


def test_config_sends_default_export_keys(api):
    import expenses

    slug = api("/api/project/create", {"name": "Asociación Ejemplo Sur"})["current"]
    assert api(f"/api/config?project={slug}")["default_export_keys"] == expenses.DEFAULT_EXPORT_KEYS


def test_project_proposal_accepts_exchange_rate_as_a_number(workspace):
    import proposals

    slug = project.create("Asociación Ejemplo Sur", None)
    for number in (655.957, 655):
        assert proposals._project_problem({}, {"exchange_rate": number}, set()) is None
    ids = proposals.propose(slug, [{"kind": "project", "target": "project", "changes": {"exchange_rate": 655.957},
                                    "reason": "The project information states the exchange rate.",
                                    "evidence": ["Project information"]}])
    proposals.decide(slug, ids[0], True)
    assert common.load_json(project_file(slug))["exchange_rate"] == RATE
    with pytest.raises(common.WorkspaceError, match="above 0"):
        proposals.propose(slug, [{"kind": "project", "target": "project", "changes": {"exchange_rate": 0},
                                  "reason": "Test.", "evidence": []}])
    with pytest.raises(common.WorkspaceError, match="can't be empty"):
        proposals.propose(slug, [{"kind": "project", "target": "project", "changes": {"exchange_rate": " "},
                                  "reason": "Test.", "evidence": []}])


def test_api_review_saves_lines(api):
    slug = api("/api/project/create", {"name": "Asociación Ejemplo Sur"})["current"]
    checked_invoice(api, slug, total="1.250,00", currency="EUR")
    view = api(f"/api/result/factura?project={slug}")
    assert len(view["expense_lines"]) == 1
    body = {"status": "confirmed", "revision": view["revision"],
            "lines": [{"description": "Billete de avión", "amount": None, "percent": "60", "funder_percent": "100"}]}
    api(f"/api/result/factura/review?project={slug}", body)
    review = common.load_json(common.result_path(slug, "factura"))["review"]
    assert review["lines"] == [{"description": "Billete de avión", "amount": None, "percent": "60",
                                "funder_percent": "100"}]
    assert "750.00" in json.dumps(api(f"/api/result/factura?project={slug}")["expense_lines"])


def test_project_proposals_accept_exchange_rate_and_reporting_currency(api):
    import proposals

    slug = api("/api/project/create", {"name": "Asociación Ejemplo Sur", "notes": NOTES})["current"]
    ids = proposals.propose(slug, [{"kind": "project", "target": "project",
                                    "changes": {"exchange_rate": RATE, "reporting_currency": "EUR"},
                                    "reason": "The project information states the exchange rate.",
                                    "evidence": ["Project information"]}])
    waiting = api(f"/api/proposals?project={slug}")["changes"]
    assert waiting[0]["after"]["exchange_rate"] == RATE
    api(f"/api/proposals/{ids[0]}?project={slug}", {"approve": True})
    assert common.load_json(project_file(slug))["exchange_rate"] == RATE
    for bad in ("0", "-1", "abc"):
        with pytest.raises(common.WorkspaceError):
            proposals.propose(slug, [{"kind": "project", "target": "project", "changes": {"exchange_rate": bad},
                                      "reason": "Test.", "evidence": []}])


def test_project_proposal_normalizes_decimal_comma_rate(workspace):
    import proposals

    slug = project.create("Asociación Ejemplo Sur", None)
    ids = proposals.propose(slug, [{"kind": "project", "target": "project", "changes": {"exchange_rate": "655,957"},
                                    "reason": "The project information states the exchange rate.",
                                    "evidence": ["Project information"]}])
    proposals.decide(slug, ids[0], True)
    assert common.load_json(project_file(slug))["exchange_rate"] == RATE


def test_old_project_fields_and_results_load_unchanged(api):
    import expenses

    slug = project.create("Asociación Ejemplo Sur", None)
    old_project = {"name": "Asociación Ejemplo Sur", "funder": "Fundación Ejemplo", "period_start": "2025-01-01",
                   "period_end": "2025-12-31", "currency": "XAF"}
    old_fields = [{"id": "F1", "type_id": "INVOICE", "name": "supplier", "label": "Supplier", "kind": "text"},
                  {"id": "F2", "type_id": "INVOICE", "name": "total_amount", "label": "Total", "kind": "amount"},
                  {"id": "F3", "type_id": "INVOICE", "name": "currency", "label": "Currency", "kind": "text"}]
    common.save_json(project_file(slug), old_project)
    common.save_json(fields_file(slug), old_fields)
    folder, records = common.project_dir(slug) / "invoices", common.project_dir(slug) / "results"
    Image.new("RGB", (90, 120), "white").save(folder / "factura.png")
    old_result = {"invoice": "factura", "type_id": "INVOICE", "status": "passes", "rule_results": [], "visual": {},
                  "fields": {"supplier": {"value": "Proveedor Ejemplo SL", "status": "found"},
                             "total_amount": {"value": "1.250,00", "status": "found"},
                             "currency": {"value": "€", "status": "found"}},
                  "review": {"status": "confirmed", "fields": {}, "rules": {}}}
    common.save_json(records / "factura.json", old_result)
    files = [project_file(slug), fields_file(slug), records / "factura.json"]
    raw = [f.read_bytes() for f in files]
    config = api(f"/api/config?project={slug}")
    assert config["fields"] == old_fields
    view = api(f"/api/result/factura?project={slug}")
    assert len(view["expense_lines"]) == 1 and "1250.00" in json.dumps(view["expense_lines"])
    api("/api/state")
    project.show(slug)
    assert expenses.export_map(common.load_config(slug), "INVOICE")["supplier"] == "supplier"
    assert [f.read_bytes() for f in files] == raw


def test_example_template_export_keys_are_valid_and_unique_per_type(workspace):
    import expenses

    setup = json.loads((ROOT / "templates" / "example-aexcid.json").read_text(encoding="utf-8"))
    slug = project.import_setup("Plantilla Ejemplo", setup)
    config = common.load_config(slug)
    allowed = set(expenses.EXPORT_KEYS)
    for type_ in config["invoice_types"]:
        own = [f for f in config["fields"] if f["type_id"] == type_["id"]]
        explicit = [f["export_key"] for f in own if f.get("export_key")]
        assert set(explicit) <= allowed, type_["id"]
        assert len(explicit) == len(set(explicit)), type_["id"]
        mapping = expenses.export_map(config, type_["id"])
        assert set(mapping) <= allowed
        names = {f["name"] for f in expenses.effective_fields(config, type_["id"])}
        assert set(mapping.values()) <= names
        assert len(set(mapping.values())) == len(mapping), type_["id"]
        if any(f["name"] == "vendor_name" for f in own):
            assert mapping["supplier"] == "vendor_name", type_["id"]


def test_setup_export_import_keeps_export_keys_and_rate(workspace):
    import expenses

    slug = project.create("Asociación Ejemplo Sur", None)
    details = common.load_json(project_file(slug))
    common.save_json(project_file(slug), details | {"exchange_rate": RATE, "reporting_currency": "EUR"})
    fields = common.load_json(fields_file(slug))
    fields = [f | {"export_key": ""} if f["name"] == "currency" else f for f in fields]
    fields.append({"id": "INVOICE_vendor", "type_id": "INVOICE", "name": "vendor_name", "label": "Proveedor",
                   "kind": "text", "hint": "", "required": False, "export_key": "supplier"})
    fields = [f for f in fields if f["name"] != "supplier"]
    common.save_json(fields_file(slug), fields)
    setup = json.loads(json.dumps(project.export_setup(slug)))
    assert setup["format"] == "invoice-workspace-setup/1"
    assert setup["project"]["exchange_rate"] == RATE
    assert setup["project"]["reporting_currency"] == "EUR"
    copy = project.import_setup("Copia Ejemplo", setup)
    config = common.load_config(copy)
    assert config["project"]["exchange_rate"] == RATE
    assert config["fields"] == fields
    mapping = expenses.export_map(config, "INVOICE")
    assert mapping["supplier"] == "vendor_name"
    assert "currency" not in mapping


def test_old_setup_without_new_keys_imports(workspace):
    import expenses

    setup = project.export_setup(project.create("Asociación Ejemplo Sur", None))
    for key in ("exchange_rate", "reporting_currency"):
        setup["project"].pop(key, None)
    for field in setup["fields"]:
        field.pop("export_key", None)
    copy = project.import_setup("Copia Antigua", setup)
    config = common.load_config(copy)
    assert config["fields"] == setup["fields"]
    assert expenses.export_map(config, "INVOICE")["total_local"] == "total_amount"


def test_project_cli_details_and_rule_decisions_use_reviewed_snapshots(workspace, monkeypatch, capsys):
    project.create("Alpha", None)
    common.set_current_project("alpha")
    folder = common.project_dir("alpha")
    rule = {"id": "P001", "name": "Original", "type_id": "INVOICE",
            "check": "visual", "description": "Check stamp", "hint": "On invoice",
            "source": "Guideline page 1", "status": "proposed", "enabled": True}
    common.save_json(folder / "rules.json", [rule])
    monkeypatch.setattr(sys, "argv", ["project.py", "show", "--include-all-rules"])
    assert project.main() == 0
    assert json.loads(capsys.readouterr().out)["all_rules"] == [rule]

    snapshot = workspace / "rule.json"
    snapshot.write_text(json.dumps(rule))
    monkeypatch.setattr(sys, "argv", ["project.py", "decide-rule", "confirmed", str(snapshot)])
    assert project.main() == 0
    assert json.loads(capsys.readouterr().out)["status"] == "confirmed"
    assert project.main() == 1
    assert "changed" in capsys.readouterr().err

    before = common.load_json(folder / "project.json")
    draft = workspace / "details.json"
    draft.write_text(json.dumps({"expected": before, "changes": {"funder": "Example"}}))
    monkeypatch.setattr(sys, "argv", ["project.py", "edit-details", str(draft)])
    assert project.main() == 0
    assert json.loads(capsys.readouterr().out)["funder"] == "Example"
    assert project.main() == 1
    assert "changed" in capsys.readouterr().err
    entries = common.read_history("alpha")
    assert any(e["action"] == "rules edited" and e["detail"]["changed"] for e in entries)
    assert any(e["action"] == "project edited" and e["detail"]["changed"] for e in entries)


def test_project_show_type_filters_applicable_visual_rules(workspace):
    project.create("Alpha", None)
    folder = common.project_dir("alpha")
    config = common.load_config("alpha")
    config["invoice_types"].extend([
        {"id": "OTHER", "name": "Other", "enabled": True},
        {"id": "DISABLED", "name": "Disabled", "enabled": False},
    ])
    common.save_json(folder / "invoice_types.json", config["invoice_types"])
    rules = [
        {"id": "R1", "name": "All", "type_id": "ALL", "check": "visual", "status": "confirmed", "enabled": True},
        {"id": "R2", "name": "Other", "type_id": "OTHER", "check": "visual", "status": "confirmed", "enabled": True},
        {"id": "R3", "name": "Proposed", "type_id": "INVOICE", "check": "visual", "status": "proposed", "enabled": True},
    ]
    common.save_json(folder / "rules.json", rules)
    scoped = project.show("alpha", type_id="INVOICE")
    assert list(scoped["fields_by_type"]) == ["INVOICE"]
    assert [r["id"] for r in scoped["visual_rules_to_judge"]] == ["R1"]
    assert project.show("alpha")["visual_rules_to_judge"] == ["R1", "R2"]
    with pytest.raises(common.WorkspaceError, match="No enabled invoice type"):
        project.show("alpha", type_id="DISABLED")


def test_cli_template_creation_reports_actual_project_defaults(workspace, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["project.py", "create", "Template start", "--template"])
    assert project.main() == 0
    output = json.loads(capsys.readouterr().out)
    assert output["template_defaults"] == common.load_json(
        common.project_dir(output["created"]) / "project.json"
    )


def test_feedback_export_requires_project_and_omits_private_content(api):
    api('/api/project/create', {'name': 'Alpha'})
    api('/api/project/create', {'name': 'Beta'})
    common.save_json(common.project_dir('alpha') / 'results' / 'person.json', {
        'review': {'status': 'confirmed', 'fields': {'name': 'PRIVATE NAME'}}})
    common.save_json(common.project_dir('beta') / 'results' / 'other.json', {
        'review': {'status': 'draft', 'fields': {'name': 'OTHER PRIVATE NAME'}}})
    common.log('alpha', 'PRIVATE PERSON', 'PRIVATE ACTION', {'detail': 'PRIVATE TEXT'})
    alpha = api('/api/export/feedback?project=alpha')
    beta = api('/api/export/feedback?project=beta')
    assert alpha['confirmed_reviews'] == 1 and beta['confirmed_reviews'] == 0
    assert 'PRIVATE' not in json.dumps(alpha) and 'person' not in json.dumps(alpha)
    with pytest.raises(HTTPError, match='400'):
        api('/api/export/feedback')
