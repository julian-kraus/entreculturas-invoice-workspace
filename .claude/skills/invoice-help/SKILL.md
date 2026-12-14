---
name: invoice-help
description: Explain what this invoice workspace can do and suggest the next step for the selected project. Use when someone asks for help, what they can do, how it works, or seems unsure what to do next.
---

# Help

Run `./.tools/uv run tools/project.py list` and answer in plain words, short. Coverage labels describe whether readings and judgments were recorded, not whether they are correct. Incomplete means items need checking. Unknown means the older result did not record coverage. A value marked not checked is different from one the assistant looked for but did not find.

1. Which project is selected, and how many invoices it has, checked and not yet checked.
2. What they can ask you in the chat:
   - "Check the new invoices" (check-invoices)
   - "Propose rules from the guidelines" (propose-rules)
   - "Suggest improvements" (suggest-improvements): proposes clearer descriptions from corrections
   - "Add these invoice files" or "Add these guidelines" (add-files)
   - "Import these shared rules" (share-rules)
   - "Switch to project …" or "Start a new project" (switch-project)
   - "Open the workspace" (open-workspace)
3. The page can copy a request for one invoice, the displayed batch, or a specific finding. Ask the person to paste it into this project chat. The page is also where they add invoices, upload the required funder guidelines when creating a project, or add further guidelines under **Project setup → Project details**, review proposals in **Project setup → Inbox**, change descriptions, and review findings and values. Guideline detection sends readable guideline text, invoice type and field definitions, and existing rules to Codex using the signed-in plan. Invoice pages are processed through the assistant used in chat. Scanned guidelines need OCR or a text-readable version. Each editable rule finding shows an outcome selector and the original assistant decision. Changing the outcome opens Your reason. Edit reason lets staff add their explanation to the existing decision. Reset finding clears the invoice-specific edits to that finding. On a checked invoice, **Export** opens the Export view with that invoice selected. The invoice list can open it with several selected invoices. Choose a layout, copy or download the table, and download the combined results PDF. Checked invoices without confirmed reviews can be included as drafts. The same view offers results CSV, copy results and register row, project and setup workbooks, setup JSON, a confirmed-rules ZIP, selected history entries and feedback files. Setup exports omit invoices, results and guidelines and are not a backup. Open **Help** in the main navigation for workspace guidance. Use **Settings → History** for project activity and **Settings → Assistant settings** to change models. A setup JSON can also be merged into an existing project after a preview; new rules and differences enter the Inbox for review.
4. When no projects exist, the page opens New project automatically. A project created on the page needs at least one successful guideline upload. If an upload fails, retry or select another file. One suggested next step based on the project's state, for example confirming proposed rules before the first check, or reviewing invoices that need a look.

## First-use introduction and guide

For a person starting out, briefly explain in their preferred language: use the page to add files and review results, and the project chat to ask the assistant to propose rules or check invoices. Copying a request does not start the assistant. Staff must verify the assistant's work before confirming. Point them to Help on the page and the staff guide at `guide/en.md` or `guide/es.md`. Windows setup has not yet been tested end to end.

Before suggesting installation or commands, check what the current assistant can actually access and execute. In a browser-only chat, do not claim access to local files, workspace skills, project history or persistent rules. If permitted by the organization, the person may provide an invoice, guidelines and an approved copy of the rules as attachments, request a sourced review, and retain the approved rules and decisions themselves for future chats. This fallback does not synchronize with the local workspace.
