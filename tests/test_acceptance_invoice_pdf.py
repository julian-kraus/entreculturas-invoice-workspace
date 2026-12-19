"""#42 one formatted, navigable invoice PDF: results report followed by the annotated original pages.

Acceptance tests written before the implementation. Invented data only.

Interfaces used:
- GET /api/export/invoice/<invoice>/pdf?project=<slug> (new route; the name is the most likely one, the task
  only says "a new invoice export route" next to the existing /api/export/invoice/<invoice> JSON route).
- results.save / results.save_review / results.detail_state()["marked_pdf"] (existing): the stored
  per-version marked PDF must use the same combined format.
- export.export_table with the computed:invoice_notes column (existing): the spreadsheet notes cell that the
  report's values must equal.

Font coverage: the plan bundles an open-licence Unicode TTF such as DejaVu Sans or Noto Sans. Neither has CJK
ideographs or colour emoji, so for those characters the tests only require that rendering succeeds and the
surrounding Latin text (accents, ñ, €, ¿) survives intact in the extracted text.
"""

import ctypes
import re
import unicodedata

import pypdfium2
import pypdfium2.raw as pdfium_c
from PIL import Image

from test_export import common, http, ok, results, workspace  # noqa: F401

ORIGINAL_PAGES = 4
MARGIN = 18  # points; every extracted character must lie at least this far inside the page edge
OVERLAP = 2.0  # points; two text segments overlapping more than this in both directions overlap visibly
DRAFT_WORDS = ("draft", "borrador")
CONFIRMED_WORDS = ("confirmed", "confirmad")
FAILED_COLOR, PASSED_COLOR = (190, 50, 40), (30, 125, 80)

SHORT_RULES = [  # (rule id, name); names are unique, short and never a substring of one another
    ("R1", "Stamp ALPHA"), ("R2", "Signature BRAVO"), ("R3", "Receipt CHARLIE"), ("R4", "Payment DELTA"),
]
AI_REASON_R1 = "Stamp visible near the total."
REVIEW_REASON_R1 = "Reviewer says the stamp belongs to another supplier."
SUMMARY = "Office supplies bought for the spring workshop."
QUESTIONS = ["Is the proof of payment in a separate file?", "Who signed on behalf of the association?"]
HIDDEN_VALUE = "HIDDENVALUE"
R1_BOX, R2_BOX, TOTAL_BOX, HIDDEN_BOX = [0.1, 0.1, 0.5, 0.3], [0.2, 0.5, 0.7, 0.8], [0.6, 0.6, 0.9, 0.7], [0.1, 0.1, 0.9, 0.9]


# -- project and invoices ---------------------------------------------------------------------

def make_project(slug="demo"):
    base = common.PROJECTS / slug
    (base / "invoices").mkdir(parents=True)
    common.save_json(base / "project.json", {"name": "Demo", "period_start": "2025-01-01", "period_end": "2025-12-31"})
    common.save_json(base / "invoice_types.json", [{"id": "DOC", "name": "Document", "enabled": True},
                                                   {"id": "LONG", "name": "Long document", "enabled": True},
                                                   {"id": "EMPTY", "name": "Empty document", "enabled": True}])
    fields = [{"id": f"{t}_TOTAL", "type_id": t, "name": "total_amount", "label": "Total", "kind": "amount"}
              for t in ("DOC", "LONG", "EMPTY")]
    fields.append({"id": "DOC_SECRET", "type_id": "DOC", "name": "secret_code", "label": "Secret code",
                   "kind": "text", "enabled": False})
    common.save_json(base / "fields.json", fields)
    rules = [{"id": rule_id, "type_id": "DOC", "name": name, "check": "visual", "severity": "error",
              "status": "confirmed", "enabled": True} for rule_id, name in SHORT_RULES]
    rules += [{"id": f"L{i:02d}", "type_id": "LONG", "name": f"Long rule {i:02d}", "check": "visual",
               "severity": "error", "status": "confirmed", "enabled": True} for i in range(LONG_RULES)]
    common.save_json(base / "rules.json", rules)
    common.save_json(base / "learnings.json", [])
    common.set_current_project(slug)
    return slug


def add_source(slug, invoice_id, pages=ORIGINAL_PAGES, original_name=None):
    folder = common.project_dir(slug) / "invoices"
    images = [Image.new("RGB", (600, 800), "white") for _ in range(pages)]
    images[0].save(folder / f"{invoice_id}.pdf", save_all=True, append_images=images[1:])
    if original_name:
        common.save_json(folder / ".upload-names" / f"{invoice_id}.json",
                         {"file": f"{invoice_id}.pdf", "original": original_name})


def short_reading():
    return {
        "type_id": "DOC",
        "summary": SUMMARY,
        "questions": list(QUESTIONS),
        "fields": {"total_amount": {"status": "found", "value": "125.00", "page": 2, "box": TOTAL_BOX},
                   "secret_code": {"status": "found", "value": HIDDEN_VALUE, "page": 3, "box": HIDDEN_BOX}},
        "visual": {
            "R1": {"verdict": "pass", "reason": AI_REASON_R1, "page": 2, "box": R1_BOX},
            "R2": {"verdict": "pass", "reason": "Signature matches the beneficiary.", "page": 4, "box": R2_BOX},
            "R3": {"verdict": "unclear", "reason": "The receipt copy is too faint to read."},
            "R4": {"verdict": "fail", "reason": "No proof of payment was attached."},
        },
    }


def add_short(slug, invoice_id="short", review="draft"):
    """Four original pages; evidence only on pages 2 (R1) and 4 (R2). R1 is overridden to failed by a reviewer."""
    add_source(slug, invoice_id)
    results.save(slug, invoice_id, short_reading())
    if review:
        results.save_review(slug, invoice_id, {
            "revision": results.detail_state(slug, invoice_id)["revision"], "status": review,
            "rules": {"R1": "failed"}, "rule_reasons": {"R1": REVIEW_REASON_R1}})
    return invoice_id


def add_other(slug):
    """Another invoice in the same project whose data must never appear in the first invoice's PDF."""
    add_source(slug, "zebra", pages=1)
    reading = short_reading() | {"summary": "ZEBRA other summary.", "questions": ["ZEBRA other question?"]}
    reading["fields"] = {}
    reading["visual"] = {rule_id: {"verdict": "fail", "reason": f"ZEBRA reason {rule_id}."} for rule_id, _ in SHORT_RULES}
    results.save(slug, "zebra", reading)


LONG_RULES = 40
LONG_NAME = ("Factura-Señora-Ñúñez-café-" * 10)[:196] + ".pdf"
LONG_FINDING = " ".join(f"lng{j:04d}" for j in range(700))[:4996] + " end"
UNICODE_SUMMARY = "Compra de café para la Señora Ñúñez: 1.234,56 € en Cádiz. 東京 🎉"
UNICODE_QUESTION = "¿Quién firmó el recibo de 50 € en Málaga? 東京 🎉"


def long_reason(i):
    return f"Reason {i:02d} " + " ".join(f"w{i:02d}x{j:02d}" for j in range(70))


def add_long(slug, invoice_id="long"):
    add_source(slug, invoice_id, pages=2, original_name=LONG_NAME)
    verdicts = ("pass", "fail", "unclear")
    visual = {f"L{i:02d}": {"verdict": verdicts[i % 3], "reason": long_reason(i)} for i in range(LONG_RULES)}
    visual["L00"]["reason"] = LONG_FINDING
    visual["L01"] |= {"page": 2, "box": [0.2, 0.2, 0.4, 0.4]}
    results.save(slug, invoice_id, {"type_id": "LONG", "summary": UNICODE_SUMMARY,
                                    "questions": [UNICODE_QUESTION], "visual": visual,
                                    "fields": {"total_amount": {"status": "found", "value": "1.234,56"}}})
    return invoice_id


def add_empty(slug, invoice_id="empty"):
    """No summary, no questions and no applicable rules: every report section is empty."""
    add_source(slug, invoice_id, pages=1)
    results.save(slug, invoice_id, {"type_id": "EMPTY", "summary": "", "questions": [], "fields": {}, "visual": {}})
    return invoice_id


# -- reading the PDF --------------------------------------------------------------------------

def fetch(http, slug, invoice_id):  # noqa: F811
    return http(f"/api/export/invoice/{invoice_id}/pdf?project={slug}")


def fetch_pdf(http, slug, invoice_id):  # noqa: F811
    response = ok(fetch(http, slug, invoice_id))
    assert response.headers.get("Content-Type", "").startswith("application/pdf")
    assert response.body.startswith(b"%PDF")
    return pypdfium2.PdfDocument(response.body)


def stored_pdf(slug, invoice_id):
    marked = results.detail_state(slug, invoice_id)["marked_pdf"]
    path = common.ROOT / marked
    assert path.is_file(), marked
    return pypdfium2.PdfDocument(path.read_bytes())


def squash(text):
    """Text without whitespace or control/format characters, so line wrapping does not matter.

    PDFium reports a hyphen that ends a line as U+FFFE; it stands for the original '-'."""
    text = text.replace("￾", "-")
    return "".join(c for c in text if not c.isspace() and unicodedata.category(c) not in ("Cc", "Cf", "Co"))


def page_text(document, index):
    return document[index].get_textpage().get_text_range()


def report_count(document, original_pages):
    count = len(document) - original_pages
    assert count >= 1, "the PDF must start with at least one report page"
    return count


def report_text(document, original_pages):
    return "\n".join(page_text(document, i) for i in range(report_count(document, original_pages)))


def in_order(expected, text):
    """Every word of `expected` appears in `text`, in order (page headers or footers may sit between words)."""
    haystack, position = squash(text), 0
    for word in expected.split():
        found = haystack.find(squash(word), position)
        if found < 0:
            return False
        position = found + len(squash(word))
    return True


def links(document, index):
    """Link annotations on a page: their rectangle (left, bottom, right, top) and target page index (-1 if none)."""
    page = document[index]
    found, position, link = [], ctypes.c_int(0), pdfium_c.FPDF_LINK()
    while pdfium_c.FPDFLink_Enumerate(page.raw, ctypes.byref(position), ctypes.byref(link)):
        destination = pdfium_c.FPDFLink_GetDest(document.raw, link)
        if not destination:
            action = pdfium_c.FPDFLink_GetAction(link)
            if action:
                destination = pdfium_c.FPDFAction_GetDest(document.raw, action)
        target = pdfium_c.FPDFDest_GetDestPageIndex(document.raw, destination) if destination else -1
        rect = pdfium_c.FS_RECTF()
        assert pdfium_c.FPDFLink_GetAnnotRect(link, ctypes.byref(rect))
        found.append({"page": index, "target": target,
                      "rect": (min(rect.left, rect.right), min(rect.top, rect.bottom),
                               max(rect.left, rect.right), max(rect.top, rect.bottom))})
    return found


def report_links(document, original_pages):
    return [link for i in range(report_count(document, original_pages)) for link in links(document, i)]


def band_text(document, index, bottom, top):
    page = document[index]
    return page.get_textpage().get_text_bounded(0, bottom - 1, page.get_width(), top + 1)


def name_positions(document, index, name):
    """(bottom, top) of every occurrence of `name` on the page."""
    textpage = document[index].get_textpage()
    searcher = textpage.search(name, match_case=True)
    spots = []
    while (hit := searcher.get_next()) is not None:
        start, count = hit
        boxes = [textpage.get_charbox(i) for i in range(start, start + count)]
        spots.append((min(b[1] for b in boxes), max(b[3] for b in boxes)))
    return spots


def finding_for_link(document, link, names):
    """The finding whose name sits on the link's line, or is the nearest name above it on the same page."""
    middle = (link["rect"][1] + link["rect"][3]) / 2
    best = None
    for name in names:
        for bottom, top in name_positions(document, link["page"], name):
            if top + 3 >= middle:  # PDF y grows upwards: the name is on this line or above it
                distance = max(0.0, bottom - middle)
                if best is None or distance < best[0]:
                    best = (distance, name)
    return best[1] if best else None


def assert_layout_is_clean(document, original_pages, out_dir):
    """Render every page to PNG and check report text stays inside the margins without overlapping lines."""
    for index in range(len(document)):
        image = document[index].render(scale=1.5).to_pil()
        image.save(out_dir / f"page-{index + 1}.png")
        assert image.width > 0 and image.height > 0
    for index in range(report_count(document, original_pages)):
        page = document[index]
        width, height = page.get_width(), page.get_height()
        textpage = page.get_textpage()
        assert textpage.count_chars() > 0, f"report page {index + 1} has no selectable text"
        for char in range(textpage.count_chars()):
            letter = textpage.get_text_range(char, 1)
            if not letter.strip():
                continue
            left, bottom, right, top = textpage.get_charbox(char)
            if left == right == bottom == top == 0:
                continue
            assert (left >= MARGIN and right <= width - MARGIN and bottom >= MARGIN and top <= height - MARGIN), (
                f"report page {index + 1}: {letter!r} at {(left, bottom, right, top)} is outside the margins "
                f"of a {width}x{height} page")
        rects = [textpage.get_rect(i) for i in range(textpage.count_rects())]
        for i, first in enumerate(rects):
            for second in rects[i + 1:]:
                across = min(first[2], second[2]) - max(first[0], second[0])
                down = min(first[3], second[3]) - max(first[1], second[1])
                assert not (across > OVERLAP and down > OVERLAP), (
                    f"report page {index + 1}: text at {first} overlaps text at {second}")


def spreadsheet_notes(slug, invoice_id):
    import export
    layout = {"id": "notes", "name": "Notes", "locale": "en", "sort": ["selection"],
              "columns": [{"header": "Notes", "source": "computed:invoice_notes"}]}
    table = export.export_table(slug, layout, {"invoices": [invoice_id], "include_drafts": True})
    assert table["rows"], "the invoice must be in the spreadsheet export"
    return table["rows"][0][-1]


def note_sections(slug, invoice_id):
    import export
    return export.invoice_note_sections(common.load_json(common.result_path(slug, invoice_id)))


# -- the route -----------------------------------------------------------------------------

def test_route_returns_report_pages_then_the_annotated_original_pages(http, tmp_path):
    slug = make_project()
    add_short(slug)
    document = fetch_pdf(http, slug, "short")
    reports = report_count(document, ORIGINAL_PAGES)
    assert len(document) == reports + ORIGINAL_PAGES
    for index in range(reports):
        assert page_text(document, index).strip(), "report pages are real text, not pictures"
    assert_layout_is_clean(document, ORIGINAL_PAGES, tmp_path)


def test_annotated_pages_keep_todays_marks_and_numbers(http, tmp_path):
    slug = make_project()
    add_short(slug)
    document = fetch_pdf(http, slug, "short")
    reports = report_count(document, ORIGINAL_PAGES)
    from marks import draw
    drawn = draw(slug, "short", out_dir=tmp_path / "today", save_pages=True)
    assert len(drawn["pages"]) == ORIGINAL_PAGES
    for number, png in enumerate(drawn["pages"], start=1):
        expected = Image.open(common.ROOT / png).convert("RGB")
        page = document[reports + number - 1]
        actual = page.render(scale=expected.width / page.get_width()).to_pil().convert("RGB").resize(expected.size)
        difference = sum(abs(a - b) for a, b in zip(actual.tobytes(), expected.tobytes())) / len(expected.tobytes())
        assert difference < 6, f"original page {number} differs from today's marked page ({difference:.1f})"

    def pixel(number, x, y):
        page = document[reports + number - 1]
        image = page.render(scale=2).to_pil().convert("RGB")
        return image.getpixel((min(image.width - 1, int(x * image.width) + 2), int(y * image.height)))

    def close(color, expected):
        return all(abs(c - e) <= 45 for c, e in zip(color, expected))

    assert close(pixel(2, R1_BOX[0], (R1_BOX[1] + R1_BOX[3]) / 2), FAILED_COLOR), "R1 is failed after the review"
    assert close(pixel(4, R2_BOX[0], (R2_BOX[1] + R2_BOX[3]) / 2), PASSED_COLOR)
    assert min(pixel(3, HIDDEN_BOX[0], 0.5)) > 235, "a switched-off field gets no mark"
    assert min(pixel(1, 0.1, 0.5)) > 235


def test_invoice_without_a_result_gets_a_plain_error(http):
    slug = make_project()
    add_short(slug)
    add_source(slug, "unchecked", pages=1)
    fetch_pdf(http, slug, "short")  # the route exists and serves checked invoices
    for invoice_id in ("unchecked", "missing"):
        response = fetch(http, slug, invoice_id)
        assert response.status in (400, 404), response.status
        assert not response.headers.get("Content-Type", "").startswith("application/pdf")
        assert not response.body.startswith(b"%PDF")
        assert response.json().get("error")


# -- report content ---------------------------------------------------------------------------

def test_report_holds_identity_draft_status_summary_findings_and_questions(http):
    slug = make_project()
    add_short(slug, review="draft")
    document = fetch_pdf(http, slug, "short")
    text = report_text(document, ORIGINAL_PAGES)
    flat = squash(text).lower()
    assert squash("short.pdf") in squash(text)
    assert any(word in flat for word in DRAFT_WORDS), "an unconfirmed invoice is visibly marked as a draft"
    notes = squash(spreadsheet_notes(slug, "short"))
    sections = note_sections(slug, "short")
    assert {f["outcome"] for f in sections["findings"]} == {"passed", "failed", "unclear"}
    values = [sections["summary"], *sections["questions"]]
    for finding in sections["findings"]:
        values += [finding["name"], finding["message"]]
        assert squash(finding["outcome"]).lower() in notes.lower()
        assert squash(finding["outcome"]).lower() in flat, f"the outcome of {finding['name']} is missing"
    for value in values:
        assert value and squash(value) in notes, f"{value!r} is not in the spreadsheet notes cell"
        assert squash(value) in squash(text), f"{value!r} is not in the report"
    assert SUMMARY in values and all(question in values for question in QUESTIONS)


def test_reviewer_override_wins_in_report_and_notes(http):
    slug = make_project()
    add_short(slug, review="confirmed")
    text = report_text(fetch_pdf(http, slug, "short"), ORIGINAL_PAGES)
    notes = spreadsheet_notes(slug, "short")
    for output in (text, notes):
        assert squash(REVIEW_REASON_R1) in squash(output)
        assert squash(AI_REASON_R1) not in squash(output)
    flat = squash(text).lower()
    assert any(word in flat for word in CONFIRMED_WORDS)
    assert not any(word in flat for word in DRAFT_WORDS), "a confirmed invoice is not labelled as a draft"


def test_findings_are_grouped_by_final_outcome(http):
    slug = make_project()
    add_short(slug, review="confirmed")
    text = squash(report_text(fetch_pdf(http, slug, "short"), ORIGINAL_PAGES))
    outcome = {f["name"]: f["outcome"] for f in note_sections(slug, "short")["findings"]}
    assert outcome["Stamp ALPHA"] == "failed"  # the reviewer's decision, not the assistant's pass
    order = sorted(outcome, key=lambda name: text.rfind(squash(name)))
    assert all(text.rfind(squash(name)) >= 0 for name in order)
    sequence = [outcome[name] for name in order]
    groups = [kind for i, kind in enumerate(sequence) if i == 0 or sequence[i - 1] != kind]
    assert len(groups) == len(set(groups)), f"findings are not grouped by final outcome: {sequence}"


def test_no_data_from_other_invoices_or_switched_off_fields(http):
    slug = make_project()
    add_short(slug)
    add_other(slug)
    document = fetch_pdf(http, slug, "short")
    text = "\n".join(page_text(document, i) for i in range(len(document)))
    assert "zebra" not in squash(text).lower()
    assert HIDDEN_VALUE.lower() not in squash(text).lower()


# -- links ------------------------------------------------------------------------------------

def test_findings_link_to_their_evidence_page_only_when_evidence_exists(http):
    slug = make_project()
    add_short(slug, review="confirmed")
    document = fetch_pdf(http, slug, "short")
    reports = report_count(document, ORIGINAL_PAGES)
    names = [name for _, name in SHORT_RULES]
    evidence = {"Stamp ALPHA": 2, "Signature BRAVO": 4}
    all_links = report_links(document, ORIGINAL_PAGES)
    assert all(0 <= link["target"] < len(document) for link in all_links if link["target"] != -1)
    to_original = [link for link in all_links if link["target"] >= reports]
    linked = {}
    for link in to_original:
        name = finding_for_link(document, link, names)
        assert name in evidence, f"a link to page index {link['target']} belongs to {name!r}, which has no evidence"
        assert link["target"] == reports + evidence[name] - 1, (name, link["target"])
        linked[name] = link
    assert set(linked) == set(evidence), "every finding with evidence links to its evidence page"
    for name, link in linked.items():
        line = band_text(document, link["page"], link["rect"][1], link["rect"][3])
        numbers = set(re.findall(r"\d+", line))
        assert {str(evidence[name]), str(reports + evidence[name])} & numbers, (
            f"{name}: the link line {line!r} does not name the evidence page")
    assert {link["target"] - reports + 1 for link in to_original} == {2, 4}, "pages 1 and 3 hold no evidence"
    for name in set(names) - set(evidence):
        page = max(i for i in range(reports) if name_positions(document, i, name))
        bottom, top = name_positions(document, page, name)[-1]
        line = band_text(document, page, bottom, top)
        assert not re.search(r"(?i)(page|página|pág\.?|p\.)\s*\d", line), f"{name} claims a page: {line!r}"
        assert not any(link["page"] == page and link["target"] >= reports
                       and link["rect"][1] <= top + 1 and link["rect"][3] >= bottom - 1 for link in all_links), (
            f"{name} has no evidence but has a link to an original page")


def test_contents_entries_are_internal_links_to_the_findings(http):
    slug = make_project()
    add_short(slug, review="confirmed")
    document = fetch_pdf(http, slug, "short")
    reports = report_count(document, ORIGINAL_PAGES)
    contents = [link for link in report_links(document, ORIGINAL_PAGES) if 0 <= link["target"] < reports]
    assert contents, "the report has a clickable contents list"
    names = [name for _, name in SHORT_RULES]
    reached = set()
    for link in contents:
        label = band_text(document, link["page"], link["rect"][1], link["rect"][3])
        label = squash(re.sub(r"[\s.·…\d]+$", "", label.strip()))
        assert label, f"contents link on page {link['page'] + 1} has no label"
        target = squash(page_text(document, link["target"]))
        assert label[:15] in target, f"contents entry {label!r} does not lead to a page showing it"
        reached |= {name for name in names if squash(name) in target}
    assert reached, "the contents list leads to the findings"


# -- long, Unicode and empty reports ----------------------------------------------------------

def test_long_unicode_report_spans_pages_without_clipping_or_losing_text(http, tmp_path):
    slug = make_project()
    add_long(slug)
    document = fetch_pdf(http, slug, "long")
    reports = report_count(document, 2)
    assert reports > 3, f"the long fixture must produce more than 3 report pages, got {reports}"
    assert len(LONG_NAME) == 200 and len(LONG_FINDING) == 5000
    assert_layout_is_clean(document, 2, tmp_path)
    text = report_text(document, 2)
    assert squash(LONG_NAME) in squash(text), "the 200-character file name is shown in full"
    assert in_order(LONG_FINDING, text), "the 5,000-character finding is shown in full"
    for i in range(1, LONG_RULES):
        assert squash(f"Long rule {i:02d}") in squash(text), f"Long rule {i:02d} is missing"
        assert in_order(long_reason(i), text), f"the reason of Long rule {i:02d} is incomplete"
    # Latin text with accents, ñ, € and ¿ must survive exactly; CJK and emoji may be missing from the font.
    assert squash("Compra de café para la Señora Ñúñez: 1.234,56 € en Cádiz.") in squash(text)
    assert squash("¿Quién firmó el recibo de 50 € en Málaga?") in squash(text)
    notes = squash(spreadsheet_notes(slug, "long"))
    for value in (squash("Compra de café para la Señora Ñúñez"), squash("¿Quién firmó el recibo de 50 €")):
        assert value in notes
    all_links = report_links(document, 2)
    to_original = [link for link in all_links if link["target"] >= reports]
    assert {link["target"] for link in to_original} == {reports + 1}, "only Long rule 01 has evidence (page 2)"
    contents = [link for link in all_links if 0 <= link["target"] < reports]
    assert any(link["target"] > link["page"] for link in contents), "contents lead to findings on later pages"


def test_report_with_empty_sections_renders(http, tmp_path):
    slug = make_project()
    add_empty(slug)
    document = fetch_pdf(http, slug, "empty")
    reports = report_count(document, 1)
    assert len(document) == reports + 1
    assert_layout_is_clean(document, 1, tmp_path)
    text = squash(report_text(document, 1)).lower()
    assert "empty.pdf" in text
    assert any(word in text for word in DRAFT_WORDS)


# -- the stored marked PDF uses the same format -----------------------------------------------

def test_stored_marked_pdf_is_the_same_combined_report(http):
    slug = make_project()
    add_short(slug, review="draft")
    served = fetch_pdf(http, slug, "short")
    stored = stored_pdf(slug, "short")
    reports = report_count(served, ORIGINAL_PAGES)
    assert len(stored) == len(served)
    stored_text = squash(report_text(stored, ORIGINAL_PAGES)).lower()
    assert any(word in stored_text for word in DRAFT_WORDS)
    for value in (SUMMARY, REVIEW_REASON_R1, *QUESTIONS, *(name for _, name in SHORT_RULES)):
        assert squash(value).lower() in stored_text
    assert {link["target"] for link in report_links(stored, ORIGINAL_PAGES) if link["target"] >= reports} == {
        reports + 1, reports + 3}
    results.save_review(slug, "short", {"revision": results.detail_state(slug, "short")["revision"],
                                        "status": "confirmed", "rules": {"R1": "failed"},
                                        "rule_reasons": {"R1": REVIEW_REASON_R1}})
    confirmed = squash(report_text(stored_pdf(slug, "short"), ORIGINAL_PAGES)).lower()
    assert any(word in confirmed for word in CONFIRMED_WORDS)
    assert not any(word in confirmed for word in DRAFT_WORDS)
