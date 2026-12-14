"""The invoice report shares reviewed notes and preserves evidence navigation."""
from PIL import Image
import sys
import ctypes
from concurrent.futures import ThreadPoolExecutor
import threading
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import pypdfium2 as pdfium
import pypdfium2.raw as raw
import pytest

from invoice_pdf import create_invoice_pdf


def test_report_contains_reviewed_notes_and_evidence_link(tmp_path):
    result = {"invoice": "one", "file": "factura.pdf", "summary": "Resumen €", "questions": ["¿Por qué?"],
              "rule_results": [{"rule_id": "r", "name": "Tax", "outcome": "failed", "message": "Old reason", "severity": "error", "evidence": {"page": 1, "box": [0.1, 0.1, 0.2, 0.2]}},
                               {"rule_id": "s", "name": "Other", "outcome": "failed", "message": "Missing receipt"},
                               {"rule_id": "t", "name": "Uncertain", "outcome": "unclear", "message": "Need clarification"}],
              "review": {"status": "draft", "rules": {"r": "passed"}, "rule_reasons": {"r": "Reviewed reason"}}}
    target = tmp_path / "report.pdf"
    create_invoice_pdf(result, [{"rule_id": "r", "page": 1, "number": 1, "box": [0.1, 0.1, 0.2, 0.2]}], [Image.new("RGB", (200, 300), "white")], target)
    doc = pdfium.PdfDocument(target)
    text = " ".join(page.get_textpage().get_text_range() for page in doc)
    for value in ("factura.pdf", "Draft", "Resumen €", "¿Por qué?", "passed", "Reviewed reason", "failed", "Missing receipt", "unclear", "Need clarification"):
        assert value in text
    assert "Old reason" not in text
    assert len(doc) >= 2
    destinations = []
    for page in doc:
        position = ctypes.c_int(0)
        link = raw.FPDF_LINK()
        while raw.FPDFLink_Enumerate(page.raw, ctypes.byref(position), ctypes.byref(link)):
            destination = raw.FPDFLink_GetDest(doc.raw, link)
            destinations.append(raw.FPDFDest_GetDestPageIndex(doc.raw, destination))
    assert destinations[:3] == [0, 0, 0]
    assert destinations[3:] == [len(doc) - 1]


def test_page_only_finding_does_not_link_another_supplier_mark(tmp_path):
    result = {"invoice": "one", "rule_results": [{"rule_id": "r", "name": "Receipt", "outcome": "unclear",
              "message": "Review", "evidence": {"page": 1, "unmarked_reason": "Unable to box"}}]}
    target = tmp_path / "report.pdf"
    create_invoice_pdf(result, [{"rule_id": "r", "page": 2, "box": [0.1, 0.1, 0.2, 0.2], "number": 7}],
                       [Image.new("RGB", (200, 300), "white") for _ in range(2)], target)
    doc = pdfium.PdfDocument(target)
    text = " ".join(page.get_textpage().get_text_range() for page in doc)
    assert "Page 1, not marked" in text
    assert "Unable to box" in text
    assert "mark 7" not in text
    position, link = ctypes.c_int(0), raw.FPDF_LINK()
    count = 0
    for page in doc:
        position.value = 0
        while raw.FPDFLink_Enumerate(page.raw, ctypes.byref(position), ctypes.byref(link)):
            count += 1
    assert count == 3  # Contents links only, no false evidence link.


def test_removed_finding_location_is_not_replaced_by_another_supplier_mark(tmp_path):
    result = {"invoice": "one", "rule_results": [{"rule_id": "r", "name": "Receipt",
              "outcome": "unclear", "message": "Review", "evidence": {"page": None}}]}
    target = tmp_path / "removed.pdf"
    create_invoice_pdf(result, [{"rule_id": "r", "page": 2, "box": [0.1, 0.1, 0.2, 0.2], "number": 7}],
                       [Image.new("RGB", (200, 300), "white") for _ in range(2)], target)
    doc = pdfium.PdfDocument(target)
    text = " ".join(page.get_textpage().get_text_range() for page in doc)
    assert "No location" in text
    assert "mark 7" not in text
    links = []
    for page in doc:
        position, link = ctypes.c_int(0), raw.FPDF_LINK()
        while raw.FPDFLink_Enumerate(page.raw, ctypes.byref(position), ctypes.byref(link)):
            links.append(raw.FPDFDest_GetDestPageIndex(doc.raw, raw.FPDFLink_GetDest(doc.raw, link)))
    assert len(links) == 3  # Contents links only.


def test_finding_links_only_its_matching_supplier_location(tmp_path):
    box = [0.2, 0.2, 0.3, 0.3]
    result = {"invoice": "one", "rule_results": [{"rule_id": "r", "name": "Receipt",
              "outcome": "unclear", "message": "Review", "evidence": {"page": 2, "box": box}}]}
    target = tmp_path / "matched.pdf"
    marks = [{"rule_id": "r", "page": 1, "box": [0.1, 0.1, 0.2, 0.2], "number": 7},
             {"rule_id": "r", "page": 2, "box": box, "number": 8}]
    create_invoice_pdf(result, marks, [Image.new("RGB", (200, 300), "white") for _ in range(2)], target)
    doc = pdfium.PdfDocument(target)
    text = " ".join(page.get_textpage().get_text_range() for page in doc)
    assert "Page 2, mark 8" in text
    assert "mark 7" not in text
    destinations = []
    for page in doc:
        position, link = ctypes.c_int(0), raw.FPDF_LINK()
        while raw.FPDFLink_Enumerate(page.raw, ctypes.byref(position), ctypes.byref(link)):
            destinations.append(raw.FPDFDest_GetDestPageIndex(doc.raw, raw.FPDFLink_GetDest(doc.raw, link)))
    assert len(destinations) == 4
    assert destinations[-1] == len(doc) - 1


def test_long_report_wraps_and_renders_all_pages(tmp_path):
    # Noto Sans covers Latin accents and euro signs, but not CJK or emoji.
    result = {"invoice": "one", "file": "a" * 200 + ".pdf", "summary": "España €",
              "rule_results": [{"rule_id": "long", "name": "Finding", "outcome": "unclear",
                                "message": "palabra " * 625} for _ in range(3)], "questions": []}
    target = tmp_path / "long.pdf"
    create_invoice_pdf(result, [], [Image.new("RGB", (200, 300), "white")], target)
    doc = pdfium.PdfDocument(target)
    assert len(doc) > 4
    for page in doc:
        bitmap = page.render(scale=1)
        assert bitmap.width > 0 and bitmap.height > 0
        text = page.get_textpage()
        for index in range(text.count_chars()):
            left, bottom, right, top = text.get_charbox(index)
            if right > left and top > bottom:
                assert 40 <= left <= right <= page.get_width() - 40
                assert 40 <= bottom <= top <= page.get_height() - 40


MISSING_GLYPHS = "Some characters could not be shown in this PDF. Check the original document."


@pytest.mark.parametrize("text", ["株式会社", "فاتورة", "Receipt \U0001F600"])
def test_characters_the_font_lacks_are_reported(tmp_path, text):
    result = {"invoice": "one", "file": "factura.pdf", "summary": "Resumen",
              "rule_results": [{"rule_id": "r", "name": "Supplier", "outcome": "unclear", "message": text}],
              "questions": []}
    target = tmp_path / "report.pdf"
    create_invoice_pdf(result, [], [Image.new("RGB", (200, 300), "white")], target)
    first_page = " ".join(pdfium.PdfDocument(target)[0].get_textpage().get_text_range().split())
    assert MISSING_GLYPHS in first_page
    assert first_page.index(MISSING_GLYPHS) < first_page.index("Resumen")
    assert "Supplier" in first_page


def test_supported_characters_add_no_notice(tmp_path):
    result = {"invoice": "one", "file": "factura.pdf", "summary": "España € ¿Por qué? Ünïcödé",
              "rule_results": [], "questions": ["Línea\nsegunda\tcolumna"]}
    target = tmp_path / "report.pdf"
    create_invoice_pdf(result, [], [Image.new("RGB", (200, 300), "white")], target)
    text = " ".join(page.get_textpage().get_text_range() for page in pdfium.PdfDocument(target))
    assert "could not be shown" not in text


from test_export import add_invoice, bare_project, http, workspace  # noqa: E402, F401


def test_invoice_pdf_download_and_unchecked_error(http):
    slug = bare_project()
    add_invoice(slug, "pdf-one", confirm=False)
    response = http(f"/api/export/invoice-pdf/pdf-one?project={slug}", {}, method="POST")
    assert response.status == 200
    assert response.headers["Content-Type"] == "application/pdf"
    assert response.body.startswith(b"%PDF-")
    response = http(f"/api/export/invoice-pdf/missing?project={slug}", {}, method="POST")
    assert response.status == 400
    assert "not been checked" in response.json()["error"].lower()


def test_invoice_pdf_nested_export_route(http):
    slug = bare_project()
    add_invoice(slug, "pdf-one", confirm=False)
    response = http(f"/api/export/invoice/pdf-one/pdf?project={slug}", {}, method="POST")
    assert response.status == 200
    assert response.headers["Content-Type"] == "application/pdf"
    assert response.body.startswith(b"%PDF-")
    response = http(f"/api/export/invoice/missing/pdf?project={slug}", {}, method="POST")
    assert response.status == 400
    assert "not been checked" in response.json()["error"].lower()


@pytest.mark.parametrize("first_path,second_path", [
    ("/api/export/invoice-pdf/pdf-one", "/api/export/invoice/pdf-one/pdf"),
    ("/api/export/invoice/pdf-one/pdf", "/api/export/invoice-pdf/pdf-one"),
])
def test_concurrent_invoice_pdf_downloads_preserve_each_render(http, workspace, monkeypatch,
                                                               first_path, second_path):
    import server
    from review_lock import review_lock

    slug = bare_project()
    add_invoice(slug, "pdf-one", confirm=False)
    reading_first = threading.Event()
    release_first = threading.Event()
    second_at_lock = threading.Event()
    second_rendered = threading.Event()
    original_read = Path.read_bytes
    original_setup_lock = server.SETUP_WRITE_LOCK
    render_count = 0

    def fake_draw(project_slug, invoice_id, **kwargs):
        nonlocal render_count
        with review_lock(project_slug):
            render_count += 1
            target = kwargs["out_dir"] / f"{invoice_id}-marked.pdf"
            target.write_bytes(f"%PDF-render-{render_count}".encode())
            if render_count == 2:
                second_rendered.set()
            return {"pdf": str(target)}

    def paused_read(path):
        if path.name == "pdf-one-marked.pdf" and path.parent.name.startswith("export-") and not reading_first.is_set():
            reading_first.set()
            assert release_first.wait(5)
        return original_read(path)

    class ObservedLock:
        def __enter__(self):
            if reading_first.is_set():
                second_at_lock.set()
            return original_setup_lock.__enter__()

        def __exit__(self, *args):
            return original_setup_lock.__exit__(*args)

    monkeypatch.setattr(server, "draw_marked", fake_draw)
    monkeypatch.setattr(Path, "read_bytes", paused_read)
    monkeypatch.setattr(server, "SETUP_WRITE_LOCK", ObservedLock())
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(http, f"{first_path}?project={slug}", {}, "POST")
        try:
            assert reading_first.wait(5)
            second = pool.submit(http, f"{second_path}?project={slug}", {}, "POST")
            assert second_at_lock.wait(5)
            assert not second_rendered.wait(0.3)
        finally:
            release_first.set()
        first_response, second_response = first.result(timeout=5), second.result(timeout=5)
    assert first_response.status == second_response.status == 200
    assert first_response.body == b"%PDF-render-1"
    assert second_response.body == b"%PDF-render-2"
