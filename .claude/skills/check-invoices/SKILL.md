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

If no project is selected, ask which project to use (see the switch-project skill).

## 2. Choose the invoices and how to work through them

If the person named invoices, check those. Otherwise run `./.tools/uv run tools/pages.py pending` and check every pending invoice. If nothing is pending, say so and stop.

With one invoice, or when you cannot start subagents, do step 3 yourself for each invoice, one at a time.

With two or more invoices and subagents available, give each invoice to its own subagent, at most 4 running at once; start the next when one finishes. Give each subagent:
- the invoice name, the project slug to pin with `INVOICE_PROJECT`, and `--set evaluation` if this is a test invoice run
- the instruction to load the project as in step 1 (with that slug, without asking) and follow step 3 of this skill exactly (point it to this file and to result-format.md), and not to run `proposals.py`
- the instruction to report back only: the invoice name, the save result (status, failed and unclear rules, staged or not), its questions, and for each ambiguous description the `kind`, `target` id, what was unclear and a suggested clearer text, and any requirement from `project.notes` that no confirmed rule covers. No other invoice details, since invoices contain personal data.

Saving from several subagents at once is safe; if a save says another operation is busy, wait briefly and save again. If a subagent fails or returns without a saved result, check that invoice yourself with step 3.

## 3. For each invoice

a. **Look at every page.** Run `./.tools/uv run tools/pages.py render <invoice>` and look at every page image. Compare any visible project identifiers and funder with the selected project. If the document clearly identifies a different project, ask which one to use before saving. For a question about a single existing finding, inspect the named page and explain the evidence. Save a new check when the person asks for a recheck.

b. **Map the pages.** Before reading any field, write a short page map in your working notes, one line per page: what the page is (for example invoice, receipt, bank transfer proof, delivery note, signature or attendance sheet, quote, other), the issuer and date if visible, and whether it belongs to the main document or supports it. A file can hold several documents; the main document is the one the expense is claimed for. Keep it brief for a single-page invoice. The map is for your work and is not saved.

c. **Choose the invoice type** from the main document: the type whose description fits best. Write one sentence on why. If none fits well, pick the closest and add a question.

d. **Read every field of that type.** Use the page map to look on the page where each value should be: invoice fields on the main document, payment details on the payment proof. Copy values as written on the document, keeping the original number format and currency. Set `status` to `found`, `uncertain` (hard to read or partly guessed) or `not_found`. Never invent a value. If a value appears on more than one page with different contents, use the main document and say which page you used in the field's `note`.

   Every type's fields in `fields_by_type` include `expense_description`, `payment_date` and `payment_method`, unless the type defines its own:
   - `expense_description`: a few words on what was bought or paid, in the language of the documents (for example "Material de oficina").
   - `payment_date` and `payment_method`: from the payment proof in the bundle (receipt, bank statement, transfer order), as found in the page map. Write the method as shown: cash, bank transfer, cheque with its number, or bank charge. Use `not_found` when the bundle has no payment proof.
   Never convert amounts to euros and never split an invoice into expense lines; staff do that on the workspace page with the project's exchange rate.

e. **Judge the visual rules.** For each rule in `visual_rules_to_judge` that belongs to this type, decide `pass`, `fail` or `unclear`, with one sentence quoting what you saw and on which page. Use the page map: if a rule needs a supporting document (a receipt, a payment proof, a signature) and the map shows the file does not contain one, say so plainly in the reason. Use `unclear` when you cannot tell. Never pass a rule you could not see evidence for.

f. Mark the evidence, only where a rule needs it: each found field that a confirmed rule of this type checks (the rule's `field`), and each visual verdict that points at something on the page (a stamp, a signature, a payment note). Other fields are read but not marked. On each page that has items:
   1. `./.tools/uv run tools/grid.py grid <page image>` and look at the grid image. Note a cell range (like `J8:K9`) that covers each item completely.
   2. Write those ranges to `spec.json` in the invoice's work folder, e.g. `{"total_amount": "J8:K8", "R_VOL_101": "E6:I8"}`, run `./.tools/uv run tools/grid.py sheet <page image> <spec.json>` and look at the sheet. For each item, choose the sub-range (`a1` to `d4`) that tightly covers it.
   3. Write `{"total_amount": {"cells": "J8:K8", "sub": "a2:d3"}, ...}` to the spec, run `./.tools/uv run tools/grid.py finalize <page image> <spec.json>` and look at the check image. Each value must sit fully inside its red frame.
   4. If a frame cuts off part of a value, widen the range or sub-range and finalize again, once. If it is still not right, leave that item without a box. A wrong mark is worse than no mark.
   5. Use the boxes printed by `finalize`, with the page number.

g. Write the draft as described in [result-format.md](result-format.md) to `draft.json` in the invoice's work folder, then run `./.tools/uv run tools/results.py save <invoice> <draft.json>`. If it reports problems, fix the draft and save again. Mention in `summary` when the file holds supporting documents, or lacks one a rule expected.

## 4. Flag unclear descriptions

If a field or rule description was ambiguous for an invoice (for example the bundle has two documents that each carry a number or date and the description doesn't say which one), choose the most likely reading and explain it in the field's `note` while checking. Collect these: from your own checks and from the subagents' reports.

After all invoices are saved, propose clearer descriptions once, from this session only:
- Run `./.tools/uv run tools/proposals.py list` and skip anything already waiting for the same item.
- Merge suggestions for the same item into one change, with every invoice that showed the problem in `evidence`.
- Write them as described in the suggest-improvements skill and run `./.tools/uv run tools/proposals.py propose` once with the whole list.

Do not change descriptions yourself.

## 5. Report back

Collect the subagents' reports if you used them. Reply in plain words, per invoice: the status, any failed rules, and your questions. Point the person to the workspace page to review the marks and confirm. Say when no confirmed rules applied. For a staged recheck, explain that the confirmed result remains available until the reviewer accepts the candidate.

## Limits

- Apply only the confirmed rules from step 1. Do not add your own rules.
- Do not edit rules, descriptions, tools or the page. If a rule or description looks wrong, say so in your reply instead.
- To check test invoices, the run-evaluation skill uses these same steps with `--set evaluation` on `pages.py` and `results.py`.
