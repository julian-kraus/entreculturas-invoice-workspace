"""Two in-flight downloads of one invoice's PDF both come back complete."""
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import pypdfium2 as pdfium
import pypdfium2.raw as raw

from test_export import add_invoice, bare_project, http, workspace  # noqa: F401


def test_overlapping_pdf_downloads_are_complete(http, monkeypatch):
    """The first download is held mid-response until the second request has reached the server."""
    import threading
    from concurrent.futures import ThreadPoolExecutor
    import server
    slug = bare_project()
    add_invoice(slug, "pdf-one", confirm=False)
    real_guard, real_send = server.Handler.guard, server.Handler.send_file
    arrivals, second_arrived = [], threading.Event()
    state = {"held": False}

    def guard(self, action):
        arrivals.append(self.path)
        if len(arrivals) == 2:
            second_arrived.set()
        return real_guard(self, action)

    def send_file(self, path, download=False):
        if download and not state["held"]:
            state["held"] = True
            assert second_arrived.wait(10), "the second download never arrived"
        return real_send(self, path, download)

    monkeypatch.setattr(server.Handler, "guard", guard)
    monkeypatch.setattr(server.Handler, "send_file", send_file)
    url = f"/api/export/invoice-pdf/pdf-one?project={slug}"
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(http, url)
        while not arrivals:
            time.sleep(0.01)
        second = pool.submit(http, url)
        responses = [first.result(), second.result()]
    for response in responses:
        assert response.status == 200
        assert len(response.body) == int(response.headers["Content-Length"])
        doc = pdfium.PdfDocument(response.body)
        text = " ".join(page.get_textpage().get_text_range() for page in doc)
        assert "pdf-one" in text and "Draft" in text
        assert len(doc) >= 2
        assert list(doc[len(doc) - 1].get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE]))
