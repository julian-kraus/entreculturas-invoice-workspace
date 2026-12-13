"""Export layouts: the columns staff choose for their funder's justification list, and the rows they give.

build_table is a pure function from results, a layout and an invoice selection to rows, shared by this
command line and the workspace page. One row per expense line. Unconfirmed results can be included as drafts
when explicitly requested. Missing values give empty cells, never 0.

Usage:
  ./.tools/uv run tools/export.py list
  ./.tools/uv run tools/export.py rows <layout> [selection]                 # JSON
  ./.tools/uv run tools/export.py tsv <layout> [--no-header] [selection]    # for pasting into a spreadsheet
  ./.tools/uv run tools/export.py xlsx <layout> [selection]                 # Excel file in the results folder
  selection: --invoices a,b,c   or   --type <type id> --from YYYY-MM-DD --to YYYY-MM-DD
"""

from __future__ import annotations

import argparse
import csv
import io
import re
import sys
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from checks import current_display, final_fields, record_for_display
from common import (
    WorkspaceError, check_id, current_project, describe_changes, invoice_files, load_config, load_json, log,
    now_iso, print_json, project_dir, rel, result_path, save_json, slugify,
)
from expenses import EXPORT_KEYS, expense_lines, export_map
from values import parse_date, parse_decimal, parse_percent

LAYOUT_FORMAT = "invoice-workspace-export/1"
WRONG_FILE = "This file is not an export layout from the invoice workspace."
COMPUTED = {
    "order_number": "Running number", "budget_line": "Budget line", "type_name": "Invoice type",
    "total_eur": "Total in EUR", "share_percent": "Share charged (%)", "imputed_eur": "Charged amount in EUR",
    "funder_amount": "Charged to funder", "other_amount": "Charged to other entities",
    "payment": "Payment date and method", "status": "Check result", "invoice_notes": "Invoice notes and findings",
}
CELL_LIMIT = 32767
NOTES_TEXT = {
    "en": {"summary": "Summary", "findings": "Findings", "questions": "Questions", "empty": "none",
           "reviewed": "reviewer changed", "continues": "… (continues in the PDF)"},
    "es": {"summary": "Resumen", "findings": "Observaciones", "questions": "Preguntas", "empty": "ninguno",
           "reviewed": "cambiado por el revisor", "continues": "… (continúa en el PDF)"},
}
MONEY = {"field:total_local", "computed:total_eur", "computed:imputed_eur", "computed:funder_amount",
         "computed:other_amount"}
DATES = {"field:invoice_date", "field:payment_date"}
FORMATS = ("date", "number", "percent", "text")
LOCALES = ("es", "en")
SORT_KEYS = ("budget_line", "type_name", "invoice_date", "supplier", "selection")
DEFAULT_SORT = ["budget_line", "invoice_date"]
LAYOUT_KEYS = {"id", "name", "locale", "sort", "columns"}
COLUMN_KEYS = {"header", "source", "format"}
SELECTION_KEYS = {"invoices", "type_id", "date_from", "date_to", "include_drafts"}
EXPORT_TEXT = {
    "en": {"status": "Review status", "draft": "Draft"},
    "es": {"status": "Estado de revisión", "draft": "Borrador"},
}
MAX_COLUMNS, MAX_TEXT = 100, 200
DEFAULT_COLUMNS = [
    ("Budget line", "computed:budget_line"), ("Invoice date", "field:invoice_date"),
    ("Invoice number", "field:invoice_number"), ("Supplier", "field:supplier"),
    ("Description", "field:description"), ("Total in local currency", "field:total_local"),
    ("Total in EUR", "computed:total_eur"), ("Share charged", "computed:share_percent"),
    ("Charged amount in EUR", "computed:imputed_eur"), ("Payment date and method", "computed:payment"),
    ("Charged to funder", "computed:funder_amount"), ("Charged to other entities", "computed:other_amount"),
]
CENT = Decimal("0.01")


def default_layout() -> dict:
    """The general expense list: every column from the expense lines, neutral headers, no funder's template."""
    return {"id": "expense-list", "name": "Expense list", "locale": "es", "sort": list(DEFAULT_SORT),
            "columns": [{"header": header, "source": source} for header, source in DEFAULT_COLUMNS]}


def default_format(source: str) -> str:
    if source in MONEY:
        return "number"
    if source == "computed:share_percent":
        return "percent"
    return "date" if source in DATES else "text"


# ---------- layouts ----------

def _text(value, what: str, *, required: bool = False) -> str:
    if not isinstance(value, str) or len(value) > MAX_TEXT or (required and not value.strip()):
        raise WorkspaceError(f"{what} must be text of at most {MAX_TEXT} characters" +
                             (" and can't be empty." if required else "."))
    return value


def _check_column(column, number: int) -> None:
    if not isinstance(column, dict) or not set(column) <= COLUMN_KEYS or "source" not in column:
        raise WorkspaceError(f"Column {number} could not be read.")
    header = _text(column.get("header", ""), f"The heading of column {number}")
    source = column["source"]
    kind, _, name = source.partition(":") if isinstance(source, str) else ("", "", "")
    if not (source == "blank" or (kind == "field" and name in EXPORT_KEYS) or (kind == "computed" and name in COMPUTED)
            or (kind == "constant" and len(name) <= MAX_TEXT)):
        raise WorkspaceError(f"Column '{header or number}' uses an unknown source.")
    if column.get("format") is not None and column["format"] not in FORMATS:
        raise WorkspaceError(f"Column '{header or number}' uses an unknown format.")


def validate_layout(layout) -> dict:
    """Refuse a layout the export could not use. Returns it unchanged."""
    if not isinstance(layout, dict):
        raise WorkspaceError("The export layout could not be read.")
    unknown = set(layout) - LAYOUT_KEYS
    if unknown:
        raise WorkspaceError(f"The export layout has unknown parts: {sorted(unknown)}.")
    check_id(layout.get("id"), "layout id")
    name = _text(layout.get("name"), "The layout name", required=True)
    if layout.get("locale", "es") not in LOCALES:
        raise WorkspaceError(f"'{name}': choose Spanish or English numbers.")
    sort = layout.get("sort", DEFAULT_SORT)
    if not isinstance(sort, list) or any(key not in SORT_KEYS for key in sort) or len(set(sort)) != len(sort):
        raise WorkspaceError(f"'{name}': unknown sort order.")
    columns = layout.get("columns")
    if not isinstance(columns, list) or len(columns) > MAX_COLUMNS:
        raise WorkspaceError(f"'{name}' needs a list of at most {MAX_COLUMNS} columns.")
    for number, column in enumerate(columns, start=1):
        _check_column(column, number)
    return layout


def validate_layouts(layouts) -> list[dict]:
    if not isinstance(layouts, list):
        raise WorkspaceError("Expected a list of export layouts.")
    for layout in layouts:
        validate_layout(layout)
    ids = [layout["id"] for layout in layouts]
    if len(set(ids)) != len(ids):
        raise WorkspaceError("Every export layout needs its own id.")
    return layouts


def available_sources(config: dict) -> list[dict]:
    """Every column source with a plain label; a field is available when some invoice type fills it."""
    type_ids = dict.fromkeys([t.get("id") for t in config["invoice_types"]] + [f.get("type_id") for f in config["fields"]])
    keys = {key for type_id in type_ids if type_id for key in export_map(config, type_id)}
    return ([{"source": f"field:{key}", "label": label, "available": key in keys} for key, label in EXPORT_KEYS.items()]
            + [{"source": f"computed:{name}", "label": label, "available": True} for name, label in COMPUTED.items()]
            + [{"source": "blank", "label": "Empty column", "available": True},
               {"source": "constant:", "label": "Fixed text", "available": True}])


def unique_id(name: str, taken) -> str:
    base = slugify(name)[:70]
    layout_id, number = base, 2
    while layout_id in taken:
        layout_id, number = f"{base}-{number}", number + 1
    return layout_id


def layout_file(layout: dict) -> dict:
    """A layout as a small file to share with colleagues or another project."""
    return {"format": LAYOUT_FORMAT, "exported_at": now_iso(),
            "layout": {"name": layout["name"], "locale": layout.get("locale", "es"),
                       "sort": layout.get("sort", list(DEFAULT_SORT)), "columns": layout["columns"]}}


def read_layout_file(file, layouts: list[dict], config: dict) -> dict:
    """A shared layout with a fresh id and name for this project, and the headings of columns it can't fill."""
    if not isinstance(file, dict) or file.get("format") != LAYOUT_FORMAT:
        raise WorkspaceError(WRONG_FILE)
    data = file.get("layout")
    if not isinstance(data, dict) or not isinstance(data.get("columns"), list) or not isinstance(data.get("name"), str):
        raise WorkspaceError("The layout in this file could not be read.")
    names = {layout["name"] for layout in layouts}
    name = data["name"].strip()
    if name in names:
        name, number = f"{name} (imported)", 2
        while name in names:
            name, number = f"{data['name'].strip()} (imported {number})", number + 1
    layout = validate_layout({
        "id": unique_id(name, {layout["id"] for layout in layouts}), "name": name,
        "locale": data.get("locale", "es"), "sort": data.get("sort", list(DEFAULT_SORT)),
        "columns": [{k: v for k, v in c.items() if k in COLUMN_KEYS} if isinstance(c, dict) else c
                    for c in data["columns"]]})
    available = {s["source"] for s in available_sources(config) if s["available"]}
    unavailable = [c.get("header", "") for c in layout["columns"]
                   if c["source"].startswith("field:") and c["source"] not in available]
    return {"layout": layout, "unavailable": unavailable}


# ---------- selection and rows ----------

def _iso_date(value, what: str) -> date | None:
    if value in (None, ""):
        return None
    try:
        if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            return date.fromisoformat(value)
    except ValueError:
        pass
    raise WorkspaceError(f"The {what} '{value}' is not a date. Use the form 2025-12-31.")


def _selection(selection, config: dict) -> tuple:
    if not isinstance(selection, dict) or not set(selection) <= SELECTION_KEYS:
        raise WorkspaceError("The invoice selection could not be read.")
    if not isinstance(selection.get("include_drafts", False), bool):
        raise WorkspaceError("The invoice selection could not be read.")
    ids = selection.get("invoices")
    type_id = selection.get("type_id") or None
    start, end = _iso_date(selection.get("date_from"), "start date"), _iso_date(selection.get("date_to"), "end date")
    if ids is not None:
        if type_id or start or end:
            raise WorkspaceError("Choose either a list of invoices or a filter, not both.")
        if not isinstance(ids, list):
            raise WorkspaceError("The invoice selection could not be read.")
        ids = [check_id(i, "invoice") for i in ids]
    if type_id is not None and type_id not in {t.get("id") for t in config["invoice_types"]}:
        raise WorkspaceError(f"There is no invoice type '{type_id}' in this project.")
    if start and end and start > end:
        raise WorkspaceError("The start date is after the end date.")
    return ids, type_id, start, end


def _field(result: dict, config: dict, key: str):
    name = export_map(config, result.get("type_id")).get(key) if result.get("type_id") else None
    field = final_fields(result).get(name) or {} if name else {}
    return None if field.get("status") == "not_found" or field.get("value") in (None, "") else field["value"]


def _matches(result: dict, config: dict, type_id, start, end) -> bool:
    if type_id and result.get("type_id") != type_id:
        return False
    if start or end:
        day = parse_date(_field(result, config, "invoice_date"))
        return day is not None and (not start or day >= start) and (not end or day <= end)
    return True


def _natural(text) -> tuple:
    """A.6 before A.10; empty last."""
    if text in (None, ""):
        return (1,)
    return (0, tuple((0, int(part), "") if part.isdigit() else (1, 0, part.casefold())
                     for part in re.findall(r"\d+|\D+", str(text))))


def _sort_key(line: dict, keys: list[str], position: dict) -> tuple:
    parts = []
    for key in keys:
        if key in ("budget_line", "type_name"):
            parts.append(_natural(line[key]))
        elif key == "invoice_date":
            day = parse_date(line["fields"]["invoice_date"])
            parts.append((day is None, day or date.min))
        elif key == "supplier":
            supplier = line["fields"]["supplier"]
            parts.append((supplier is None, str(supplier or "").casefold()))
        else:
            parts.append(position[line["invoice"]])
    return (*parts, line["invoice"], line["line"])


def _value(source: str, line: dict, number: int):
    if source == "blank":
        return None
    kind, _, name = source.partition(":")
    if kind == "constant":
        return name
    if kind == "field":
        return line["fields"].get(name)
    if name == "order_number":
        return number
    if name == "status" and line.get("status") and line.get("coverage", "unknown") != "complete":
        return f"{line['status']}, coverage {line.get('coverage', 'unknown')}"
    if name == "payment":
        paid = line["fields"]["payment_date"]
        day = parse_date(paid)
        parts = [day.strftime("%d/%m/%Y") if day else paid, line["fields"]["payment_method"]]
        return ", ".join(str(p) for p in parts if p not in (None, "")) or None
    return line.get(name)


def _typed(value, fmt: str):
    """The cell as the format reads it: Decimal for numbers and percents, date for dates; text when unreadable."""
    if value is None or value == "":
        return None
    if fmt in ("number", "percent") and not isinstance(value, Decimal):
        number = (parse_decimal if fmt == "number" else parse_percent)(value)
        return str(value) if number is None else number
    if fmt == "date" and not isinstance(value, date):
        day = parse_date(str(value))
        return day or str(value)
    return value


def invoice_note_sections(result: dict) -> dict:
    """Return the displayed invoice's final notes for reuse by export formats."""
    displayed = record_for_display(result) or {}
    return {"summary": displayed.get("summary") or "", "findings": displayed.get("rule_results") or [],
            "questions": displayed.get("questions") or []}


def invoice_notes(result: dict, locale: str) -> str:
    labels = NOTES_TEXT[locale]
    sections = invoice_note_sections(result)

    def single_line(value):
        return re.sub(r"[\t\r\n]+", " ", str(value)).strip()

    findings = []
    for finding in sections["findings"]:
        marker = f" ({labels['reviewed']})" if finding.get("overridden") else ""
        name = single_line(finding.get("name") or finding.get("rule_id") or labels["empty"])
        outcome = single_line(finding.get("outcome") or labels["empty"])
        reason = single_line(finding.get("message") or labels["empty"])
        findings.append(f"{name}: {outcome}{marker}: {reason}")
    values = [single_line(sections["summary"]), "; ".join(findings),
              "; ".join(single_line(question) for question in sections["questions"] if question)]
    text = " | ".join(f"{labels[key]}: {value or labels['empty']}"
                      for key, value in zip(("summary", "findings", "questions"), values))
    suffix = labels["continues"]
    return text if len(text) <= CELL_LIMIT else text[:CELL_LIMIT - len(suffix)] + suffix


def build_table(config: dict, results: list[dict], layout: dict, selection: dict) -> dict:
    """Rows for selected checked invoices, with drafts only when requested, sorted by the layout."""
    validate_layout(layout)
    ids, type_id, start, end = _selection(selection, config)
    by_id = {result["invoice"]: result for result in results}
    if ids is not None:
        missing = [i for i in ids if i not in by_id]
        if missing:
            raise WorkspaceError(f"No invoice '{missing[0]}' in this project.")
        chosen = [by_id[i] for i in dict.fromkeys(ids)]
    else:
        chosen = [result for result in results if _matches(result, config, type_id, start, end)]
    include_drafts = selection.get("include_drafts", False)
    def checked(r):
        return r.get("_has_result", bool(set(r) - {"invoice", "filename"}))
    def confirmed(r):
        return (r.get("review") or {}).get("status") == "confirmed"
    selected = [r for r in chosen if checked(r) and (confirmed(r) or include_drafts)]
    left_out = [{"id": r["invoice"], "invoice": r["invoice"], "filename": r.get("filename", r["invoice"]), "file": r.get("filename", r["invoice"]),
                 "reason": "not checked yet" if not checked(r) else "review not confirmed"}
                for r in chosen if not checked(r) or (not confirmed(r) and not include_drafts)]
    position = {result["invoice"]: index for index, result in enumerate(chosen)}
    lines = [line | {"invoice_notes": invoice_notes(result, layout.get("locale", "es")),
                     "draft": not confirmed(result)}
             for result in selected for line in expense_lines(result, config)]
    lines.sort(key=lambda line: _sort_key(line, layout.get("sort", DEFAULT_SORT), position))
    columns = layout["columns"]
    formats = [column.get("format") or default_format(column["source"]) for column in columns]
    rows = [[_typed(_value(column["source"], line, number), fmt) for column, fmt in zip(columns, formats)]
            for number, line in enumerate(lines, start=1)]
    headers = [column.get("header", "") for column in columns]
    if include_drafts:
        labels = EXPORT_TEXT[layout.get("locale", "es")]
        headers = [labels["status"]] + headers
        formats = ["text"] + formats
        rows = [[labels["draft"] if line["draft"] else ""] + row for line, row in zip(lines, rows)]
    return {"name": layout["name"], "locale": layout.get("locale", "es"),
            "headers": headers, "formats": formats, "rows": rows, "include_drafts": include_drafts,
            "layout_signature": {"id": layout["id"], "locale": layout.get("locale", "es"),
                                 "sort": layout.get("sort", DEFAULT_SORT), "columns": columns},
            "invoices": list(dict.fromkeys(line["invoice"] for line in lines)),
            "row_ids": [[line["invoice"], line["line"]] for line in lines], "left_out": len(left_out),
            "left_out_invoices": left_out}


# ---------- output ----------

def spreadsheet_literal(value, *, xlsx=False):
    """Protect risky text; XLSX callers must also set the cell type to string."""
    if not isinstance(value, str):
        return value
    if re.fullmatch(r"-\d+(?:[.,]\d+)?%?", value):
        return value
    if value.startswith(("\t", "\r", "\n")) or re.match(r"^[\s\u200b]*[=+\-@＝＋－＠]", value):
        lead = len(value) - len(value.lstrip("\t\r\n"))
        value = " " * lead + value[lead:]
        return value if xlsx else "'" + value
    return value


def spreadsheet_row(values):
    out = io.StringIO(newline="")
    csv.writer(out, delimiter="\t", lineterminator="\r\n").writerow(
        [delimited_cell(v) if v is not None else "" for v in values])
    return out.getvalue()[:-2]


def delimited_cell(value):
    return spreadsheet_literal(value)


def format_cell(value, fmt: str, locale: str = "es") -> str:
    """A cell as text: 1234,56 and 33,33% in Spanish, dates dd/mm/yyyy, missing values empty."""
    if value is None:
        return ""
    if isinstance(value, date):
        return value.strftime("%d/%m/%Y")
    if isinstance(value, Decimal):
        if fmt == "percent":
            text = format(value.quantize(CENT, rounding=ROUND_HALF_UP), "f")
            text = (text.rstrip("0").rstrip(".") if "." in text else text) + "%"
        elif fmt == "number":
            text = format(value.quantize(CENT, rounding=ROUND_HALF_UP), "f")
        else:
            text = format(value, "f")
        return text.replace(".", ",") if locale == "es" else text
    return str(value)


def formatted_rows(table: dict) -> list[list[str]]:
    return [[format_cell(value, fmt, table["locale"]) for value, fmt in zip(row, table["formats"])]
            for row in table["rows"]]


def apply_export_edits(table: dict, original, edited, row_ids, layout_signature) -> None:
    """Apply export-only text edits when the source table is still the one reviewed."""
    current = formatted_rows(table)
    if original != current or row_ids != table["row_ids"] or layout_signature != table["layout_signature"]:
        raise WorkspaceError("The invoice data or layout changed since this table was prepared. Refresh the table before downloading.")
    if (not isinstance(edited, list) or len(edited) != len(current) or
            any(not isinstance(row, list) or len(row) != len(table["headers"]) or
                any(not isinstance(cell, str) or len(cell) > CELL_LIMIT
                    for cell in row) for row in edited)):
        raise WorkspaceError("The edited table contains invalid values.")
    for i, row in enumerate(edited):
        for j, value in enumerate(row):
            if table.get("include_drafts") and j == 0 and value != current[i][j]:
                raise WorkspaceError("The review status cannot be edited.")
            if value != current[i][j]:
                # Keep useful spreadsheet types only if formatting preserves the entered text.
                typed = _typed(value, table["formats"][j])
                table["rows"][i][j] = typed if format_cell(typed, table["formats"][j], table["locale"]) == value else value


def to_tsv(table: dict, header: bool = True) -> str:
    """Tab-separated text that pastes into Excel or LibreOffice as aligned cells."""
    lines = ([table["headers"]] if header else []) + table["rows"]
    return "".join(spreadsheet_row([spreadsheet_literal(value) if isinstance(value, str) else
                                     format_cell(value, fmt, table["locale"])
                                     for value, fmt in zip(row, table["formats"])]) + "\r\n" for row in lines)



def to_csv(table: dict) -> bytes:
    """CSV for spreadsheets: ';' with Spanish numbers, ',' with English ones. Text never starts a formula."""
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";" if table["locale"] == "es" else ",", lineterminator="\r\n")
    writer.writerow([delimited_cell(h) for h in table["headers"]])
    for typed, cells in zip(table["rows"], formatted_rows(table)):
        writer.writerow([delimited_cell(value) if isinstance(value, str) else text for value, text in zip(typed, cells)])
    return ("﻿" + out.getvalue()).encode("utf-8")


def to_xlsx(table: dict, title: str) -> bytes:
    """An Excel workbook with real numbers and dates; text stays text."""
    book = Workbook()
    sheet = book.active
    sheet.title = re.sub(r"[\[\]:*?/\\]", "", title).strip()[:31] or "Export"
    for column, header in enumerate(table["headers"], start=1):
        cell = sheet.cell(row=1, column=column, value=spreadsheet_literal(header, xlsx=True))
        cell.data_type, cell.font = "s", Font(bold=True)
    for number, row in enumerate(table["rows"], start=2):
        for column, (value, fmt) in enumerate(zip(row, table["formats"]), start=1):
            if value is None:
                continue
            cell = sheet.cell(row=number, column=column)
            if isinstance(value, date):
                cell.value, cell.number_format = value, "DD/MM/YYYY"
            elif isinstance(value, Decimal):
                cell.value = value / 100 if fmt == "percent" else value
                cell.number_format = "0.00%" if fmt == "percent" else "0.00"
            elif isinstance(value, int):
                cell.value = value
            else:
                cell.value = spreadsheet_literal(value if isinstance(value, str) else format_cell(value, fmt, table["locale"]), xlsx=True)
                cell.data_type = "s"
    for column, header in enumerate(table["headers"], start=1):
        sheet.column_dimensions[get_column_letter(column)].width = min(max(len(header) + 2, 12), 40)
    sheet.freeze_panes = "A2"
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def preview(table: dict) -> dict:
    """What the page shows and copies: text cells, counts and the tab-separated text."""
    return {"headers": table["headers"], "rows": formatted_rows(table), "row_ids": table["row_ids"],
            "layout_signature": table["layout_signature"], "row_count": len(table["rows"]),
            "invoice_count": len(table["invoices"]), "left_out": table["left_out"],
            "left_out_invoices": table["left_out_invoices"],
            "tsv": to_tsv(table), "tsv_rows_only": to_tsv(table, header=False)}


# ---------- files ----------

def layouts_path(slug: str):
    return project_dir(slug) / "exports.json"


def load_layouts(slug: str) -> list[dict]:
    """The project's layouts; projects from before export layouts get the default, without writing a file."""
    path = layouts_path(slug)
    return validate_layouts(load_json(path)) if path.exists() else [default_layout()]


def find_layout(slug: str, layout_id) -> dict:
    check_id(layout_id, "layout id")
    layout = next((layout for layout in load_layouts(slug) if layout["id"] == layout_id), None)
    if layout is None:
        raise WorkspaceError("This export layout no longer exists in this project.")
    return layout


def save_layouts(slug: str, layouts, who: str) -> int:
    """Save all layouts and log each change with before and after; a removed layout stays in the history."""
    validate_layouts(layouts)
    path = layouts_path(slug)
    before = load_json(path) if path.exists() else [default_layout()]
    save_json(path, layouts)
    changes = describe_changes(before, layouts)
    if changes["changed"]:
        log(slug, who, "export layouts edited", changes)
    return len(changes["changed"])


def load_results(slug: str) -> list[dict]:
    from review_lock import review_lock
    with review_lock(slug):
        return _load_results(slug)


def _load_results(slug: str) -> list[dict]:
    """Every invoice of the project with its result as shown on the page; unchecked invoices have none."""
    config = load_config(slug)
    records = []
    for invoice_id, path in invoice_files(slug).items():
        result = current_display(load_json(result_path(slug, invoice_id)), config)
        records.append((result or {}) | {"invoice": invoice_id, "filename": path.name, "_has_result": result is not None})
    return records


def make_selection(invoices: str | None = None, type_id: str | None = None, date_from: str | None = None,
                   date_to: str | None = None, include_drafts: str | None = None) -> dict:
    """A selection from command-line or address options: a comma-separated list of invoices, or a filter."""
    selection = {} if invoices is None else {"invoices": [i.strip() for i in invoices.split(",") if i.strip()]}
    filters = {"type_id": type_id, "date_from": date_from, "date_to": date_to}
    if include_drafts is not None:
        flag = str(include_drafts).strip().lower()
        if flag not in ("true", "1", "yes", "on", "false", "0", "no", "off", ""):
            raise WorkspaceError("Include drafts must be true or false.")
        selection["include_drafts"] = flag in ("true", "1", "yes", "on")
    return selection | {key: value for key, value in filters.items() if value is not None}


def export_table(slug: str, layout: dict, selection: dict) -> dict:
    from review_lock import review_lock
    with review_lock(slug):
        return build_table(load_config(slug), load_results(slug), layout, selection)


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    for name in ("rows", "tsv", "xlsx"):
        command = sub.add_parser(name)
        command.add_argument("layout")
        command.add_argument("--invoices", help="Comma-separated invoice ids.")
        command.add_argument("--type", dest="type_id")
        command.add_argument("--from", dest="date_from")
        command.add_argument("--to", dest="date_to")
        command.add_argument("--include-drafts", action="store_true")
        if name == "tsv":
            command.add_argument("--no-header", action="store_true")
    args = parser.parse_args()
    try:
        slug = current_project()
        if args.command == "list":
            print_json([{"id": layout["id"], "name": layout["name"], "columns": [c.get("header", "") for c in layout["columns"]]}
                        for layout in load_layouts(slug)])
            return 0
        layout = find_layout(slug, args.layout)
        table = export_table(slug, layout, make_selection(args.invoices, args.type_id, args.date_from, args.date_to,
                                                           str(args.include_drafts).lower()))
        if args.command == "rows":
            print_json(preview(table) | {"invoices": table["invoices"]})
        elif args.command == "tsv":
            sys.stdout.write(to_tsv(table, header=not args.no_header))
        else:
            results_dir = project_dir(slug) / "results"
            path = results_dir / f"export-{layout['id']}-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}.xlsx"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(to_xlsx(table, layout["name"]))
            log(slug, "assistant", "export created", {"layout": layout["id"], "file": path.name, "rows": len(table["rows"]), "include_drafts": table["include_drafts"]})
            print_json({"file": rel(path), "rows": len(table["rows"]), "left_out": table["left_out"],
                        "left_out_invoices": table["left_out_invoices"]})
    except WorkspaceError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
