"""Draw the evidence marks on the invoice pages and save a marked PDF.

Usage:
  ./.tools/uv run tools/marks.py <invoice>
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw

import common
from checks import final_fields
from common import WorkspaceError, current_project, load_config, load_json, print_json, project_dir, rel, result_path, work_dir
from expenses import switched_off
from grid import font, to_pixels
from pages import render

COLORS = {"passed": (30, 125, 80), "failed": (190, 50, 40), "unclear": (200, 130, 20),
          "not_applicable": (82, 98, 109), "field": (40, 80, 170)}



def mark_is_hidden(item: dict, hidden: set[str]) -> bool:
    """Match both ordinary field marks and supplier-document field marks."""
    if "rule_id" in item:
        return False
    label = item.get("label") or ""
    supplier = re.fullmatch(r"supplier_invoice_[0-9]+\.(.+)", label)
    return (supplier.group(1) if supplier else label) in hidden


def marks_for(result: dict, hidden: set[str] = frozenset()) -> list[dict]:
    """One numbered mark per finding with evidence, then per located field without a finding.

    `hidden` names switched-off fields, which get no mark."""
    items, used = [], set()
    for outcome in result.get("rule_results", []):
        evidence = outcome.get("evidence")
        overrides = ((result.get("review") or {}).get("evidence") or {}).get("rules") or {}
        reviewer_location = outcome["rule_id"] in overrides
        supplier_results = outcome.get("supplier_results") or []
        original_location = None
        if reviewer_location and supplier_results:
            priority = {"failed": 3, "unclear": 2, "passed": 1, "not_applicable": 0}
            worst = max(supplier_results, key=lambda item: priority.get(item.get("outcome"), 2))
            original_location = worst.get("evidence")
            if not original_location or not original_location.get("page"):
                original_location = next((item["evidence"] for item in supplier_results
                                          if (item.get("evidence") or {}).get("page")), original_location)
        kind = outcome["outcome"]
        # An explicit reviewer decision can keep the evidence for an exempt finding.
        # Existing automatic exemptions have no numbered finding in their saved PDFs.
        has_finding_mark = kind in COLORS and (kind != "not_applicable" or outcome.get("overridden"))
        if evidence and evidence.get("box") and has_finding_mark:
            items.append({"label": outcome["name"], "rule_id": outcome["rule_id"], "page": evidence["page"], "box": evidence["box"],
                          "kind": outcome["outcome"]})
            used.add((evidence["page"], tuple(evidence["box"])))
        for index, supplier in enumerate(supplier_results, 1):
            location = supplier.get("evidence") or {}
            if reviewer_location and original_location and location.get("page") == original_location.get("page") and location.get("box") == original_location.get("box"):
                continue
            key = (location.get("page"), tuple(location.get("box") or []))
            if location.get("box") and key not in used and supplier.get("outcome") in COLORS:
                items.append({"label": f"{outcome['name']} · supplier invoice {index}", "rule_id": outcome["rule_id"],
                              "page": location["page"], "box": location["box"],
                              "kind": supplier["outcome"]})
                used.add(key)
    for name, field in final_fields(result).items():
        if field.get("box") and (field.get("page"), tuple(field["box"])) not in used:
            items.append({"label": name, "page": field["page"], "box": field["box"],
                          "kind": "unclear" if field.get("status") == "uncertain" else "field"})
    from bundles import final_supplier_invoices
    for index, supplier in enumerate(final_supplier_invoices(result), 1):
        for name, field in supplier.get("fields", {}).items():
            if field.get("box") and (field.get("page"), tuple(field["box"])) not in used:
                items.append({"label": f"supplier_invoice_{index}.{name}", "page": field["page"],
                              "box": field["box"], "kind": "unclear" if field.get("status") == "uncertain" else "field"})
                used.add((field["page"], tuple(field["box"])))
    for number, item in enumerate(items, start=1):
        item["number"] = number
    return [item for item in items if not mark_is_hidden(item, hidden)]


def summary_pages(result: dict, items: list[dict]) -> list[Image.Image]:
    """Create readable pages explaining the findings and numbered marks."""
    pages = []
    width, height, margin = 1240, 1754, 80
    body_font, title_font = font(25), font(38)
    image = None
    canvas = None
    y = 0

    def new_page():
        nonlocal image, canvas, y
        image = Image.new("RGB", (width, height), "white")
        canvas = ImageDraw.Draw(image)
        canvas.text((margin, margin), "Invoice findings", fill="black", font=title_font)
        pages.append(image)
        y = margin + 65

    def write(text):
        nonlocal y
        for paragraph in str(text).split("\n"):
            words = paragraph.split()
            lines, line = [], ""
            for word in words:
                candidate = f"{line} {word}".strip()
                if line and canvas.textlength(candidate, font=body_font) > width - margin * 2:
                    lines.append(line)
                    line = word
                else:
                    line = candidate
            lines.append(line)
            for line in lines:
                if y > height - margin - 36:
                    new_page()
                canvas.text((margin, y), line, fill="black", font=body_font)
                y += 34
        y += 12

    new_page()
    write(f"Document: {result.get('display_file') or result.get('file') or result.get('invoice', '')}")
    review = result.get("review") or {}
    write(f"Review: {review.get('status', 'awaiting confirmation')} · Result: {result.get('status', '')}")
    coverage = (result.get("coverage") or {}).get("state", "unknown")
    if coverage != "complete":
        write(f"Coverage: {coverage}")
    outdated = (result.get("coverage") or {}).get("outdated_rules") or []
    if outdated:
        write("Some saved findings refer to rules that no longer apply: " + ", ".join(outdated))
    findings = result.get("rule_results") or []
    if not findings:
        write("No confirmed rules apply to this document." if result.get("current_rule_count") == 0
              else "No findings recorded; check coverage.")
    for finding in findings:
        mark = next((m for m in items if m.get("rule_id") == finding.get("rule_id")), None)
        evidence = finding.get("evidence") or {}
        location = (f" · Page {mark['page']}, mark {mark['number']}" if mark else
                    f" · Page {evidence['page']}, not marked" if evidence.get("page") else "")
        write(f"{finding.get('name', '')} · {finding.get('outcome', '').replace('_', ' ')}{location}")
        if finding.get("message"):
            write(finding["message"])
    return pages


def draw(slug: str, invoice_id: str, *, result: dict | None = None,
         out_dir: Path | None = None, save_pages: bool = True) -> dict:
    from review_lock import review_lock
    with review_lock(slug):
        return _draw(slug, invoice_id, result=result, out_dir=out_dir, save_pages=save_pages)


def _draw(slug: str, invoice_id: str, *, result: dict | None = None,
          out_dir: Path | None = None, save_pages: bool = True) -> dict:
    if result is None:
        result = load_json(result_path(slug, invoice_id))
    if not result:
        raise WorkspaceError(f"There is no result for '{invoice_id}' yet.")
    page_files = [common.ROOT / page["path"] for page in render(slug, invoice_id, result.get("source_digest"))]
    results_dir = project_dir(slug) / "results"
    if out_dir is None:
        out_dir = work_dir(slug, invoice_id) / "redrawn"
    out_dir.mkdir(parents=True, exist_ok=True)
    from invoice_pdf import create_invoice_pdf
    config = load_config(slug)
    from checks import applicable_rules, current_display
    result = current_display(result, config)
    result["current_rule_count"] = len(applicable_rules(result, config))
    items = marks_for(result, switched_off(config, result.get("type_id")))
    if any(item["page"] < 1 or item["page"] > len(page_files) for item in items):
        raise WorkspaceError("An evidence box points to a page outside this document. Check its page number.")
    marked_pages, outputs = [], []
    for page_file in page_files:
        number = int(page_file.stem.split("-")[1])
        image = Image.open(page_file).convert("RGB")
        canvas = ImageDraw.Draw(image)
        label_font = font(max(18, image.width // 60))
        for item in (i for i in items if i["page"] == number):
            color = COLORS[item["kind"]]
            left, top, right, bottom = to_pixels(item["box"], image.width, image.height)
            canvas.rectangle([left, top, right, bottom], outline=color, width=5)
            tag = str(item["number"])
            tw = canvas.textlength(tag, font=label_font) + 14
            th = label_font.size + 10 if hasattr(label_font, "size") else 26
            tx, ty = max(0, right - tw), max(0, top - th)
            canvas.rectangle([tx, ty, tx + tw, ty + th], fill=color)
            canvas.text((tx + 7, ty + 4), tag, fill=(255, 255, 255), font=label_font)
        if save_pages:
            path = out_dir / f"{invoice_id}-page-{number}.png"
            image.save(path)
            outputs.append(rel(path))
        marked_pages.append(image)
    pdf_path = out_dir / f"{invoice_id}-marked.pdf"
    if not marked_pages:
        raise WorkspaceError("The invoice has no readable pages.")
    create_invoice_pdf(result, items, marked_pages, pdf_path)
    return {"invoice": invoice_id, "marks": items, "pages": outputs, "pdf": rel(pdf_path)}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("invoice")
    args = parser.parse_args()
    try:
        print_json(draw(current_project(), args.invoice))
    except WorkspaceError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
