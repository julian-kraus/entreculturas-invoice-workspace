---
name: check-invoices
description: Check invoices in the selected project against its confirmed rules, mark where each value was found, and save the results for review. Use when someone asks to check, read or analyse invoices, or says new invoices were added.
model: sonnet
effort: medium
---

# Check invoices

Work from the repository root. Run the commands as written. Every tool prints JSON or a plain error to fix.

To look at an image: in Claude Code, Read the PNG file. In Codex, open it with the image viewing tool.

## 1. Load the project

Resolve the requested project using `tools/project.py list` and pin its slug with `INVOICE_PROJECT` on every command as described in AGENTS.md. Keep the same project through rendering, checking and saving. Then run `./.tools/uv run tools/project.py show`. Keep in mind:
- `invoice_types`: description and `what_to_look_for` for each type
- `fields_by_type`: the fields to read for each type, with hints
- `confirmed_rules` and `visual_rules_to_judge`: the only rules you apply
- `learnings`: tips from earlier corrections; follow them
- `project.notes`: the project information staff wrote (eligible period, implementing partner names, budget details). Use it as context when judging visual rules and project identifiers, not as extra rules. If it conflicts with what a rule asks, judge `unclear` and ask. If it mentions a requirement no confirmed rule covers, say so in your reply and suggest proposing rules.

If there are no enabled invoice types, explain that a type must be enabled or added under Project setup → Invoice types and stop before reading or saving invoices.

If no project is selected, ask which project to use (see the switch-project skill).

Before checking any invoices, every proposed rule and proposed change in Project setup → Inbox must be confirmed or rejected. If the Inbox contains items, explain that the person must handle them first and stop. The inspection and save tools enforce this again under the project lock in case a proposal arrives while you are working. Existing invoice reviews remain available.

## 2. Choose the invoices and how to work through them

An initial-check request, including a copied batch request, applies only to invoices that are still unchecked. Run `./.tools/uv run tools/pages.py pending` and intersect its IDs with any IDs named in the request. Report named IDs that are unavailable or already checked, skip them and continue with the rest. If nothing is pending, say so and stop. A recheck must be explicitly requested for one invoice. If it includes a base revision, use that revision for the recheck and refuse to replace work if it no longer matches.

With one invoice, or when you cannot start subagents, do step 3 yourself for each invoice, one at a time.

With two or more invoices and subagents available, give each invoice to its own subagent, at most 4 running at once; start the next when one finishes. Give each subagent:
- the invoice name and the project slug to pin with `INVOICE_PROJECT`
- the instruction to load the project as in step 1 (with that slug, without asking) and follow step 3 of this skill exactly (point it to this file and to result-format.md), and not to run `proposals.py`
- the instruction to report back only: the invoice name, the save result (status, failed and unclear rules, staged or not) or the conflict or failure that stopped it, its questions, each ambiguous description (which field, type or rule and what was unclear), and any requirement from `project.notes` that no confirmed rule covers. No other invoice details, since invoices contain personal data.

Each attempt works in its own scratch directory and saves are checked under the project lock, so subagents can save at the same time. If a save says another operation is busy, wait briefly and save again. If a subagent fails or returns without a saved result or a reported conflict, check that invoice yourself with step 3.

## 3. For each invoice

a. **Inspect and look at every page.** Run `./.tools/uv run tools/results.py inspect <invoice>` before reading. For an initial check, proceed only if `revision` is null. For a recheck, require a revision, no candidate and no saved staff draft; if the request supplied a revision, it must match. Record the returned `source_digest`, `config_digest` and, for rechecks, the base `revision`. If a candidate or draft exists, ask the person to review that saved work on the page. Reload `./.tools/uv run tools/project.py show` for this invoice, then inspect again and continue only if both digests and the revision match the first inspection. Use that reloaded configuration while reading. Run `./.tools/uv run tools/pages.py render <invoice>` and look at every page image. Work in a uniquely named scratch directory under the invoice work folder for this attempt and copy the rendered page images there before generating grids, specs and drafts, so another check cannot overwrite them. Compare any visible project identifiers and funder with the selected project. If the document clearly identifies a different project, ask which one to use before saving. For a question about a single existing finding, inspect the named page and explain the evidence rather than saving a check.

b. **Map the pages.** Before reading any field, write a short page map in your working notes, one line per page: what the page is (for example invoice, receipt, bank transfer proof, delivery note, signature or attendance sheet, quote, other), the issuer and date if visible, and whether it belongs to the main document or supports it. A file can hold several documents; the main document is the one the expense is claimed for. Keep it brief for a single-page invoice. The map is for your work and is not saved.

c. **Choose the invoice type** from the main document: the type whose description fits best. Write one sentence on why. If none fits well, pick the closest and add a question.

d. **Read every field of that type.** Use the page map to look on the page where each value should be: invoice fields on the main document, payment details on the payment proof. Copy values as written on the document, keeping the original number format and currency. Set `status` to `found`, `uncertain` (hard to read or partly guessed) or `not_found`. Never invent a value. If a value appears on more than one page with different contents, use the main document and say which page you used in the field's `note`.

   Every type's fields in `fields_by_type` include `expense_description`, `payment_date` and `payment_method`, unless the type defines its own:
   - `expense_description`: a few words on what was bought or paid, in the language of the documents (for example "Material de oficina").
   - `payment_date` and `payment_method`: from the payment proof in the bundle (receipt, bank statement, transfer order), as found in the page map. Write the method as shown: cash, bank transfer, cheque with its number, or bank charge. Use `not_found` when the bundle has no payment proof.
   Never convert amounts to euros and never split an invoice into expense lines; staff do that on the workspace page with the project's exchange rate.

e. **Judge the visual rules.** For each rule in `visual_rules_to_judge` that belongs to this type, decide `pass`, `fail` or `unclear`, with one sentence quoting what you saw and on which page. Use the page map: if a rule needs a supporting document (a receipt, a payment proof, a signature) and the map shows the file does not contain one, say so plainly in the reason. Use `unclear` when you cannot tell. Never pass a rule you could not see evidence for.

f. Mark evidence for every extracted field whose location you can confirm, and each visual verdict that points at something on the page (a stamp, a signature, a payment note). On each page that has items:
   1. `./.tools/uv run tools/grid.py grid <page image>` and look at the grid image. Note a cell range (like `J8:K9`) that covers each item completely.
   2. Write those ranges to `spec.json` in this attempt's scratch directory, e.g. `{"total_amount": "J8:K8", "R_VOL_101": "E6:I8"}`, run `./.tools/uv run tools/grid.py sheet <page image> <spec.json>` and look at the sheet. For each item, choose the sub-range (`a1` to `d4`) that tightly covers it.
   3. Write `{"total_amount": {"cells": "J8:K8", "sub": "a2:d3"}, ...}` to the spec, run `./.tools/uv run tools/grid.py finalize <page image> <spec.json>` and look at the check image. Each value must sit fully inside its red frame.
   4. If a frame cuts off part of a value, widen the range or sub-range and finalize again, once. If it is still not right, leave that item without a box. A wrong mark is worse than no mark.
   5. Use the boxes printed by `finalize`, with the page number.

g. Write the draft as described in [result-format.md](result-format.md) to `draft.json` in this attempt's scratch directory. Mention in `summary` when the file holds supporting documents, or lacks one a rule expected. For an initial check run `./.tools/uv run tools/results.py save <invoice> <draft.json> --intent initial --source-digest <source_digest> --config-digest <config_digest>`. For a recheck use `--intent recheck --revision <revision>` with the same digest arguments. The save checks eligibility and revisions again under the project lock. If the source, configuration or saved result changed, or another candidate appeared, preserve the saved work and report the conflict rather than retrying with a fresh revision. Fix draft validation errors and retry with the original inspection values. Continue other invoices after a conflict or failure.

## 4. Flag unclear descriptions

If a field or rule description was ambiguous for an invoice (for example the bundle has two documents that each carry a number or date and the description doesn't say which one), choose the most likely reading and explain it in the field's `note`. Collect these from your own checks and from the subagents' reports, and list them once in your reply, grouped by field, type or rule with the invoices that showed them. Ask the person to confirm the reviews, then use the improvement-request action to propose clearer descriptions based on confirmed reviews. Do not propose or change descriptions yourself during a check.

## 5. Report back

Collect the subagents' reports if you used them. Reply in plain words, per invoice: the status, any failed rules, and your questions. List skipped, unavailable and failed invoices so the person can retry. Point the person to the workspace page to review the marks and confirm. Say when no confirmed rules applied. For a staged recheck, explain that the confirmed result remains available until the reviewer accepts the candidate.

## Limits

- Apply only the confirmed rules from step 1. Do not add your own rules.
- Do not edit rules, descriptions, tools or the page. If a rule or description looks wrong, say so in your reply instead.
