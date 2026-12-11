# NGO first-time onboarding plan

The goal is to take a staff member from a repository link to a project with guidelines, reviewed rules and a first checked invoice. The person needs a signed-in Claude Code or Codex assistant with permission to access a folder and run commands. A repository URL on its own cannot install software. Internet access and permission to run locally installed programs are needed for setup.

## First-use journey

1. Open a new empty folder in the signed-in assistant and use the copyable setup request in the README. The assistant checks the operating system and folder, downloads the repository with Git or the ZIP, reads its instructions, installs uv and managed Python within the folder, checks the installation and opens the local workspace. If files already exist, ask before replacing them.
2. Start a fresh chat in that folder so the workspace skills load. The assistant briefly explains that staff add guidelines and review results on the page, while invoice checks are requested in chat.
3. Choose **New project**, name it and add project information. The neutral standard setup starts with one invoice type, five fields and no rules. The bundled AEXCID template is a separate choice with funder-specific project details and proposed rules. Staff check those defaults for their project. Copy and import remain available for sharing existing setups.
4. Add readable funder guidelines during project creation or in Project details. Automatic detection needs a signed-in Codex command-line installation, and sends guideline text and project rule configuration to that account. The assistant can also propose rules in chat. Scanned pages need OCR or a text-readable version. The Inbox presents proposed rules for human review; no proposed rule applies to an invoice until confirmed.
5. Add an invoice on the page or in chat. Handle Inbox items first, then ask in chat to check it. Inspect the result and marked evidence on the page, correct and confirm it, and export when needed. Repeat for more invoices.

## Installation and recovery

- If Git is unavailable, download the repository ZIP from the link in `AGENTS.md` and unpack it into the empty workspace. The assistant reads the checkout instructions only after downloading it.
- If a download fails, internet is blocked, the folder is unwritable, executables cannot run, or organizational policy blocks installation, show the error and ask the user or IT team to address that specific condition. Do not instruct users to disable system protections.
- If port 8790 is occupied, check whether it is the existing workspace or another service and report the appropriate next step. Keep the server running during use.
- On updates or removal, back up the entire `projects/` directory, `workspace.json` and local assistant preferences before replacing the workspace. Follow the README recovery procedure. A setup export is not a full project backup.
- If the automatic rule check is unavailable or interrupted, show the failure and retry option and offer the chat proposal workflow for readable documents. A scanned PDF is not automatically readable by that fallback.

## Verification matrix

| Scenario | Evidence | Status |
| --- | --- | --- |
| macOS ARM, isolated folder without workspace runtime | Downloaded uv 0.13.14 and managed Python 3.12.16 into the folder; installed locked dependencies. The isolated workspace started on port 18794 and created a synthetic project through its API. | Passed on this Mac; this is a simulation, not a clean machine. |
| Locked tests and skill sync in isolated folder | `pytest -q tests` reported 271 passed; skill sync check passed; project list started empty. | Passed for the copied checkout at test time. |
| Git-free acquisition | Downloaded and inspected the public main-branch ZIP with curl and unzip. | Download passed on this Mac; full setup from an extracted ZIP was not exercised. |
| Git acquisition | Cloned the public main branch into a separate temporary directory. | Clone passed on this Mac; full setup from that checkout was not exercised. |
| macOS fresh machine without Git or Python | Full URL-to-project assistant-guided flow, launcher, permissions and recovery. | Not tested on a fresh machine. |
| Windows and Linux clean machines without Git or Python | Full acquisition, managed runtime, startup, first project and invoice. Include PowerShell policy, paths with spaces, network failures, permissions and occupied port. | Not tested on native Windows or Linux. |
| Assistant accounts and permissions | Verify the actual NGO's Codex or Claude sign-in, folder trust, command approval and limits. | Not verified with the NGO's accounts. |
| Rules from guidelines | Exercise a real signed-in Codex run with synthetic readable guidelines, then review cited proposals. Try a scanned guideline and a failed/interrupted run. | Not tested as part of this clean-install run. |
| First invoice and review | Use a synthetic invoice and confirmed rule, check in chat, review evidence, confirm and export. Include an Inbox-blocked check and a no-applicable-rules result. | Not tested as part of this clean-install run. |

## Owner decisions before release

- Should the neutral first project have additional general invoice types and fields? The current standard setup contains only one generic type. Agree the categories before distributing a broader default.
- Should any common rules ship with a new project? The neutral setup currently has none. The bundled AEXCID rules are proposed and specific to that funder; staff must review them before confirmation.
- Must automatic guideline detection work for Claude-only staff? The current automatic run is Codex-only, while chat rule proposals can use either supported assistant.
- Which operating systems, permissions and assistant accounts will NGO staff actually use? The native Windows and Linux steps and the complete first-invoice journey need testing on those environments before promising a frictionless handover.
