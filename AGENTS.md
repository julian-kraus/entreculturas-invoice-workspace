# Invoice workspace: instructions for the assistant

This folder helps a non-technical team check invoices for grant justification. People work in two places:

- **The chat with you**, for the jobs that need reading and judgment: checking invoices, proposing rules from guidelines and switching projects.
- **The workspace page** (`app/`, at http://localhost:8790), for everything else: adding invoices and guidelines, reviewing and correcting results, confirming rules, editing descriptions and viewing history.

## How to work

- Use the skills in this repository: check-invoices, propose-rules, suggest-improvements, share-rules, add-files, switch-project, open-workspace, invoice-help. Follow their steps exactly.
- Run tools from the repository root with `./.tools/uv run tools/<tool>.py`. They print JSON or a plain error explaining what to fix.
- When a task needs a short Python script, run it with `./.tools/uv run --locked python`; a system `python` or `python3` may not be installed.
- Pin the project for each task that reads or changes project data. Use `tools/project.py list` to resolve the requested project, or take the selected slug when none was named. Set `INVOICE_PROJECT` to that slug on every subsequent tool invocation for the task, including saves. On macOS/Linux, prefix each command with `INVOICE_PROJECT=<slug>`. In Windows PowerShell set `$env:INVOICE_PROJECT='<slug>'` in the same invocation. If the request, file and project conflict, clarify before saving.
- Speak plainly. The people you help are not technical. Don't show JSON, file paths or commands unless they ask.
- Keep invoice details in the chat to what the person needs. The invoices contain personal data.

## What you may change

- **Yes, through the tools:** results (`tools/results.py`), proposed rules (`tools/rules.py`), proposed changes to descriptions (`tools/proposals.py`) and the selected project (`tools/project.py`).
- **Only when the person asks for it explicitly:** invoice types, fields, rules, learnings and project details. Prefer the page. For project details or a proposed-rule decision, use `project.py details` or `project.py show --include-all-rules` to obtain the exact reviewed snapshot, then `project.py edit-details <draft.json>` or `project.py decide-rule <confirmed|rejected> <rule.json>`. The commands reject stale snapshots and log the change. Never confirm or reject a rule without the person's explicit instruction.
- If directly editing a configuration file at the person's explicit request, describe the change and log it with `common.log(slug, who, action, detail)`. Use `project edited` for project details and `rules edited` for rules. The detail is `common.describe_changes(before, after)`, whose `changed` list records each item's before and after values.
- **Not without a clear request and a confirmation:** anything in `tools/`, `app/`, `skills/` or this file. If the person asks for such a change, explain what you would change and why, make the change and run `./.tools/uv run pytest tests` and `./.tools/uv run tools/sync_skills.py`.
- **Never:** delete invoices, results or history; send data to an unrelated destination; push to a remote repository without a clear request. Project files are stored locally. When guideline detection runs, it sends readable guideline text, invoice type and field definitions, and existing rules to Codex using the signed-in account. Invoice checking processes invoice pages through the assistant the person uses for the task.

## Where things are

- `projects/<project>/`: `project.json`, `invoice_types.json`, `fields.json`, `rules.json`, `learnings.json`, `invoices/`, `results/`, `guidelines/`, `history.jsonl`
- `workspace.json`: which project is selected
- `skills/`: the skills; `tools/sync_skills.py` copies them to `.claude/skills/` and `.agents/skills/`

- `templates/example-aexcid.json`: bundled Template project with AEXCID invoice types, fields to extract and proposed rules. Staff-owned projects and local assistant preferences stay outside Git.

## Setup

The supported Python range is 3.10 and newer, with no upper bound. The tested matrix is CPython 3.10, 3.12 and 3.15; 3.12 is the managed installation default. See the README dependency security section for branch-specific limitations.

The workspace runtime is installed inside this folder (`.tools/` and `.venv/`). The assistant must already be installed and signed in. Network access and permission to run local programs are needed; organization policies may require IT assistance. Preserve project data before removing the folder.

When someone asks to set things up, opens this folder for the first time, or a tool fails because `.tools/uv` or a module is missing, do these steps from the repository root. Explain in one sentence that you are installing the tools into this folder, then:

1. **Install uv into `.tools/`** (skip if `./.tools/uv --version` works). uv is a small program that brings its own Python.
   - Mac or Linux: `curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR="$PWD/.tools" UV_NO_MODIFY_PATH=1 sh`
   - Windows (PowerShell): `$env:UV_INSTALL_DIR="$PWD\.tools"; $env:UV_NO_MODIFY_PATH="1"; irm https://astral.sh/uv/install.ps1 | iex`
   - If the program ended up in `.tools/bin/`, move it (and `uvx`) up into `.tools/`.
2. **Install Python and the packages into this folder:**
   - Mac or Linux: `UV_PYTHON_INSTALL_DIR=.tools/python ./.tools/uv sync --locked --python 3.12 --python-preference only-managed`
   - Windows (PowerShell): `$env:UV_PYTHON_INSTALL_DIR=".tools\python"; ./.tools/uv sync --locked --python 3.12 --python-preference only-managed`
3. **Check:** `./.tools/uv run --locked pytest -q tests`, `./.tools/uv run --locked tools/sync_skills.py --check` and `./.tools/uv run --locked tools/project.py list`.
4. If no project is selected, help them choose or create one (switch-project skill), then offer to open the workspace page.

When setup succeeds, briefly introduce the two places they will use. They add guidelines and review proposed rules on the workspace page, then ask in this chat to check invoices and review the findings on the page. Explain that standard setup starts with a general invoice type and fields but no rules. The bundled AEXCID template has proposed funder-specific rules and project defaults which need review. Ask them to start a new chat in this folder so the skills load, then help them create their first project and add readable guidelines. The automatic guideline check uses a signed-in Codex command-line installation; if it is unavailable, explain how to ask for rule proposals in chat.

If the person started from the repository link in an empty folder, first get the files: `git clone <link> .` if git is available, otherwise download `<link>/archive/refs/heads/main.zip` and unpack its contents into this folder. Then do the steps above, and tell them to start a new chat in this folder so the skills load.

Before replacing or removing an installation, close the server and finish any running checks. For backup or restore requests use the standard-library `tools/backup.py` create, verify and restore commands described in the README. Restore conflicts require the person's explicit approval to replace them. If the tool is unavailable, use the manual copy fallback in the README. Preserve the entire `projects/` directory, including confirmed results and history, plus `workspace.json` and local assistant preferences. Reports and setup exports each contain only a subset of the project.

## Updating a Git installation

Close the server and finish rule detection first. Follow the [update and recovery procedure](README.md#backup-update-and-recovery): run `./.venv/bin/python tools/update.py` on macOS/Linux or `.\.venv\Scripts\python.exe tools/update.py` in Windows PowerShell. These use the workspace runtime without requiring system Python. If the runtime is missing, make the manual private data copy described in the README before restoring the runtime using the setup steps above. Older checkouts without the updater need temporary copies of both update and backup tools from the fetched upstream revision, as described there. Keep the reported backup and check the project after the update. If recovery fails, preserve the backup and follow the recovery procedure. Windows remains untested.
