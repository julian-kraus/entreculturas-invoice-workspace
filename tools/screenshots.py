"""Capture workspace screens with invented data in an isolated temporary workspace."""
from __future__ import annotations

import argparse
import sys
import tempfile
import threading
from pathlib import Path

from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "tools"))
sys.path.insert(0, str(REPO / "app"))

import common
import results
import server


def seed(root: Path) -> None:
    # The server imports PROJECTS by value, and file URLs resolve against ROOT.
    # Redirect both modules before any project or workspace data is accessed.
    common.ROOT = server.ROOT = root
    common.PROJECTS = server.PROJECTS = root / "projects"
    common.WORKSPACE_FILE = root / "workspace.json"
    project = common.PROJECTS / "synthetic"
    invoices = project / "invoices"
    invoices.mkdir(parents=True)
    (project / "guidelines").mkdir()
    (project / "guidelines" / "example.txt").write_text(
        "Synthetic guideline: document the purpose and keep proof of payment.\n", encoding="utf-8"
    )
    common.save_json(project / "project.json", {"name": "Synthetic demonstration project"})
    common.save_json(project / "invoice_types.json", [{"id": "DOC", "name": "Example invoice", "enabled": True}])
    common.save_json(project / "fields.json", [
        {"id": "F1", "type_id": "DOC", "name": "total_amount", "label": "Total", "kind": "amount"},
        {"id": "F2", "type_id": "DOC", "name": "invoice_number", "label": "Invoice number", "kind": "text"},
    ])
    common.save_json(project / "rules.json", [
        {"id": "R1", "type_id": "DOC", "name": "Payment evidence and project purpose", "check": "visual",
         "severity": "error", "status": "confirmed", "enabled": True},
        {"id": "R2", "type_id": "DOC", "name": "Invoice total is present", "check": "required",
         "field": "total_amount", "severity": "error", "status": "confirmed", "enabled": True},
    ])
    common.save_json(project / "learnings.json", [])
    common.set_current_project("synthetic")
    pages = []
    for number in (1, 2):
        image = Image.new("RGB", (400, 500), "white")
        draw = ImageDraw.Draw(image)
        for y, line in enumerate(("SYNTHETIC EXAMPLE - NOT A REAL INVOICE", f"Example invoice, page {number} of 2",
                                  "Supplier: Example organization", "Invoice number: DEMO-001",
                                  "Project supplies: 125.00 EUR", "This document is invented for layout review.")):
            draw.text((20, 40 + y * 55), line, fill="black")
        pages.append(image)
    pages[0].save(invoices / "example-invoice.pdf", save_all=True, append_images=pages[1:])
    explanation = ("The example document mentions project supplies, but the available payment evidence does not clearly "
                   "identify the transaction or explain how the entire amount relates to the project. "
                   "Please compare the supporting documents and record the reason for your decision.")
    from expenses import active_fields
    readings = {field["name"]: {"value": None, "status": "not_found"}
                for field in active_fields(common.load_config("synthetic"), "DOC")}
    readings.update({"total_amount": {"status": "found", "value": "125.00", "page": 1, "box": [0.1, 0.3, 0.7, 0.4]},
                     "invoice_number": {"status": "found", "value": "DEMO-001", "page": 1, "box": [0.1, 0.2, 0.7, 0.3]}})
    results.save("synthetic", "example-invoice", {
        "type_id": "DOC",
        "fields": readings,
        "visual": {"R1": {"verdict": "unclear", "reason": explanation, "page": 2, "box": [0.1, 0.2, 0.8, 0.4]}},
        "summary": "Synthetic checked invoice for layout review. The invoice and all details are invented.",
        "questions": ["Can the project team provide a separate proof of payment that identifies this transaction, "
                      "and explain which part of these supplies is charged to the project budget?",
                      "Does the supporting documentation cover the entire amount and the correct project period?"],
    })


def capture(output: Path, port: int) -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            for language in ("es", "en"):
                for width in (400, 1280):
                    context = browser.new_context(viewport={"width": width, "height": 900}, device_scale_factor=1)
                    try:
                        page = context.new_page()
                        page.add_init_script(f"localStorage.setItem('workspace-language', '{language}')")
                        page.goto(f"http://127.0.0.1:{port}/", wait_until="networkidle")
                        page.locator('#invoice-list [data-invoice-id="example-invoice"]').wait_for()
                        if page.locator('html').get_attribute('lang') != language:
                            raise RuntimeError(f"Language did not load: {language}")

                        def screenshot(screen: str) -> None:
                            path = output / f"{screen}-{language}-{width}.png"
                            page.screenshot(path=str(path), full_page=True, animations="disabled")
                            print(path, flush=True)

                        screenshot("invoice-list")
                        page.locator('#invoice-list [data-invoice-id="example-invoice"]').click()
                        page.locator('#invoice-detail .review-detail').wait_for()
                        page.locator('#invoice-detail img').first.wait_for()
                        page.wait_for_function("""() => {
                          const images = [...document.querySelectorAll('#invoice-detail img')];
                          return images.length >= 2 && images.every(image => image.complete && image.naturalWidth > 0);
                        }""")
                        page.get_by_text("Payment evidence and project purpose", exact=True).first.wait_for()
                        page.get_by_text("Can the project team provide a separate proof of payment", exact=False).wait_for()
                        screenshot("invoice-review")
                        page.locator('#tab-setup').click()
                        page.locator('#panel-setup:visible').wait_for()
                        screenshot("project-setup")
                        page.locator('#new-project-btn').click()
                        page.locator('#new-project-dialog[open]').wait_for()
                        screenshot("new-project")
                    finally:
                        context.close()
        finally:
            browser.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="directory for the PNG screenshots")
    args = parser.parse_args()
    output = args.output.resolve()
    # Avoid writing screenshots into project data or replacing the workspace file.
    if output == REPO / "projects" or output.is_relative_to(REPO / "projects") or output == REPO / "workspace.json":
        parser.error("Choose an output directory outside repository project data.")
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="invoice-screenshots-") as temporary:
        seed(Path(temporary).resolve())
        http = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        thread = threading.Thread(target=http.serve_forever, daemon=True)
        thread.start()
        try:
            capture(output, http.server_port)
        finally:
            http.shutdown()
            thread.join()
            http.server_close()


if __name__ == "__main__":
    main()
