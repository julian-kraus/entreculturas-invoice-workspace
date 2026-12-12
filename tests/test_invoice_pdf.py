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


def test_export_view_pdf_links_generate_current_report(http, tmp_path):
    import json
    import shutil
    import subprocess
    import pytest
    import common
    import results

    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is needed to exercise the export view")
    slug = bare_project()
    ids = ["legacy", "no-stored"]
    for invoice_id in ids:
        add_invoice(slug, invoice_id, confirm=invoice_id == "legacy")
        path = results.result_path(slug, invoice_id)
        result = json.loads(path.read_text())
        result.update(summary="Current summary", questions=["Current question?"])
        path.write_text(json.dumps(result))
    (common.ROOT / results.detail_state(slug, "no-stored")["marked_pdf"]).unlink()
    details = {i: http(f"/api/export/invoice/{i}?project={slug}").json() for i in ids}
    assert details["legacy"]["marked_pdf_url"]
    assert not details["no-stored"]["marked_pdf_url"]
    app = Path(__file__).resolve().parents[1] / "app"
    (tmp_path / "package.json").write_text('{"type":"module"}')
    for name, exposed in (("export-layouts.js", "loadPreview"), ("workspace-exports.js", "loadInvoiceOptions")):
        (tmp_path / name).write_text((app / name).read_text() + f"\nexport {{ {exposed} }};\n")
    (tmp_path / "workspace-tools.js").write_text('export const historyDetails = null, historyRow = null, loadProjectHistory = null;')
    (tmp_path / "workspace.js").write_text('''
export const state = {current: "project", tab: "export", exportDraft: [{id:"layout", columns:[{}]}],
  exportSaved: [], exportLayout:"layout", exportPick:new Set(), exportSelection:{}, invoices:[]};
export let details = {};
export const setDetails = value => details = value;
export const api = async (method, path) => path === "/api/exports/rows" ? globalThis.preview : details[decodeURIComponent(path.split("/").pop())];
export const projectUrl = (path, project = state.current) => path + "?project=" + project;
export const clone = x => structuredClone(x);
export const el = (tag, attrs = {}, ...children) => ({tag, ...attrs, children: children.flat(Infinity), isConnected:true,
  append(...items) {this.children.push(...items)}, replaceChildren(...items) {this.children = items}, addEventListener() {}});
export const button = (text) => el("button", {text});
export const askConfirm = null, clipboardTable = null, confirmLeave = null, copyText = null, notify = null,
  spreadsheetLiteral = x => x, when = x => x;
''')
    (tmp_path / "test.js").write_text('''
globalThis.window = {addEventListener(){}};
globalThis.sessionStorage = {getItem(){return null}};
const nodes = {};
globalThis.document = {getElementById(id){return nodes[id]}, querySelectorAll(){return []}};
const {state, setDetails, el} = await import("./workspace.js");
const {loadPreview} = await import("./export-layouts.js");
const {loadInvoiceOptions} = await import("./workspace-exports.js");
setDetails(JSON.parse(process.argv[2]));
const links = [];
for (const id of Object.keys(JSON.parse(process.argv[2]))) {
  state.invoices = [{id, file:id}];
  globalThis.preview = {rows:[["value"]], headers:["Header"], row_ids:[[id]], row_count:1, invoice_count:1};
  nodes["export-preview"] = el("div"); nodes["export-preview-status"] = el("div");
  nodes["export-preview"].replaceChildren = (...children) => {nodes["export-invoice-pdfs"] = children.find(x => x?.id === "export-invoice-pdfs")};
  await loadPreview(); await Promise.resolve();
  links.push(nodes["export-invoice-pdfs"].children[0]?.href || null);
  const container = el("div");
  await loadInvoiceOptions(container, id, "project", () => true);
  links.push(container.children[0]?.children.find(x => x?.tag === "a")?.href || null);
}
process.stdout.write(JSON.stringify(links));
''')
    run = subprocess.run([node, str(tmp_path / "test.js"), json.dumps(details)], check=True, capture_output=True, text=True)
    links = json.loads(run.stdout)
    assert len(links) == 4
    for link in links:
        assert link
        response = http(link.replace("project=project", f"project={slug}"))
        assert response.status == 200
        doc = pdfium.PdfDocument(response.body)
        text = " ".join(page.get_textpage().get_text_range() for page in doc)
        assert "Current summary" in text and "Current question?" in text
        assert len(doc) >= 2
        position, found = ctypes.c_int(0), raw.FPDF_LINK()
        assert raw.FPDFLink_Enumerate(doc[0].raw, ctypes.byref(position), ctypes.byref(found))
