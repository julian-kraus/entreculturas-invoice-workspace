import { t } from "./i18n.js";
import {
  api, bindTranslation, clone, el, notify, state, when
} from "./workspace.js";

function translatedText(tag, attrs, key) {
  const node = el(tag, attrs);
  return bindTranslation(node, () => { node.textContent = t(key); });
}

// ---------- history ----------
const HISTORY_NAMES = { notes: "history_project_information", period_start: "history_project_start", period_end: "history_project_end", currency: "history_local_currency", reporting_currency: "history_reporting_currency", exchange_rate: "history_exchange_rate" };

function historyAction(action) {
  const key = `history_action_${action.replaceAll(" ", "_")}`;
  const translated = t(key);
  return translated === key ? action : translated;
}

const projectEntry = (entry) => entry.action.startsWith("project ") ||
  (entry.action.startsWith("proposal ") && entry.detail?.what === "Project details");

// Detail lines for a history entry, with plain names for project detail keys.
export function historyDetails(entry) {
  const names = projectEntry(entry) ? Object.fromEntries(Object.entries(HISTORY_NAMES).map(([key, value]) => [key, t(value)])) : {};
  return describeHistory(entry.detail || {}, names);
}

export function describeHistory(value, names = {}, label = "", key = "") {
  if (Array.isArray(value)) {
    return value.flatMap((item) => describeHistory(item, names, label, key));
  }
  if (value && typeof value === "object") {
    return Object.entries(value).flatMap(([key, item]) =>
      describeHistory(item, names, [label, names[key] || key.replaceAll("_", " ")].filter(Boolean).join(" · "), key));
  }
  const text = value === null || value === "" ? t("history_value_empty") : key === "what" && names[value] ? names[value] : String(value);
  return [label ? `${label}: ${text}` : text];
}

export function historyRow(entry, checkbox) {
  const details = historyDetails(entry);
  const detailsList = el("ul");
  bindTranslation(detailsList, () => detailsList.replaceChildren(...historyDetails(entry).map(text => el("li", { text }))));
  const timestamp = el("span");
  bindTranslation(timestamp, () => { timestamp.textContent = ` · ${when(entry.at)} · ${entry.who}`; });
  const action = el("b");
  bindTranslation(action, () => { action.textContent = historyAction(entry.action); });
  const title = [action, timestamp];
  return el("li", {}, checkbox ? el("label", {}, checkbox, " ", title) : el("span", {}, title),
    details.length ? el("details", {}, translatedText("summary", {}, "history_details"),
      detailsList) : null);
}

export async function loadProjectHistory(panel, project, render) {
  const loading = el("p", { class: "muted", role: "status" });
  let loadingError = null;
  bindTranslation(loading, () => { loading.textContent = loadingError ? (loadingError.translation ? loadingError.translation() : loadingError.message) : t("history_loading"); });
  const subsection = state.settingsSub;
  panel.replaceChildren(loading);
  const current = () => project === state.current && state.tab === "settings" &&
    state.settingsSub === subsection && loading.isConnected;
  let entries;
  try {
    entries = await api("GET", "/api/history?limit=300", undefined, project);
  } catch (error) {
    if (current()) { loadingError = error; loading.textContent = error.translation ? error.translation() : error.message; }
    return;
  }
  if (!current()) return;
  panel.replaceChildren(entries.length
    ? render(entries)
    : translatedText("p", { class: "empty" }, "history_empty"));
}

export async function loadHistory() {
  const panel = document.getElementById("history-body");
  const project = state.current;
  if (!project) {
    panel.replaceChildren(translatedText("p", { class: "empty" }, "history_choose_project"));
    return;
  }
  await loadProjectHistory(panel, project, entries =>
    el("ul", { class: "history" }, entries.map(entry => historyRow(entry))));
}

// ---------- assistant settings ----------
const JOB_LABELS = {
  reading: ["settings_job_reading", "settings_help_reading"],
  rules: ["settings_job_rules", "settings_help_rules"],
  other: ["settings_job_other", "settings_help_other"],
};
const MODEL_LABELS = { haiku: "settings_haiku", sonnet: "settings_sonnet", opus: "settings_opus" };
const EFFORT_LABELS = { low: "settings_low", medium: "settings_medium", high: "settings_high", xhigh: "settings_xhigh", max: "settings_max" };

export async function loadSettings() {
  const panel = document.getElementById("assistant-settings-body");
  const loading = el("p", { class: "muted", role: "status" });
  let loadingError = null;
  bindTranslation(loading, () => { loading.textContent = loadingError ? (loadingError.translation ? loadingError.translation() : loadingError.message) : t("settings_loading"); });
  panel.replaceChildren(loading);
  const current = () => state.tab === "settings" && state.settingsSub === "assistant" && panel.contains(loading);
  let data;
  try {
    data = await api("GET", "/api/settings");
  } catch (error) {
    if (current()) { loadingError = error; loading.textContent = error.translation ? error.translation() : error.message; }
    return;
  }
  if (!current()) return;

  let saved = JSON.stringify(data.settings);
  const draft = clone(data.settings);
  const dirty = el("span", { class: "dirty", role: "status" });
  const updateDraft = (object, key, value) => {
    object[key] = value;
    state.settingsDirty = JSON.stringify(draft) !== saved;
    dirty.textContent = state.settingsDirty ? t("settings_unsaved") : "";
  };
  bindTranslation(dirty, () => { dirty.textContent = state.settingsDirty ? t("settings_unsaved") : ""; });
  const select = (options, labels, value, onChange, name) => {
    const node = el("select", { onchange: (e) => onChange(e.target.value) },
      options.map((o) => labels[o] ? translatedText("option", { value: o }, labels[o]) : el("option", { value: o, text: o })));
    if (name) bindTranslation(node, () => node.setAttribute("aria-label", name()));
    node.value = value;
    return node;
  };
  const rows = Object.entries(JOB_LABELS).map(([job, [title, help]]) => el("tr", {},
    el("td", {}, translatedText("b", {}, title), translatedText("div", { class: "small muted" }, help)),
    el("td", {}, select(data.claude_models, MODEL_LABELS, draft.claude[job].model,
      (v) => updateDraft(draft.claude[job], "model", v), () => t("settings_model_label", { job: t(title) }))),
    el("td", {}, select(data.efforts, EFFORT_LABELS, draft.claude[job].effort,
      (v) => updateDraft(draft.claude[job], "effort", v), () => t("settings_effort_label", { job: t(title) })))));
  const codexModel = el("input", { value: draft.codex.model,
    oninput: (e) => updateDraft(draft.codex, "model", e.target.value.trim()) });
  bindTranslation(codexModel, () => { codexModel.placeholder = t("settings_codex_placeholder"); });
  const save = el("button", { type: "button", class: "primary", onclick: async () => {
    const controls = panel.querySelectorAll("input, select, button");
    state.settingsSaving = true;
    controls.forEach(control => { control.disabled = true; });
    save.textContent = t("settings_saving");
    try {
      const response = await api("PUT", "/api/settings", { value: draft });
      saved = JSON.stringify(draft);
      codexModel.value = draft.codex.model;
      state.settingsDirty = false;
      dirty.textContent = "";
      notify(() => t(response.changes ? "settings_saved" : "settings_unchanged"));
    } catch (error) { notify(() => error.translation ? error.translation() : error.message, true); }
    finally {
      state.settingsSaving = false;
      controls.forEach(control => { control.disabled = false; });
      save.textContent = t("settings_save");
    }
  } });
  bindTranslation(save, () => { save.textContent = t(state.settingsSaving ? "settings_saving" : "settings_save"); });
  panel.replaceChildren(
    translatedText("p", { class: "muted" }, "settings_intro"),
    el("h3", { text: "Claude Code" }),
    el("div", { class: "table-wrap" }, el("table", { class: "plain" },
      el("thead", {}, el("tr", {}, translatedText("th", {}, "settings_job"), translatedText("th", {}, "settings_model"), translatedText("th", {}, "settings_effort"))),
      el("tbody", {}, rows))),
    translatedText("p", { class: "small muted" }, "settings_next_chat"),
    el("h3", { text: "Codex" }),
    translatedText("p", { class: "small muted" }, "settings_codex_help"),
    el("div", { class: "card" },
      el("div", { class: "grid2" },
        el("label", {}, translatedText("span", {}, "settings_codex_model"), codexModel),
        el("label", {}, translatedText("span", {}, "settings_effort"), select(data.efforts, EFFORT_LABELS, draft.codex.effort,
          (v) => updateDraft(draft.codex, "effort", v))))),
    el("div", { class: "savebar" }, dirty, save));
}
