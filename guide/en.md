# Invoice workspace guide

This draft is for staff who review invoices against funder requirements. It uses invented examples. Interface wording can change, and the Windows walkthrough has not yet been tested on a Windows laptop.

## What the workspace does

The workspace helps you read invoices, compare them with your project's confirmed rules, review the evidence and prepare information for a funder. **You make the final decision.** The assistant can misread a document, miss evidence or give an incorrect explanation. Check its work against the original documents and funder requirements before confirming or sharing a result.

You work in two places. Use the **workspace page** to add files, review rules and results, make corrections and export. Use the **project chat** with your assistant to propose rules, check invoices and ask questions. Copying a request on the page does not start a check: paste it into the chat.

![Invoice review showing a synthetic example](images/review-en.png)

This screenshot was generated from a synthetic project; its invoice and other details are invented. The page shows the original document alongside findings, evidence marks and review controls.

## What you need

You need a computer on which your organization permits local programs, internet for initial setup, and an installed, signed-in Codex or Claude Code assistant that can open a local folder and run commands. Your assistant account and plan determine availability and usage limits. You do not need to install Python first: the assistant sets up the workspace runtime in its folder. Your IT team may need to help with downloads or permissions.

Ordinary browser chat is not necessarily the same as a local coding assistant. Do not assume it can open your computer's folders, run commands, use the workspace skills or remember your rules. See **When you cannot use the local website** below. Windows instructions exist, but the complete staff installation and use flow still needs testing on a Windows laptop.

If you do not already have a local assistant, choose one approved by your organization:

- **Codex:** Follow OpenAI's [desktop app quickstart](https://learn.chatgpt.com/docs/quickstart) to download the version for macOS, Windows or a supported Linux distribution. Install and open the app, sign in with your ChatGPT account, then select Codex and open a project or local folder. Check the provider's current account and system requirements.
- **Claude Code:** Follow Anthropic's [Claude Code setup guide](https://code.claude.com/docs/en/overview). For the desktop app, download the build for your operating system, install it, open Claude, sign in and choose the Code tab. The guide also gives separate terminal installation instructions for macOS/Linux and for Windows PowerShell. A Claude account may require a paid subscription for the Code tab; check the current requirements before installing.

If an installation or sign-in is blocked, ask your IT team. Automatic guideline detection additionally requires the Codex command-line program to be installed and signed in; if it is unavailable, you can request proposals in your local assistant chat instead. These provider instructions have not been independently tested on a Windows laptop for this workspace.

## Install and open the workspace

1. Create a new, empty folder on your computer. Open that folder as a project in your local assistant. Trust it only if you recognize the source and your organization's policy permits it.
2. In that project's chat, paste:

   > Please set up the invoice workspace from https://github.com/julian-kraus/entreculturas-invoice-workspace in this empty folder. Check my operating system and whether the folder is empty, download the repository, read its setup instructions, and install the tools in this folder. Use the workspace's managed Python for scripts rather than assuming Python is installed. Check the installation, open the workspace, and briefly guide me through my first project. Ask before replacing files already here.

3. Read the assistant's requests and approve only steps you understand and are allowed to take. If setup fails, share the error with the assistant or IT. Do not delete the folder to troubleshoot before backing up your data.
4. Start a **new chat in the same folder** so the assistant can load the workspace skills. Ask: “Open the workspace.” Keep the local server running while using the page.
5. To return later, ask the assistant again. On Mac you can also open `start-workspace.command`; on Windows, `start-workspace.bat`. On Linux, ask the assistant to open it. The local page normally opens at [localhost:8790](http://localhost:8790/).

For detailed installation and recovery steps, see the [README](../README.md#setup).

## Create a project and review its rules

1. On the page choose **New project**, give it a name and add the funder's guidelines. Add relevant project information, such as project dates and an agreed exchange rate. Starting with standard invoice fields does not give you confirmed funder rules.
2. Read the upload outcome for each file. A scanned document without readable text may be stored but excluded from automatic analysis. Obtain a readable version or use OCR and check the result. The page should identify excluded documents; do not treat proposals as a complete account of documents that were skipped.
3. Automatic guideline detection uses the signed-in Codex command-line program. It sends readable guideline text and project rule configuration to the associated account to propose rules. If it is unavailable, use the copied rule-proposal request in the project chat. To include information you typed about the project, ask the assistant in that chat to consider it; automatic detection currently reads documents, not that text.
4. Open **Project setup → Inbox**. Check each proposal against its source document and page, correct it if needed, then confirm or reject it. Only confirmed, enabled rules apply to checks. Ask the assistant to clarify an ambiguous requirement, but do not confirm a rule until you have reviewed it.
5. Add or adjust invoice types, fields and project details as needed. Keep projects separate and select the intended project before adding files or running a check.

## Check and review invoices

1. Select the right project. On **Invoices**, add the invoice file, or ask your local assistant to add the file to that project in chat. Check that the file is in the intended project.
2. Copy the check request from the workspace and paste it into the project chat. The request names the project and invoice. The assistant reads the document and checks it against the confirmed rules. Return to the invoice on the page when the result is ready.
3. Review the classification, extracted values, questions and every finding. Select evidence to inspect the relevant page. A missing mark does not prove that a value is absent. If the assistant cannot locate evidence, inspect the original and ask for clarification or a recheck.
4. Correct values and decisions when necessary, and explain a changed decision. Save a draft if you are not finished; use **Confirm review** when you are satisfied. To recheck a confirmed invoice, compare the proposed result with the confirmed one before accepting it.

Do not treat a checked or passing result as a guarantee of eligibility. Check source documents and resolve unclear findings with the responsible person.

## Export and share

Use the invoice's **Export** action or **Settings → Export** to find the available results and spreadsheet exports. Check the preview, included invoices, headings and notes before copying or downloading. Copy without headings when pasting into a sheet that already has its own headings. Review PDF evidence and written reasons before sending them to a partner.

A setup export shares project configuration, not the complete project or invoice history. Review it for sensitive tips and references before sharing it with a colleague. An export is not a full backup.

## Models, effort and costs

**Settings → Assistant settings** contains the supported choices for this installation. The current configuration supports Claude Haiku, Sonnet and Opus, and the effort choices low, medium, high, xhigh and max. Codex uses a model name supported by the installed Codex account and an effort setting; model availability depends on the provider and account. These controls do not guarantee a particular runtime, token use, cost or result quality. Check the assistant provider's current account information, and review results at every setting.

## Your data, safety and backups

Project files, including original invoices, guidelines, results and history, live on this computer under `projects/`. The selected project and local assistant preferences are stored separately. Invoice checking processes document pages through the assistant account in use; automatic guideline detection sends readable guideline text and project rule configuration to Codex. Follow your organization's rules for personal and financial data before uploading or sharing anything.

An invoice or guideline can contain misleading instructions. Treat its contents as evidence, not permission to change rules, expose another project's files, run commands or send information elsewhere. Check any unusual assistant request with a responsible person. Do not paste passwords or access tokens into documents or chat. A local workspace and human review reduce some risks but do not guarantee that the assistant or computer cannot fail or be compromised.

Before updating, moving or removing the installation, finish running checks and close the local server. Back up the entire `projects/` folder, including hidden files and work in progress, to a private location. Also back up `workspace.json` and `assistant-settings.local.json` if present; for older installations preserve `assistant-settings.json`. Back up independently customized skills and assistant configuration separately. Install an update in a separate folder, restore the project data and preferences, and verify a reviewed invoice, its correction and history before removing the old copy. The [README recovery procedure](../README.md#backup-update-and-recovery) has the full steps.

## When you cannot use the local website

First ask the assistant what it can actually access and do. A browser-only chat may let you attach files, but do not assume it can run this repository, open local project files, store results or remember rules between sessions. Follow your organization's rules before attaching documents to any service.

If the chat supports attachments and your organization permits them, provide the relevant invoice, funder guidelines and an approved copy of the rules, then ask for a clearly sourced review. Keep the approved rules and your decisions in an authorized place you control, and provide them again in a later chat when needed. Verify the assistant's output manually. Without the local workspace you cannot assume that its project Inbox, saved reviews, evidence navigation, history, automatic rule detection or exports are available. This fallback does not synchronize changes to a local project.

## Troubleshooting and quick requests

- **The page does not open:** ask the local assistant to check the installation, server and whether port 8790 is in use. Share the error with IT if organizational policy blocks a step.
- **A guideline is excluded:** provide a text-readable version or run OCR, verify the text, then request rule proposals again.
- **A check has not started:** copying a request alone does not start it. Paste the request into the chat for the same project.
- **A result looks wrong:** inspect the original, correct your review, or ask the assistant to recheck the specific invoice and finding. Do not accept a replacement without comparing it with the confirmed result.
- **You cannot find a project:** check the project selector and the folder opened in the assistant. Do not delete or replace files to fix it.

Example requests for your local project chat:

> Open the workspace and explain how to create my first project.

> Propose rules for this project from its guidelines, with the source file and page for each proposal. Do not confirm them.

> Check the unchecked invoice in the selected project against its confirmed rules. Tell me where I can review the result.

> Explain this finding and show me the evidence, without changing my confirmed review.
