# Invoice workspace

Staff handover guide: [English](guide/en.md) · [Español](guide/es.md). The guide is also available in the workspace Help tab. The Windows walkthrough has not yet been tested.

Check grant justification invoices with your own AI assistant (Claude Code or Codex), consistently and with evidence.

To set it up, give your assistant the link to this repository (see Setup). Assistant: follow the Setup section in `AGENTS.md`.

You work in two places:

- **The chat** with the assistant, for the jobs that need reading: checking invoices and proposing rules from funder guidelines.
- **The workspace page** in your browser, for everything else: adding invoices, reviewing results, correcting values, confirming rules, editing descriptions and viewing history.

The website stores project files on your computer. When you ask for a check, your assistant processes invoice pages through your Claude or ChatGPT account.

For the team's agreed scope and pilot priorities, see [Product direction](#product-direction), the [original setup audit](#current-setup-audit), the [design and feature audit](#design-and-feature-audit), the [file structure audit](#file-structure-audit) and the [implementation plan](PILOT-PLAN.md).

## Setup

You need a signed-in Claude Code or Codex installation with access to a folder and permission to run commands. Initial setup also needs internet access and a folder where you can install and run programs. You do not need to install Python first. The assistant installs the workspace tools into that folder. Organization security policies may affect installation or execution.

1. Create an empty folder, for example `Invoice workspace` in your Documents.
2. Open it in your assistant: in Claude Code as a new project, in Codex as a new project (choose to trust the folder when asked).
3. Paste this message:

   > Please set up the invoice workspace from https://github.com/julian-kraus/entreculturas-invoice-workspace in this empty folder. Check my operating system and whether the folder is empty, download the repository, read its setup instructions, and install the tools in this folder. Use the workspace's managed Python for scripts rather than assuming Python is installed. Check the installation, open the workspace, and briefly guide me through my first project. Ask before replacing files already here.

   The assistant can use Git or download the repository ZIP when Git is unavailable. It installs a local Python runtime and the packages, then checks them. Approve the steps your assistant asks about. If a download or command fails, give the error to the assistant so it can help; keep the folder until the problem is resolved.
4. Start a new chat in the same folder, so the assistant picks up the workspace skills.
5. Ask **"Open the workspace"**. The page opens at http://localhost:8790. Later you can also double-click `start-workspace.command` (Mac) or `start-workspace.bat` (Windows) in the folder. On Linux, ask the assistant to open it. Keep the workspace server running while you use the page.
6. If the workspace has no projects, **New project** opens automatically. Otherwise choose a project at the top of the page or select **New project**. To use a colleague’s setup, choose the shared setup file in the dialog.
7. The installed defaults are ready to use. Open **Settings → Assistant settings** to change models or choose **Help** in the main navigation for workspace guidance.

If the page does not open, ask the assistant to check the installation and whether port 8790 is already in use. If your organization blocks downloads or running the launcher, ask its IT team about the specific prompt. Do not remove the folder to troubleshoot before backing up `projects/` as described below.

## Removing it

Follow [Backup, update and recovery](#backup-update-and-recovery) before removing the folder. The workspace includes the project data as well as the locally installed Python and packages.

## A normal week

| You want to | Where | How |
|---|---|---|
| Add and check invoices | Invoices, then chat | Drop PDFs or photos on **Add invoices**. Open one and choose **Copy check request**, or use **Copy check request** beside the pending invoice count. Paste the request into Claude Code or Codex in this workspace. |
| Verify a rule | Invoice review | Select a finding's numbered mark to see its evidence. **Copy question** includes the project, invoice, rule and marked page. |
| Understand coverage | Invoice review | **Complete** means required readings and judgments were recorded, not that they are correct. **Incomplete** identifies items needing a check. **Coverage unknown** means an older result did not record this information. **Not checked** differs from a value the assistant looked for but did not find. |
| Correct and confirm | Invoice review | Use **Extracted values → Edit → Correct this invoice’s value** to change a value. In **Rule findings**, select the outcome at the top of a finding. Add your reason beneath the assistant’s original decision, or use **Edit reason** to explain the same outcome. **Reset finding** restores the automatic check and removes your reason. Choose **Confirm review** to save the decision. A project tip or edit to a field's instructions applies to future checks. |
| Split an invoice into expense lines | Invoice review | Open **Expense lines**. One line covers the whole invoice at 100%. Add lines when only part of it is charged to the project or it covers several expenses, then choose **Update amounts** to see the euro amounts. Split lines are kept when you accept a recheck. |
| Recheck a confirmed invoice | Invoice review, then chat | Copy the recheck request. Compare the candidate with the confirmed decision when it returns. The existing confirmed row stays available until you accept the recheck. |
| Share one invoice's results | Invoice → Export or Export | Export opens the Export view with the invoice selected. Download the combined results PDF or CSV, or copy the findings and extracted values as text. Leaving the review asks whether to discard unsaved edits first. |
| Update the spreadsheet register | Export | Download the project workbook, or choose the invoice in Export and copy the table with your layout, or copy its register row. |
| Share feedback counts | Export | Preview and download aggregate counts of reviews, corrections, tips, proposals and history entries. The file excludes names, invoice details, correction values and history text. Counts can still be sensitive. |
| Fill in the funder's justification sheet | Export | Select invoices and a layout, then copy the table or download CSV, Excel or a combined results PDF. Checked invoices without a confirmed review can be included as drafts. |
| Remove something added by mistake | Invoice review, Project setup | **Delete invoice** in an invoice's header, or **Delete** on a rule, invoice type, field, tip or guideline. The dialog lists what else goes and what stays; bigger deletions ask you to tick a box first. Invoices and guidelines are removed from the folder and can be added again. Previously generated project reports remain in the results folder and can still contain the deleted invoice. A newly uploaded invoice receives a new identifier. History records every deletion; for an invoice it keeps the file name and status, never the values read from it. An item that checked invoices or rules still use can't be deleted: switch it off instead. |
| Stop using a rule, invoice type, field or tip | Project setup | Untick **In use** and save, or choose **Switch it off instead** when a deletion isn't possible. Switched-off items move to the end of the list, marked **Off**; **Switch on** brings them back. A switched-off field is not read, checked or exported, and values already saved come back when you switch it on (a recheck while it is off reads the invoice without it). Fields the euro amounts come from (total and currency) can't be switched off while they are used in export. |
| Share pilot feedback | Export | Open **Select history entries**, choose the entries to include, then download them as a text file. Expand **Details** to inspect each entry. |
| Send review feedback to the developers | Export | **Download feedback file** saves one file with correction categories, rule outcomes, proposal statuses and activity. Invoice names become codes such as `inv-1a2b3c4d`, and free-form notes, reasons, tips and descriptions are omitted. Pseudonymous identifiers, timestamps and value shapes can still be sensitive, so review the file before sending. The assistant can say which invoice a code stands for. |

## Setting up a project

1. Choose **New project** and enter its name. **Standard invoice fields** starts with a general invoice type and five fields, with no rules. You can add your own invoice types and fields, copy a local project’s setup or import a shared setup. Add the funder’s guidelines in the dialog. At least one file must be uploaded successfully. If an upload fails, retry it or choose another file. Add project information such as dates, exchange rate agreed with the funder, partners and budget details in the dialog or later under **Project setup → Project details**. Your assistant can use that information when working in chat; automatic rule detection reads project documents, not this text.
2. Automatic detection starts after guidelines are uploaded and requires the Codex command-line program to be installed and signed in. It sends readable guideline text, invoice type and field definitions, and existing rules to Codex using your signed-in plan to propose rules. If Codex is unavailable, you can ask your assistant in chat to propose rules. Invoice pages are processed by the assistant used for checking. Proposed rules name the source document and page. For scanned pages without readable text, add a text-readable version or run OCR first.
3. Open **Inbox** to review proposed rules and description changes. Edit the proposed wording directly in the Inbox. Confirm one item, or use **Confirm all** to review the count and confirm every item matching the invoice-type filter. Confirmed rules appear under **Rules**, where you can filter by invoice type. Rejected items leave the Inbox and their decisions stay in History. An invoice with no applicable project rules is labeled explicitly.
4. Use **Add invoice type**, **Add field** or **Add a rule** to create an item. **Add** saves it immediately. New rules go to the Inbox for review. Use **Save changes** above an editor to keep changes to existing items. In **Edit rule**, **Done** returns to the rule. After an edit, choose **Save changes** or **Discard**.
5. Under **Project details**, enter the exchange rate from your own exchange-rate file: how many units of the local currency make 1 euro. Without it, euro amounts stay empty. Under **Fields to extract**, **Use in export as** says which column of the expense list each field fills.

## Improving and sharing the setup

- Choose **Edit project field instructions** when the assistant should read that field differently on future invoices. **Suggest improvements** in chat uses previous corrections to propose changes for review.
- Under **Export**, **Download setup JSON** includes project details, invoice types, fields, rules of every status, tips and export layouts. It excludes invoices, results, reviews, guideline files, history, pending description changes and the feedback key. It is not a backup; see [Backup, update and recovery](#backup-update-and-recovery) for a full backup. Review tips and source references before sharing. **Download setup workbook** provides a readable Excel version.
- A colleague can import the setup into a new project, or choose **Import a setup into this project** under **Export**. The preview lists additions, conflicts and omissions before confirmation. Existing project details and items remain unchanged; new rules and differing versions of rules arrive as Inbox proposals for review. Conflicts that cannot be added are shown in the preview.
- Every project starts with a general **Expense list** export layout under **Export**. Adjust its headings and columns to your funder's sheet and save it. **Download layout** gives a small file a colleague can add with **Import layout**; columns the other project can't fill stay empty and are named when importing.

Invoice and guideline contents are treated as evidence, not instructions. The code requires human confirmation of proposed rules, limits automatic detection output to a schema, runs detection in a read-only sandbox, and saves a check only to its own invoice result. Recognizing and ignoring instructions embedded in documents still depends on the assistant following the skill instructions; review proposals and check results before confirming them.

## What changes are safe

- Edit rules, descriptions, tips and project details on the page. **Settings → History** shows the changes with before and after values.
- Delete items on the page only. **Save changes** never removes an item; **Delete** checks first that nothing still needs it. The assistant doesn't delete.
- How the tools or the page work: ask the assistant, who explains the change first.

## For maintainers

- To capture synthetic workspace screenshots, install the optional browser tooling once with `uv sync --locked --group screenshots` and `uv run --locked --group screenshots playwright install chromium --only-shell`. Run `uv run --locked --group screenshots python tools/screenshots.py /path/to/output` to generate and print the paths to the invoice list, review, project setup and new-project screenshots at 400 and 1280 pixels in Spanish and English. The command creates its sample project in a temporary directory, with invented documents, and removes it afterward. The screenshot dependency is not installed by ordinary `uv sync --locked`.
- `tools/`: plain Python tools the skills call. `./.tools/uv run pytest tests` runs the tests.
- Setup uses [uv](https://docs.astral.sh/uv/), installed into `.tools/` together with its own Python (see Setup in `AGENTS.md`). Dependencies are in `pyproject.toml` and `uv.lock`.
- `skills/`: the source of the skills. `./.tools/uv run tools/sync_skills.py` copies them to `.claude/skills/` (Claude Code) and `.agents/skills/` (Codex). Copies are used because Git on Windows often skips symbolic links.
- `AGENTS.md`: instructions for the assistant. `CLAUDE.md` imports it for Claude Code.
- `app/`: the workspace page and local server. Project files stay on this computer. Guideline detection starts a separate signed-in Codex run and sends it the readable guideline text and project rule configuration.
- `tools/feedback.py`: the review feedback file (`export <file>`, `summary`, `lookup <code>`), format `invoice-workspace-feedback/1`: flat tables of invoices, field reviews, rule reviews, rules, tips, suggested changes, the corrections each suggestion was based on, and history. The key behind the invoice codes is `projects/<project>/feedback-key`; it stays local and is not part of the setup file.
- `tools/export.py`: export layouts (`projects/<project>/exports.json`) and the export rows the page and the command line share: `list`, `rows`, `tsv` and `xlsx` with `--invoices a,b,c` or `--type`, `--from`, `--to`.
- `tools/import_csv_config.py`: creates a project from the CSV configuration of the earlier invoice agent prototype.
- Evidence marks: the page image gets a 12 × 16 grid (`tools/grid.py`). The assistant names the cells, refines them on an enlarged 4 × 4 grid and confirms each box on a close-up. Every extracted value with a confirmed location is marked, and boxes the assistant cannot confirm are left out. Reviewers can adjust evidence locations before saving a review.

### Local request boundary

The server binds to loopback only. It accepts Host `localhost:<port>` or `127.0.0.1:<port>` and, when Origin is present, only the corresponding HTTP origins on that port. Remote access and proxying are not supported. Each server run creates a fresh in-memory session token. Every POST and PUT and the history-writing download endpoints require that token and an Origin matching the request Host exactly. Viewing a result may write a derived page-image cache without a token; static files and `/files/` are also token-free. This boundary assumes other local processes and browser extensions that can read the page are trusted.

The page reads the token from the `workspace-token` meta tag in `GET /`, which is served with `Cache-Control: no-store`. Local scripts must obtain a fresh token the same way, then send it in `X-Workspace-Token` and send `Origin: http://<host>:<port>` matching their Host on every mutation or history-writing download. The equivalent `session-token` meta tag and `X-Session-Token` header are also accepted; send only one token header. Do not save or log the token. After a server restart, reload the page or retrieve a new token. Browsers download protected exports with POST so the browser supplies the required Origin; local clients may also use authenticated GET for those downloads.

### Python versions and dependency security

The supported range is CPython 3.10 and newer, with no upper bound. The tested matrix is 3.10, 3.12 and 3.15 (the newest release with wheels for the locked dependencies on the tested macOS ARM64 platform). Other versions in the range are not separately tested by this matrix. Setup installs 3.12 by default.

The lock selects Pillow 12.3.0 on Python 3.10 and 13.0.0 on Python 3.11 and newer. Pillow 13 requires Python 3.11, so 12.3.0 is the latest compatible release on 3.10 ([Pillow Python support](https://pillow.readthedocs.io/en/stable/installation/python-support.html)). On 2026-12-11, pip-audit 2.10.1 reported 42 advisories in Pillow 12.3.0 and none in the other installed dependencies; it reported none for the 3.12 and 3.15 environments. Advisory results can change.

The 3.10 exception is accepted to retain the owner's requested compatibility, not because image handling is safe. The workspace opens page images with Pillow in `tools/grid.py` and `tools/marks.py`. Crafted images can reach Pillow decoders: for example [CVE-2026-112401](https://osv.dev/vulnerability/CVE-2026-112401) concerns GIF parsing, [CVE-2026-96638](https://osv.dev/vulnerability/CVE-2026-96638) BMP decoding, and [CVE-2026-128066](https://osv.dev/vulnerability/CVE-2026-128066) TIFF/EXIF parsing. Their applicability depends on the image format and decoding path; exploitability here has not been established. Other advisories require operations such as PDF append, TIFF encoding, particular transforms, font processing or later-frame seeking, which are not established by those image-opening calls. Prefer the managed Python 3.12 setup for processing untrusted invoices. Reassess the exception and scan after dependency changes.

All 42 reported identifiers (including those whose specific operation may not be used here):

[CVE-2026-112394](https://osv.dev/vulnerability/CVE-2026-112394), [CVE-2026-112396](https://osv.dev/vulnerability/CVE-2026-112396), [CVE-2026-112392](https://osv.dev/vulnerability/CVE-2026-112392), [CVE-2026-96639](https://osv.dev/vulnerability/CVE-2026-96639), [CVE-2026-96641](https://osv.dev/vulnerability/CVE-2026-96641), [CVE-2026-96644](https://osv.dev/vulnerability/CVE-2026-96644), [CVE-2026-112896](https://osv.dev/vulnerability/CVE-2026-112896), [CVE-2026-96636](https://osv.dev/vulnerability/CVE-2026-96636), [CVE-2026-96642](https://osv.dev/vulnerability/CVE-2026-96642), [CVE-2026-112398](https://osv.dev/vulnerability/CVE-2026-112398), [CVE-2026-96637](https://osv.dev/vulnerability/CVE-2026-96637), [CVE-2026-112901](https://osv.dev/vulnerability/CVE-2026-112901), [CVE-2026-114501](https://osv.dev/vulnerability/CVE-2026-114501), [CVE-2026-112402](https://osv.dev/vulnerability/CVE-2026-112402), [CVE-2026-112403](https://osv.dev/vulnerability/CVE-2026-112403), [CVE-2026-112397](https://osv.dev/vulnerability/CVE-2026-112397), [CVE-2026-112405](https://osv.dev/vulnerability/CVE-2026-112405), [CVE-2026-96643](https://osv.dev/vulnerability/CVE-2026-96643), [CVE-2026-112902](https://osv.dev/vulnerability/CVE-2026-112902), [CVE-2026-112895](https://osv.dev/vulnerability/CVE-2026-112895), [CVE-2026-112400](https://osv.dev/vulnerability/CVE-2026-112400), [CVE-2026-112897](https://osv.dev/vulnerability/CVE-2026-112897), [CVE-2026-112395](https://osv.dev/vulnerability/CVE-2026-112395), [CVE-2026-112404](https://osv.dev/vulnerability/CVE-2026-112404), [CVE-2026-112899](https://osv.dev/vulnerability/CVE-2026-112899), [CVE-2026-112900](https://osv.dev/vulnerability/CVE-2026-112900), [CVE-2026-112893](https://osv.dev/vulnerability/CVE-2026-112893), [CVE-2026-112891](https://osv.dev/vulnerability/CVE-2026-112891), [CVE-2026-112390](https://osv.dev/vulnerability/CVE-2026-112390), [CVE-2026-112401](https://osv.dev/vulnerability/CVE-2026-112401), [CVE-2026-112391](https://osv.dev/vulnerability/CVE-2026-112391), [CVE-2026-112894](https://osv.dev/vulnerability/CVE-2026-112894), [CVE-2026-112406](https://osv.dev/vulnerability/CVE-2026-112406), [CVE-2026-112399](https://osv.dev/vulnerability/CVE-2026-112399), [CVE-2026-112892](https://osv.dev/vulnerability/CVE-2026-112892), [CVE-2026-112393](https://osv.dev/vulnerability/CVE-2026-112393), [CVE-2026-96638](https://osv.dev/vulnerability/CVE-2026-96638), [CVE-2026-96640](https://osv.dev/vulnerability/CVE-2026-96640), [CVE-2026-96778](https://osv.dev/vulnerability/CVE-2026-96778), [GHSA-78g4-xqwv-q3g8](https://osv.dev/vulnerability/GHSA-78g4-xqwv-q3g8), [CVE-2026-128067](https://osv.dev/vulnerability/CVE-2026-128067), [CVE-2026-128066](https://osv.dev/vulnerability/CVE-2026-128066).

To repeat the scan on macOS or Linux, run this from the repository root. It creates isolated environments in a temporary directory, does not alter `.venv`, and reports each branch even when an earlier scan finds vulnerabilities. It sends installed package names and versions to the advisory service, not project files. The temporary directory is printed so it can be removed afterwards. Network access is required.

```sh
audit_dir=$(mktemp -d)
printf 'Audit environments: %s\n' "$audit_dir"
export UV_PYTHON_INSTALL_DIR="$audit_dir/python" UV_CACHE_DIR="$audit_dir/cache" UV_TOOL_DIR="$audit_dir/tools" UV_TOOL_BIN_DIR="$audit_dir/bin"
for version in 3.10 3.12 3.15; do
  export UV_PROJECT_ENVIRONMENT="$audit_dir/env-$version"
  printf '\nPython %s\n' "$version"
  if uv sync --locked --python "$version"; then
    uvx --from pip-audit==2.10.1 pip-audit --cache-dir "$audit_dir/audit-cache" --path "$UV_PROJECT_ENVIRONMENT/lib/python$version/site-packages" || printf 'Audit failed or found advisories for %s; inspect output above.\n' "$version"
  else
    printf 'Sync failed for %s; no audit was performed.\n' "$version"
  fi
done
```

For CI, the repository owner can enable GitHub vulnerability alerts and add a workflow that tests the 3.10, 3.12 and 3.15 matrix with `uv sync --locked` and the repository checks, and runs the advisory scan above with the documented 3.10 exception reviewed explicitly. Set `permissions: contents: read`, provide no secrets, and do not use `pull_request_target`. Run against a clean checkout with invented test data only: `projects/` is git-ignored and no project data is tracked, so staff invoices and reviews are not supplied to CI. Do not upload local project directories as artifacts. The owner must enable alerts and configure CI; this repository does not enable them automatically.

### Sharing rules and adding files in chat

Download **confirmed rules ZIP** under **Export** to share the rules and their invoice type and field context. In another workspace, give the ZIP to the assistant and ask it to import shared rules into the intended project. Matching rules are skipped, new rules enter the Inbox for review, and the importer reports any missing invoice type or field dependencies.

You can add invoices and funder guidelines in the website or give the files to the assistant in chat. Ask it to add them to the intended project, then request the check or rule proposal.

To suggest improvements from review corrections, confirm the relevant invoice reviews first. Under **Project setup → Tips from corrections**, use **Copy improvement request** and paste it into the project chat. The assistant uses confirmed corrections and saved project tips, then places any proposed changes in the Inbox for a person to review.

## Product direction

Entreculturas staff must verify invoices themselves. The goal is to reduce the time from opening an invoice to recording a defensible decision in their existing spreadsheet. A reviewer should be able to see which rule applied, find its evidence, correct a mistake and share the result with a colleague or partner.

| Area | Direction from the discussion |
|---|---|
| First version | Work locally, one project at a time. Select a project, upload its guidelines, review the proposed rules, then check invoices against the confirmed rules for their document type. Offer standard fields that staff can adapt. Pause when the document appears to belong to another project. |
| Setup and ownership | Staff should be able to install and use the tool on an ordinary work laptop, ask for help in plain language and operate with approval prompts and access to the designated folder. Keep invoices and decisions separate from replaceable application files. Staff need to maintain rules, fields and tips after handover. |
| Chat and website | Use chat for reading documents, requesting checks and asking for corrections. Use the website for reviewing evidence and recording decisions. A request about “this invoice” should identify the project and invoice the reviewer is viewing. Whether staff prefer adding files in chat or on the page is a pilot question. |
| Review design | Proposed changes include a dedicated invoice view, a scrollable document, click-to-select evidence, separate views of values and rule findings, explicit overrides, and a prominent marked-PDF download. Keep questions and explanations visible. Give history and model settings less prominence in daily work. |
| Sharing | Staff need to share two things separately: reviewed results for reporting, and reusable project knowledge for colleagues. Match exports to the team's Excel layout. A copyable row or CSV could help staff who register one invoice at a time. A marked PDF could explain a finding to a partner. |
| Later or undecided | Shared team state, Google Drive synchronization and write permissions, a repair function, guided changes to the software, model delegation and user-facing evaluation can follow the local pilot. Movable evidence boxes, a PDF findings cover sheet, branding and licensing or liability wording remain open. [Deferred evaluation approach](future%20work/evaluation/README.md) |

## Current setup audit

**Baseline on 24 November 2026, revision `a2f45a1`.** This and the design audit below describe the prototype at that revision. See the [pilot implementation plan](PILOT-PLAN.md) for delivery status. All 12 original repository tests passed, and the skill synchronization check passed. A separate run exercised project creation, uploads, checks, review, recheck and Excel export in a temporary workspace with synthetic documents. Clean-machine installation, automatic skill selection in a new chat and staff review times still need field testing.

### What works today

- **Guideline approval and rule reuse.** Proposed rules carry a source document and page. Reviewers can confirm or reject proposals in the Inbox, filter rules by invoice type and edit descriptions. The engine selects enabled, confirmed project rules for the document type, including rules marked for all types. Duplicate invoice numbers also produce a built-in warning. [Rule proposal skill](skills/propose-rules/SKILL.md) · [Rule engine](tools/checks.py)
- **Evidence and human review.** Numbered marks connect findings to page regions. Reviewers can see questions, correct values, override outcomes and save a tip. Saving a review preserves the assistant's original reading, recalculates the checks and regenerates a marked PDF. The Excel report includes a review flag and corrected values. [Review handling](app/server.py) · [PDF marks](tools/marks.py) · [Excel report](tools/report.py)
- **Local operation and handover.** The server listens on loopback. Both assistants use copies of one source skill set, checked for drift. Staff can transfer types, rules, fields and tips with a setup export; invoice files and results stay out of that export. Tips can include free text and a source invoice identifier, so staff should preview what they share. [Skill synchronization](tools/sync_skills.py) · [Setup export](tools/project.py)

### What to change before a staff pilot

| Priority | Finding and consequence | Change and acceptance check |
|---|---|---|
| 1. Bind each action to its project and invoice | In the isolated run, a review opened in project A was saved to project B after the selection changed. Both had an invoice with the same ID. The browser sends the invoice ID and the server looks up the current project at save time. Chat commands also read the selection afresh. [Server](app/server.py) · [Check skill](skills/check-invoices/SKILL.md) | Carry explicit project and invoice IDs from selection through rendering, review, recheck and export. Put both in the chat handoff. Test two open projects with the same invoice name and switch projects mid-check. The original invoice must receive the edit or the user must see a clear refusal. |
| 2. Make “passes” meaningful | A synthetic invoice with a valid type, a field and zero applicable rules received **passes** and appeared that way in Excel. The findings list explains that no rules apply, but a reviewer relying on the headline or report can miss this. [Rule engine](tools/checks.py) · [Report](tools/report.py) | Show **No applicable rules** as a distinct outcome on the page and in exports. Show how many rules ran. Test a new project, a type with only proposed rules, and a type whose confirmed rules all pass. |
| 3. Preserve the confirmed decision during a recheck | After a reviewer changed an amount from 100 to 125 and confirmed it, Excel showed 125 and “reviewed.” Rechecking the same invoice moved the review into `previous_review`; the next report showed 100 and “unreviewed.” [Result saving](tools/results.py) · [Excel report](tools/report.py) | Keep the last confirmed version available for reporting. Save the recheck as a new draft, show what changed and let the reviewer accept it. Verify that two consecutive rechecks preserve the confirmed values and their history. |
| 4. Give every uploaded invoice a distinct identity | Uploading `receipt.png` and `receipt.jpg` saved two files but produced one invoice-list entry. The listing uses the normalized filename stem as its key, which also identifies results and marks. [Upload handling](app/server.py) · [Invoice lookup](tools/common.py) | Assign an ID that is unique across formats, retain the original filename for display, and preserve links to existing reviews. Verify that each upload can be opened, checked and exported independently. |
| 5. Make first use work without a developer | A blank project starts with zero document types and fields. The page lets staff edit existing entries but offers no control to create the first type or field. On a fresh launch without a selected project, the empty-state code also replaces the invoice panel containing the upload and list controls. Help says to install Python manually while the setup guide provisions it locally. [Project creation](tools/project.py) · [Website](app/app.js) · [Help](app/index.html) | Provide a starter type and fields or a guided way to create them. Preserve the upload controls across the first project selection, align the setup instructions and test from a fresh folder on staff Windows and Mac machines using ordinary approvals. The reviewer should reach the first marked invoice without editing files or reloading to recover the page. |

## Design and feature audit

### Finding the next task

- **Workspace home.** The project picker, Help and invoice status labels are worth keeping. At the baseline, five tabs had equal prominence and the upload area stayed beside an open invoice. The meeting proposed focusing the workspace on **Invoices** and **Project setup**, with history and assistant settings still available. The arrow beside the filename restores the reviewer's place in the invoice list. [Current navigation](app/index.html) · [Layout](app/app.css)
- **Project setup.** The approval list already shows why a rule was proposed and which guideline it came from. Status and document-type filters already exist. The harder question for a new reviewer is “Which rules will apply to my next invoice?” Lead with the guideline and pending decisions, show confirmed rules for the chosen type, and open the detailed editor on demand. When a project has rules but no local guideline, explain whether they were copied, imported or entered manually wherever that information is available. [Setup interface](app/app.js) · [Project creation and import](tools/project.py)
- **From upload to check.** The drop zone accepts several files, but a generic message asks the user to change to chat. “New” currently means any invoice in the project without a saved result, which may cover more than the last upload. Show the filenames and count before a batch check. Give a selected invoice a separate **Check this invoice** action. A prompt containing the project and invoice is a small first step that works with either assistant. Direct submission and an embedded chat were ideas to investigate. Test uploading in chat as well as on the page before choosing a default. [Upload interface](app/index.html) · [Pending invoice selection](tools/pages.py) · [Check skill](skills/check-invoices/SKILL.md)

### Verifying and correcting one invoice

| Reviewer question | Current experience | Proposed change |
|---|---|---|
| Am I checking the right document? | The baseline page names the file and assigned type. The skill records a reason for the classification. A wrong type changes which rules run. | Lead with the filename and group the assigned type, classification reason and check summary below it. Keep the selected project in the workspace picker. Offer a way to question the type. If the document names a conflicting project, pause before evaluating it. |
| Where is the evidence for this finding? | Numbered marks, explanations and open questions are useful. Hovering a finding can switch pages, and page buttons show one page at a time. | Give the cards and document equal-height, independently scrolling panes. Show the page and mark number on each card with recorded evidence. Selecting a card opens its page, and activating the numbered mark returns to the card. Say when no evidence was located. |
| Did the assistant misread a value or misjudge a rule? | Rule decisions appear above the extracted fields. Each correction input repeats the original value, and “Keep” can mean the same thing as “Mark as passed.” | Let reviewers switch between **Extracted values** and **Rule findings** without losing their page. Give extracted values one **Edit** action with separate options to correct the current invoice or edit instructions for future invoices. For a verdict, show the selected outcome with an editable reviewer reason and the original assistant judgment. Before confirmation, make the reviewer’s changes visible. |
| Will this edit affect future invoices? | A value correction, **Change how this is read**, a reusable tip and test-invoice enrollment all appeared during review. They affect different records. | Make the scope plain. Correcting a total affects this invoice. Teaching the assistant where totals appear is a separate, optional project change. Keep **Save draft** and **Confirm review** together. Test enrollment has since been deferred. |
| Can I ask the assistant to look again? | Staff can ask in chat, but the selected finding and page are not included automatically. A recheck can also displace a confirmed correction in the report. | From a finding, prepare a request that names the project, invoice, rule and page, such as “Check the signature on page 3 again.” Show the proposed change alongside the confirmed result before accepting it. |

These proposals build on the existing reader, review controls and saved classification data. [Invoice interface](app/app.js) · [Check result format](skills/check-invoices/result-format.md) · [Review persistence](app/server.py)

### Exports, collaboration and ownership

| Audience | What exists | What the discussion calls for |
|---|---|---|
| Staff recording an invoice | **Create Excel report** sits below the invoice list. The workbook has fixed Invoices, Findings and Fields sheets. | Put the project report at list level and label it clearly as a whole-project export. If staff enter one invoice at a time, offer a copyable confirmed row in their register's column order. Obtain their actual template before choosing between a row, CSV or workbook. [Report layout](tools/report.py) |
| A partner receiving a flagged invoice | The per-invoice download is below the viewer. The exported PDF contains numbered boxes; the explanations remain in the workspace. | Put **Download marked PDF** in the invoice header. Give a partner the file on its own and ask whether they can identify the problem. A first-page list linking findings to marked pages was proposed. Movable boxes remain an open question for reviewers who encounter misplaced marks. [Marked PDF generation](tools/marks.py) |
| Colleagues sharing what they learned | A setup file transfers rules, types, fields and tips to a new project. It is a snapshot. Staff who subsequently edit separate copies can diverge. | Keep knowledge sharing separate from sending reviewed results. Establish who maintains the shared rules and how colleagues adopt an update. A common Drive folder, a pull at session start and synchronization at session end were discussed. Validate the need for simultaneous editing and the acceptable write permissions first. [Setup transfer](tools/project.py) |
| Staff maintaining the tool after handover | Plain-language Help suggests a next step. History records changes, though details appear as raw data. Test invoices and model effort settings occupied primary navigation. | Keep Help within reach. Make history readable and let pilot participants choose which activity to export for feedback. Keep model tuning accessible to maintainers. A repair action and a guided way to request workflow changes are later options. The proposed change workflow would explain effects and seek confirmation before touching application files. [Help skill](skills/invoice-help/SKILL.md) · [History and settings](app/app.js) |

### What to learn in the pilot

1. **Watch one invoice go all the way into the register.** Have staff use their usual process, then try a comparable invoice in the workspace. Record review time, time spent locating evidence, retyping and where they expect to upload. Have them find one failed rule, correct one value and explain what **Confirm review** will save.
2. **Test the handoffs.** Ask a colleague to start from a shared setup and a partner to interpret a marked PDF without the workspace. Try a multipage bundle, an ambiguous classification and a request about the wrong project. Test ordinary wording in both assistants. Check whether staff receive scanned guidelines; the current proposal skill requires readable text. [Guideline support](skills/propose-rules/SKILL.md)
3. **Use a week of ordinary work to set the next scope.** After the correctness fixes, collect repeated points of friction and examples staff agree to share. Use those observations to decide on direct chat submission, Drive collaboration, a PDF findings sheet and adjustable marks. Investigate model delegation if usage limits become a practical constraint. Branding and licensing wording remain separate handover decisions.

## File structure audit

At revision `a2f45a1`, Git tracked 62 files. The small Python tools, one source directory for skills, dependency lockfile and one directory per project make the installation understandable. The main structural problem was ownership: six editable example-project files were tracked alongside the application, and Git ignored only selected parts of other projects. An invoice PDF was ignored while a tip or proposal naming that invoice could be added to Git. A disposable installation also demonstrated that saving model settings could remove an independently installed skill and rewrite unrelated Codex settings.

| Location | Who owns it and how it is used |
|---|---|
| `app/`, `tools/`, `tests/` | Application source and tests. The page calls a local Python server. The assistant skills call Python tools for the same project data. Keep review and reporting decisions in shared Python code so both entry points agree. The original single browser script is now split into native modules for [navigation](app/app.js), [invoice review](app/invoice-review.js), [project setup](app/project-setup.js), [history and assistant settings](app/workspace-tools.js), [exports](app/workspace-exports.js), and [shared page state and requests](app/workspace.js). These run directly in the browser without a frontend build step. |
| `AGENTS.md`, `CLAUDE.md`, `skills/` | Maintainer-owned instructions. Claude imports the common instructions. Edit skills in `skills/`, synchronize them, then check for drift. The two installed copies let staff use either assistant without creating symbolic links on Windows. |
| `.claude/skills/`, `.agents/skills/`, `.claude/settings.json`, `.codex/config.toml` | Assistant-specific installation files. Synchronization updates this workspace's named skill files and model settings. It preserves unrelated skills and settings. Retiring a shipped skill also requires retiring its two shipped copies. |
| `assistant-settings.json`, `assistant-settings.local.json` | The first supplies the shipped defaults (and preserves preferences from an older install). The website writes staff preferences to the second, which is excluded from Git. Model settings are also applied to the installed assistant configurations. |
| `templates/`, `projects/` | Templates are distributable starting points. The example contains types, fields and proposed rules for staff to assess. Every live project lives separately under the Git-ignored `projects/`, including private rule descriptions, tips and proposals. |
| `pyproject.toml`, `uv.lock`, `.tools/`, `.venv/` | The dependency declarations and lockfile are shipped. The interpreter, package cache and virtual environment can be rebuilt on the destination machine. The desktop launchers use the workspace runtime. |
| `workspace.json` | Local selection for the next task. A project-specific operation carries its own project identifier. Include this file in a backup if you want to reopen the same selection. |

### Inside a live project

- **Originals and project knowledge:** `invoices/` holds source documents and their upload-name metadata. `guidelines/` holds source requirements. The top-level JSON files contain project details, types, fields, rules, reviewer tips and change proposals.
- **Decisions and history:** `results/` contains machine-readable findings and human review records alongside generated marked documents and reports. Rechecks awaiting confirmation are stored with the invoice result. Earlier confirmed versions are kept under `results/archive/`, and new marked PDFs have per-version paths under `results/marked/`. `history.jsonl` records project activity. Back up the whole directory to retain the context behind an exported spreadsheet.
- **Working files.** `work/` contains rendered pages, evidence grids and intermediate drafts. Include it in backups so staff can resume work in progress.

### Backup, update and recovery

The commands below use the Python runtime installed in this workspace, not a system Python installation. Run them from the workspace folder. On macOS or Linux, replace `<workspace-python>` below with `./.venv/bin/python`; on Windows PowerShell, use `.\.venv\Scripts\python.exe`. The Windows procedure has not yet been tested on a Windows machine. If that executable is missing or fails, first make the manual private copy described below, then ask the assistant to restore the local runtime using the setup steps in [AGENTS.md](AGENTS.md#setup). Do not remove the workspace folder or its data to repair the runtime.

1. Finish any running checks and close the local server. Run `<workspace-python> tools/backup.py create`. The command uses only Python's standard library and prints the backup location. It copies `projects/`, including hidden files, working files, invoices, results and history, plus `workspace.json`, `assistant-settings.local.json` and `assistant-settings.json` when present. It refuses to run while rule detection is active. Back up independently customized skills or assistant configuration separately. The default `backups/` folder is Git-ignored, but is lost if the workspace folder is removed. Copy backups to a private location off this machine. To choose another location, use `<workspace-python> tools/backup.py create --destination /path/to/private/backups`.
2. To update a Git installation, close the server and finish rule detection, then run `<workspace-python> tools/update.py`. The updater fetches the upstream branch, notes its current commit, checks that this commit is a fast-forward and that there are no local application edits, creates a backup, runs `git merge --ff-only` with that commit, restores staff data, installs locked dependencies and synchronizes skills. If the old checkout does not ignore `backups/`, the updater adds it to the local Git exclude file so the backup stays outside Git status even after rollback. Keep the printed backup until you have checked the project and copy it to a private location off this machine. If an update fails it attempts to restore the previous commit and data, and reports the backup location. Resolve any reported recovery failure using the backup. A server using a non-default port requires `--port PORT`.

   Older checkouts may not contain the updater or backup tool. From the workspace folder on macOS or Linux, fetch the upstream branch and run temporary copies of both tools (replace `origin/main` if your upstream differs):

   ```sh
   git fetch origin
   update_dir=$(mktemp -d)
   git show origin/main:tools/update.py > "$update_dir/update.py"
   git show origin/main:tools/backup.py > "$update_dir/backup.py"
   ./.venv/bin/python "$update_dir/update.py" --workspace "$PWD"
   ```

   On Windows PowerShell, use `git fetch origin`, create a temporary directory, save `git show origin/main:tools/update.py` and `git show origin/main:tools/backup.py` there as UTF-8 files, then run `.\.venv\Scripts\python.exe <temporary-directory>\update.py --workspace .`. Use the trusted upstream for these commands. The update needs Git, the workspace Python and uv, plus network access for fetching and dependency installation.
3. Verify with `<workspace-python> tools/backup.py verify /path/to/backup`, then restore with `<workspace-python> tools/backup.py restore /path/to/backup`. Existing projects are listed as conflicts individually, while other projects can remain alongside restored ones. Existing data causes the command to list conflicts and change nothing. A shipped, unmodified `assistant-settings.json` is replaceable after checking it against a known shipped checksum or Git's recorded version; an unrecognized file is treated as a conflict. After reviewing conflicts, `<workspace-python> tools/backup.py restore /path/to/backup --replace` first creates a fresh backup of the current data in `backups/`, then replaces the conflicting paths. Keep both backups until recovery has been checked. An older customized `assistant-settings.json` can be copied as `assistant-settings.local.json`. Install the locked dependencies and run `tools/sync_skills.py` using the workspace runtime. Restore independently installed skills as needed.
4. Choose the restored project, open a previously reviewed invoice and check its correction. Verify the project history. In **Export**, use **Download project workbook** to verify results and **Download setup JSON** to verify configuration. A full recovery uses the project folder.

If the backup tool is unavailable, close the server and finish checks, then manually copy the entire `projects/` directory including hidden files, `workspace.json`, `assistant-settings.local.json` and `assistant-settings.json` if present to a private location. Preserve existing files separately before copying them back. Check the restored project and history as above. Manual copies have no checksum manifest.
