import {
  api, askConfirm, bindTranslation, button, clone, compareLabels, confirmDelete, confirmLeave, copyProposalRequest, dismissRuleDetectionFailure, el, notify, promptButton, radioGroup, state, uploadFiles, uploadSummary, when, startRuleDetection, refreshRuleDetection
} from "./workspace.js";
import { serverError, t, translateMessage } from "./i18n.js";

const CHECK_METHODS = ["visual", "required", "date_in_period", "range", "enum", "regex"];
const FIELD_KINDS = ["text", "amount", "date"];

// The export column each field of a type fills, the same way the server reads it.
function exportKeys(typeId) {
  const known = new Set((state.config.export_keys || []).map(k => k.key));
  const defaults = state.config.default_export_keys || {};
  const fields = state.draft.fields.filter(f => f.type_id === typeId);
  const explicit = new Set(fields.filter(f => known.has(f.export_key)).map(f => f.export_key));
  return new Map(fields.map(f => {
    if (known.has(f.export_key)) return [f.id, f.export_key];
    if (f.export_key === "") return [f.id, ""];
    const key = Object.hasOwn(defaults, f.name) ? defaults[f.name] : undefined;
    return [f.id, key && !explicit.has(key) ? key : ""];
  }));
}

function exportKeyLabel(key) {
  return (state.config.export_keys || []).find(k => k.key === key)?.label || key;
}

// ---------- setup ----------
let loadedProject = null;
let setupRequest = 0;
const inboxErrors = new Map();
const openSetupItems = new Set();
let guidelineUploadResults = null;
let pendingDetectionRefresh = null;
let detectionRefreshRunning = false;
let detectionStatus = null;

function setupNotice(text, failed = false, unapplied = []) {
  const notice = document.getElementById("setup-notice");
  const message = el("span");
  bindTranslation(message, () => { message.textContent = translateMessage(text); });
  notice.replaceChildren(message);
  if (unapplied.length) {
    const summary = el("summary");
    bindTranslation(summary, () => { summary.textContent = t("setup_unapplied_edits"); });
    notice.append(el("details", {}, summary,
      ...unapplied.map(({ expected, edits }) => el("div", {}, el("b", { text: expected.name || expected.target_name || expected.id }),
        el("ul", {}, Object.entries(edits).map(([key, value]) => el("li", { text: `${key}: ${changeText(value)}` })))))));
  }
  notice.classList.toggle("error", failed);
  notice.hidden = !translateMessage(text);
}

export function clearSetup() {
  setupRequest++;
  inboxErrors.clear();
  openSetupItems.clear();
  guidelineUploadResults = null;
  setupNotice("");
  document.getElementById("rule-detection-status")?.remove();
  loadedProject = null;
  pendingDetectionRefresh = null;
  detectionStatus = null;
  state.draft = null;
  state.editRule = null;
  document.getElementById("inbox-count").textContent = "";
  document.querySelector('[data-sub="inbox"]').hidden = true;
  document.getElementById("setup-body").replaceChildren();
  for (const tab of document.querySelectorAll("[data-sub]")) tab.removeAttribute("aria-current");
}

export async function loadSetup() {
  clearSetup();
  const request = setupRequest;
  const project = state.current;
  const body = document.getElementById("setup-body");
  const loading = el("p");
  bindTranslation(loading, () => { loading.textContent = t("setup_loading"); });
  body.replaceChildren(loading);
  try {
    const config = await api("GET", "/api/config?inbox=1", undefined, project);
    if (request !== setupRequest || state.tab !== "setup") return;
    loadedProject = project;
    state.config = config;
    state.draft = clone(config);
    state.setupDirty = false;
    state.setupSub ??= pendingCount() ? "inbox" : "rules";
    renderSetup();
    void refreshRuleDetection(project);
  } catch (error) {
    if (request !== setupRequest || state.tab !== "setup") return;
    const message = el("p");
    const retry = button("", () => loadSetup().catch(err => notify(() => err.translation ? err.translation() : err.message, true)));
    bindTranslation(message, () => { message.textContent = t("setup_load_failed"); });
    bindTranslation(retry, () => { retry.textContent = t("setup_retry"); });
    body.replaceChildren(message, retry);
    throw error;
  }
}

function pendingCount() {
  return state.config.rules.filter(rule => rule.status === "proposed").length + state.config.pending_changes.length;
}

function markDirty() {
  state.setupDirty = true;
  const flag = document.getElementById("dirty-flag");
  if (flag) {
    flag.textContent = t("setup_unsaved");
    for (const action of flag.parentElement.querySelectorAll("button")) action.disabled = false;
  }
}

function bind(object, key, input, onChange = markDirty) {
  input.addEventListener(input.type === "checkbox" ? "change" : "input", () => {
    object[key] = input.type === "checkbox" ? input.checked : input.value;
    onChange?.();
  });
  return input;
}

function typeOptions(withAll) {
  const option = el("option", { value: "" });
  bindTranslation(option, () => { option.textContent = t("export_all_types"); });
  return [withAll ? option : null,
    ...state.draft.invoice_types.map((t) => el("option", { value: t.id, text: t.name }))];
}

function focusRuleRow(ruleId) {
  const opener = document.querySelector(`[data-edit-rule="${CSS.escape(ruleId)}"]`);
  if (!opener) {
    document.querySelector(`[data-sub="${CSS.escape(state.setupSub)}"]`)?.focus();
    return;
  }
  const disclosure = opener.closest("details");
  if (disclosure) disclosure.open = true;
  opener.focus();
}

function saveBar(part, rule = null) {
  const project = loadedProject;
  const draft = state.draft;
  const actions = el("div", { class: rule ? "action-row rule-save-actions" : "savebar setup-savebar" },
    el("span", { id: "dirty-flag", class: "dirty", role: "status" }),
    button("", async () => {
      if (draft !== state.draft) return;
      if (!(await confirmLeave()) || draft !== state.draft) return;
      state.draft = clone(state.config);
      state.editRule = null;
      state.setupDirty = false;
      renderSetup();
      if (rule) focusRuleRow(rule.id);
    }),
    button("", async event => {
      if (draft !== state.draft || project !== state.current) return;
      const save = event.currentTarget;
      const panel = save.closest("#panel-setup");
      panel.inert = true;
      try {
        const { changes } = await api("PUT", `/api/config/${part}`, { value: draft[part], expected: state.config[part] }, project);
        if (draft !== state.draft || state.tab !== "setup") return;
        state.setupDirty = false;
        notify(() => changes ? t("setup_saved") : t("setup_unchanged"));
        await loadSetup();
        if (rule && state.tab === "setup" && loadedProject === project) {
          panel.inert = false;
          focusRuleRow(rule.id);
        }
      } catch (error) { notify(() => error.translation ? error.translation() : error.message, true); }
      finally { panel.inert = false; }
    }, "primary"));
  const flag = actions.querySelector("#dirty-flag");
  const [discard, save] = actions.querySelectorAll("button");
  bindTranslation(flag, () => { flag.textContent = state.setupDirty ? t("setup_unsaved") : ""; });
  bindTranslation(discard, () => { discard.textContent = rule && !state.setupDirty ? t("setup_done") : t("setup_discard"); });
  bindTranslation(save, () => { save.textContent = t("setup_save"); });
  for (const action of actions.querySelectorAll("button")) action.disabled = !state.setupDirty;
  if (!rule) return actions;
  actions.querySelector("button").disabled = false;
  const heading = el("h3", { tabindex: "-1" });
  bindTranslation(heading, () => { heading.textContent = t("setup_edit_rule"); });
  return el("div", { class: "savebar setup-savebar rule-editor-header" }, heading, actions);
}

export function renderSetup() {
  if (!state.draft || loadedProject !== state.current) return;
  if (!state.setupDirty && pendingDetectionRefresh === loadedProject) {
    queueMicrotask(() => reconcileDetection());
  }
  const count = pendingCount();
  renderDetectionStatus();
  const inboxTab = document.querySelector('[data-sub="inbox"]');
  inboxTab.hidden = count === 0 && state.setupSub !== "inbox";
  for (const tab of document.querySelectorAll("[data-sub]")) {
    if (tab.dataset.sub === state.setupSub) tab.setAttribute("aria-current", "page");
    else tab.removeAttribute("aria-current");
  }
  document.getElementById("inbox-count").textContent = `(${count})`;
  const views = { inbox: inboxView, rules: rulesView, types: typesView,
    fields: fieldsView, learnings: learningsView, project: projectView };
  const editing = state.editRule && state.draft.rules.find(rule => rule.id === state.editRule);
  document.getElementById("setup-body").replaceChildren(editing ? ruleEditor(editing) : views[state.setupSub]());
}

function filterBar() {
  const type = el("select", { onchange: e => {
    for (const item of document.querySelectorAll("#setup-body details[data-remember-key]")) {
      if (item.open) openSetupItems.add(item.dataset.rememberKey);
      else openSetupItems.delete(item.dataset.rememberKey);
    }
    state.typeFilter = e.target.value;
    renderSetup();
    document.querySelector('#setup-body .setup-type-filter')?.focus();
  } }, typeOptions(true));
  type.classList.add("setup-type-filter");
  const label = el("span");
  bindTranslation(label, () => { label.textContent = t("export_invoice_type"); });
  bindTranslation(type, () => {
    type.setAttribute("aria-label", t("export_invoice_type"));
    type.options[0].textContent = t("export_all_types");
  });
  type.value = state.typeFilter;
  return el("label", {}, label, " ", type);
}

function guidelinesView() {
  const project = loadedProject;
  const files = state.config.guidelines || [];
  const notes = (state.config.project.notes || "").trim();
  async function addGuidelines(selected, previous = []) {
    const results = await uploadFiles(selected, "/api/guidelines/upload", project);
    if (!results.length || project !== loadedProject || state.tab !== "setup") return;
    const section = document.querySelector("#setup-body .guidelines");
    if (results.some(result => !result.error)) {
      try {
        const config = await api("GET", "/api/config", undefined, project);
        if (project !== loadedProject || state.tab !== "setup") return;
        state.config.guidelines = config.guidelines;
        section?.replaceWith(guidelinesView());
        renderDetectionStatus();
      } catch (error) { notify(() => error.translation ? error.translation() : error.message, true); }
    }
    if (results.some(result => result.analysis === "analyzed")) await startRuleDetection(project);
    else if (results.some(result => !result.error)) await refreshRuleDetection(project);
    const allResults = [...previous, ...results];
    guidelineUploadResults = uploadSummary(allResults,
      failed => addGuidelines(failed, allResults.filter(result => !result.error)));
    guidelineUploadResults.addEventListener("click", event => {
      if (!guidelineUploadResults.isConnected) guidelineUploadResults = null;
    });
    document.querySelector("#setup-body .guideline-upload-results")?.replaceChildren(guidelineUploadResults);
  }
  const picker = el("input", { type: "file", accept: ".pdf,.txt,.md", multiple: true, hidden: true,
    onchange: async e => {
      try {
        await addGuidelines(picker.files);
      } catch (error) { notify(() => error.translation ? error.translation() : error.message, true); }
      finally { picker.value = ""; }
    } });
  const heading = el("h3");
  const privacy = el("p", { class: "muted small" });
  const empty = el("p", { class: "muted" });
  const add = button(t("setup_guidelines_add"), () => picker.click());
  const drop = el("div", { class: "project-document-drop" }, picker, add);
  const dropHint = el("p", { class: "small muted" });
  bindTranslation(dropHint, () => { dropHint.textContent = t("project_documents_hint"); });
  drop.append(dropHint);
  drop.addEventListener("dragover", event => { event.preventDefault(); drop.classList.add("drag-over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("drag-over"));
  drop.addEventListener("drop", event => {
    event.preventDefault();
    drop.classList.remove("drag-over");
    void addGuidelines(event.dataTransfer.files).catch(error => notify(() => error.translation ? error.translation() : error.message, true));
  });
  const copy = files.length || notes ? button(t("setup_guidelines_copy"), () => copyProposalRequest(project, t("chat_propose_rules", { project })).catch(error => notify(() => error.translation ? error.translation() : error.message, true))) : null;
  bindTranslation(heading, () => { heading.textContent = t("setup_guidelines_title"); });
  bindTranslation(privacy, () => { privacy.textContent = t("setup_guidelines_privacy"); });
  bindTranslation(empty, () => { empty.textContent = state.config.rules.length ? t("setup_guidelines_existing") : t("setup_guidelines_add_source"); });
  bindTranslation(add, () => { add.textContent = t("setup_guidelines_add"); });
  if (copy) bindTranslation(copy, () => { copy.textContent = t("setup_guidelines_copy"); });
  return el("section", { class: "guidelines" },
    heading,
    privacy,
    el("div", { class: "guideline-upload-results" }, guidelineUploadResults),
    files.length ? el("ul", { class: "guideline-files" }, files.map(name => el("li", {}, el("span", { text: name }), deleteButton("guideline", name, name)))) :
      empty,
    drop, el("div", { class: "action-row" }, copy));
}

function renderDetectionStatus() {
  if (!detectionStatus || !loadedProject || state.tab !== "setup") return;
  const { status, message, excluded_files: excludedFiles = [], pending_files: pendingFiles = [], uninspected_files: uninspectedFiles = [] } = detectionStatus;
  const count = pendingCount();
  let box = document.getElementById("rule-detection-status");
  // A completed run's count is historical. Inbox state is the live source of
  // what still needs review, including proposals added through other paths.
  if ((status === "completed" && !count && !excludedFiles.length && !pendingFiles.length && !uninspectedFiles.length) ||
      (status !== "idle" && status !== "completed" && !message && !excludedFiles.length && !pendingFiles.length && !uninspectedFiles.length)) {
    box?.remove();
    return;
  }
  if (!box) {
    box = el("div", { id: "rule-detection-status", class: "setup-notice", role: "status", "aria-live": "polite" });
    document.getElementById("setup-notice").after(box);
  }
  box.classList.toggle("error", status === "failed");
  const translatedText = (tag, render) => {
    const node = el(tag);
    return bindTranslation(node, () => { node.textContent = render(); });
  };
  const translatedButton = (render, action) => {
    const node = button(render(), action);
    return bindTranslation(node, () => { node.textContent = render(); });
  };
  if (status === "idle") {
    const hasGuidelines = (state.config.guidelines || []).length > 0;
    box.replaceChildren(translatedText("p", () => hasGuidelines
      ? t("setup_detection_check_help") : t("setup_detection_add_help")));
    if (hasGuidelines) {
      const project = loadedProject;
      const start = translatedButton(() => t("setup_detection_check"), async () => {
        if (project !== loadedProject || project !== state.current || state.tab !== "setup") return;
        start.disabled = true;
        await startRuleDetection(project);
      });
      box.append(start);
    } else {
      box.append(translatedButton(() => t("setup_detection_add"), () => document.querySelector('[data-sub="project"]')?.click()));
    }
  } else if (status === "completed") {
    box.replaceChildren();
    if (count) box.append(translatedText("p", () => t("setup_detection_pending", { count })),
      translatedButton(() => t("setup_detection_inbox"), () => document.querySelector('[data-sub="inbox"]')?.click()));
  } else {
    box.replaceChildren(translatedText("p", () => serverError(message)));
    if (status === "failed") {
      const project = loadedProject;
      box.append(translatedButton(() => t("setup_detection_retry"), () => startRuleDetection(project)),
        translatedButton(() => t("setup_detection_dismiss"), () => dismissRuleDetectionFailure(project)));
    }
  }
  if (excludedFiles.length) box.append(translatedText("p", () => t(status === "completed" ? "detection_incomplete" : "detection_excluded")),
    el("ul", {}, excludedFiles.map(name => el("li", { text: name }))));
  if (pendingFiles.length) {
    const project = loadedProject;
    box.append(translatedText("p", () => t("detection_not_yet_analyzed")),
      el("ul", {}, pendingFiles.map(name => el("li", { text: name }))),
      translatedButton(() => t("setup_detection_check"), () => startRuleDetection(project)));
  }
  if (uninspectedFiles.length) box.append(translatedText("p", () => t("detection_status_unverified")),
    el("ul", {}, uninspectedFiles.map(name => el("li", { text: name }))));
}

window.addEventListener("rule-detection", async event => {
  const { project, status } = event.detail;
  if (project !== loadedProject || state.tab !== "setup") return;
  detectionStatus = event.detail;
  renderDetectionStatus();
  if (status === "completed") {
    pendingDetectionRefresh = project;
    await reconcileDetection();
  }
});

async function reconcileDetection() {
  const project = pendingDetectionRefresh;
  if (!project || detectionRefreshRunning || project !== loadedProject || state.tab !== "setup" || state.setupDirty || state.inboxBusy || state.editRule) return;
  detectionRefreshRunning = true;
  try {
    const config = await api("GET", "/api/config?inbox=1", undefined, project);
    if (project !== loadedProject || state.tab !== "setup" || state.setupDirty || state.inboxBusy || state.editRule) return;
    pendingDetectionRefresh = null;
    state.config.rules = config.rules;
    state.config.pending_changes = config.pending_changes;
    state.draft.rules = clone(config.rules);
    state.draft.pending_changes = clone(config.pending_changes);
    renderDetectionStatus();
    if (state.setupSub === "inbox" && !state.editRule) {
      const active = document.activeElement;
      const body = document.getElementById("setup-body");
      const focusWasInside = body.contains(active);
      const focusName = focusWasInside ? active.getAttribute("aria-label") : null;
      const selectionStart = focusWasInside && typeof active.selectionStart === "number" ? active.selectionStart : null;
      const selectionEnd = selectionStart === null ? null : active.selectionEnd;
      renderSetup();
      if (focusWasInside) {
        const match = focusName && [...body.querySelectorAll("[aria-label]")].find(node => node.getAttribute("aria-label") === focusName);
        const target = match || document.querySelector('[data-sub="inbox"]');
        target?.focus({ preventScroll: true });
        if (selectionStart !== null && match?.setSelectionRange) match.setSelectionRange(selectionStart, selectionEnd);
      }
    } else {
      document.querySelector('[data-sub="inbox"]').hidden = !pendingCount();
      document.getElementById("inbox-count").textContent = `(${pendingCount()})`;
    }
  } catch (error) {
    if (project === loadedProject) notify(() => error.translation ? error.translation() : error.message, true);
  } finally {
    detectionRefreshRunning = false;
    if (pendingDetectionRefresh && pendingDetectionRefresh !== project && pendingDetectionRefresh === loadedProject)
      queueMicrotask(() => reconcileDetection());
  }
}

function ruleInputs(rule, onChange, inbox = false) {
  const label = (key, control) => {
    const text = el("span");
    bindTranslation(text, () => { text.textContent = t(key); });
    return el("label", {}, text, control);
  };
  const input = (key, control) => {
    control.dataset.ruleKey = key;
    return bind(rule, key, control, onChange);
  };
  const translated = key => {
    const node = el("span");
    bindTranslation(node, () => { node.textContent = t(key); });
    return node;
  };
  const checkLabel = value => CHECK_METHODS.includes(value) ? t(`setup_check_method_${value}`) : (value || t("setup_check_method_visual"));
  const translatedOption = (value, key, attributes = {}) => {
    const option = el("option", { value, ...attributes });
    bindTranslation(option, () => { option.textContent = t(key); });
    return option;
  };
  function checkSettings() {
    const check = input("check", el("select", {}, CHECK_METHODS.map(value => {
      const option = el("option", { value });
      bindTranslation(option, () => { option.textContent = checkLabel(value); });
      return option;
    })));
    check.value = rule.check;
    const severity = radioGroup(`rule-severity-${rule.id}`, t("setup_check_if_fails"),
      [["error", t("setup_check_error")], ["warning", t("setup_check_warning")]], rule.severity || "error", value => {
      rule.severity = value;
      onChange?.();
    });
    bindTranslation(severity, () => {
      severity.querySelector("legend").textContent = t("setup_check_if_fails");
      severity.querySelectorAll("label").forEach((node, index) => {
        node.lastChild.textContent = t(index ? "setup_check_warning" : "setup_check_error");
      });
    });
    const types = el("fieldset", { class: "rule-type-scope" }, el("legend", {}, translated("setup_check_types")));
    const currentTypes = () => rule.type_ids?.length ? rule.type_ids : [rule.type_id];
    const all = el("input", { type: "checkbox", checked: currentTypes().includes("ALL") });
    const selections = state.draft.invoice_types.map(item => {
      const checkbox = el("input", { type: "checkbox", value: item.id, checked: currentTypes().includes(item.id) });
      return { item, checkbox };
    });
    function updateScope() {
      const selected = selections.filter(row => row.checkbox.checked).map(row => row.item.id);
      rule.type_ids = all.checked ? ["ALL"] : selected;
      rule.type_id = rule.type_ids[0] || "";
      selections.forEach(row => { row.checkbox.disabled = all.checked; });
      rule.field = "";
      showCheckFields();
      onChange?.();
    }
    all.addEventListener("change", updateScope);
    for (const row of selections) row.checkbox.addEventListener("change", updateScope);
    selections.forEach(row => { row.checkbox.disabled = all.checked; });
    types.append(el("label", { class: "inline-control" }, all, translated("setup_check_every_type")),
      ...selections.map(row => el("label", { class: "inline-control" }, row.checkbox, row.item.name)));
    const fields = el("div", { class: "grid2" });
    function showCheckFields() {
      fields.replaceChildren();
      fields.hidden = rule.check === "visual";
      if (fields.hidden) return;
      const targets = currentTypes().includes("ALL") ? state.draft.invoice_types.map(t => t.id) : currentTypes();
      const fieldsFor = typeId => {
        const own = state.draft.fields.filter(field => field.type_id === typeId);
        return [...own, ...(state.config.standard_fields || []).filter(field => !own.some(item => item.name === field.name))];
      };
      const candidates = targets.length ? fieldsFor(targets[0]) : [];
      const options = candidates.filter(field => targets.every(typeId =>
        fieldsFor(typeId).some(other => other.name === field.name)));
      const field = input("field", el("select", { required: true }, translatedOption("", "setup_check_choose_field", { "data-placeholder": true }),
        options.map(f => el("option", { value: f.name, text: `${f.label} (${f.name})` }))));
      field.value = rule.field || "";
      fields.append(label("setup_check_field", field));
      const valueKey = { range: "setup_check_range", enum: "setup_check_allowed", regex: "setup_check_pattern" }[rule.check];
      if (valueKey) fields.append(label(valueKey, input("value", el("input", { value: rule.value || "" }))));
      if (rule.check === "range") fields.append(label("setup_check_currency", input("currency",
        el("input", { value: rule.currency || "", maxlength: 3, placeholder: "EUR" }))));
    }
    check.addEventListener("change", () => {
      showCheckFields();
      if (inbox) settings.querySelector("summary").textContent = t("setup_check_summary", { method: checkLabel(rule.check) });
    });
    showCheckFields();
    const documentScope = input("document_scope", el("select", {},
      translatedOption("bundle", "setup_check_bundle"),
      translatedOption("supplier_invoice", "setup_check_supplier")));
    documentScope.value = rule.document_scope || "bundle";
    return el("div", { class: "rule-check-settings" },
      types, el("div", { class: "grid2" }, label("setup_check_method", check), severity,
        label("setup_check_apply_to", documentScope)),
      fields, el("label", { class: "inline-control" }, input("enabled", el("input", { type: "checkbox", checked: rule.enabled !== false })), translated("setup_check_enabled")));
  }
  const settings = inbox ? el("details", { class: "rule-check-disclosure" }, el("summary")) : checkSettings();
  if (inbox) bindTranslation(settings.querySelector("summary"), () => {
    settings.querySelector("summary").textContent = t("setup_check_summary", { method: checkLabel(rule.check) });
  });
  if (inbox) settings.addEventListener("toggle", () => {
    if (settings.open && settings.childElementCount === 1) settings.append(checkSettings());
  });
  return el("div", { class: "card rule-inputs" },
    label("setup_rule_name", input("name", el("input", { required: true, value: rule.name || "" }))),
    label("setup_rule_requirement", input("description", el("textarea", { value: rule.description || "" }))),
    label("setup_rule_where", input("hint", el("textarea", { value: rule.hint || "" }))),
    label("setup_rule_source_input", input("source", el("input", { value: rule.source || "" }))), settings);
}

function ruleEditor(rule) {
  const bar = saveBar("rules", rule);
  const original = state.config.rules.find(saved => saved.id === rule.id);
  const inputs = ["name", "description", "hint", "type_id", "type_ids", "document_scope", "currency", "check", "severity", "field", "value", "source", "enabled"];
  const value = (entry, key) => key === "enabled" ? entry.enabled !== false : String(entry[key] ?? "");
  function updateActions() {
    state.setupDirty = inputs.some(key => value(rule, key) !== value(original, key));
    bar.querySelector(".dirty").textContent = state.setupDirty ? t("setup_unsaved") : "";
    bar.querySelector("button").textContent = state.setupDirty ? t("setup_discard") : t("setup_done");
    bar.querySelector(".primary").disabled = !state.setupDirty;
    if (!state.setupDirty && pendingDetectionRefresh === loadedProject) queueMicrotask(() => reconcileDetection());
  }
  return el("div", {}, bar, ruleInputs(rule, updateActions));
}

function typeName(type) {
  if (type === "ALL") return t("setup_check_every_type");
  return state.draft.invoice_types.find(t => t.id === type)?.name || type;
}

function matchesType(type) {
  return !state.typeFilter || type === state.typeFilter || type === "ALL" || (Array.isArray(type) && (type.includes("ALL") || type.includes(state.typeFilter)));
}
function ruleScope(rule) { return rule.type_ids?.length ? rule.type_ids : rule.type_id; }
function ruleScopeName(rule) { const scope = ruleScope(rule); return Array.isArray(scope) ? scope.map(typeName).join(", ") : typeName(scope); }

function entryPart(kind) { return kind === "rule" ? "rules" : "pending_changes"; }
function entryKey(kind, id) { return `${kind}/${id}`; }

function inboxDirty() {
  return ["rules", "pending_changes"].some(part => JSON.stringify(state.draft[part]) !== JSON.stringify(state.config[part]));
}

function inboxEdited() {
  state.setupDirty = inboxDirty();
  if (!state.setupDirty && pendingDetectionRefresh === loadedProject) queueMicrotask(() => reconcileDetection());
}

function replaceEntry(part, id, item) {
  for (const config of [state.config, state.draft]) {
    const index = config[part].findIndex(row => row.id === id);
    if (index >= 0) config[part].splice(index, 1, ...(item ? [clone(item)] : []));
  }
}

function decisionApplied(kind, item) {
  const part = entryPart(kind);
  if (kind === "rule") { replaceEntry(part, item.id, item); return; }
  replaceEntry(part, item.id, null);
  if (item.status !== "approved") return;
  if (item.kind === "project") {
    for (const [key, value] of Object.entries(item.reviewed_after || item.after)) {
      if (JSON.stringify(state.draft.project[key]) === JSON.stringify(state.config.project[key])) state.draft.project[key] = value;
      state.config.project[key] = value;
    }
    return;
  }
  const targetPart = { field: "fields", invoice_type: "invoice_types", rule: "rules" }[item.kind];
  const saved = state.config[targetPart].find(row => row.id === item.target);
  const draft = state.draft[targetPart].find(row => row.id === item.target);
  if (!saved || !draft) return;
  for (const [key, value] of Object.entries(item.reviewed_after || item.after)) {
    if (JSON.stringify(draft[key]) === JSON.stringify(saved[key])) draft[key] = value;
    saved[key] = value;
  }
}

function decisionRequest(kind, item, approve) {
  const expected = state.config[entryPart(kind)].find(original => original.id === item.id);
  const edits = {};
  if (approve) {
    const original = kind === "rule" ? expected : expected.after;
    const proposed = kind === "rule" ? item : item.after;
    for (const [key, value] of Object.entries(proposed)) {
      if (JSON.stringify(value) === JSON.stringify(original[key])) continue;
      const typed = kind === "change" && original[key] !== null && ["object", "number"].includes(typeof original[key]);
      if (typed && typeof value === "string") {
        try { edits[key] = JSON.parse(value); }
        catch {
          const translation = () => t("setup_invalid_value", { key, name: item.target_name || item.name });
          throw Object.assign(new Error(translation()), { translation });
        }
      } else edits[key] = value;
    }
  }
  return { kind, expected, edits };
}

function validateInboxRows(entries) {
  for (const { kind, item } of entries) {
    const key = entryKey(kind, item.id);
    const row = document.querySelector(`[data-inbox-key="${CSS.escape(key)}"]`);
    if (!row) return false;
    const original = state.config[entryPart(kind)].find(saved => saved.id === item.id);
    if (kind === "rule") {
      if (item.name !== original.name && !item.name?.trim()) {
        const name = row.querySelector('[data-rule-key="name"]');
        name.focus();
        setupNotice(() => t("setup_rule_name_required"), true);
        return false;
      }
      if (["check", "type_id", "field"].some(k => item[k] !== original[k]) && item.check !== "visual" && !item.field) {
        const settings = row.querySelector(".rule-check-disclosure");
        settings.open = true;
        settings.dispatchEvent(new Event("toggle"));
        const field = settings.querySelector('[data-rule-key="field"]');
        field.focus();
        field.reportValidity();
        setupNotice(() => t("setup_rule_field_required"), true);
        return false;
      }
    } else {
      const invalid = row.querySelector("input:invalid, textarea:invalid, select:invalid");
      if (invalid) { invalid.focus(); invalid.reportValidity(); return false; }
    }
  }
  return true;
}

async function decideInbox(entries, approve, batch, trigger) {
  const project = loadedProject;
  const draft = state.draft;
  if (state.inboxBusy || !trigger.isConnected || project !== state.current || state.tab !== "setup") return;
  const list = document.querySelector(".setup-list");
  const index = [...list.children].indexOf(trigger.closest("article"));
  if (approve && !validateInboxRows(entries)) return;
  if (batch) {
    const rules = entries.filter(entry => entry.kind === "rule").length;
    const changes = entries.length - rules;
    const scope = state.typeFilter ? t("setup_inbox_scope_type", { type: typeName(state.typeFilter) }) : t("setup_inbox_scope_all");
    if (!(await askConfirm(t("setup_inbox_confirm_prompt", { rules, changes, scope }), t("setup_inbox_confirm_all", { count: entries.length })))) return;
  }
  if (draft !== state.draft || !trigger.isConnected || state.inboxBusy) return;
  const panel = document.getElementById("panel-setup");
  state.inboxBusy = true;
  panel.inert = true;
  try {
    const items = entries.map(({ kind, item }) => decisionRequest(kind, item, approve));
    const { results } = await api("POST", "/api/inbox/decide", { approve, items }, project);
    if (draft !== state.draft || project !== loadedProject) return;
    const errors = [];
    const unapplied = [];
    for (const [position, result] of results.entries()) {
      const key = entryKey(result.kind, result.id);
      inboxErrors.delete(key);
      if (result.error) {
        errors.push(result);
        if (result.current?.status === (result.kind === "rule" ? "proposed" : "pending")) inboxErrors.set(key, result);
        else {
          if (Object.keys(items[position].edits).length) unapplied.push(items[position]);
          if (result.current) decisionApplied(result.kind, result.current);
          else replaceEntry(entryPart(result.kind), result.id, null);
        }
      } else decisionApplied(result.kind, result.item);
    }
    const done = results.length - errors.length;
    const noticeText = () => {
      const single = entries[0].kind === "rule" ? (approve ? t("setup_rule_confirmed_notice") : t("setup_rule_rejected_notice")) :
        (approve ? t("setup_change_approved_notice") : t("setup_change_rejected_notice"));
      const message = batch ? t("setup_inbox_confirmed_count", { done, total: entries.length }) : done ? single : "";
      const first = errors[0];
      const failure = first ? `${errors.length > 1 ? `${t("setup_inbox_attention_count", { count: errors.length })} ` : ""}${first.current?.name || first.current?.target_name || first.id}: ${serverError(first.error)}` : "";
      return [message, failure].filter(Boolean).join(" ");
    };
    inboxEdited();
    renderSetup();
    panel.inert = false;
    const rows = document.querySelectorAll(".setup-item-heading");
    (rows[Math.min(Math.max(0, index), rows.length - 1)] || document.querySelector(`[data-sub="${state.setupSub}"]`)).focus({ preventScroll: true });
    setupNotice(noticeText, Boolean(errors.length), unapplied);
  } catch (error) { setupNotice(() => error.translation ? error.translation() : error.message, true); }
  finally {
    panel.inert = false;
    state.inboxBusy = false;
    if (!state.setupDirty && pendingDetectionRefresh === loadedProject) queueMicrotask(() => reconcileDetection());
  }
}

function decisionButtons(item, kind) {
  const decide = (approve, e) => decideInbox([{ kind, item }], approve, false, e.currentTarget);
  const original = kind === "rule" && state.config.rules.find(rule => rule.id === item.id);
  const reject = button("", e => decide(false, e));
  const approve = button("", e => decide(true, e), "primary");
  bindTranslation(reject, () => { reject.textContent = t("setup_reject"); });
  bindTranslation(approve, () => { approve.textContent = t(kind === "rule" ? "setup_confirm" : "setup_approve"); });
  return el("div", { class: "action-row", role: "group", "aria-label": item.name || item.target_name || item.id },
    original ? deleteButton("rule", original, original.name || original.id) : null, reject, approve);
}

const PART_OF = { rule: "rules", invoice_type: "invoice_types", field: "fields", tip: "learnings" };
const IN_USE_KEY = { rules: "enabled", invoice_types: "enabled", fields: "enabled", learnings: "active" };

function isOff(part, item) { return item[IN_USE_KEY[part]] === false; }

// Off items go to the end of their list, keeping their order otherwise.
function onFirst(part, items) {
  return [...items.filter(item => !isOff(part, item)), ...items.filter(item => isOff(part, item))];
}

function setupIdle() {
  if (!state.setupDirty) return true;
  notify(() => t("setup_save_first"), true);
  return false;
}

// Switch one item on or off and save it straight away, like ticking "In use" and saving.
async function saveInUse(part, id, inUse, trigger) {
  const project = loadedProject;
  if (!setupIdle() || project !== state.current) return;
  const value = clone(state.config[part]);
  const item = value.find(entry => entry.id === id);
  if (!item) return;
  item[IN_USE_KEY[part]] = inUse;
  if (trigger) trigger.disabled = true;
  try {
    await api("PUT", `/api/config/${part}`, { value, expected: state.config[part] }, project);
    notify(() => t(inUse ? "setup_switched_on" : "setup_switched_off"));
    await loadSetup();
  } catch (error) {
    notify(() => error.translation ? error.translation() : error.message, true);
    if (trigger?.isConnected) trigger.disabled = false;
  }
}

function deleteButton(kind, item, label, text = null) {
  const project = loadedProject;
  const control = el("button", { type: "button", class: "ghost delete-item", "aria-haspopup": "dialog",
    onclick: async event => {
      const trigger = event.currentTarget;
      if (!setupIdle() || project !== state.current) return;
      try {
        const answer = await confirmDelete(kind, item.id ?? item, { trigger });
        if (project !== state.current || state.tab !== "setup") return;
        if (answer === "switch-off") {
          await saveInUse(PART_OF[kind], item.id, false);
          document.querySelector(`[aria-label="${CSS.escape(t("setup_switch_on_label", { label }))}"]`)?.focus();
        }
        if (answer === "deleted") {
          notify(() => t("setup_deleted", { label }));
          await loadSetup();
          document.querySelector(`[data-sub="${CSS.escape(state.setupSub)}"]`)?.focus();
        }
      } catch (error) { notify(() => error.translation ? error.translation() : error.message, true); }
    } });
  bindTranslation(control, () => {
    control.textContent = t(text ? "setup_delete_rule" : "delete");
    control.setAttribute("aria-label", t("setup_delete_label", { label }));
  });
  return control;
}

function switchOnButton(part, item, label) {
  const control = el("button", { type: "button", class: "ghost",
    onclick: event => saveInUse(part, item.id, true, event.currentTarget) });
  bindTranslation(control, () => {
    control.textContent = t("setup_switch_on");
    control.setAttribute("aria-label", t("setup_switch_on_label", { label }));
  });
  return control;
}

function itemHead(part, kind, item, label, ...extra) {
  const off = isOff(part, item);
  const offBadge = off ? el("span", { class: "pill off" }) : null;
  if (offBadge) bindTranslation(offBadge, () => { offBadge.textContent = t("setup_off"); });
  return el("div", { class: "head" }, el("div", { class: "item-title" }, el("b", { text: label }), ...extra,
    offBadge),
    el("div", { class: "action-row" }, off ? switchOnButton(part, item, label) : null, deleteButton(kind, item, label)));
}

function rowError(kind, id) {
  const key = entryKey(kind, id);
  const error = inboxErrors.get(key);
  if (!error) return null;
  const original = state.config[entryPart(kind)].find(row => row.id === id);
  const stale = JSON.stringify(original) !== JSON.stringify(error.current);
  const review = stale ? button("", async () => {
      const draft = state.draft;
      if (!(await askConfirm(t("setup_inbox_replace_draft"), t("setup_inbox_use_latest"))) || draft !== state.draft) return;
      replaceEntry(entryPart(kind), id, error.current);
      inboxErrors.delete(key);
      inboxEdited();
      renderSetup();
    }) : null;
  if (review) bindTranslation(review, () => { review.textContent = t("setup_inbox_review_latest"); });
  const message = el("p");
  bindTranslation(message, () => { message.textContent = serverError(error.error); });
  return el("div", { class: "inbox-error" }, message, review);
}

function rememberedDetails(key, ...children) {
  const details = el("details", { open: openSetupItems.has(key), "data-remember-key": key }, ...children);
  details.addEventListener("toggle", () => {
    if (!details.isConnected) return;
    if (details.open) openSetupItems.add(key);
    else openSetupItems.delete(key);
  });
  return details;
}

function setupRow(title, meta, details, actions, key) {
  const metadata = el("span", { class: "row-meta" });
  bindTranslation(metadata, () => { metadata.textContent = typeof meta === "function" ? meta() : meta; });
  if (actions) {
    return el("article", { class: "setup-row inbox-item", "data-inbox-key": key },
      el("div", { class: "setup-item" },
        el("div", { class: "setup-item-title" }, el("h4", { class: "setup-item-heading", tabindex: "-1", text: title }), metadata),
        details), actions);
  }
  return el("div", { class: "setup-row" },
    rememberedDetails(key, el("summary", {}, el("strong", { text: title }), metadata), details));
}

function ruleRow(rule) {
  if (rule.status === "proposed") {
    const original = state.config.rules.find(item => item.id === rule.id);
    const details = el("div", { class: "setup-row-details" },
      rule.reason ? el("p", { text: rule.reason }) : null, ruleInputs(rule, inboxEdited, true), rowError("rule", rule.id));
    return setupRow(original.name || original.id, () => t("setup_inbox_new_rule", { scope: ruleScopeName(original) }), details, decisionButtons(rule, "rule"), entryKey("rule", rule.id));
  }
  const edit = button(t("setup_rule_edit"), () => {
    state.editRule = rule.id;
    renderSetup();
    document.querySelector(".rule-editor-header h3").focus();
  });
  bindTranslation(edit, () => { edit.textContent = t("setup_rule_edit"); });
  edit.dataset.editRule = rule.id;
  const translatedText = (key, value) => {
    const node = el("p");
    return bindTranslation(node, () => { node.textContent = t(key, value === undefined ? {} : { value }); });
  };
  const metadata = el("p", { class: "muted small" });
  bindTranslation(metadata, () => {
    metadata.textContent = [CHECK_METHODS.includes(rule.check) ? t(`setup_check_method_${rule.check}`) : rule.check,
      rule.field, rule.value, t(rule.severity === "warning" ? "setup_check_warning" : "setup_check_error")]
      .filter(Boolean).join(" · ");
  });
  const details = el("div", { class: "setup-row-details" },
    rule.description ? el("p", { text: rule.description }) : translatedText("setup_rule_no_description"),
    rule.source ? translatedText("setup_rule_source", rule.source) : null,
    rule.reason ? translatedText("setup_rule_reason", rule.reason) : null,
    rule.hint ? translatedText("setup_rule_hint", rule.hint) : null,
    metadata,
    el("div", { class: "action-row" }, edit,
      rule.enabled === false ? switchOnButton("rules", rule, rule.name || rule.id) : null,
      deleteButton("rule", rule, rule.name || rule.id, true)));
  const meta = () => [ruleScopeName(rule), rule.enabled === false ? t("setup_off") : ""].filter(Boolean).join(" · ");
  const row = setupRow(rule.name || rule.id, meta, details, null, `rule:${rule.id}`);
  row.classList.toggle("off-item", rule.enabled === false);
  return row;
}

function rulesView() {
  const rules = state.draft.rules.filter(rule => rule.status === "confirmed");
  const visible = onFirst("rules", rules.filter(rule => matchesType(ruleScope(rule))));
  const heading = el("h3");
  bindTranslation(heading, () => { heading.textContent = t("setup_rules_confirmed"); });
  const empty = el("p", { class: "muted" });
  bindTranslation(empty, () => { empty.textContent = rules.length ? t("setup_rules_empty_type") : t("setup_rules_empty"); });
  return el("div", {}, el("div", { class: "setup-list-head" }, heading,
    el("div", { class: "action-row" }, rules.length ? filterBar() : null, addButton("rules"))),
    visible.length ? el("div", { class: "setup-list" }, visible.map(ruleRow))
      : empty);
}

const ADD_LABEL_KEYS = { invoice_types: "setup_add_invoice_type", fields: "setup_add_field", rules: "setup_add_rule" };

function addButton(part) {
  const project = loadedProject;
  const draft = state.draft;
  const unavailable = part === "fields" && !draft.invoice_types.length;
  const add = el("button", { type: "button", class: "ghost", disabled: unavailable, "data-add": part, "aria-haspopup": "dialog",
    onclick: event => {
      if (draft === state.draft && project === loadedProject && project === state.current) openAddDialog(part, event.currentTarget);
    } });
  bindTranslation(add, () => { add.textContent = t(ADD_LABEL_KEYS[part]); });
  if (!unavailable) return add;
  const hint = el("span", { class: "muted" });
  bindTranslation(hint, () => { hint.textContent = t("setup_add_field_requires_type"); });
  return el("div", { class: "action-row" }, add, hint);
}

function newItem(part) {
  if (part === "rules") {
    let number = 1;
    const ids = new Set([...state.draft.rules.map(rule => rule.id), ...(state.config.retired_ids || [])]);
    while (ids.has(`M${String(number).padStart(3, "0")}`)) number++;
    return { id: `M${String(number).padStart(3, "0")}`, type_id: state.typeFilter || "ALL", name: "", check: "visual",
      field: null, value: "", severity: "error", description: "", hint: "", source: "", status: "proposed", enabled: true };
  }
  if (part === "invoice_types") return { name: "", enabled: true, budget_line: "", description: "", what_to_look_for: "" };
  return { type_id: state.typeFilter || "", name: "", label: "", kind: "text", required: false, hint: "" };
}

function assignDefinitionId(item, part, existing) {
  const field = part === "fields";
  const name = field ? item.label : item.name;
  const base = name.normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "") || (field ? "field" : "type");
  const prefix = field ? base : base.toUpperCase();
  const retired = new Set(state.config.retired_ids || []);
  const taken = new Set([...existing.map(i => field ? i.name : i.id), ...(field ? [] : retired)]);
  let technical = prefix;
  let suffix = 1;
  while (taken.has(technical)) technical = `${prefix}_${++suffix}`;
  if (field) {
    let n = existing.length + 1;
    while (existing.some(i => i.id === `F${n}`) || retired.has(`F${n}`)) n++;
    item.id = `F${n}`;
    item.name = technical;
  } else item.id = technical;
}

function newItemInputs(part, item) {
  if (part === "rules") return ruleInputs(item, null);
  const field = part === "fields";
  const label = key => {
    const node = el("span");
    return bindTranslation(node, () => { node.textContent = t(key); });
  };
  const name = el("label", {}, label("setup_type_name"), bind(item, field ? "label" : "name", el("input", { required: true, maxlength: "80" }), null));
  if (!field) return el("div", { class: "card" }, name,
    el("label", {}, label("setup_type_budget"), bind(item, "budget_line", el("input"), null)),
    el("label", {}, label("setup_type_description"), bind(item, "description", el("textarea"), null)),
    el("label", {}, label("setup_type_look_for"), bind(item, "what_to_look_for", el("textarea"), null)));
  const types = state.draft.invoice_types;
  let typeControl;
  if (types.length === 1) {
    item.type_id = types[0].id;
    typeControl = el("span", { class: "muted" });
    bindTranslation(typeControl, () => { typeControl.textContent = `${t("export_invoice_type")}: ${types[0].name}`; });
  } else {
    const select = bind(item, "type_id", el("select", {}, typeOptions(false)), null);
    if (item.type_id) select.value = item.type_id;
    item.type_id = select.value;
    typeControl = el("label", {}, label("export_invoice_type"), select);
  }
  const kinds = el("fieldset", { class: "choice-group" }, el("legend", {}, label("setup_field_kind")),
    FIELD_KINDS.map(value => el("label", {},
      el("input", { type: "radio", name: "new-field-kind", value, checked: item.kind === value, onchange: () => { item.kind = value; } }),
      label(`setup_field_kind_${value}`))));
  return el("div", { class: "card" }, name, typeControl,
    kinds,
    el("label", { class: "inline-control" }, bind(item, "required", el("input", { type: "checkbox" }), null), label("setup_field_required")),
    el("label", {}, label("setup_field_hint"), bind(item, "hint", el("textarea"), null)));
}

function openAddDialog(part, trigger) {
  const project = loadedProject;
  const draft = state.draft;
  const expected = state.config[part];
  const item = newItem(part);
  const errorText = el("p", { class: "dialog-error", role: "alert", hidden: true });
  const submit = el("button", { type: "submit", class: "primary" });
  bindTranslation(submit, () => { submit.textContent = t("setup_add_action"); });
  const title = el("h2", { id: "add-item-title" });
  bindTranslation(title, () => { title.textContent = t(ADD_LABEL_KEYS[part]); });
  const cancel = button("", () => dialog.close());
  bindTranslation(cancel, () => { cancel.textContent = t("cancel"); });
  const form = el("form", {}, title, newItemInputs(part, item),
    errorText, el("div", { class: "row-end" }, cancel, submit));
  const dialog = el("dialog", { class: "wide add-item-dialog", "aria-labelledby": "add-item-title" }, form);
  dialog.addEventListener("cancel", event => { if (submit.disabled) event.preventDefault(); });
  dialog.addEventListener("close", () => {
    dialog.remove();
    if (state.tab === "setup" && project === loadedProject) {
      (trigger.isConnected ? trigger : document.querySelector(`[data-add="${part}"]`))?.focus();
    }
  }, { once: true });
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (submit.disabled || project !== state.current || draft !== state.draft) return;
    const nameKey = part === "fields" ? "label" : "name";
    item[nameKey] = item[nameKey].trim();
    if (!item[nameKey]) {
      const input = form.querySelector("input");
      input.value = "";
      input.reportValidity();
      return;
    }
    if (part !== "rules") assignDefinitionId(item, part, draft[part]);
    const value = [item, ...expected];
    submit.disabled = true;
    form.inert = true;
    errorText.hidden = true;
    try {
      await api("PUT", `/api/config/${part}`, { value, expected }, project);
      if (project === loadedProject && draft === state.draft) {
        // Add only this record to the saved baseline and retain other edits in the draft.
        state.config[part] = value;
        draft[part].unshift(clone(item));
        if (part === "fields") state.typeFilter = item.type_id;
        renderSetup();
        notify(() => part === "rules" ? t("setup_added_rule") : part === "fields" ? t("setup_added_field") : t("setup_added_type"));
      }
      dialog.close();
    } catch (error) {
      errorText.textContent = error.message;
      errorText.hidden = false;
    } finally {
      form.inert = false;
      submit.disabled = false;
      if (dialog.open) submit.focus();
    }
  });
  document.body.append(dialog);
  dialog.showModal();
  form.querySelector("input").focus();
}

function typesView() {
  const types = onFirst("invoice_types", [...state.draft.invoice_types].sort((a, b) => compareLabels(a.name, b.name)));
  const label = key => {
    const node = el("span");
    return bindTranslation(node, () => { node.textContent = t(key); });
  };
  const cards = types.map((item) => el("div", { class: `card${isOff("invoice_types", item) ? " off-item" : ""}` },
    itemHead("invoice_types", "invoice_type", item, item.name || t("setup_this_invoice_type"), el("span", { class: "muted small", text: item.id })),
    el("div", { class: "grid2" },
      el("label", {}, label("setup_type_name"), bind(item, "name", el("input", { value: item.name || "" }))),
      el("label", {}, label("setup_type_budget"), bind(item, "budget_line", el("input", { value: item.budget_line || "" })))),
    el("label", {}, label("setup_type_description"), bind(item, "description", el("textarea", { value: item.description || "" }))),
    el("label", {}, label("setup_type_look_for"), bind(item, "what_to_look_for", el("textarea", { value: item.what_to_look_for || "", rows: 5 }))),
    el("label", { style: "display:flex;gap:6px;align-items:center;color:var(--ink)" }, bind(item, "enabled", el("input", { type: "checkbox", checked: item.enabled !== false })), label("setup_type_enabled"))));
  const help = el("p", { class: "small muted" });
  bindTranslation(help, () => { help.textContent = t("setup_type_help"); });
  return el("div", {}, saveBar("invoice_types"), addButton("invoice_types"), help,
    el("div", { class: "cards" }, cards));
}

function fieldsView() {
  const label = (key, params = {}) => {
    const node = el("span");
    return bindTranslation(node, () => { node.textContent = t(key, params); });
  };
  const fields = onFirst("fields", state.draft.fields.filter((f) => !state.typeFilter || f.type_id === state.typeFilter));
  const selects = [];
  const warning = el("p", { class: "small warning-text", role: "status" });
  const refreshExport = () => {
    const problems = [];
    for (const typeId of new Set(state.draft.fields.map(f => f.type_id))) {
      const keys = exportKeys(typeId);
      for (const select of selects.filter(s => s.dataset.type === typeId)) select.value = keys.get(select.dataset.field) || "";
      const used = state.draft.fields.filter(f => f.type_id === typeId && f.export_key).map(f => f.export_key);
      const twice = [...new Set(used.filter((key, i) => used.indexOf(key) !== i))];
      const typeName = state.draft.invoice_types.find(t => t.id === typeId)?.name || typeId;
      for (const key of twice) problems.push(t("setup_duplicate_export", { type: typeName, column: exportKeyLabel(key) }));
    }
    warning.textContent = problems.join(" ");
    warning.hidden = !problems.length;
  };
  const cards = fields.map((f) => {
    const selected = f.kind || "text";
    const kindLabel = value => FIELD_KINDS.includes(value) ? t(`setup_field_kind_${value}`) : value;
    const summary = el("summary");
    bindTranslation(summary, () => { summary.textContent = t("setup_field_kind_summary", { kind: kindLabel(f.kind || "text") }); });
    const kind = el("fieldset", { class: "choice-group" }, el("legend", {}, label("setup_field_kind")),
      FIELD_KINDS.map(value => el("label", {},
        el("input", { type: "radio", name: `field-kind-${f.id}`, value, checked: selected === value,
          onchange: () => { f.kind = value; summary.textContent = t("setup_field_kind_summary", { kind: kindLabel(value) }); markDirty(); } }),
        label(`setup_field_kind_${value}`))));
    const exportAs = el("select", { "data-type": f.type_id, "data-field": f.id, onchange: (e) => { f.export_key = e.target.value; markDirty(); refreshExport(); } },
      el("option", { value: "", "data-i18n": "setup_field_not_exported", text: t("setup_field_not_exported") }),
      (state.config.export_keys || []).map(k => el("option", { value: k.key, text: k.label })));
    bindTranslation(exportAs, () => { exportAs.options[0].textContent = t("setup_field_not_exported"); });
    selects.push(exportAs);
    return el("div", { class: `card${isOff("fields", f) ? " off-item" : ""}` },
      itemHead("fields", "field", f, f.label || f.name || t("setup_this_field"), el("span", { class: "muted small", text: `${f.type_id} · ${f.name}` })),
      el("div", { class: "grid2" },
        el("label", {}, label("setup_field_label"), bind(f, "label", el("input", { value: f.label || "" }))),
        Object.assign(rememberedDetails(`field:${f.id}`, summary, kind), { className: "field-kind" }),
        el("label", {}, label("setup_field_export"), exportAs),
        el("label", { style: "display:flex;gap:6px;align-items:center;color:var(--ink)" }, bind(f, "required", el("input", { type: "checkbox", checked: f.required })), label("setup_field_required")),
        el("label", { style: "display:flex;gap:6px;align-items:center;color:var(--ink)" }, bind(f, "enabled", el("input", { type: "checkbox", checked: f.enabled !== false })), label("setup_field_enabled"))),
      el("label", {}, label("setup_field_hint"), bind(f, "hint", el("textarea", { id: `hint-${f.id}`, value: f.hint || "" }))));
  });
  bindTranslation(warning, refreshExport);
  return el("div", {},
    el("div", { class: "fields-toolbar" },
      el("div", { class: "fields-toolbar-controls" }, addButton("fields"), filterBar()),
      saveBar("fields")),
    el("p", { class: "small muted" }, label("setup_field_help")),
    standardFieldsNote(), warning,
    el("div", { class: "cards" }, cards.length ? cards : el("p", { class: "muted" }, label("setup_field_empty"))));
}

function standardFieldsNote() {
  const standard = state.config.standard_fields || [];
  if (!standard.length) return null;
  const typeId = state.typeFilter;
  const own = new Set(state.draft.fields.filter(f => f.type_id === typeId).map(f => f.name));
  const missing = typeId ? standard.filter(f => !own.has(f.name)) : [];
  const customize = (field) => {
    let index = state.draft.fields.length + 1;
    while (state.draft.fields.some(i => i.id === `F${index}`)) index++;
    state.draft.fields.unshift({ id: `F${index}`, type_id: typeId, name: field.name, label: field.label, kind: field.kind,
      required: false, hint: field.hint });
    markDirty(); renderSetup();
  };
  const note = el("p", { class: "small" });
  bindTranslation(note, () => { note.textContent = t("setup_field_standard", { fields: standard.map(f => f.label).join(", ") }); });
  const controls = missing.map(f => {
    const control = el("button", { type: "button", class: "ghost", onclick: () => customize(f) });
    bindTranslation(control, () => { control.textContent = t("setup_field_customize", { field: f.label }); });
    return control;
  });
  const choose = el("p", { class: "small muted" });
  bindTranslation(choose, () => { choose.textContent = t("setup_field_choose_type"); });
  return el("div", { class: "card" }, note,
    missing.length ? el("div", { class: "action-row small" }, controls) : typeId ? null : choose);
}

function tipLabel(tip) {
  const text = String(tip.text || "").trim().replace(/\s+/g, " ");
  return text.length > 50 ? `${t("setup_tip_label")}: ${text.slice(0, 47)}…` : `${t("setup_tip_label")}: ${text || tip.id}`;
}

function learningsView() {
  const label = (key, tag = "span", attrs = {}) => {
    const node = el(tag, attrs);
    return bindTranslation(node, () => { node.textContent = t(key); });
  };
  const items = onFirst("learnings", state.draft.learnings).map((l) => {
    const source = el("span", { class: "muted small" });
    bindTranslation(source, () => { source.textContent = t("setup_tip_source", { id: l.id, source: l.source_invoice || t("setup_tip_manual"), date: when(l.created) }); });
    return el("div", { class: `card${isOff("learnings", l) ? " off-item" : ""}` },
    itemHead("learnings", "tip", l, tipLabel(l), source),
    el("label", {}, label("setup_tip_label"), bind(l, "text", el("textarea", { value: l.text || "" }))),
    el("label", { style: "display:flex;gap:6px;align-items:center;color:var(--ink)" }, bind(l, "active", el("input", { type: "checkbox", checked: l.active !== false })), label("setup_tip_active")));
  });
  const project = loadedProject;
  const request = promptButton(t("setup_tip_request"),
    () => t("chat_improvements", { project }), "handoff_improvements");
  bindTranslation(request, () => { request.textContent = t("setup_tip_request"); });
  return el("div", {}, saveBar("learnings"),
    el("div", { class: "action-row" }, request),
    label("setup_tip_request_help", "p", { class: "small muted" }),
    label("setup_tip_help", "p", { class: "small muted" }),
    el("div", { class: "cards" }, items.length ? items : label("setup_tip_empty", "p", { class: "muted" })));
}

function requestSetupChanges(project) {
  const title = el("h2", { id: "change-request-title" });
  const instructions = el("p");
  const textLabel = el("span");
  const request = el("textarea", { rows: 5 });
  const fileLabel = el("span");
  const picker = el("input", { type: "file", accept: ".pdf,.txt,.md", multiple: true });
  const privacy = el("p", { class: "small muted" });
  const results = el("div", { role: "status", "aria-live": "polite" });
  const uploaded = [];
  let pending = [];
  let busy = false;
  picker.addEventListener("change", () => { pending = [...picker.files]; });
  const close = button("", async () => {
    if (busy) return;
    if ((request.value.trim() || pending.length) && !(await askConfirm(() => t("change_request_discard")))) return;
    dialog.close();
  });
  const copy = button("", async () => {
    const text = request.value.trim();
    if (!text) { notify(() => t("change_request_need_text"), true); request.focus(); return; }
    if (busy || project !== state.current || project !== loadedProject) return;
    busy = true;
    close.disabled = true;
    copy.disabled = true;
    picker.disabled = true;
    try {
      const outcomes = await uploadFiles(pending, "/api/guidelines/upload", project);
      if (project !== state.current || project !== loadedProject) return;
      const newFiles = outcomes.filter(item => !item.error).map(item => item.storedFile);
      uploaded.push(...newFiles);
      if (newFiles.length) {
        state.config.guidelines = [...new Set([...(state.config.guidelines || []), ...newFiles])];
        state.draft.guidelines = [...state.config.guidelines];
        document.querySelector("#setup-body .guidelines")?.replaceWith(guidelinesView());
        await refreshRuleDetection(project);
      }
      pending = outcomes.filter(item => item.error).map(item => item.file);
      picker.value = "";
      results.replaceChildren(...outcomes.map(item => {
        const row = el("p");
        return bindTranslation(row, () => { row.textContent = `${item.file.name} — ${item.error ? translateMessage(item.error) : t(`document_${item.analysis}`)}`; });
      }));
      if (pending.length) { notify(() => t("change_request_upload_failed"), true); return; }
      const prompt = t("change_request_prompt", { project, request: JSON.stringify(text), files: JSON.stringify(uploaded) });
      await copyProposalRequest(project, prompt);
    } catch (error) {
      notify(() => error.translation ? error.translation() : error.message, true);
    } finally {
      busy = false;
      close.disabled = false;
      copy.disabled = false;
      picker.disabled = false;
    }
  }, "primary");
  const dialog = el("dialog", { class: "wide", "aria-labelledby": "change-request-title" }, title, instructions,
    el("label", {}, textLabel, request), el("label", {}, fileLabel, picker), privacy, results,
    el("div", { class: "row-end" }, close, copy));
  for (const [node, key] of [[title, "change_request_title"], [instructions, "change_request_help"],
    [textLabel, "change_request_text"], [fileLabel, "change_request_files"], [privacy, "change_request_privacy"],
    [close, "close"], [copy, "change_request_copy"]]) {
    bindTranslation(node, () => { node.textContent = t(key); });
  }
  dialog.addEventListener("cancel", event => { event.preventDefault(); close.click(); });
  dialog.addEventListener("close", () => dialog.remove(), { once: true });
  document.body.append(dialog);
  dialog.showModal();
  request.focus();
}

function projectView() {
  const p = state.draft.project;
  const label = (key, tag = "span", attrs = {}) => {
    const node = el(tag, attrs);
    return bindTranslation(node, () => { node.textContent = t(key); });
  };
  const rateLine = el("p", { id: "exchange-rate-line", class: "small", "aria-live": "polite" });
  const showRate = () => {
    const rate = String(p.exchange_rate ?? "").trim().replace(".", ",");
    rateLine.textContent = rate ? `1 ${(p.reporting_currency || "EUR").toUpperCase()} = ${rate} ${p.currency || t("setup_project_local_fallback")}` : t("setup_project_rate_empty");
  };
  const live = (input) => { input.addEventListener("input", showRate); return input; };
  bindTranslation(rateLine, showRate);
  return el("div", {}, saveBar("project"), el("div", { class: "card" },
    el("label", {}, label("setup_project_name"), bind(p, "name", el("input", { value: p.name || "" }))),
    el("label", {}, label("setup_project_funder"), bind(p, "funder", el("input", { value: p.funder || "" }))),
    el("div", { class: "grid2" },
      el("label", {}, label("setup_project_start"), bind(p, "period_start", el("input", { type: "date", value: p.period_start || "" }))),
      el("label", {}, label("setup_project_end"), bind(p, "period_end", el("input", { type: "date", value: p.period_end || "" })))),
    el("fieldset", {}, label("setup_project_currencies", "legend"),
      el("div", { class: "grid2" },
        el("label", {}, label("setup_project_local_currency"), live(bind(p, "currency", el("input", { value: p.currency || "" })))),
        el("label", {}, label("setup_project_reporting_currency"), live(bind(p, "reporting_currency", el("input", { value: p.reporting_currency || "", maxlength: "3", placeholder: "EUR" })))),
        el("div", { class: "field-with-hint" },
          el("label", {}, label("setup_project_exchange_rate"),
            live(bind(p, "exchange_rate", el("input", { value: String(p.exchange_rate ?? "").replace(".", ","), inputmode: "decimal",
              "aria-describedby": "exchange-rate-hint exchange-rate-line" })))),
          label("setup_project_rate_help", "span", { id: "exchange-rate-hint", class: "small muted" }))),
      rateLine),
    (state.config.pending_changes || []).some(c => c.kind === "project") ? label("setup_project_pending", "p", { class: "small muted" }) : null,
    el("label", {}, label("setup_project_information"),
      bind(p, "notes", el("textarea", { value: p.notes || "", rows: 6, "aria-describedby": "project-notes-hint" }))),
    label("setup_project_information_help", "p", { id: "project-notes-hint", class: "small muted" }),
  ), guidelinesView(), (() => {
    const action = button(t("change_request_open"), () => requestSetupChanges(loadedProject));
    bindTranslation(action, () => { action.textContent = t("change_request_open"); });
    return el("div", { class: "action-row" }, action);
  })());
}

// ---------- proposals ----------
function changeText(value) {
  if (value === null || value === undefined || value === "") return t("setup_proposal_empty");
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}

function proposalFieldLabel(key) {
  const keys = { period_start: "setup_project_start", period_end: "setup_project_end", currency: "setup_project_local_currency",
    exchange_rate: "setup_project_exchange_rate", reporting_currency: "setup_project_reporting_currency", notes: "setup_project_information" };
  return keys[key] ? t(keys[key]) : key.replaceAll("_", " ");
}

function proposedInput(change, key, original) {
  const current = change.after[key];
  const label = el("span");
  bindTranslation(label, () => { label.textContent = t("setup_proposal_proposed", { field: proposalFieldLabel(key) }); });
  if (key === "required" && typeof original === "boolean") {
    return el("label", { class: "inline-control" }, bind(change.after, key, el("input", { type: "checkbox", checked: current }), inboxEdited), label);
  }
  const choices = key === "kind" ? FIELD_KINDS.map(value => [value]) : key === "severity" ? [["error"], ["warning"]] : null;
  let input;
  if (choices) {
    input = el("select", {}, choices.map(([value]) => {
      const option = el("option", { value });
      bindTranslation(option, () => {
        option.textContent = t(key === "kind" ? `setup_field_kind_${value}` : value === "error" ? "setup_check_error" : "setup_check_warning");
      });
      return option;
    }));
    input.value = current;
  } else {
    const value = current !== null && typeof current === "object" ? JSON.stringify(current) : current ?? "";
    input = el(typeof original === "number" ? "input" : "textarea", { value, ...(typeof original === "number" ? { type: "number", step: "any" } : {}) });
  }
  return el("label", {}, label, bind(change.after, key, input, inboxEdited));
}

function correctionLine(item) {
  const empty = value => value === null || value === undefined || value === "" ? t("setup_basis_nothing") : value;
  if (item.rule_id) {
    const outcome = value => value ? String(value).replaceAll("_", " ") : t("setup_basis_no_outcome");
    const reason = item.reviewer_reason ? t("setup_basis_reason", { reason: item.reviewer_reason }) : "";
    return t("setup_basis_rule_correction", { rule: item.rule || item.rule_id,
      assistant: outcome(item.assistant_outcome), reviewer: outcome(item.reviewer_outcome), reason, invoice: item.invoice });
  }
  return t("setup_basis_field_correction", { field: item.field || item.field_id,
    assistant: empty(item.assistant_read), reviewer: empty(item.reviewer), invoice: item.invoice });
}

function basisDetails(change) {
  const basis = change.basis;
  if (!basis) {
    return change.evidence?.length ? translatedText("p", "setup_based_on", { evidence: change.evidence.join(", ") }) : null;
  }
  const corrections = basis.corrections || [];
  const tips = basis.learnings || [];
  if (!corrections.length && !tips.length) {
    return change.evidence?.length ? translatedText("p", "setup_based_on", { evidence: change.evidence.join(", ") }) : null;
  }
  const invoices = new Set(corrections.map(item => item.invoice)).size;
  const about = corrections.filter(item => item.about_target);
  const others = corrections.filter(item => !item.about_target);
  const summary = el("summary", { class: "muted small" });
  bindTranslation(summary, () => {
    const scope = change.kind === "project" || !corrections.length ? "" : t("setup_basis_scope", { count: about.length });
    const parts = [corrections.length ? t("setup_basis_corrections", { count: corrections.length, invoices, scope }) : null,
      tips.length ? t("setup_basis_tips_count", { count: tips.length }) : null].filter(Boolean);
    summary.textContent = t("setup_basis_summary", { parts: parts.join(t("setup_basis_and")) });
  });
  const list = items => el("ul", { class: "small" }, items.map(item => {
    const row = el("li");
    return bindTranslation(row, () => { row.textContent = correctionLine(item); });
  }));
  return el("details", { class: "basis" }, summary,
    about.length ? translatedText("p", "setup_basis_about") : null,
    about.length ? list(about) : null,
    others.length && about.length ? translatedText("p", "setup_basis_other") : null,
    others.length ? list(others) : null,
    tips.length ? translatedText("p", "setup_basis_tips") : null,
    tips.length ? el("ul", { class: "small" }, tips.map(tip => el("li", { text: tip.text }))) : null);
}

function translatedText(tag, key, values = {}) {
  const node = el(tag, { class: "muted small" });
  bindTranslation(node, () => { node.textContent = t(key, values); });
  return node;
}

function changeRow(change) {
  const original = state.config.pending_changes.find(row => row.id === change.id);
  const details = el("div", { class: "setup-row-details" }, el("p", { text: change.reason }),
    el("div", { class: "diff card" }, Object.keys(change.after).map(key => el("div", {},
      currentProposal(change, key),
      proposedInput(change, key, original.after[key])))),
    basisDetails(change), rowError("change", change.id));
  return setupRow(change.target_name || change.target, () => change.kind === "project" ? t("setup_inbox_change_project") : t("setup_inbox_change_kind", { kind: t(`setup_inbox_kind_${change.kind}`) }), details, decisionButtons(change, "change"), entryKey("change", change.id));
}

function currentProposal(change, key) {
  const node = el("div", { class: "before" });
  bindTranslation(node, () => { node.textContent = t("setup_proposal_current", { field: proposalFieldLabel(key), value: changeText(change.before[key]) }); });
  return node;
}

function changeType(change) {
  if (change.kind === "project") return "ALL";
  if (change.kind === "invoice_type") return change.target;
  const items = change.kind === "rule" ? state.config.rules : state.config.fields;
  return items.find(item => item.id === change.target)?.type_id;
}

function inboxView() {
  const changes = state.draft.pending_changes.filter(change => matchesType(changeType(change)));
  const visible = new Set(state.config.rules.filter(rule => rule.status === "proposed" && matchesType(ruleScope(rule))).map(rule => rule.id));
  const rules = state.draft.rules.filter(rule => visible.has(rule.id));
  const entries = [...rules.map(item => ({ kind: "rule", item })), ...changes.map(item => ({ kind: "change", item }))];
  const count = pendingCount();
  const heading = el("h3");
  bindTranslation(heading, () => { heading.textContent = t("setup_inbox_heading"); });
  const confirm = entries.length ? button("", e => decideInbox(entries, true, true, e.currentTarget), "primary") : null;
  if (confirm) bindTranslation(confirm, () => { confirm.textContent = t("setup_inbox_confirm_all", { count: entries.length }); });
  const empty = el("p", { class: "muted" });
  bindTranslation(empty, () => { empty.textContent = t(count ? "setup_inbox_empty_type" : "setup_inbox_empty"); });
  return el("div", {}, el("div", { class: "setup-list-head" }, heading,
    el("div", { class: "action-row" }, count ? filterBar() : null, confirm)),
    changes.length || rules.length ? el("div", { class: "setup-list" }, ...changes.map(changeRow), ...rules.map(ruleRow))
      : empty);
}
