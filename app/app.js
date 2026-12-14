import { locale, t, translateMessage } from "./i18n.js";
import {
  api, askConfirm, clone, confirmLeave, copyProposalRequest, copyText, el, hasUnsavedChanges, notify, setSelectOptions, state, uploadFiles, uploadSummary, startRuleDetection, refreshRuleDetection
} from "./workspace.js";
import {
  backToList, clearExportPick, clearInvoices, displayInvoiceView, invalidateInvoiceRequests, loadInvoices, selectInvoice
} from "./invoice-review.js";
import {
  clearSetup, loadSetup, renderSetup
} from "./project-setup.js";
import {
  loadHistory, loadSettings
} from "./workspace-tools.js";
import { loadExports } from "./workspace-exports.js";
import { loadInvoiceRulesStatus } from "./invoice-rules-status.js";

function directLink(address) {
  const url = new URL(address);
  const hash = url.hash.slice(1);
  const view = hash === "inbox" ? "inbox" : hash.startsWith("invoice=") ? "invoice" : null;
  return { project: url.searchParams.get("project"), view, id: view === "invoice" ? decodeURIComponent(hash.slice(8)) : null };
}

// Reconcile failed navigation with what is actually displayed, rather than a
// possibly stale URL left behind by navigation through the workspace itself.
function currentViewAddress(address) {
  const url = new URL(address);
  if (state.current) url.searchParams.set("project", state.current);
  else url.searchParams.delete("project");
  if (state.tab === "invoices" && state.selected) url.hash = `invoice=${encodeURIComponent(state.selected)}`;
  else if (state.tab === "setup" && state.setupSub === "inbox" && !state.editRule) url.hash = "inbox";
  else url.hash = "";
  return url.href;
}

async function openDirectLink(address) {
  const link = directLink(address);
  if (!link.view || !link.project) return true;
  if (link.project !== state.current) {
    if (!state.projects.some(project => project.slug === link.project) ||
        !(await askConfirm(() => t("link_switch_project", { project: link.project }), () => t("link_switch_confirm")))) return false;
    await switchProject(link.project);
    if (link.project !== state.current) return false;
  }
  if (link.view === "inbox") {
    if (state.tab === "setup" && state.setupSub === "inbox" && !state.editRule) return true;
    await openInvoiceRules("inbox");
    return state.tab === "setup" && state.setupSub === "inbox" && !state.editRule;
  }
  if (state.tab !== "invoices") await showTab("invoices");
  if (state.tab !== "invoices" || state.current !== link.project) return false;
  if (!state.invoices.some(invoice => invoice.id === link.id)) {
    notify(() => t("link_invoice_not_found"), true);
    return false;
  }
  if (state.selected !== link.id) await selectInvoice(link.id);
  return state.selected === link.id;
}

// Only one navigation may ask for confirmation at a time. If more links arrive
// while it is open, process the latest one after the current navigation settles.
let pendingDirectLink = null;
let processingDirectLink = false;
let directLinksReady = false;
async function queueDirectLink(address) {
  pendingDirectLink = address;
  if (!directLinksReady || processingDirectLink) return;
  processingDirectLink = true;
  try {
    while (pendingDirectLink !== null) {
      const next = pendingDirectLink;
      pendingDirectLink = null;
      try {
        const opened = await openDirectLink(next);
        if (!opened && pendingDirectLink === null && window.location.href === next) {
          history.replaceState(history.state, "", currentViewAddress(next));
        }
      } catch (error) {
        notify(() => error.translation ? error.translation() : error.message, true);
        if (pendingDirectLink === null && window.location.href === next) {
          history.replaceState(history.state, "", currentViewAddress(next));
        }
      }
    }
  } finally { processingDirectLink = false; }
}

// Render a deliberately small Markdown subset using DOM nodes only. Guide content
// is bundled with the workspace, but never interpret it as HTML or script.
function appendGuideInline(parent, value) {
  const pattern = /(!?\[[^\]]+\]\([^)]+\)|\*\*[^*]+\*\*|`[^`]+`)/g;
  let offset = 0;
  for (const match of value.matchAll(pattern)) {
    parent.append(document.createTextNode(value.slice(offset, match.index)));
    const token = match[0];
    const link = /^(!?)\[([^\]]+)\]\(([^)]+)\)$/.exec(token);
    if (link) {
      let href = link[3];
      if (href.startsWith('../README.md')) href = '/?help=1&document=readme' + href.slice('../README.md'.length);
      if (link[1] && /^images\/review-(en|es)\.png$/.test(href)) {
        const image = document.createElement('img');
        image.src = '/guide/' + href;
        image.alt = link[2];
        image.loading = 'lazy';
        parent.append(image);
      } else if (!link[1] && (/^https?:\/\//i.test(href) || href.startsWith('/?help=1&document=readme'))) {
        const a = document.createElement('a');
        a.textContent = link[2];
        a.href = href;
        if (/^https?:\/\//i.test(href)) { a.target = '_blank'; a.rel = 'noopener noreferrer'; }
        parent.append(a);
      } else parent.append(document.createTextNode(link[2]));
    } else {
      const node = document.createElement(token.startsWith('**') ? 'strong' : 'code');
      node.textContent = token.startsWith('**') ? token.slice(2, -2) : token.slice(1, -1);
      parent.append(node);
    }
    offset = match.index + token.length;
  }
  parent.append(document.createTextNode(value.slice(offset)));
}

function renderGuide(source) {
  const fragment = document.createDocumentFragment();
  let list = null;
  for (const raw of source.split('\n')) {
    const line = raw.trim();
    if (!line) { list = null; continue; }
    const heading = /^(#{1,3})\s+(.+)$/.exec(line);
    const item = /^(?:([-*])\s+|(\d+)\.\s+)(.+)$/.exec(line);
    let node;
    if (heading) {
      list = null;
      node = document.createElement(heading[1].length === 1 ? 'h3' : 'h4');
      node.id = heading[2].toLowerCase().replace(/[^\p{L}\p{N}\s-]/gu, '').replace(/\s/g, '-');
      appendGuideInline(node, heading[2]);
    } else if (item) {
      const kind = item[1] ? 'ul' : 'ol';
      if (!list || list.tagName.toLowerCase() !== kind) { list = document.createElement(kind); if (item[2]) list.start = Number(item[2]); fragment.append(list); }
      node = document.createElement('li');
      appendGuideInline(node, item[3]);
      list.append(node);
      continue;
    } else {
      list = null;
      node = document.createElement(line.startsWith('> ') ? 'blockquote' : 'p');
      appendGuideInline(node, line.startsWith('> ') ? line.slice(2) : line);
    }
    fragment.append(node);
  }
  return fragment;
}

let guideRequest = 0;
async function loadGuide() {
  const request = ++guideRequest;
  const content = document.getElementById('guide-content');
  try {
    const url = new URL(window.location.href);
    const readme = url.searchParams.get('document') === 'readme';
    const response = await fetch(readme ? '/guide/readme' : `/guide/${locale()}.md`);
    if (!response.ok) throw new Error();
    const source = await response.text();
    if (request === guideRequest) {
      content.replaceChildren(renderGuide(source));
      document.getElementById('show-guide').hidden = !readme;
      if (readme && url.hash) document.getElementById(decodeURIComponent(url.hash.slice(1)))?.scrollIntoView();
    }
  } catch {
    if (request === guideRequest) content.replaceChildren(document.createTextNode(t('guide_load_error')));
  }
}

function setWelcome(visible, remember = false) {
  document.querySelectorAll('[data-welcome]').forEach(node => { node.hidden = !visible; });
  if (remember) { try { localStorage.setItem('workspace-intro-dismissed', '1'); } catch { /* Optional preference. */ } }
}

let resumeProjectGuidelines = () => {};

async function openInvoiceRules(kind, typeId = "") {
  if (state.tab === "setup") {
    if (!(await confirmLeave())) return;
    if (state.setupDirty) { state.draft = clone(state.config); state.setupDirty = false; }
    state.editRule = null;
  }
  await showTab("setup");
  if (state.tab !== "setup") return;
  state.setupSub = kind;
  state.typeFilter = typeId || "";
  renderSetup();
  document.querySelector(`[data-sub="${kind}"]`)?.focus();
}

function updateStartingSetup() {
  const source = document.querySelector('[name="starting-setup"]:checked').value;
  const file = document.getElementById("new-project-file");
  document.getElementById("copy-project-label").hidden = source !== "copy";
  document.getElementById("import-project-label").hidden = source !== "import";
  document.getElementById("new-project-copy").required = source === "copy";
  file.required = source === "import";
}
import { loadExports as loadExportLayouts } from "./export-layouts.js";

// ---------- projects ----------
function renderProjectOptions() {
  const select = document.getElementById("project-select");
  setSelectOptions(select,
    ...(state.current ? [] : [el("option", { value: "", "data-placeholder": true, text: t("choose_a_project") })]),
    ...state.projects.map((p) => el("option", { value: p.slug, text: t("project_invoice_count", { name: p.name, count: p.invoices }) })),
  );
  select.value = state.current || "";
}

async function loadState(selected) {
  const data = await api("GET", "/api/state");
  state.current = selected === undefined ? data.current : selected;
  state.projects = data.projects;
  document.getElementById("incomplete-project").hidden = !data.projects.some(
    project => project.slug === state.current && project.guidelines_required);
  renderProjectOptions();
  const copy = document.getElementById("new-project-copy");
  setSelectOptions(copy, ...data.projects.map((p) => el("option", { value: p.slug, text: p.name })));
  document.getElementById("copy-project-choice").hidden = !data.projects.length;
  if (!data.projects.length && document.querySelector('[name="starting-setup"]:checked').value === "copy") {
    document.querySelector('[name="starting-setup"][value="standard"]').checked = true;
  }
  updateStartingSetup();

}

async function activateProject(slug, tab) {
  document.getElementById("invoice-upload-results").replaceChildren();
  Object.assign(state, { current: slug, config: null, setupSub: null, typeFilter: "",
    setupDirty: false, reviewDirty: false, settingsDirty: false, exports: null, exportDraft: [], exportLayout: null,
    exportUnsaved: new Set(), exportDirty: false, exportPreview: null,
    exportSelection: { mode: "all", type: "", from: "", to: "" }, exportPick: new Set() });
  clearInvoices();
  clearSetup();
  const select = document.getElementById("project-select");
  if (![...select.options].some(option => option.value === slug)) {
    setSelectOptions(select, ...select.options, new Option(slug, slug));
  }
  select.value = slug;
  try { await loadState(slug); }
  finally { await showTab(tab, true); }
  resumeProjectGuidelines();
}

async function whileSwitchingProject(action) {
  const surfaces = document.querySelectorAll("main, .topbar, .tabs");
  surfaces.forEach(surface => { surface.inert = true; });
  try { await action(); }
  finally { surfaces.forEach(surface => { surface.inert = false; }); }
}

async function switchProject(slug) {
  if (!slug || slug === state.current) return;
  document.getElementById("project-select").value = state.current || "";
  if (!(await confirmLeave())) return;
  await whileSwitchingProject(async () => {
    await api("POST", "/api/project/switch", { slug });
    await activateProject(slug, state.tab);
    notify(() => t("project_switched"));
  });
}

// ---------- tabs ----------
async function showTab(tab, force = false) {
  if (!force && tab === state.tab) {
    if (tab === "invoices" && state.selected) await backToList();
    return;
  }
  if (!force && !(await confirmLeave())) return;
  if (tab !== state.tab) {
    if (state.tab === "invoices") invalidateInvoiceRequests();
    state.setupDirty = false;
    state.reviewDirty = false;
    state.settingsDirty = false;
    state.exportDirty = false;
  }
  state.tab = tab;
  for (const button of document.querySelectorAll("[data-tab]")) {
    const active = button.dataset.tab === tab;
    if (active) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
    document.getElementById(button.getAttribute("aria-controls")).hidden = !active;
  }
  const noProject = !state.current && (tab === "invoices" || tab === "setup");
  document.getElementById("no-project").hidden = !noProject;
  if (noProject) { document.getElementById(`panel-${tab}`).hidden = true; return; }
  if (tab === "export") { await Promise.all([loadExportLayouts(), loadExports()]); return; }
  if (tab === "settings") { await showSettingsSub(state.settingsSub, true); return; }
  if (tab === "invoices") {
    displayInvoiceView(Boolean(state.selected));
    if (await loadInvoices() && state.selected) await selectInvoice(state.selected, true);
    void loadInvoiceRulesStatus(state.current, openInvoiceRules);
  }
  if (tab === "setup") await loadSetup();
  if (tab === "help") await loadGuide();
}

async function showSettingsSub(sub, force = false) {
  const previous = state.settingsSub;
  if (!force && (sub === previous || !(await confirmLeave()))) return;
  if (sub !== previous) { state.settingsDirty = false; state.exportDirty = false; }
  state.settingsSub = sub;
  for (const button of document.querySelectorAll("[data-settings-sub]")) {
    if (button.dataset.settingsSub === (sub === "sheet" ? "export" : sub)) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  for (const panel of document.querySelectorAll("[data-settings-panel]")) {
    panel.hidden = panel.dataset.settingsPanel !== sub;
  }
  if (sub === "assistant") await loadSettings();
  if (sub === "history") await loadHistory();
  if (sub === "export") await loadExports();
  if (sub === "sheet") await loadExportLayouts();
}

// ---------- start ----------
function wire() {
  let dismissed = false;
  try { dismissed = localStorage.getItem('workspace-intro-dismissed') === '1'; } catch { /* Optional preference. */ }
  setWelcome(!dismissed);
  document.querySelectorAll('[data-welcome-dismiss]').forEach(button => button.addEventListener('click', () => setWelcome(false, true)));
  document.querySelectorAll('[data-welcome-help]').forEach(button => button.addEventListener('click', async () => {
    const projectDialog = document.getElementById('new-project-dialog');
    if (projectDialog.open) {
      window.open('/?help=1', '_blank', 'noopener');
      return;
    }
    setWelcome(false, true);
    await showTab('help');
  }));
  document.getElementById('show-intro').addEventListener('click', () => setWelcome(true));
  document.getElementById('show-guide').addEventListener('click', () => {
    const url = new URL(window.location.href);
    url.searchParams.delete('document');
    url.hash = '';
    history.replaceState(history.state, '', url.href);
    void loadGuide();
  });
  window.addEventListener('language-change', () => { if (state.tab === 'help') void loadGuide(); });
  window.addEventListener("hashchange", event => { void queueDirectLink(event.newURL); });
  document.getElementById("invoice-detail").addEventListener("review-inbox", () => {
    openInvoiceRules("inbox").catch(error => notify(() => error.translation ? error.translation() : error.message, true));
  });
  window.addEventListener("proposal-copied", event => {
    if (event.detail.project === state.current && state.tab === "invoices") void loadInvoiceRulesStatus(state.current, openInvoiceRules);
  });
  document.getElementById("invoice-detail").addEventListener("review-rules", event => {
    openInvoiceRules("rules", event.detail.typeId).catch(error => notify(() => error.translation ? error.translation() : error.message, true));
  });
  document.getElementById("invoice-detail").addEventListener("click", async (event) => {
    const exportAction = event.target.closest("[data-export-invoice]");
    if (exportAction) {
      if (!(await confirmLeave())) return;
      state.reviewDirty = false;
      state.exportPick = new Set([exportAction.dataset.exportInvoice]);
      state.exportSelection.mode = "ids";
      await showTab("export");
      return;
    }
    const action = event.target.closest("[data-edit-field]");
    if (!action) return;
    try {
      await showTab("setup");
      if (state.tab !== "setup") return;
      state.setupSub = "fields";
      state.typeFilter = action.dataset.type;
      renderSetup();
      document.getElementById(`hint-${action.dataset.editField}`)?.focus();
    } catch (error) { notify(() => error.translation ? error.translation() : error.message, true); }
  });
  window.addEventListener("language-change", renderProjectOptions);
  document.getElementById("project-select").addEventListener("change", (e) => switchProject(e.target.value).catch((err) => notify(() => err.translation ? err.translation() : err.message, true)));
  for (const button of document.querySelectorAll("[data-tab]")) {
    button.addEventListener("click", () => showTab(button.dataset.tab).catch((err) => notify(() => err.translation ? err.translation() : err.message, true)));
  }
  for (const button of document.querySelectorAll("[data-sub]")) {
    button.addEventListener("click", async () => {
      if (state.setupDirty && !(await confirmLeave())) return;
      if (state.setupDirty) { state.draft = clone(state.config); state.setupDirty = false; }
      state.editRule = null;
      state.setupSub = button.dataset.sub;
      if (state.draft) renderSetup();
      else { try { await loadSetup(); } catch (error) { notify(() => error.translation ? error.translation() : error.message, true); } }
    });
  }
  for (const button of document.querySelectorAll("[data-settings-sub]")) {
    button.addEventListener("click", () => showSettingsSub(button.dataset.settingsSub).catch((err) => notify(() => err.translation ? err.translation() : err.message, true)));
  }
  document.getElementById("panel-settings").addEventListener("open-funder-sheet", () => {
    showSettingsSub("sheet").catch(error => notify(() => error.translation ? error.translation() : error.message, true));
  });
  document.getElementById("panel-settings").addEventListener("back-to-export", () => {
    showSettingsSub("export").catch(error => notify(() => error.translation ? error.translation() : error.message, true));
  });
  const dialog = document.getElementById("new-project-dialog");
  const projectForm = document.getElementById("new-project-form");
  const projectInputs = document.getElementById("new-project-inputs");
  const projectResult = document.getElementById("new-project-result");
  const projectCancel = document.getElementById("new-project-cancel");
  const projectSubmit = projectForm.querySelector("[type=submit]");
  const projectTitle = document.getElementById("new-project-title");
  const projectPropose = document.getElementById("new-project-propose");
  const documentPicker = document.getElementById("new-project-guidelines");
  const documentDrop = document.getElementById("new-project-drop");
  const documentList = document.getElementById("new-project-file-list");
  let projectDocuments = [];
  const showDocuments = files => {
    projectDocuments = [...files];
    documentList.textContent = projectDocuments.map(file => file.name).join(", ");
  };
  documentPicker.addEventListener("change", () => showDocuments(documentPicker.files));
  documentDrop.addEventListener("dragover", event => { event.preventDefault(); documentDrop.classList.add("drag-over"); });
  documentDrop.addEventListener("dragleave", () => documentDrop.classList.remove("drag-over"));
  documentDrop.addEventListener("drop", event => {
    event.preventDefault();
    documentDrop.classList.remove("drag-over");
    showDocuments(event.dataTransfer.files);
  });
  let projectResultTranslations = [];
  let projectResultTitle = "project_created";
  function resetProjectDialog() {
    projectResultTranslations = [];
    projectForm.reset();
    showDocuments([]);
    projectForm.querySelectorAll("[data-language-select]").forEach(select => { select.value = locale(); });
    projectInputs.hidden = false;
    projectInputs.inert = false;
    projectResult.hidden = true;
    projectResult.replaceChildren();
    projectCancel.textContent = t("cancel");
    projectTitle.textContent = t("new_project");
    projectPropose.hidden = true;
    projectPropose.onclick = null;
    projectSubmit.hidden = false;
    projectNeedsGuidelines = false;
    projectCancel.disabled = false;
    updateStartingSetup();
  }
  let projectBusy = false;
  let projectNeedsGuidelines = false;
  function renderProjectResult() {
    projectResultTranslations.forEach(render => render());
  }
  window.addEventListener("language-change", renderProjectResult);
  async function addGuidelines(project, files, previous = []) {
    projectBusy = true;
    projectCancel.disabled = true;
    let results;
    try {
      results = await uploadFiles(files, "/api/guidelines/upload", project);
    } finally {
      projectBusy = false;
      projectCancel.disabled = false;
    }
    const combined = [...previous, ...results];
    const failed = combined.filter(result => result.error);
    const added = combined.length - failed.length;
    projectNeedsGuidelines = added === 0;
    projectCancel.disabled = false;
    projectCancel.textContent = projectNeedsGuidelines ? t("finish_later") : t("done");
    projectResultTranslations = [];
    const translated = (node, render) => { projectResultTranslations.push(() => render(node)); render(node); return node; };
    const summary = translated(el("p", { class: "project-result-summary" }), node => {
      const addedMessage = t("guidelines_added", { count: added });
      node.textContent = failed.length ? t("guidelines_failed", { added: addedMessage, count: failed.length }) : addedMessage;
      projectCancel.textContent = t(projectNeedsGuidelines ? "finish_later" : "done");
      projectTitle.textContent = t(projectResultTitle);
      projectPropose.textContent = t("copy_chat_request");
    });
    projectResult.replaceChildren(summary);
    if (combined.length) {
      projectResult.append(el("ul", { class: "project-result-files" }, combined.map(result =>
        translated(el("li"), node => { node.textContent = result.error ? `${result.file.name} — ${translateMessage(result.error)}` : `${result.file.name} — ${t(`document_${result.analysis}`)}`; }))));
    }
    if (failed.length) {
      projectResult.append(translated(el("button", { type: "button", class: "ghost", onclick: async event => {
        event.currentTarget.disabled = true;
        await addGuidelines(project, failed.map(result => result.file), combined.filter(result => !result.error));
        (projectResult.querySelector("button") || (!projectPropose.hidden && projectPropose) || projectCancel).focus();
      } }), node => { node.textContent = t("retry_failed"); }));
    }
    if (!added) {
      const replacement = el("input", { type: "file", accept: ".pdf,.txt,.md", multiple: true });
      const addReplacement = el("button", { type: "button", class: "ghost", text: t("upload_guidelines"), disabled: true,
        onclick: async event => {
          event.currentTarget.disabled = true;
          await addGuidelines(project, [...replacement.files]);
          (projectResult.querySelector("button") || projectCancel).focus();
        } });
      replacement.addEventListener("change", () => { addReplacement.disabled = !replacement.files.length; });
      const choice = el("span");
      projectResult.append(translated(el("p", { role: "alert" }), node => { node.textContent = t("guideline_required"); }),
        el("label", {}, translated(choice, node => { node.textContent = t("choose_other_guidelines"); }), replacement),
        translated(addReplacement, node => { node.textContent = t("upload_guidelines"); }));
    }
    projectPropose.hidden = !added;
    projectPropose.textContent = t("copy_chat_request");
    if (results.some(result => result.analysis === "analyzed")) await startRuleDetection(project);
    if (added) {
      try { await loadState(project); } catch (error) { notify(() => error.translation ? error.translation() : error.message, true); }
      projectResult.append(translated(el("p", { class: "muted" }), node => { node.textContent = t("project_documents_detect_help"); }),
        el("div", { id: "new-project-detection", role: "status", "aria-live": "polite" }));
      projectPropose.onclick = () => copyText(t("proposal_request", { project }), () => t("request_copied"));
      const copyProposal = projectPropose.onclick;
      projectPropose.onclick = () => copyProposalRequest(project, copyProposal).catch(error => notify(() => error.translation ? error.translation() : error.message, true));
      await refreshRuleDetection(project);
      if (state.current === project && state.tab === "setup") {
        try { await loadSetup(); } catch (error) { notify(() => error.translation ? error.translation() : error.message, true); }
      }
    }
  }

  resumeProjectGuidelines = () => {
    const project = state.projects.find(item => item.slug === state.current && item.guidelines_required);
    if (!project || dialog.open) return;
    projectNeedsGuidelines = true;
    projectInputs.hidden = true;
    projectInputs.inert = true;
    projectResult.hidden = false;
    projectSubmit.hidden = true;
    projectCancel.textContent = t("finish_later");
    projectCancel.disabled = false;
    projectTitle.textContent = t("add_guidelines");
    projectResultTitle = "add_guidelines";
    dialog.showModal();
    void addGuidelines(project.slug, []);
  };

  dialog.addEventListener("cancel", event => {
    if (projectBusy) event.preventDefault();
  });
  dialog.addEventListener("close", resetProjectDialog);
  window.addEventListener("rule-detection", event => {
    const { project, status, message, excluded_files: excludedFiles = [], uninspected_files: uninspectedFiles = [] } = event.detail;
    const box = document.getElementById("new-project-detection");
    if (!box || project !== state.current) return;
    box.replaceChildren(el("p", { text: message || "" }));
    if (excludedFiles.length) {
      const key = status === "completed" ? "detection_incomplete" : "detection_excluded";
      const warning = el("p", { text: t(key) });
      projectResultTranslations.push(() => { warning.textContent = t(key); });
      box.append(warning, el("ul", {}, excludedFiles.map(name => el("li", { text: name }))));
    }
    if (uninspectedFiles.length) {
      const warning = el("p", { text: t("detection_status_unverified") });
      projectResultTranslations.push(() => { warning.textContent = t("detection_status_unverified"); });
      box.append(warning, el("ul", {}, uninspectedFiles.map(name => el("li", { text: name }))));
    }
    if (status === "failed") box.append(el("button", { type: "button", class: "ghost",
      onclick: () => startRuleDetection(project), text: t("retry_detection") }));
  });
  document.getElementById("new-project-btn").addEventListener("click", async () => { if (await confirmLeave()) dialog.showModal(); });
  document.getElementById("resume-guidelines").addEventListener("click", () => resumeProjectGuidelines());
  document.getElementById("new-project-cancel").addEventListener("click", () => dialog.close());
  document.querySelectorAll('[name="starting-setup"]').forEach(option =>
    option.addEventListener("change", updateStartingSetup));
  document.getElementById("new-project-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      const source = document.querySelector('[name="starting-setup"]:checked').value;
      const file = source === "import" ? document.getElementById("new-project-file").files[0] : null;
      const name = document.getElementById("new-project-name").value;
      const guidelines = projectDocuments;
      if (!guidelines.length) {
        throw Object.assign(new Error(t("choose_guideline_files")), { translation: () => t("choose_guideline_files") });
      }
      const submit = projectSubmit;
      const notes = document.getElementById("new-project-notes").value;
      submit.disabled = true;
      projectBusy = true;
      projectCancel.disabled = true;
      try {
        await whileSwitchingProject(async () => {
          let created;
          if (file) {
            let setup;
            try { setup = JSON.parse(await file.text()); } catch {
              throw Object.assign(new Error(t("setup_read_error")), { translation: () => t("setup_read_error") });
            }
            created = await api("POST", "/api/project/import", { name, setup, notes, require_guidelines: true });
          } else {
            const startingSetup = { copy_rules_from: source === "copy" ? document.getElementById("new-project-copy").value : "" };
            created = await api("POST", "/api/project/create", { name, notes, require_guidelines: true, ...startingSetup });
          }
          const project = created.current;
          projectNeedsGuidelines = true;
          projectInputs.hidden = true;
          projectInputs.inert = true;
          projectSubmit.hidden = true;
          projectCancel.textContent = t("done");
          projectTitle.textContent = t("project_created");
          projectResultTitle = "project_created";
          projectResult.hidden = false;
          projectResult.replaceChildren(el("p", { role: "status", text: t("project_adding") }));
          try {
            await activateProject(project, "setup");
          } catch (error) {
            notify(() => t("project_refresh_error", { error: error.translation ? error.translation() : error.message }), true);
          }
          await addGuidelines(project, guidelines);
          (projectNeedsGuidelines ? projectResult.querySelector("button") : projectCancel)?.focus();
        });
      } finally {
        submit.disabled = false;
        projectBusy = false;
        projectCancel.disabled = false;
      }

    } catch (error) { notify(() => error.translation ? error.translation() : error.message, true); }
  });
  document.getElementById("export-selected-btn").addEventListener("click", async () => {
    try {
      state.exportSelection.mode = "ids";
      await showTab("export");
    } catch (error) { notify(() => error.translation ? error.translation() : error.message, true); }
  });
  document.getElementById("export-clear-btn").addEventListener("click", clearExportPick);
  const drop = document.getElementById("invoice-drop");
  const input = document.getElementById("invoice-upload");
  drop.addEventListener("click", () => input.click());
  input.addEventListener("change", async () => {
    await addInvoices(input.files);
    input.value = "";
  });
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", async (e) => {
    e.preventDefault(); drop.classList.remove("over");
    await addInvoices(e.dataTransfer.files);
  });
  window.addEventListener("beforeunload", (e) => { if (hasUnsavedChanges()) e.preventDefault(); });
}

async function addInvoices(files, previous = []) {
  const project = state.current;
  const results = await uploadFiles(files, "/api/invoices/upload", project);
  if (!results.length || state.current !== project) return;
  const allResults = [...previous, ...results];
  const feedback = document.getElementById("invoice-upload-results");
  if (allResults.some(result => result.error)) {
    feedback.replaceChildren(uploadSummary(allResults,
      failed => addInvoices(failed, allResults.filter(result => !result.error))));
  } else {
    feedback.replaceChildren();
    notify(() => t("invoices_added", { count: allResults.length }));
  }
  if (results.some(result => !result.error)) await loadInvoices();
}

async function poll() {
  if (document.hidden || !state.current || state.tab !== "invoices") return;
  await Promise.all([loadInvoices({ poll: true }), loadInvoiceRulesStatus(state.current, openInvoiceRules)]);
}

document.addEventListener("visibilitychange", () => { if (!document.hidden) void poll(); });

(async () => {
  wire();
  try {
    await loadState();
    try {
      const saved = JSON.parse(sessionStorage.getItem(`export-selection:${state.current}`) || "null");
      if (saved) { state.exportSelection = saved.selection; state.exportPick = new Set(saved.ids); }
    } catch { /* Storage is unavailable. */ }
    await showTab("invoices", true);
    directLinksReady = true;
    await queueDirectLink(window.location.href);
    if (new URL(window.location.href).searchParams.get('help') === '1') await showTab('help');
    else if (!state.projects.length) document.getElementById("new-project-dialog").showModal();
    else resumeProjectGuidelines();
  } catch (error) { notify(() => error.translation ? error.translation() : error.message, true); }
  setInterval(poll, 6000);
})();
