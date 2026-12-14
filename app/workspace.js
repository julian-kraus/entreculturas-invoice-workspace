import { deleteImpact, locale, serverError, t, translateMessage } from "./i18n.js";

export const state = {
  tab: "invoices",
  current: null,
  projects: [],
  invoices: [],
  selected: null,
  detail: null,
  detailRequest: 0,
  listScroll: 0,
  reviewView: "findings",
  reviewDirty: false,
  config: null,
  draft: null,
  setupSub: null,
  setupDirty: false,
  inboxBusy: false,
  settingsSub: "history",
  settingsDirty: false,
  settingsSaving: false,
  typeFilter: "",
  editRule: null,
  exports: null,
  exportTypes: [],
  exportDraft: [],
  exportLayout: null,
  exportUnsaved: new Set(),
  exportDirty: false,
  exportPreview: null,
  exportSelection: { mode: "all", type: "", from: "", to: "" },
  exportPick: new Set(),
};

// ---------- helpers ----------
const labelCollator = new Intl.Collator(undefined, { sensitivity: "base", numeric: true });

export function compareLabels(left, right) {
  return labelCollator.compare(left, right);
}

function sortSelectOptions(select) {
  const selected = select.selectedOptions[0];
  const options = [...select.options].sort((a, b) => {
    const promptFirst = Number(b.hasAttribute("data-placeholder")) - Number(a.hasAttribute("data-placeholder"));
    return promptFirst || compareLabels(a.label, b.label);
  });
  select.replaceChildren(...options);
  select.selectedIndex = selected ? options.indexOf(selected) : -1;
}

export function setSelectOptions(select, ...options) {
  const previous = select.value;
  select.replaceChildren(...options);
  if ([...select.options].some(option => option.value === previous)) select.value = previous;
  sortSelectOptions(select);
}

export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "value") {
      if (tag !== "select") node.value = value;
    }
    else if (key === "checked") node.checked = Boolean(value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  if (tag === "select") {
    sortSelectOptions(node);
    if (attrs.value != null && attrs.value !== false) node.value = attrs.value;
  }
  return node;
}

export function projectUrl(path, project = state.current) {
  const url = new URL(path, window.location.origin);
  if (project) url.searchParams.set("project", project);
  return url.pathname + url.search;
}

const sessionToken = document.querySelector('meta[name="workspace-token"]').content;
export function authHeaders() { return { "X-Workspace-Token": sessionToken, "X-Workspace-Language": locale() }; }

const globalRoutes = new Set(["/api/state", "/api/settings", "/api/project/create", "/api/project/switch", "/api/project/import"]);

export async function api(method, path, body, project = state.current) {
  const options = { method, headers: { "X-Workspace-Language": locale(), "X-Workspace-Token": sessionToken } };
  if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  const global = globalRoutes.has(path);
  if (!global && !project) throw Object.assign(new Error(t("error_no_project")), { translation: () => t("error_no_project") });
  if (!global && project !== state.current) throw Object.assign(new Error(t("error_changed")), { translation: () => t("error_changed") });
  const response = await fetch(global ? path : projectUrl(path, project), options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (data.error) {
      throw Object.assign(new Error(serverError(data.error)), { translation: () => serverError(data.error) });
    }
    throw Object.assign(new Error(t("error_request", { status: response.status })), {
      translation: () => t("error_request", { status: response.status })
    });
  }
  if (!global && project !== state.current) throw Object.assign(new Error(t("error_changed")), { translation: () => t("error_changed") });
  return data;
}

export async function download(path, body, project = state.current) {
  if (!project || project !== state.current) throw Object.assign(new Error(t("error_changed")), { translation: () => t("error_changed") });
  const options = { method: "POST", headers: { ...authHeaders(), "Content-Type": "application/json" }, body: JSON.stringify(body ?? {}) };
  const response = await fetch(projectUrl(path, project), options);
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    const translation = () => data.error ? serverError(data.error) : t("export_download_failed", { status: response.status });
    throw Object.assign(new Error(translation()), { translation });
  }
  const name = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") || "")?.[1] || "export";
  const url = URL.createObjectURL(await response.blob());
  const link = el("a", { href: url, download: name });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

let noticeTimer = null;
window.addEventListener("language-change", () => {
  const box = document.getElementById("notice");
  if (box) box.hidden = true;
  clearTimeout(noticeTimer);
});
export function notify(message, isError = false) {
  const box = document.getElementById("notice");
  box.textContent = translateMessage(message);
  box.className = isError ? "notice error" : "notice";
  box.hidden = false;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => { box.hidden = true; }, isError ? 9000 : 4000);
}

export function pill(text, kind) {
  return el("span", { class: `pill ${String(kind || "").replace(/\s+/g, "-")}`, text });
}

export function when(iso) {
  if (!iso) return "";
  const date = new Date(iso);
  return date.toLocaleString(locale(), { dateStyle: "medium", timeStyle: "short" });
}

export function clone(value) { return JSON.parse(JSON.stringify(value)); }

function readFileAsDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(Object.assign(new Error(t("file_read_error", { name: file.name })), {
      translation: () => t("file_read_error", { name: file.name })
    }));
    reader.readAsDataURL(file);
  });
}

export function askConfirm(message, yesLabel = () => t("leave")) {
  const dialog = document.getElementById("confirm-dialog");
  const isLeave = translateMessage(yesLabel) === t("leave");
  bindTranslation(document.getElementById("confirm-text"), () => {
    document.getElementById("confirm-text").textContent = translateMessage(message);
    document.getElementById("confirm-no").textContent = t(isLeave ? "stay" : "cancel");
    document.getElementById("confirm-yes").textContent = translateMessage(yesLabel);
  });
  return new Promise((resolve) => {
    const finish = (answer) => { dialog.close(); resolve(answer); };
    document.getElementById("confirm-yes").onclick = () => finish(true);
    document.getElementById("confirm-no").onclick = () => finish(false);
    dialog.oncancel = () => resolve(false);
    dialog.showModal();
  });
}

const DELETE_WHAT = new Set(["invoice", "guideline", "rule", "invoice_type", "field", "tip"]);

const translationBindings = new Map();
export function bindTranslation(node, render) {
  translationBindings.set(node, render);
  render();
  return node;
}
window.addEventListener("language-change", () => {
  for (const [node, render] of translationBindings) {
    if (node.isConnected === false) translationBindings.delete(node);
    else render();
  }
});

function sentenceList(key, lines) {
  if (!lines.length) return [];
  const title = el("p", { class: "small" });
  bindTranslation(title, () => { title.textContent = t(key); });
  return [title, el("ul", { class: "small" }, lines.map(impactLine))];
}

function impactLine(text) {
  const line = el("li");
  return bindTranslation(line, () => { line.textContent = deleteImpact(text); });
}

// Ask the server what deleting this item takes, show it, and delete only after an explicit yes.
// Resolves to "deleted", "switch-off" (blocked; staff chose to switch the item off) or null.
export async function confirmDelete(kind, id, { trigger } = {}) {
  const project = state.current;
  const query = new URLSearchParams({ kind, id });
  const impact = await api("GET", `/api/delete/impact?${query}`, undefined, project);
  const what = DELETE_WHAT.has(kind) ? t(`delete_${kind}`) : kind;
  const titleId = `delete-title-${Math.random().toString(36).slice(2)}`;
  const error = el("p", { class: "dialog-error", role: "alert" });
  const blocked = impact.blocked.length > 0;
  const heading = el("h2", { id: titleId, text: blocked ? t("delete_blocked", { what, name: impact.name }) : t("delete_question", { what, name: impact.name }) });
  const tick = el("input", { type: "checkbox" });
  const yes = el("button", { type: "button", class: "primary danger", text: t("delete") });
  const no = el("button", { type: "button", class: "ghost", text: blocked ? t("close") : t("cancel") });
  const switchOff = el("button", { type: "button", class: "primary", text: t("switch_off_instead") });
  const deleteAck = el("span");
  bindTranslation(deleteAck, () => { deleteAck.textContent = t("delete_ack", { what: DELETE_WHAT.has(kind) ? t(`delete_${kind}`) : kind }); });
  const hint = el("p", { class: "small muted" });
  bindTranslation(hint, () => { hint.textContent = t(blocked ? "switch_off_hint" : "delete_history"); });
  const body = blocked
    ? [el("ul", {}, impact.blocked.map(impactLine)),
      impact.offer_switch_off ? hint : ""]
    : [...sentenceList("also_removes", impact.also_deleted), ...sentenceList("this_stays", impact.kept),
      hint,
      impact.needs_checkbox ? el("label", { class: "delete-confirm" }, tick, deleteAck) : ""];
  const actions = el("div", { class: "row-end" }, no, blocked ? (impact.offer_switch_off ? switchOff : "") : yes);
  const dialog = el("dialog", { class: "wide delete-dialog", "aria-labelledby": titleId }, heading, ...body, error, actions);
  yes.disabled = impact.needs_checkbox;
  tick.onchange = () => { yes.disabled = !tick.checked; };
  const updateDeleteLanguage = () => {
    const translatedWhat = DELETE_WHAT.has(kind) ? t(`delete_${kind}`) : kind;
    heading.textContent = t(blocked ? "delete_blocked" : "delete_question", { what: translatedWhat, name: impact.name });
    yes.textContent = t("delete");
    no.textContent = t(blocked ? "close" : "cancel");
    switchOff.textContent = t("switch_off_instead");
  };
  bindTranslation(heading, updateDeleteLanguage);
  document.body.append(dialog);
  return new Promise((resolve) => {
    let answer = null;
    let busy = false;
    dialog.addEventListener("cancel", (event) => { if (busy) event.preventDefault(); });
    dialog.addEventListener("close", () => {
      dialog.remove();
      if (trigger?.isConnected) trigger.focus();
      resolve(answer);
    }, { once: true });
    no.onclick = () => dialog.close();
    switchOff.onclick = () => { answer = "switch-off"; dialog.close(); };
    yes.onclick = async () => {
      yes.disabled = no.disabled = busy = true;
      error.textContent = "";
      try {
        await api("POST", "/api/delete", { kind, id, expected: impact.expected, confirmed: impact.needs_checkbox ? tick.checked : false }, project);
        answer = "deleted";
        dialog.close();
      } catch (problem) {
        bindTranslation(error, () => { error.textContent = problem.translation ? problem.translation() : problem.message; });
        busy = no.disabled = false;
        yes.disabled = impact.needs_checkbox && !tick.checked;
      }
    };
    dialog.showModal();
    (blocked ? (impact.offer_switch_off ? switchOff : no) : (impact.needs_checkbox ? tick : no)).focus();
  });
}

export function hasUnsavedChanges() {
  return state.setupDirty || state.inboxBusy || state.reviewDirty || state.settingsDirty || state.exportDirty;
}

export async function confirmLeave() {
  if (state.inboxBusy) return false;
  if (state.settingsSaving) {
    notify(() => t("settings_saving"));
    return false;
  }
  if (hasUnsavedChanges()) return askConfirm(() => t("unsaved"));
  return true;
}

export function copiedRequest(project, invoice, value) {
  const key = `workspace.copied.${encodeURIComponent(project)}.${encodeURIComponent(invoice)}`;
  try {
    if (value !== undefined) localStorage.setItem(key, value === true ? "1" : value || "0");
    const stored = localStorage.getItem(key);
    return stored === "1" ? true : stored && stored !== "0" ? stored : false;
  } catch { return false; }
}

export function reconcileCopiedRequest(project, invoice) {
  const saved = copiedRequest(project, invoice.id);
  if (!saved) return;
  let before;
  try { before = JSON.parse(saved); } catch { before = {}; }
  if (invoice.result_error !== before.result_error || invoice.revision !== before.revision ||
      invoice.pending_recheck !== before.pending_recheck || invoice.has_result !== before.has_result) {
    copiedRequest(project, invoice.id, false);
  }
}

export function reconcileCopiedProposal(project, count, status) {
  const saved = copiedRequest(project, "proposal");
  if (!saved) return false;
  let before;
  try { before = JSON.parse(saved); } catch { return false; }
  if (count !== before.count || status !== before.status) {
    copiedRequest(project, "proposal", false);
    return false;
  }
  return true;
}

export async function copyProposalRequest(project, request) {
  const [proposals, detection] = await Promise.all([
    api("GET", "/api/proposals", undefined, project),
    api("GET", "/api/rule-detection/status", undefined, project),
  ]);
  if (state.current !== project) return;
  const count = proposals.rules.length + proposals.changes.length;
  if (await (typeof request === "function" ? request() : copyText(request, () => t("handoff_inbox")))) {
    copiedRequest(project, "proposal", JSON.stringify({ count, status: detection.status }));
    window.dispatchEvent(new CustomEvent("proposal-copied", { detail: { project } }));
  }
}

export async function copyText(text, message) {
  try {
    await navigator.clipboard.writeText(text);
    notify(message);
    return true;
  } catch {
    const value = el("textarea", { value: text, readOnly: true, "aria-label": t("text_to_copy"), rows: 6 });
    const copyTitle = el("h2", { id: "copy-dialog-title" });
    const instructions = el("p");
    const close = button(t("close"), () => dialog.close());
    bindTranslation(copyTitle, () => { copyTitle.textContent = t("copy_text"); close.textContent = t("close"); });
    bindTranslation(instructions, () => { instructions.textContent = t("handoff_manual_copy"); });
    bindTranslation(value, () => { value.setAttribute("aria-label", t("text_to_copy")); });
    const dialog = el("dialog", { class: "wide", "aria-labelledby": "copy-dialog-title" }, copyTitle, instructions, value, close);
    dialog.addEventListener("close", () => dialog.remove(), { once: true });
    document.body.append(dialog);
    dialog.showModal();
    value.focus();
    value.select();
    return false;
  }
}

export function button(text, onclick, style = "ghost") {
  return el("button", { type: "button", class: style, onclick, text });
}

export function radioGroup(name, label, choices, selected, onSelect) {
  return el("fieldset", { class: "choice-group" }, el("legend", { text: label }),
    choices.map(([value, text]) => el("label", {},
      el("input", { type: "radio", name, value, checked: selected === value, onchange: () => onSelect(value) }), text)));
}

export function promptButton(label, recipe, message = null) {
  const resolve = request => typeof request === "function" ? request() : request;
  return button(label, () => {
    const request = resolve(recipe);
    return message ? copyText(request, () => t(message)) : copyText(request, () => t("request_copied"));
  });
}

export async function uploadFiles(files, endpoint, project = state.current) {
  const results = [];
  for (const file of files) {
    try {
      const data = await readFileAsDataUrl(file);
      if (state.current !== project) throw Object.assign(new Error(t("project_changed")), { translation: () => t("project_changed") });
      const response = await api("POST", endpoint, { name: file.name, data }, project);
      results.push({ file, error: null, analysis: response.analysis, storedFile: response.file });
    } catch (error) { results.push({ file, error: error.translation || error.message }); }
  }
  return results;
}

export function uploadSummary(results, retry) {
  const failed = results.filter(result => result.error);
  const added = results.length - failed.length;
  const summary = el("p");
  bindTranslation(summary, () => { summary.textContent = t("upload_summary", { added, failed: failed.length }); });
  const panel = el("section", { class: "card upload-results", role: "status" },
    summary,
    el("ul", {}, results.map(result => {
      const item = el("li");
      return bindTranslation(item, () => { item.textContent = `${result.file.name} — ${result.error ? translateMessage(result.error) : result.analysis ? t(`document_${result.analysis}`) : t("added")}`; });
    })));
  if (failed.length) {
    const retryButton = button(t("retry_files"), async event => {
    event.currentTarget.disabled = true;
    await retry(failed.map(result => result.file));
    });
    bindTranslation(retryButton, () => { retryButton.textContent = t("retry_files"); });
    panel.append(retryButton);
  }
  const dismiss = button(t("dismiss"), () => panel.remove());
  bindTranslation(dismiss, () => { dismiss.textContent = t("dismiss"); });
  panel.append(dismiss);
  return panel;
}

// Detection jobs remain scoped to their project while the user navigates.
const detectionJobs = new Map();
const detectionPending = new Set();

function announceDetection(project, result) {
  detectionJobs.set(project, result);
  window.dispatchEvent(new CustomEvent("rule-detection", { detail: { project, ...result } }));
}

export async function refreshRuleDetection(project) {
  if (!project || state.current !== project) return;
  try {
    const result = await api("GET", "/api/rule-detection/status", undefined, project);
    announceDetection(project, result);
    if (result.status === "running" && !detectionPending.has(project)) {
      detectionPending.add(project);
      setTimeout(async () => {
        detectionPending.delete(project);
        if (state.current === project) await refreshRuleDetection(project);
      }, 3000);
    }
  } catch (error) {
    if (state.current === project) announceDetection(project, { status: "failed", message: error.message });
  }
}

export async function startRuleDetection(project) {
  if (!project || state.current !== project) return;
  try {
    const result = await api("POST", "/api/rule-detection/start", {}, project);
    announceDetection(project, result);
    await refreshRuleDetection(project);
  } catch (error) {
    if (state.current === project) {
      await refreshRuleDetection(project);
      if (detectionJobs.get(project)?.status !== "running")
        announceDetection(project, { status: "failed", message: error.message });
    }
  }
}

export async function dismissRuleDetectionFailure(project) {
  if (!project || state.current !== project) return;
  try {
    const result = await api("POST", "/api/rule-detection/dismiss", {}, project);
    if (state.current === project) announceDetection(project, result);
  } catch (error) {
    if (state.current === project) announceDetection(project, { status: "failed", message: error.message });
  }
}

export function spreadsheetLiteral(value) {
  if (typeof value !== "string") return value ?? "";
  if (/^-\d+(?:[.,]\d+)?%?$/.test(value)) return value;
  return /^[\t\r\n]/u.test(value) || /^[\s\u200b]*[=+\-@＝＋－＠]/u.test(value) ? "'" + value : value;
}

export function clipboardTable(data, headings) {
  const cell = value => {
    const text = String(spreadsheetLiteral(value));
    return /[\t\r\n"]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
  };
  return [...(headings ? [data.headers] : []), ...data.rows]
    .map(row => row.map(cell).join("\t"))
    .join("\r\n") + "\r\n";
}
