"""#3 export data: expense lines, EUR amounts, funder split. Pure computations, invented data only."""

import importlib
import json
import sys
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import checks  # noqa: E402
import values  # noqa: E402

MONEY_KEYS = ("total_eur", "share_percent", "imputed_eur", "funder_amount", "other_amount")
RATE = "655.957"  # XAF per 1 EUR


class _LazyModule:
    """Import tools/expenses.py on first use, so a missing module fails each test body, not the whole run."""

    def __getattr__(self, name):
        return getattr(importlib.import_module("expenses"), name)


@pytest.fixture
def expenses():
    return _LazyModule()


def config(rate=RATE, reporting="EUR", fields=None, types=None):
    project = {"name": "Demo", "exchange_rate": rate}
    if reporting is not None:
        project["reporting_currency"] = reporting
    return {
        "project": project,
        "invoice_types": types or [{"id": "SUM", "name": "Suministros", "budget_line": "A.4.c"},
                                   {"id": "PER", "name": "Personal local"}],
        "fields": fields if fields is not None else [
            {"id": f"{t}_{n}", "type_id": t, "name": n, "label": n, "kind": k}
            for t in ("SUM", "PER")
            for n, k in (("supplier", "text"), ("invoice_number", "text"), ("invoice_date", "date"),
                         ("total_amount", "amount"), ("currency", "text"))
        ],
        "rules": [], "learnings": [],
    }


def result(total="1.311.914", currency="XAF", review=None, type_id="SUM", **extra):
    fields = {"supplier": "Proveedor Ejemplo SL", "invoice_number": "F-2025-001", "invoice_date": "15/03/2025",
              "total_amount": total, "currency": currency} | extra
    return {"invoice": "factura-1", "type_id": type_id, "status": "passes",
            "fields": {k: ({"value": v, "status": "found"} if v is not None else {"value": None, "status": "not_found"})
                       for k, v in fields.items()},
            "review": review or {"status": "confirmed", "fields": {}, "rules": {}}}


def assert_decimal_or_none(line):
    for key in MONEY_KEYS:
        assert line[key] is None or isinstance(line[key], Decimal), (key, line[key])
        assert not isinstance(line[key], float)
    total_local = line["fields"].get("total_local")
    assert total_local is None or isinstance(total_local, Decimal)


# -- parsing -----------------------------------------------------------------------

def test_parse_decimal_reads_amounts_as_decimals():
    cases = {"1.234,56": Decimal("1234.56"), "1,234.56": Decimal("1234.56"), "30.000 FCFA": Decimal("30000"),
             "30 000 FCFA": Decimal("30000"), "1.250,00 EUR": Decimal("1250.00"), "0": Decimal("0"), 1500: Decimal("1500"),
             "12,5": Decimal("12.5")}
    for raw, expected in cases.items():
        parsed = values.parse_decimal(raw)
        assert isinstance(parsed, Decimal), raw
        assert parsed == expected, raw
    for empty in ("", None, "   ", "abc", "S/N"):
        assert values.parse_decimal(empty) is None, empty


def test_parse_decimal_rejects_booleans():
    for flag in (True, False):
        try:
            parsed = values.parse_decimal(flag)
        except (TypeError, ValueError):
            continue
        assert parsed is None


def test_parse_rate_and_percent_use_decimal_comma():
    assert values.parse_rate("655,957") == Decimal("655.957")
    assert values.parse_rate("655.957") == Decimal("655.957")
    assert isinstance(values.parse_rate("655,957"), Decimal)
    assert values.parse_rate("") is None
    assert values.parse_percent("33,33 %") == Decimal("33.33")
    assert values.parse_percent("40") == Decimal("40")
    assert isinstance(values.parse_percent("33,33 %"), Decimal)
    assert values.parse_percent("") is None


def test_parse_amount_is_unchanged():
    assert values.parse_amount("30.000") == 30000.0
    assert values.parse_amount("1.234,56 EUR") == 1234.56
    assert values.parse_amount("30 000 FCFA") == 30000.0
    assert isinstance(values.parse_amount("30.000"), float)
    assert isinstance(values.parse_amount(5), float)
    assert values.parse_amount("") is None and values.parse_amount(None) is None


# -- one line per invoice by default ------------------------------------------------

def test_default_line_converts_local_amount_with_project_rate(expenses):
    lines = expenses.expense_lines(result(), config())
    assert len(lines) == 1
    line = lines[0]
    assert_decimal_or_none(line)
    assert (line["invoice"], line["line"], line["lines_total"]) == ("factura-1", 1, 1)
    assert (line["type_id"], line["type_name"], line["budget_line"]) == ("SUM", "Suministros", "A.4.c")
    assert (line["status"], line["review_status"]) == ("passes", "confirmed")
    assert line["paid_in_reporting_currency"] is False
    assert line["fields"]["supplier"] == "Proveedor Ejemplo SL"
    assert line["fields"]["invoice_number"] == "F-2025-001"
    assert line["fields"]["invoice_date"] == "15/03/2025"
    assert line["fields"]["total_local"] == Decimal("1311914")
    assert line["total_eur"] == Decimal("2000.00")
    assert line["share_percent"] == Decimal("100")
    assert line["imputed_eur"] == Decimal("2000.00")
    assert line["funder_amount"] is None and line["other_amount"] is None


def test_budget_line_falls_back_to_type_name(expenses):
    line = expenses.expense_lines(result(type_id="PER"), config())[0]
    assert line["budget_line"] == "Personal local"


def test_reviewer_corrections_are_used(expenses):
    review = {"status": "confirmed", "fields": {"total_amount": "655.957", "supplier": "Proveedor Corregido SL"}}
    line = expenses.expense_lines(result(total="999", review=review), config())[0]
    assert line["fields"]["total_local"] == Decimal("655957")
    assert line["total_eur"] == Decimal("1000.00")
    assert line["fields"]["supplier"] == "Proveedor Corregido SL"


# -- missing values are empty, never 0 ---------------------------------------------

def test_missing_amount_leaves_every_derived_value_empty(expenses):
    review = {"status": "confirmed", "lines": [{"description": None, "amount": None, "percent": "50",
                                                "funder_percent": "100"}]}
    line = expenses.expense_lines(result(total=None, review=review), config())[0]
    assert_decimal_or_none(line)
    assert line["fields"]["total_local"] is None
    for key in ("total_eur", "imputed_eur", "funder_amount", "other_amount"):
        assert line[key] is None, key
    assert line["share_percent"] == Decimal("50")


def test_missing_rate_for_local_invoice_leaves_eur_values_empty(expenses):
    for rate in ("", None):
        cfg = config(rate=rate)
        if rate is None:
            cfg["project"].pop("exchange_rate")
        line = expenses.expense_lines(result(), cfg)[0]
        assert line["fields"]["total_local"] == Decimal("1311914")
        assert line["total_eur"] is None and line["imputed_eur"] is None
        assert line["funder_amount"] is None and line["other_amount"] is None


def test_real_zero_amount_stays_zero(expenses):
    review = {"status": "confirmed", "lines": [{"description": None, "amount": None, "percent": "100",
                                                "funder_percent": "100"}]}
    line = expenses.expense_lines(result(total="0", review=review), config())[0]
    assert_decimal_or_none(line)
    assert line["fields"]["total_local"] == Decimal("0") and line["fields"]["total_local"] is not None
    assert line["total_eur"] == Decimal("0") and line["total_eur"] is not None
    assert line["imputed_eur"] == Decimal("0")
    assert line["funder_amount"] == Decimal("0") and line["other_amount"] == Decimal("0")


def test_empty_funder_percent_leaves_split_empty(expenses):
    review = {"status": "confirmed", "lines": [{"description": None, "amount": None, "percent": "100",
                                                "funder_percent": None}]}
    line = expenses.expense_lines(result(review=review), config())[0]
    assert line["imputed_eur"] == Decimal("2000.00")
    assert line["funder_amount"] is None and line["other_amount"] is None


# -- EUR-only lines -------------------------------------------------------------

@pytest.mark.parametrize("currency", ["EUR", "eur", "€", "euros", "Euros", "euro"])
def test_eur_invoice_is_detected_and_skips_the_rate(expenses, currency):
    line = expenses.expense_lines(result(total="1.250,00", currency=currency), config(rate=""))[0]
    assert_decimal_or_none(line)
    assert line["paid_in_reporting_currency"] is True
    assert line["fields"]["total_local"] is None
    assert line["total_eur"] == Decimal("1250.00")
    assert line["imputed_eur"] == Decimal("1250.00")


def test_invoice_without_currency_uses_the_project_currency(expenses):
    cfg = config(rate="")
    cfg["project"]["currency"] = "EUR"
    line = expenses.expense_lines(result(total="1.250,00", currency=None), cfg)[0]
    assert line["paid_in_reporting_currency"] is True
    assert line["total_eur"] == Decimal("1250.00")
    cfg["project"]["currency"] = "euros"
    assert expenses.detected_paid_in_reporting(result(total="1.250,00", currency=None), cfg) is True
    cfg["project"]["currency"] = "XAF"
    assert expenses.detected_paid_in_reporting(result(total="1.250,00", currency=None), cfg) is False
    cfg["project"].pop("currency")
    assert expenses.detected_paid_in_reporting(result(total="1.250,00", currency=None), cfg) is False
    # A currency on the invoice still wins over the project currency.
    cfg["project"]["currency"] = "EUR"
    assert expenses.detected_paid_in_reporting(result(total="1.250,00", currency="XAF"), cfg) is False
    # Other reporting currencies compare by code only.
    cfg = config(rate="", reporting="USD")
    cfg["project"]["currency"] = "usd"
    assert expenses.detected_paid_in_reporting(result(total="100", currency=None), cfg) is True
    cfg["project"]["currency"] = "EUR"
    assert expenses.detected_paid_in_reporting(result(total="100", currency=None), cfg) is False


def test_old_project_without_reporting_currency_treats_eur_as_reporting(expenses):
    line = expenses.expense_lines(result(total="1.250,00", currency="EUR"), config(reporting=None))[0]
    assert line["paid_in_reporting_currency"] is True
    assert line["total_eur"] == Decimal("1250.00")


def test_explicit_paid_in_eur_overrides_currency_both_ways(expenses):
    forced_eur = {"status": "confirmed", "paid_in_reporting_currency": True}
    line = expenses.expense_lines(result(total="1.250,00", currency="XAF", review=forced_eur), config())[0]
    assert line["paid_in_reporting_currency"] is True
    assert line["fields"]["total_local"] is None
    assert line["total_eur"] == Decimal("1250.00")

    forced_local = {"status": "confirmed", "paid_in_reporting_currency": False}
    line = expenses.expense_lines(result(total="655.957", currency="EUR", review=forced_local), config())[0]
    assert line["paid_in_reporting_currency"] is False
    assert line["fields"]["total_local"] == Decimal("655957")
    assert line["total_eur"] == Decimal("1000.00")

    line = expenses.expense_lines(result(total="655.957", currency="EUR", review=forced_local), config(rate=""))[0]
    assert line["total_eur"] is None and line["imputed_eur"] is None


# -- one invoice, several lines ------------------------------------------------------

def test_invoice_split_into_several_lines(expenses):
    review = {"status": "confirmed", "lines": [
        {"description": "Salario coordinadora", "amount": None, "percent": "40", "funder_percent": "100"},
        {"description": "Salario técnico", "amount": "655957", "percent": "100", "funder_percent": "75"},
        {"description": None, "amount": None, "percent": "10", "funder_percent": None},
    ]}
    res = result(review=review, expense_description="Nóminas marzo 2025")
    lines = expenses.expense_lines(res, config())
    assert [line["line"] for line in lines] == [1, 2, 3]
    assert {line["lines_total"] for line in lines} == {3}
    assert {line["invoice"] for line in lines} == {"factura-1"}
    for line in lines:
        assert_decimal_or_none(line)
    first, second, third = lines
    assert first["fields"]["description"] == "Salario coordinadora"
    assert second["fields"]["description"] == "Salario técnico"
    assert third["fields"]["description"] == "Nóminas marzo 2025"

    assert first["fields"]["total_local"] == Decimal("1311914")
    assert (first["total_eur"], first["imputed_eur"]) == (Decimal("2000.00"), Decimal("800.00"))
    assert (first["funder_amount"], first["other_amount"]) == (Decimal("800.00"), Decimal("0.00"))

    assert second["fields"]["total_local"] == Decimal("655957")
    assert (second["total_eur"], second["imputed_eur"]) == (Decimal("1000.00"), Decimal("1000.00"))
    assert (second["funder_amount"], second["other_amount"]) == (Decimal("750.00"), Decimal("250.00"))

    assert third["share_percent"] == Decimal("10")
    assert third["imputed_eur"] == Decimal("200.00")
    assert third["funder_amount"] is None and third["other_amount"] is None


def split(*lines):
    return [{"description": None, "amount": amount, "percent": percent, "funder_percent": None}
            for amount, percent in lines]


def test_lines_without_amount_may_not_charge_more_than_the_whole_invoice(expenses):
    # Two lines without their own amount both take the full invoice total: 60% + 50% would charge 110%.
    with pytest.raises(expenses.WorkspaceError, match="more than 100%"):
        expenses.check_split(split((None, "60"), (None, "50")), Decimal("1311914"))
    with pytest.raises(expenses.WorkspaceError, match="more than 100%"):
        expenses.check_split(split((None, "60"), (None, "50")), None)
    expenses.check_split(split((None, "60"), (None, "40")), Decimal("1311914"))
    # Lines with their own amount don't count towards the 100%.
    expenses.check_split(split((None, "100"), ("1000", "100")), Decimal("1311914"))


def test_line_amounts_may_not_add_up_to_more_than_the_invoice_total(expenses):
    with pytest.raises(expenses.WorkspaceError, match="more than the invoice total"):
        expenses.check_split(split(("800000", "100"), ("600000", "100")), Decimal("1311914"))
    expenses.check_split(split(("800000", "100"), ("511914", "100")), Decimal("1311914"))
    expenses.check_split(split(("800000", "100"), ("600000", "100")), None)  # total unknown: nothing to compare


def test_one_line_is_never_refused_by_the_split_check(expenses):
    expenses.check_split(split(("2000000", "100")), Decimal("1311914"))
    expenses.check_split(None, Decimal("1311914"))


def test_split_check_reads_the_invoice_total_from_the_result(expenses):
    review = {"status": "confirmed", "lines": split(("800000", "100"), ("600000", "100"))}
    with pytest.raises(expenses.WorkspaceError, match="more than the invoice total"):
        expenses.check_result_split(result(review=review), config())
    review = {"status": "confirmed", "lines": split(("800000", "100"), ("600000", "100")),
              "fields": {"total_amount": "1.500.000"}}
    expenses.check_result_split(result(review=review), config())


@pytest.mark.parametrize("funder_percent", ["33.33", "66.67", "50", "12.5", "0", "100"])
def test_funder_and_other_add_up_to_imputed(expenses, funder_percent):
    review = {"status": "confirmed", "lines": [
        {"description": None, "amount": None, "percent": "37", "funder_percent": funder_percent}]}
    line = expenses.expense_lines(result(total="1.000.003", review=review), config())[0]
    assert_decimal_or_none(line)
    assert line["funder_amount"] + line["other_amount"] == line["imputed_eur"]
    assert line["imputed_eur"] == line["imputed_eur"].quantize(Decimal("0.01"))
    assert line["funder_amount"] == line["funder_amount"].quantize(Decimal("0.01"))


# -- rounding once at the end ---------------------------------------------------------

def test_rounding_happens_once_at_the_end(expenses):
    review = {"status": "confirmed", "lines": [
        {"description": None, "amount": None, "percent": "50", "funder_percent": "50"}]}
    line = expenses.expense_lines(result(total="1000,5", review=review), config(rate="100"))[0]
    assert_decimal_or_none(line)
    assert line["fields"]["total_local"] == Decimal("1000.5")
    assert line["total_eur"] == Decimal("10.01")  # 10.005 rounds half up
    assert line["imputed_eur"] == Decimal("5.00")  # 5.0025, not 10.01 * 50% = 5.005 -> 5.01
    assert line["funder_amount"] == Decimal("2.50")
    assert line["other_amount"] == Decimal("2.50")
    assert str(line["total_eur"]) == "10.01" and str(line["imputed_eur"]) == "5.00"


# -- serialisation ----------------------------------------------------------------

def test_serialize_is_json_safe_with_canonical_and_display_values(expenses):
    lines = expenses.expense_lines(result(total="1.250,00", currency="EUR"), config())
    data = expenses.serialize(lines)
    text = json.dumps(data)
    assert "1250.00" in text
    assert "1.250,00" in text
    assert len(data) == 1


def test_serialize_keeps_missing_values_empty(expenses):
    data = expenses.serialize(expenses.expense_lines(result(total=None), config()))
    text = json.dumps(data)
    for zero in ('"0"', '"0.00"', '"0,00"', ': 0,', ': 0}', ': 0.0'):
        assert zero not in text, zero


# -- export map and standard fields -------------------------------------------------

EXPORT_KEYS = {"supplier", "invoice_number", "invoice_date", "total_local", "currency", "description",
               "payment_date", "payment_method"}


def test_export_keys_are_a_closed_set(expenses):
    assert set(expenses.EXPORT_KEYS) == EXPORT_KEYS


def test_export_map_defaults_from_field_names(expenses):
    mapping = expenses.export_map(config(), "SUM")
    assert mapping["supplier"] == "supplier"
    assert mapping["invoice_number"] == "invoice_number"
    assert mapping["invoice_date"] == "invoice_date"
    assert mapping["total_local"] == "total_amount"
    assert mapping["currency"] == "currency"
    assert mapping["description"] == "expense_description"
    assert mapping["payment_date"] == "payment_date"
    assert mapping["payment_method"] == "payment_method"
    assert set(mapping) <= EXPORT_KEYS


def test_export_map_explicit_key_wins_blank_opts_out_unknown_ignored(expenses):
    fields = [
        {"id": "V1", "type_id": "VIA", "name": "vendor_name", "label": "Proveedor", "export_key": "supplier"},
        {"id": "V2", "type_id": "VIA", "name": "supplier", "label": "Otro proveedor"},
        {"id": "V3", "type_id": "VIA", "name": "supplier_invoice_number", "label": "Nº", "export_key": "invoice_number"},
        {"id": "V4", "type_id": "VIA", "name": "invoice_number", "label": "Nº interno"},
        {"id": "V5", "type_id": "VIA", "name": "total_amount", "label": "Total", "export_key": ""},
        {"id": "V6", "type_id": "VIA", "name": "net_amount", "label": "Neto", "export_key": "bogus_key"},
        {"id": "V7", "type_id": "VIA", "name": "item_description", "label": "Concepto", "export_key": "description"},
    ]
    cfg = config(fields=fields, types=[{"id": "VIA", "name": "Viajes"}])
    mapping = expenses.export_map(cfg, "VIA")
    assert mapping["supplier"] == "vendor_name"
    assert mapping["invoice_number"] == "supplier_invoice_number"
    assert "total_local" not in mapping
    assert "bogus_key" not in mapping and "net_amount" not in mapping.values()
    assert mapping["description"] == "item_description"
    assert set(mapping) <= EXPORT_KEYS


def test_export_map_is_per_type(expenses):
    fields = config()["fields"] + [
        {"id": "X1", "type_id": "PER", "name": "employee_name", "label": "Empleada", "export_key": "supplier"}]
    fields = [f for f in fields if not (f["type_id"] == "PER" and f["name"] == "supplier")]
    cfg = config(fields=fields)
    assert expenses.export_map(cfg, "SUM")["supplier"] == "supplier"
    assert expenses.export_map(cfg, "PER")["supplier"] == "employee_name"


def test_effective_fields_add_standard_fields_unless_type_defines_them(expenses):
    names = [f["name"] for f in expenses.effective_fields(config(), "SUM")]
    assert names[:5] == ["supplier", "invoice_number", "invoice_date", "total_amount", "currency"]
    assert {"expense_description", "payment_date", "payment_method"} <= set(names)
    assert len(names) == len(set(names)) == 8

    fields = config()["fields"] + [{"id": "PM", "type_id": "SUM", "name": "payment_method",
                                    "label": "Forma de pago", "kind": "text"}]
    effective = expenses.effective_fields(config(fields=fields), "SUM")
    methods = [f for f in effective if f["name"] == "payment_method"]
    assert len(methods) == 1 and methods[0]["label"] == "Forma de pago"


def test_check_draft_accepts_standard_fields_for_any_type():
    cfg = config()
    draft = {"type_id": "PER", "fields": {
        "total_amount": {"value": "1.000", "status": "found"},
        "expense_description": {"value": "Nómina marzo", "status": "found"},
        "payment_date": {"value": "31/03/2025", "status": "found"},
        "payment_method": {"value": "Transferencia bancaria", "status": "found"},
    }}
    assert checks.validate(draft, cfg) == []
    draft["fields"]["unknown_field"] = {"value": "x", "status": "found"}
    assert checks.validate(draft, cfg)


def test_line_fields_follow_export_map(expenses):
    fields = [
        {"id": "V1", "type_id": "VIA", "name": "vendor_name", "label": "Proveedor", "export_key": "supplier"},
        {"id": "V2", "type_id": "VIA", "name": "total_amount", "label": "Total"},
        {"id": "V3", "type_id": "VIA", "name": "currency", "label": "Moneda"},
    ]
    cfg = config(fields=fields, types=[{"id": "VIA", "name": "Viajes", "budget_line": "A.6"}])
    res = {"invoice": "billete-1", "type_id": "VIA", "status": "passes",
           "fields": {"vendor_name": {"value": "Proveedor Ejemplo SL", "status": "found"},
                      "total_amount": {"value": "65.595,70", "status": "found"},
                      "currency": {"value": "XAF", "status": "found"},
                      "payment_method": {"value": "Efectivo", "status": "found"}}}
    line = expenses.expense_lines(res, cfg)[0]
    assert line["fields"]["supplier"] == "Proveedor Ejemplo SL"
    assert line["fields"]["payment_method"] == "Efectivo"
    assert line["fields"]["invoice_number"] is None
    assert line["fields"]["description"] is None
    assert line["total_eur"] == Decimal("100.00")
    assert line["review_status"] in (None, "")
