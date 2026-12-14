# Draft format for `results.py save`

```json
{
  "type_id": "VOLUNTARIOS",
  "type_reason": "Signed request for a monthly volunteer bonus",
  "fields": {
    "total_amount": {"value": "30.000", "status": "found", "page": 1, "box": [0.7083, 0.4375, 0.8542, 0.4766]},
    "employee_name": {"value": "Relais Communautaire", "status": "uncertain", "page": 1, "box": [0.125, 0.1563, 0.4375, 0.1875],
                      "note": "Handwritten; may be a role, not a name"},
    "invoice_number": {"value": null, "status": "not_found"},
    "expense_description": {"value": "Prima voluntariado agosto", "status": "found"},
    "payment_date": {"value": "31/08/2025", "status": "found", "page": 2, "unmarked_reason": "The date is visible but a precise box could not be verified."},
    "payment_method": {"value": "Efectivo", "status": "found", "page": 2, "unmarked_reason": "The text is legible but its boundaries could not be isolated."}
  },
  "visual": {
    "R_VOL_101": {"verdict": "pass", "reason": "AEXCID stamp shows file number, caption and percentage", "page": 1,
                  "box": [0.3542, 0.3438, 0.75, 0.4688]},
    "R_VOL_105": {"verdict": "unclear", "reason": "No receipt or bank proof on these pages", "unmarked_reason": "No location can be marked for an absent document."}
  },
  "supplier_invoices": [
    {"page": 1, "fields": {"vendor_name": {"value": "Supplier A", "status": "found", "page": 1, "unmarked_reason": "No precise box was verified."}},
     "visual": {"R_SUPPLIER": {"verdict": "pass", "reason": "Supplier address is visible", "page": 1, "unmarked_reason": "No precise box was verified."}}},
    {"page": 2, "fields": {"vendor_name": {"value": "Supplier B", "status": "found", "page": 2, "unmarked_reason": "No precise box was verified."}},
     "visual": {"R_SUPPLIER": {"verdict": "unclear", "reason": "Address is obscured", "page": 2, "unmarked_reason": "No precise box was verified."}}}
  ],
  "consistency_findings": [{"description": "The line items total 90, but the invoice total is 100.", "page": 1}],
  "questions": ["Is the proof of payment in a separate file?"],
  "summary": "Volunteer bonus of 30.000 XAF for August 2025. Stamp present; payment proof not found."
}
```

- Include every field of the chosen type, including `expense_description`, `payment_date` and `payment_method`. Use `"status": "not_found"` and `"value": null` when it is not on the document.
- `status`: `found`, `uncertain` or `not_found`. If a field could not be attempted, stop and report it as not checked; do not save or label it `not_found`.
- `verdict`: `pass`, `fail`, `unclear` or `not_applicable`. Include every rule listed in the type-specific `visual_rules_to_judge`. Every verdict needs a non-blank `reason` containing a letter or digit. Explain what you observed or why the rule could not be judged.
- `box` and `page`: copy a verified box from `grid.py finalize`. When you can identify the page but cannot verify a box, retain the `page` and explain why it is unmarked in `unmarked_reason`. If no location can be confirmed, omit `page` and `box` and explain why in `unmarked_reason`. Do not invent coordinates.
- `note` is optional, for anything a reviewer should know about one field.
- `supplier_invoices` has one entry for each supplier invoice, including a single supplier invoice. Leave it empty when there is no supplier invoice. Use only supplier fields configured for the chosen type, with their normal value, status and evidence. Rules scoped to each supplier invoice are applied to each document; bundle-scoped rules use the bundle's fields. For rules scoped to each supplier invoice, put a verdict in every entry's `visual` object.
- `consistency_findings` is optional and contains actual observed cross-document discrepancies as reviewer warnings. Include an evidence `box` only when verified.
- Keep `summary` to one or two plain sentences.
