---
name: open-workspace
description: Start the invoice workspace page so the person can review invoices and edit rules and descriptions. Use when someone asks to open the workspace, the page, or the review screen.
---

# Open the workspace page

1. Check whether it already runs: open `http://localhost:8790/api/state`. If it answers, skip to step 3.
2. Start it from the repository root as a background process: `./.tools/uv run app/server.py`. It keeps running until stopped.
   - In the Claude desktop app, the preview named "workspace" starts it and shows it beside the chat.
   - If background processes stop when your command ends, ask the person to double-click `start-workspace` (Windows: `start-workspace.bat`, Mac: `start-workspace.command`) instead.
3. Tell the person the page is at http://localhost:8790 and, if the app has a browser panel, open it there.

For first-time users, give a short introduction in their preferred language: the page holds files and review controls, while the project chat is where the assistant receives requests for checks or rule proposals. A copied request must be pasted into chat. Point to Help on the page and `guide/en.md` or `guide/es.md`, and explain that Windows has not been tested end to end. Before offering install commands, check whether this assistant can actually access the local folder and run commands. If not, explain the chat-only fallback in the guide without implying project files or rules are automatically accessible or persisted.
