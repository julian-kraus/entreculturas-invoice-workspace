"""Expense lines for the funder's justification list: what each line costs in euros and who pays it.

Pure computations on a result and the project setup, without reading or writing files. One invoice
gives one line for its whole total unless staff split it in the review. Missing values stay empty
(None), never 0. Money is Decimal, computed unrounded and rounded to cents once at the end.
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from checks import final_fields
from common import WorkspaceError
from values import canonical, parse_decimal, parse_percent, parse_rate

EXPORT_KEYS = {
    "supplier": "Supplier", "invoice_number": "Invoice number", "invoice_date": "Invoice date",
    "total_local": "Total in local currency", "currency": "Currency", "description": "Expense description",
    "payment_date": "Payment date", "payment_method": "Payment method",
}
DEFAULT_EXPORT_KEYS = {
    "supplier": "supplier", "invoice_number": "invoice_number", "invoice_date": "invoice_date",
    "total_amount": "total_local", "currency": "currency", "expense_description": "description",
    "payment_date": "payment_date", "payment_method": "payment_method",
}
STANDARD_FIELDS = [
    {"name": "expense_description", "label": "Expense description", "kind": "text", "required": False,
     "hint": "A few words on what was bought or paid, in the language of the documents."},
    {"name": "payment_date", "label": "Payment date", "kind": "date", "required": False,
     "hint": "Date of the payment, from the payment proof in the documents."},
    {"name": "payment_method", "label": "Payment method", "kind": "text", "required": False,
     "hint": "How it was paid, as shown on the payment proof: cash, bank transfer, cheque with its number, bank charge."},
]
EURO_NAMES = {"eur", "€", "euro", "euros"}
MONEY_KEYS = ("total_eur", "share_percent", "imputed_eur", "funder_amount", "other_amount")
DEFAULT_LINE = {"description": None, "amount": None, "percent": "100", "funder_percent": None}
CENT = Decimal("0.01")


def effective_fields(config: dict, type_id: str) -> list[dict]:
    """The type's fields plus each standard field the type doesn't define itself."""
    own = [f for f in config["fields"] if f.get("type_id") == type_id]
    names = {f.get("name") for f in own}
    return own + [{"type_id": type_id, "standard": True} | f for f in STANDARD_FIELDS if f["name"] not in names]


def switched_off(config: dict, type_id: str | None) -> set[str]:
    """Names of the type's fields that staff switched off. Their saved values stay in the results."""
    return {f.get("name") for f in config["fields"] if f.get("type_id") == type_id and f.get("enabled") is False}


def active_fields(config: dict, type_id: str) -> list[dict]:
    """The fields to read, show, check and export for a type: effective fields that are switched on."""
    off = switched_off(config, type_id)
    return [f for f in effective_fields(config, type_id) if f.get("name") not in off]


def visible_fields(result: dict, config: dict) -> dict[str, dict]:
    """The reviewed values without the fields that are switched off."""
    off = switched_off(config, result.get("type_id"))
    return {name: field for name, field in final_fields(result).items() if name not in off}


def export_map(config: dict, type_id: str) -> dict[str, str]:
    """{export_key: field name} for one invoice type."""
    fields = active_fields(config, type_id)
    mapping: dict[str, str] = {}
    for field in fields:
        key = field.get("export_key")
        if key in EXPORT_KEYS and key not in mapping:
            mapping[key] = field["name"]
    for field in fields:
        if "export_key" in field and (field["export_key"] in EXPORT_KEYS or field["export_key"] == ""):
            continue
        key = DEFAULT_EXPORT_KEYS.get(field.get("name"))
        if key and key not in mapping:
            mapping[key] = field["name"]
    return mapping


AMOUNT_KEYS = ("total_local", "currency")


def feeds_amounts(field: dict, fields: list[dict]) -> bool:
    """Whether the euro amounts are worked out from this field: it fills the total or currency export column."""
    on = [dict(f, enabled=True) if f is field else f for f in fields]
    mapping = export_map({"fields": on}, field.get("type_id"))
    return any(mapping.get(key) == field.get("name") for key in AMOUNT_KEYS)


def validate_fields(fields: list[dict]) -> None:
    """Refuse unknown export columns, two fields of one type used as the same column, and switching off the
    fields the euro amounts are worked out from."""
    seen = set()
    for field in fields:
        name = field.get("label") or field.get("name")
        if "enabled" in field and not isinstance(field["enabled"], bool):
            raise WorkspaceError(f"Choose whether '{name}' is in use.")
        if field.get("enabled") is False and feeds_amounts(field, fields):
            raise WorkspaceError(f"'{name}' is used for the amounts in euros, so it can't be switched off. "
                                 "Set \"Use in export as\" to \"Not used in export\" first if it isn't needed.")
        key = field.get("export_key")
        if key in (None, ""):
            continue
        if key not in EXPORT_KEYS:
            raise WorkspaceError(f"'{field.get('label') or field.get('name')}' uses an unknown export column.")
        if (field.get("type_id"), key) in seen:
            raise WorkspaceError(f"Two fields of the same invoice type are used in export as "
                                 f"'{EXPORT_KEYS[key]}'. Choose one.")
        seen.add((field.get("type_id"), key))


def normalize_project(project: dict) -> dict:
    """Check the exchange rate and reporting currency, written the way they are stored."""
    project = dict(project)
    if "exchange_rate" in project:
        raw = project["exchange_rate"]
        if raw in (None, "") or (isinstance(raw, str) and not raw.strip()):
            project["exchange_rate"] = ""
        else:
            rate = parse_rate(raw) if isinstance(raw, (str, int, float)) else None
            if rate is None or rate <= 0:
                raise WorkspaceError("The exchange rate must be a number above 0, for example 655,957.")
            project["exchange_rate"] = canonical(rate)
    if "reporting_currency" in project:
        currency = project["reporting_currency"]
        currency = currency.strip().upper() if isinstance(currency, str) else None
        if currency is None or (currency and not re.fullmatch(r"[A-Z]{3}", currency)):
            raise WorkspaceError("The reporting currency must be a three-letter code, for example EUR.")
        project["reporting_currency"] = currency
    return project


def _line_number(value, what: str, parse, low: Decimal, high: Decimal | None, *, above_low: bool = False):
    if value in (None, ""):
        return None
    number = parse(value) if isinstance(value, (str, int, float)) and not isinstance(value, bool) else None
    if number is None or number < low or (above_low and number == low) or (high is not None and number > high):
        raise WorkspaceError(what)
    return canonical(number)


def normalize_lines(lines) -> list[dict] | None:
    """Check expense lines from the review. None means one line for the whole invoice."""
    if lines in (None, []):
        return None
    if not isinstance(lines, list) or any(not isinstance(line, dict) for line in lines):
        raise WorkspaceError("The expense lines could not be read.")
    clean = []
    for number, line in enumerate(lines, start=1):
        description = line.get("description")
        if description is not None and not isinstance(description, str):
            raise WorkspaceError(f"Line {number}: the description must be text.")
        percent = _line_number(line.get("percent"), f"Line {number}: the % charged to the project must be above 0 "
                               "and at most 100.", parse_percent, Decimal(0), Decimal(100), above_low=True)
        if percent is None:
            raise WorkspaceError(f"Line {number}: say which % is charged to the project.")
        amount = _line_number(line.get("amount"), f"Line {number}: the amount must be a number, 0 or more.",
                              parse_decimal, Decimal(0), None)
        if amount is not None and -Decimal(amount).as_tuple().exponent > 2:
            raise WorkspaceError(f"Line {number}: the amount can have at most 2 decimals.")
        clean.append({
            "description": (description or "").strip() or None,
            "amount": amount,
            "percent": percent,
            "funder_percent": _line_number(line.get("funder_percent"), f"Line {number}: the % charged to the funder "
                                           "must be between 0 and 100.", parse_percent, Decimal(0), Decimal(100)),
        })
    return None if clean == [DEFAULT_LINE] else clean


def _value(fields: dict, name: str | None):
    field = (fields.get(name) or {}) if name else {}
    if field.get("status") == "not_found" or field.get("value") in (None, ""):
        return None
    return field["value"]


def is_paid_in_reporting(result: dict, config: dict) -> bool:
    """True when the amounts are already in the reporting currency (EUR): the review says so,
    or the invoice's currency field shows it."""
    flag = (result.get("review") or {}).get("paid_in_reporting_currency")
    if isinstance(flag, bool):
        return flag
    return detected_paid_in_reporting(result, config)


def detected_paid_in_reporting(result: dict, config: dict) -> bool:
    """What the invoice's currency field says, ignoring the reviewer's choice."""
    name = export_map(config, result.get("type_id")).get("currency")
    currency = _value(final_fields(result), name)
    if currency is None:
        # No currency on the invoice: it is in the project's local currency.
        currency = config["project"].get("currency")
    if currency is None or not str(currency).strip():
        return False
    text = str(currency).strip().lower()
    reporting = (config["project"].get("reporting_currency") or "EUR").strip().upper()
    return text.upper() == reporting or (reporting == "EUR" and text in EURO_NAMES)


def invoice_total(result: dict, config: dict) -> Decimal | None:
    """The invoice total as read or corrected, or None when it isn't known."""
    name = export_map(config, result.get("type_id")).get("total_local")
    return parse_decimal(_value(final_fields(result), name))


def check_split(lines: list[dict] | None, total: Decimal | None) -> None:
    """Refuse a split that charges the invoice more than once. Lines without their own amount each take
    the whole invoice total at their %, so their % may add up to 100 at most; lines with their own amount
    may add up to the invoice total at most."""
    if not lines or len(lines) < 2:
        return
    percents = sum((_stored(line.get("percent")) or Decimal(0) for line in lines if line.get("amount") is None),
                   Decimal(0))
    if percents > 100:
        raise WorkspaceError(f"The lines without their own amount charge {format_es(percents)}% of the invoice "
                             "together, more than 100%. Lower their % or give each line its own amount.")
    amounts = sum((_stored(line.get("amount")) or Decimal(0) for line in lines if line.get("amount") is not None),
                  Decimal(0))
    if total is not None and amounts > total:
        raise WorkspaceError(f"The amounts of the lines add up to {format_es(amounts)}, more than the invoice total "
                             f"of {format_es(total)}. Check the amounts.")


def check_result_split(result: dict, config: dict) -> None:
    """check_split for the lines in a result's review, against its invoice total."""
    check_split((result.get("review") or {}).get("lines"), invoice_total(result, config))


def _stored(value) -> Decimal | None:
    """A number as stored in a review line ("1000.50"), or None."""
    try:
        return None if value in (None, "") else Decimal(str(value))
    except InvalidOperation:
        return None


def _cents(number: Decimal | None) -> Decimal | None:
    return None if number is None else number.quantize(CENT, rounding=ROUND_HALF_UP)


def expense_lines(result: dict, config: dict) -> list[dict]:
    """One dict per expense line of a result, with the values for the export and the amounts in euros."""
    review = result.get("review") or {}
    type_id = result.get("type_id")
    invoice_type = next((t for t in config["invoice_types"] if t.get("id") == type_id), {})
    mapping = export_map(config, type_id)
    fields = final_fields(result)
    values = {key: _value(fields, mapping.get(key)) for key in EXPORT_KEYS}
    paid_in = is_paid_in_reporting(result, config)
    rate = parse_rate(config["project"].get("exchange_rate"))
    rate = rate if rate and rate > 0 else None
    lines = review.get("lines") or [DEFAULT_LINE]
    rows = []
    for number, line in enumerate(lines, start=1):
        amount = _stored(line.get("amount")) if line.get("amount") is not None else parse_decimal(values["total_local"])
        share, funder_share = _stored(line.get("percent")), _stored(line.get("funder_percent"))
        total = amount if paid_in else (amount / rate if amount is not None and rate else None)
        imputed = total * share / 100 if total is not None and share is not None else None
        funder = _cents(imputed * funder_share / 100) if imputed is not None and funder_share is not None else None
        rows.append({
            "invoice": result.get("invoice"), "line": number, "lines_total": len(lines),
            "type_id": type_id, "type_name": invoice_type.get("name", type_id),
            "budget_line": invoice_type.get("budget_line") or invoice_type.get("name", type_id),
            "status": result.get("status"), "coverage": (result.get("coverage") or {}).get("state", "unknown"),
            "review_status": review.get("status"),
            "paid_in_reporting_currency": paid_in,
            "fields": values | {"description": line.get("description") or values["description"],
                                "total_local": None if paid_in else amount},
            "total_eur": _cents(total), "share_percent": share, "imputed_eur": _cents(imputed),
            "funder_amount": funder, "other_amount": None if funder is None else _cents(imputed) - funder,
        })
    return rows


def format_es(number: Decimal | None) -> str | None:
    """1234.56 as 1.234,56, the way the funder's sheets show numbers."""
    if number is None:
        return None
    sign, text = ("-", format(-number, "f")) if number < 0 else ("", format(number, "f"))
    whole, _, decimals = text.partition(".")
    whole = f"{int(whole):,}".replace(",", ".")
    return sign + whole + ("," + decimals if decimals else "")


def serialize(lines: list[dict]) -> list[dict]:
    """Expense lines for the page: numbers as stored strings, plus "display" with decimal commas."""
    out = []
    for line in lines:
        numbers = {key: line[key] for key in MONEY_KEYS} | {"total_local": line["fields"]["total_local"]}
        out.append(line | {key: canonical(line[key]) for key in MONEY_KEYS}
                   | {"fields": line["fields"] | {"total_local": canonical(line["fields"]["total_local"])},
                      "display": {key: format_es(value) for key, value in numbers.items()}})
    return out
