"""The invoice report shares reviewed notes and preserves evidence navigation."""
from PIL import Image
import sys
import ctypes
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import pypdfium2 as pdfium
import pypdfium2.raw as raw

from invoice_pdf import create_invoice_pdf


def test_report_contains_reviewed_notes_and_evidence_link(tmp_path):
    result = {"invoice": "one", "file": "factura.pdf", "summary": "Resumen €", "questions": ["¿Por qué?"],
              "rule_results": [{"rule_id": "r", "name": "Tax", "outcome": "failed", "message": "Old reason", "severity": "error", "evidence": {"page": 1, "box": [0.1, 0.1, 0.2, 0.2]}},
                               {"rule_id": "s", "name": "Other", "outcome": "failed", "message": "Missing receipt"},
                               {"rule_id": "t", "name": "Uncertain", "outcome": "unclear", "message": "Need clarification"}],
              "review": {"status": "draft", "rules": {"r": "passed"}, "rule_reasons": {"r": "Reviewed reason"}}}
    target = tmp_path / "report.pdf"
    create_invoice_pdf(result, [{"rule_id": "r", "page": 1, "number": 1}], [Image.new("RGB", (200, 300), "white")], target)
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


from test_export import add_invoice, bare_project, http, workspace  # noqa: E402, F401


def test_invoice_pdf_download_and_unchecked_error(http):
    slug = bare_project()
    add_invoice(slug, "pdf-one", confirm=False)
    response = http(f"/api/export/invoice-pdf/pdf-one?project={slug}")
    assert response.status == 200
    assert response.headers["Content-Type"] == "application/pdf"
    assert response.body.startswith(b"%PDF-")
    response = http(f"/api/export/invoice-pdf/missing?project={slug}")
    assert response.status == 400
    assert "no result" in response.json()["error"].lower()


def test_invoice_pdf_nested_export_route(http):
    slug = bare_project()
    add_invoice(slug, "pdf-one", confirm=False)
    response = http(f"/api/export/invoice/pdf-one/pdf?project={slug}")
    assert response.status == 200
    assert response.headers["Content-Type"] == "application/pdf"
    assert response.body.startswith(b"%PDF-")
    response = http(f"/api/export/invoice/missing/pdf?project={slug}")
    assert response.status == 400
    assert "no result" in response.json()["error"].lower()


def test_overlapping_pdf_downloads_are_complete(http, monkeypatch):
    """Hold the first response between rendering and reading until a second render has finished."""
    import threading
    from concurrent.futures import ThreadPoolExecutor
    import marks
    import server
    slug = bare_project()
    add_invoice(slug, "pdf-one", confirm=False)
    real_draw, real_send = marks.draw, server.Handler.send_file
    renders, second_rendered, first_sending = [], threading.Event(), threading.Event()

    def draw(*args, **kwargs):
        result = real_draw(*args, **kwargs)
        renders.append(result["pdf"])
        if len(renders) == 2:
            second_rendered.set()
        return result

    def send_file(self, path, download=False):
        if download and not first_sending.is_set():
            first_sending.set()
            second_rendered.wait(2)  # a second render may only finish here if requests really overlap
        return real_send(self, path, download)

    monkeypatch.setattr(marks, "draw", draw)
    monkeypatch.setattr(server.Handler, "send_file", send_file)
    url = f"/api/export/invoice-pdf/pdf-one?project={slug}"
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(http, url)
        assert first_sending.wait(10)
        responses = [first.result(), pool.submit(http, url).result()]
    for response in responses:
        assert response.status == 200
        assert len(response.body) == int(response.headers["Content-Length"])
        doc = pdfium.PdfDocument(response.body)
        text = " ".join(page.get_textpage().get_text_range() for page in doc)
        assert "pdf-one" in text and "Draft" in text
        assert len(doc) >= 2
        assert list(doc[len(doc) - 1].get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE]))
