"""Two overlapping downloads of one invoice's PDF must not share a rendered file.

The request guard normally holds the project lock for a whole GET, which hides the race.
The guard is bypassed here so only the lock inside the renderer remains, which is the
window in which one download could read a file that another one is rewriting.
"""
import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "app")]

import pypdfium2 as pdfium
import pypdfium2.raw as raw

import marks
import server
from test_export import add_invoice, bare_project, http, workspace  # noqa: E402, F401


def test_overlapping_pdf_downloads_do_not_share_a_file(http, monkeypatch):
    slug = bare_project()
    add_invoice(slug, "pdf-one", confirm=False)
    real_draw, real_send = marks.draw, server.Handler.send_file
    rendered, first_snapshot = [], {}
    second_rendered, first_held = threading.Event(), threading.Event()
    state_lock = threading.Lock()

    def draw(*args, **kwargs):
        result = real_draw(*args, **kwargs)
        with state_lock:
            rendered.append(result["pdf"])
            if len(rendered) == 2:
                second_rendered.set()
        return result

    def send_file(self, path, download=False):
        with state_lock:
            is_first = download and not first_snapshot
            if is_first:
                first_snapshot["path"] = path
        if is_first:
            first_snapshot["bytes"] = path.read_bytes()
            first_snapshot["mtime"] = os.stat(path).st_mtime_ns
            first_held.set()
            assert second_rendered.wait(20), "the second download never finished rendering"
            first_snapshot["mtime_after_hold"] = os.stat(path).st_mtime_ns if path.exists() else None
            first_snapshot["bytes_after_hold"] = path.read_bytes() if path.exists() else None
        return real_send(self, path, download)

    monkeypatch.setattr(marks, "draw", draw)
    monkeypatch.setattr(server.Handler, "send_file", send_file)
    monkeypatch.setattr(server.Handler, "guard", _unlocked_guard)
    url = f"/api/export/invoice-pdf/pdf-one?project={slug}"
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(http, url)
        assert first_held.wait(20)
        second = pool.submit(http, url)
        responses = [first.result(), second.result()]

    assert len(set(rendered)) == 2
    assert first_snapshot["mtime_after_hold"] == first_snapshot["mtime"]
    assert first_snapshot["bytes_after_hold"] == first_snapshot["bytes"]
    assert responses[0].body == first_snapshot["bytes"]
    for response in responses:
        assert response.status == 200
        assert len(response.body) == int(response.headers["Content-Length"])
        doc = pdfium.PdfDocument(response.body)
        text = " ".join(page.get_textpage().get_text_range() for page in doc)
        assert "pdf-one" in text and "Draft" in text
        assert len(doc) >= 2
        assert list(doc[len(doc) - 1].get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE]))


def _unlocked_guard(handler, action):
    try:
        action()
    except Exception as error:  # same reporting as the real guard
        handler.send_json({"error": str(error)}, 500)
