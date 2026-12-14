"""Render a searchable results report followed by the marked invoice pages."""
from pathlib import Path

from fpdf import FPDF

from export import invoice_note_sections

FONT = Path(__file__).parent / "fonts" / "NotoSans.ttf"
TEXT = {"title": "Invoice findings", "document": "Document", "review": "Review",
        "draft": "Draft", "confirmed": "Confirmed", "contents": "Contents", "summary": "Summary",
        "findings": "Findings", "questions": "Questions", "empty": "None", "page": "Page", "mark": "mark",
        "passed": "Passed", "failed": "Failed", "unclear": "Unclear", "not_applicable": "Not applicable",
        "missing_glyphs": "Some characters could not be shown in this PDF. Check the original document."}


def _texts(value):
    """Every string inside the report data, however deeply nested."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _texts(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _texts(item)


def _has_missing_glyphs(texts, cmap) -> bool:
    # The font cannot draw these characters and fpdf2 only logs them, so the
    # report says so instead of dropping them silently. Whitespace and control
    # characters are layout, not glyphs.
    return any(ord(char) not in cmap and not char.isspace() and char.isprintable()
               for text in texts for char in text)


def create_invoice_pdf(result, marks, images, target):
    sections = invoice_note_sections(result)
    pdf = FPDF()
    pdf.set_auto_page_break(True, margin=18)
    pdf.set_margins(18, 18, 18)
    pdf.add_font("Noto", fname=str(FONT))
    pdf.add_page()
    pdf.set_font("Noto", size=17)
    pdf.multi_cell(0, 9, TEXT["title"])
    pdf.set_font("Noto", size=10)

    def paragraph(value, link=None):
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(0, 6, str(value), link=link)
        pdf.ln(2)

    document = result.get("display_file") or result.get("file") or result.get("invoice", "")
    if _has_missing_glyphs(_texts([document, sections, result.get("coverage")]), pdf.fonts["noto"].cmap):
        paragraph(TEXT["missing_glyphs"])
    paragraph(f'{TEXT["document"]}: {document}')
    status = TEXT["confirmed"] if (result.get("review") or {}).get("status") == "confirmed" else TEXT["draft"]
    paragraph(f'{TEXT["review"]}: {status}')
    paragraph(f'Check result: {result.get("status", "") or "Not checked"}')
    coverage = (result.get("coverage") or {}).get("state", "unknown")
    if coverage != "complete":
        paragraph(f'Coverage: {coverage}')
    outdated = (result.get("coverage") or {}).get("outdated_rules") or []
    if outdated:
        paragraph("Some saved findings refer to rules that no longer apply: " + ", ".join(outdated))
    targets = {key: pdf.add_link() for key in ("summary", "findings", "questions")}
    paragraph(TEXT["contents"])
    for key, link in targets.items():
        paragraph(TEXT[key], link)

    def heading(key):
        pdf.set_link(targets[key], page=pdf.page_no(), y=pdf.get_y())
        pdf.set_font("Noto", size=14)
        paragraph(TEXT[key])
        pdf.set_font("Noto", size=10)

    heading("summary")
    paragraph(sections["summary"] or TEXT["empty"])
    heading("findings")
    evidence_links = []
    findings = sections["findings"]
    if not findings:
        paragraph(TEXT["empty"])
    previous_outcome = None
    for finding in sorted(findings, key=lambda item: {"passed": 0, "failed": 1, "unclear": 2}.get(item.get("outcome"), 3)):
        outcome = finding.get("outcome") or "unclear"
        if outcome != previous_outcome:
            pdf.set_font("Noto", size=12)
            paragraph(TEXT.get(outcome, outcome.replace("_", " ")))
            pdf.set_font("Noto", size=10)
            previous_outcome = outcome
        evidence = finding.get("evidence") or {}
        mark = next((item for item in marks if evidence.get("box") and
                     item.get("rule_id") == finding.get("rule_id") and
                     item.get("page") == evidence.get("page") and
                     item.get("box") == evidence.get("box")), None)
        label = f'{finding.get("name") or finding.get("rule_id")}: {finding.get("outcome", "")} '
        if mark:
            link = pdf.add_link()
            evidence_links.append((link, mark["page"]))
            label += f'({TEXT["page"]} {mark["page"]}, {TEXT["mark"]} {mark["number"]})'
            paragraph(label, link)
        else:
            if evidence.get("page"):
                label += f'({TEXT["page"]} {evidence["page"]}, not marked)'
            else:
                label += "(No location)"
            paragraph(label)
            if evidence.get("unmarked_reason"):
                paragraph(evidence["unmarked_reason"])
        paragraph(finding.get("message") or TEXT["empty"])
    heading("questions")
    for question in sections["questions"] or [TEXT["empty"]]:
        paragraph(question)
    first_invoice_page = pdf.page_no() + 1
    for link, page in evidence_links:
        pdf.set_link(link, page=first_invoice_page + page - 1, y=0)
    for image in images:
        pdf.add_page()
        pdf.image(image, x=0, y=0, w=pdf.w, h=pdf.h, keep_aspect_ratio=True)
    pdf.output(str(target))
