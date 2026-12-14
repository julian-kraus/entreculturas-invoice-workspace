"""The unified export view produces current, searchable invoice reports."""
import ctypes
import json
import threading
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as raw
import pytest

from test_export import add_invoice, bare_project, http, workspace  # noqa: F401


def test_export_view_pdf_links_generate_current_report(http):
    import common
    import results
    import server
    playwright = pytest.importorskip("playwright.sync_api")
    slug = bare_project()
    common.set_current_project(slug)
    ids = ["legacy", "no-stored"]
    for invoice_id in ids:
        add_invoice(slug, invoice_id, confirm=invoice_id == "legacy")
        path = results.result_path(slug, invoice_id)
        result = json.loads(path.read_text())
        result.update(summary="Current summary", questions=["Current question?"])
        path.write_text(json.dumps(result))
    (common.ROOT / results.detail_state(slug, "no-stored")["marked_pdf"]).unlink()
    for invoice_id in ids:
        details = http(f"/api/export/invoice/{invoice_id}?project={slug}").json()
        assert details["marked_pdf_url"]

    server_instance = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    thread = threading.Thread(target=server_instance.serve_forever, daemon=True)
    thread.start()
    try:
        with playwright.sync_playwright() as browser_api:
            try:
                browser = browser_api.chromium.launch()
            except playwright.Error as error:
                if "Executable doesn't exist" in str(error):
                    pytest.skip("Playwright Chromium is not installed")
                raise
            page = browser.new_page(accept_downloads=True)
            page.add_init_script("localStorage.setItem('workspace-language', 'en')")
            page.goto(f"http://127.0.0.1:{server_instance.server_port}/?project={slug}", wait_until="networkidle")
            page.locator("#tab-export").click()
            selector = page.locator("#export-invoice")
            selector.wait_for()
            for invoice_id in ids:
                selector.select_option(invoice_id)
                with page.expect_download() as downloaded:
                    page.get_by_role("button", name="Download results PDF", exact=True).click()
                document = pdfium.PdfDocument(Path(downloaded.value.path()).read_bytes())
                text = " ".join(p.get_textpage().get_text_range() for p in document)
                assert "Current summary" in text and "Current question?" in text
                assert len(document) >= 2
                position, found = ctypes.c_int(0), raw.FPDF_LINK()
                assert raw.FPDFLink_Enumerate(document[0].raw, ctypes.byref(position), ctypes.byref(found))
            browser.close()
    finally:
        server_instance.shutdown()
        thread.join(timeout=3)
        server_instance.server_close()
