import {
  api, askConfirm, button, clone, confirmLeave, copyText, el, notify, projectUrl, state
} from "./workspace.js";

const SORTS = [["budget_line,invoice_date", "Budget line, then invoice date"], ["invoice_date", "Invoice date"],
  ["selection", "Order of the selection"]];
const LOCALES = [["es", "Spanish: 1234,56"], ["en", "English: 1234.56"]];
const FORMATS = [["", "Automatic"], ["text", "As read"], ["date", "Date 31/12/2025"], ["number", "Number 1234,56"],
  ["percent", "Percent"]];
const PREVIEW_ROWS = 20;
let previewRequest = 0;
let previewTimer = null;

function storageKey() { return `export-layout:${state.current}`; }

function layoutId(name) {
  const base = name.normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase()
    .replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 70) || "layout";
  const taken = new Set(state.exportDraft.map(l => l.id));
  let id = base;
  for (let n = 2; taken.has(id); n++) id = `${base}-${n}`;
  return id;
}

function uniqueName(name) {
  const taken = new Set(state.exportDraft.map(l => l.name));
  let candidate = name;
  for (let n = 2; taken.has(candidate); n++) candidate = `${name} ${n}`;
  return candidate;
}

function current() { return state.exportDraft.find(l => l.id === state.exportLayout) || null; }

function sourceInfo(source) {
  if (source.startsWith("constant:")) return { label: "Fixed text", available: true };
  return state.exports.sources.find(s => s.source === source) || { label: "Unknown", available: false };
}

const sheetVisible = () => state.tab === "settings" && state.settingsSub === "sheet";

export async function loadExports() {
  const [data, config, invoices] = await Promise.all([api("GET", "/api/exports"), api("GET", "/api/config"),
    api("GET", "/api/invoices")]);
  if (!sheetVisible()) return;
  state.exports = data;
  state.exportTypes = config.invoice_types;
  state.invoices = invoices;
  state.exportDraft = clone(data.layouts);
  state.exportUnsaved = new Set();
  state.exportDirty = false;
  const saved = localStorage.getItem(storageKey());
  selectLayout(state.exportDraft.some(l => l.id === saved) ? saved : state.exportDraft[0]?.id ?? null);
}

function selectLayout(id) {
  state.exportLayout = id;
  if (id && !state.exportUnsaved.has(id)) localStorage.setItem(storageKey(), id);
  renderExport();
}

function markDirty(rerender = false) {
  state.exportDirty = true;
  if (rerender) renderExport();
  else {
    const flag = document.getElementById("export-dirty-flag");
    if (flag) flag.textContent = "Unsaved changes";
    for (const action of document.querySelectorAll("[data-needs-save]")) action.disabled = true;
    document.getElementById("export-save-note")?.removeAttribute("hidden");
    schedulePreview();
  }
}

function options(list, value) {
  return list.map(([key, text]) => el("option", { value: key, text, selected: key === value }));
}

// ---------- layout picker ----------
function picker() {
  const layout = current();
  const select = el("select", { id: "export-layout-select", onchange: () => {
    selectLayout(select.value);
    document.getElementById("export-layout-select")?.focus();
  } },
    state.exportDraft.map(l => el("option", { value: l.id, text: l.name, selected: l.id === state.exportLayout })));
  const add = (base) => {
    const name = uniqueName(base ? `${base.name} (copy)` : "New layout");
    const fresh = base ? { ...clone(base), name } : { name, locale: "es", sort: ["budget_line", "invoice_date"], columns: [] };
    fresh.id = layoutId(name);
    state.exportDraft.push(fresh);
    state.exportUnsaved.add(fresh.id);
    state.exportLayout = fresh.id;
    markDirty(true);
    document.getElementById("export-layout-name")?.focus();
  };
  const remove = async () => {
    const saved = !state.exportUnsaved.has(layout.id);
    if (!(await askConfirm(`Delete the layout “${layout.name}”?${saved ? " It stays in the history." : ""}`, "Delete layout"))) return;
    state.exportDraft = state.exportDraft.filter(l => l !== layout);
    state.exportLayout = state.exportDraft[0]?.id ?? null;
    markDirty(true);
    document.getElementById("export-layout-select")?.focus();
  };
  const file = el("input", { type: "file", accept: ".json", hidden: true, onchange: () => importLayout(file) });
  const saved = layout && !state.exportUnsaved.has(layout.id);
  return el("div", { class: "toolbar" },
    state.exportDraft.length ? el("label", { class: "inline" }, "Layout", select) : el("p", { class: "muted", text: "No layouts yet." }),
    button("New layout", () => add(null)),
    layout ? button("Duplicate", () => add(layout)) : null,
    layout ? button("Delete", remove) : null,
    saved ? el("button", { type: "button", class: "ghost", "data-needs-save": "1", disabled: state.exportDirty,
      onclick: () => download(`/api/exports/layout-file?${new URLSearchParams({ layout: layout.id })}`).catch(error => notify(error.message, true)) },
    "Download layout") : null,
    button("Import layout", () => file.click()), file);
}

// A layout file from a colleague or another project: added to the draft, saved with Save changes.
async function importLayout(input) {
  const chosen = input.files[0];
  input.value = "";
  if (!chosen) return;
  try {
    let file;
    try { file = JSON.parse(await chosen.text()); } catch { throw new Error("This file is not an export layout from the invoice workspace."); }
    const { layout, unavailable } = await api("POST", "/api/exports/import", { file });
    if (state.exportDraft.some(l => l.id === layout.id)) layout.id = layoutId(layout.name);
    state.exportDraft.push(layout);
    state.exportUnsaved.add(layout.id);
    state.exportLayout = layout.id;
    markDirty(true);
    const missing = unavailable.length ? ` Not available in this project, so they stay empty: ${unavailable.map(h => h || "a column without heading").join(", ")}.` : "";
    notify(`Imported “${layout.name}”. Save changes to keep it.${missing}`, Boolean(unavailable.length));
    document.getElementById("export-layout-name")?.focus();
  } catch (error) { notify(error.message, true); }
}

// ---------- layout options and columns ----------
function layoutOptions(layout) {
  const name = el("input", { id: "export-layout-name", value: layout.name, maxlength: "200",
    oninput: () => {
      layout.name = name.value;
      const option = document.querySelector(`#export-layout-select option[value="${CSS.escape(layout.id)}"]`);
      if (option) option.textContent = name.value;
      markDirty();
    } });
  const sortValue = (layout.sort || ["budget_line", "invoice_date"]).join(",");
  const sorts = SORTS.some(([key]) => key === sortValue) ? SORTS : [...SORTS, [sortValue, "As saved in the layout"]];
  const sort = el("select", { onchange: () => { layout.sort = sort.value ? sort.value.split(",") : []; markDirty(); } },
    options(sorts, sortValue));
  const locale = el("select", { onchange: () => { layout.locale = locale.value; markDirty(); } },
    options(LOCALES, layout.locale || "es"));
  return el("div", { class: "card" }, el("div", { class: "grid2" },
    el("label", {}, "Layout name", name), el("label", {}, "Sort rows by", sort), el("label", {}, "Numbers", locale)));
}

function columnRow(layout, column, index) {
  const columns = layout.columns;
  const info = sourceInfo(column.source);
  const title = () => column.header || `column ${index + 1}`;
  const header = el("input", { value: column.header ?? "", maxlength: "200", "aria-label": `Heading of column ${index + 1}`,
    oninput: () => { column.header = header.value; markDirty(); } });
  const format = el("select", { "aria-label": `Format of ${title()}`,
    onchange: () => { if (format.value) column.format = format.value; else delete column.format; markDirty(); } },
  options(FORMATS, column.format || ""));
  const move = (step, label) => el("button", { type: "button", class: "ghost", "aria-label": `${label} ${title()}`,
    disabled: index + step < 0 || index + step >= columns.length, "data-move": `${index + step}:${step}`,
    onclick: () => {
      columns.splice(index + step, 0, columns.splice(index, 1)[0]);
      markDirty(true);
      const again = document.querySelector(`#export-columns li:nth-child(${index + step + 1}) [data-move$=":${step}"]`);
      (again && !again.disabled ? again : document.querySelector(`#export-columns li:nth-child(${index + step + 1}) input`))?.focus();
    } }, label);
  let what = el("span", { class: "source", text: info.label });
  if (column.source.startsWith("constant:")) {
    const text = el("input", { value: column.source.slice(9), maxlength: "200", "aria-label": `Fixed text of ${title()}`,
      oninput: () => { column.source = `constant:${text.value}`; markDirty(); } });
    what = el("label", { class: "inline" }, "Fixed text", text);
  }
  return el("li", { class: "export-column" },
    el("label", {}, "Column heading", header),
    el("div", { class: "column-source" }, what,
      info.available ? null : el("span", { class: "warning-text small", text: "Not available in this project" })),
    el("label", {}, "Format", format),
    el("div", { class: "action-row" }, move(-1, "Move up"), move(1, "Move down"),
      el("button", { type: "button", class: "ghost", "aria-label": `Remove ${title()}`,
        onclick: () => { columns.splice(index, 1); markDirty(true); document.getElementById("export-add-source")?.focus(); } }, "Remove")));
}

function columnsEditor(layout) {
  const choices = state.exports.sources.filter(s => s.available && s.source !== "blank" && !s.source.startsWith("constant:"));
  const source = el("select", { id: "export-add-source", "aria-label": "Column to add" },
    choices.map(s => el("option", { value: s.source, text: s.label })));
  const push = (column) => { layout.columns.push(column); markDirty(true); document.getElementById("export-add-source")?.focus(); };
  return el("section", { class: "card" }, el("h4", { text: "Columns" }),
    layout.columns.length ? el("ol", { id: "export-columns", class: "export-columns" },
      layout.columns.map((column, index) => columnRow(layout, column, index)))
      : el("p", { class: "muted", text: "No columns yet. Add the columns of your funder's sheet in their order." }),
    el("div", { class: "toolbar" }, source,
      button("Add column", () => push({ header: choices.find(s => s.source === source.value)?.label || "", source: source.value })),
      button("Add empty column", () => push({ header: "", source: "blank" })),
      button("Add fixed text", () => push({ header: "", source: "constant:" }))));
}

function saveBar() {
  return el("div", { class: "savebar" },
    el("span", { id: "export-dirty-flag", class: "dirty", text: state.exportDirty ? "Unsaved changes" : "" }),
    button("Discard", async () => { if (await confirmLeave()) { state.exportDirty = false; await loadExports(); } }),
    button("Save changes", saveLayouts, "primary"));
}

async function saveLayouts() {
  try {
    const { changes } = await api("PUT", "/api/exports", { value: state.exportDraft });
    state.exportDirty = false;
    state.exportUnsaved = new Set();
    if (state.exportLayout) localStorage.setItem(storageKey(), state.exportLayout);
    notify(changes ? "Export layouts saved. The changes are in the history." : "Nothing changed.");
    await loadExports();
  } catch (error) { notify(error.message, true); }
}

// ---------- selection ----------
export function selectionBody() {
  const s = state.exportSelection;
  if (s.mode === "ids") return { invoices: [...state.exportPick] };
  if (s.mode === "filter") {
    return Object.fromEntries(Object.entries({ type_id: s.type, date_from: s.from, date_to: s.to }).filter(([, v]) => v));
  }
  return {};
}

function selectionQuery() {
  const body = selectionBody();
  const query = new URLSearchParams();
  if (body.invoices) query.set("invoices", body.invoices.join(","));
  if (body.type_id) query.set("type", body.type_id);
  if (body.date_from) query.set("from", body.date_from);
  if (body.date_to) query.set("to", body.date_to);
  return query;
}

function focusMode(mode) {
  document.querySelector(`#panel-export-layouts input[name="export-mode"][value="${mode}"]`)?.focus();
}

function selectionBox() {
  const s = state.exportSelection;
  const radio = (mode, text) => el("label", { class: "radio" },
    el("input", { type: "radio", name: "export-mode", value: mode, checked: s.mode === mode,
      onchange: () => { s.mode = mode; renderExport(); focusMode(mode); } }), text);
  const type = el("select", { onchange: () => { s.type = type.value; schedulePreview(); } },
    el("option", { value: "", text: "All types" }),
    state.exportTypes.map(t => el("option", { value: t.id, text: t.name, selected: t.id === s.type })));
  const date = (key, text) => el("label", {}, text, el("input", { type: "date", value: s[key],
    onchange: (event) => { s[key] = event.target.value; schedulePreview(); } }));
  const names = new Map(state.invoices.map(i => [i.id, i.file]));
  const picked = [...state.exportPick].filter(id => names.has(id));
  return el("fieldset", { class: "card" }, el("legend", { text: "Invoices" }),
    radio("all", "All confirmed invoices"), radio("filter", "Filter"),
    s.mode === "filter" ? el("div", { class: "grid2" }, el("label", {}, "Invoice type", type),
      date("from", "Invoice date from"), date("to", "Invoice date to")) : null,
    radio("ids", `Selected invoices (${picked.length})`),
    s.mode === "ids" ? el("div", {},
      picked.length ? el("ul", { class: "small" }, picked.map(id => el("li", { text: names.get(id) })))
        : el("p", { class: "small muted", text: "Tick invoices in the invoice list and choose Export selected." }),
      picked.length ? button("Clear selection", () => { state.exportPick.clear(); renderExport(); focusMode("ids"); }) : null) : null,
    el("p", { class: "small muted", text: "Only invoices with a confirmed review are exported." }));
}

// ---------- preview and actions ----------
// Copy only what the current draft and selection give: forget the old preview until the new one arrives.
function setCopyEnabled(enabled) {
  for (const action of document.querySelectorAll("[data-needs-preview]")) action.disabled = !enabled;
}

function schedulePreview() {
  state.exportPreview = null;
  previewRequest++;
  setCopyEnabled(false);
  clearTimeout(previewTimer);
  previewTimer = setTimeout(() => loadPreview().catch(error => notify(error.message, true)), 300);
}

async function loadPreview() {
  const box = document.getElementById("export-preview");
  const status = document.getElementById("export-preview-status");
  const layout = current();
  if (!box || !status || !layout) return;
  const request = ++previewRequest;
  if (!layout.columns.length) {
    box.replaceChildren();
    status.className = "small muted";
    status.textContent = "Add a column to see the preview.";
    return;
  }
  let data;
  try {
    data = await api("POST", "/api/exports/rows", { layout, selection: selectionBody() });
  } catch (error) {
    if (request === previewRequest) {
      box.replaceChildren();
      status.className = "small warning-text";
      status.textContent = error.message;
    }
    return;
  }
  if (request !== previewRequest || !sheetVisible()) return;
  state.exportPreview = data;
  setCopyEnabled(true);
  const shown = Math.min(PREVIEW_ROWS, data.row_count);
  const left = data.left_out ? ` · ${data.left_out} unconfirmed invoice${data.left_out === 1 ? "" : "s"} left out` : "";
  const caption = `Showing ${shown} of ${data.row_count} row${data.row_count === 1 ? "" : "s"} from ${data.invoice_count} invoice${data.invoice_count === 1 ? "" : "s"}${left}`;
  status.className = "small muted";
  status.textContent = caption;
  box.replaceChildren(
    el("div", { class: "table-wrap" }, el("table", { class: "plain", "aria-labelledby": "export-preview-status" },
      el("thead", {}, el("tr", {}, data.headers.map(h => el("th", { scope: "col", text: h })))),
      el("tbody", {}, data.rows.slice(0, PREVIEW_ROWS).map(row => el("tr", {}, row.map(cell => el("td", { text: cell })))))))
  );
}

async function download(path) {
  const response = await fetch(projectUrl(path));
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.error || `Download failed (${response.status})`);
  }
  const name = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") || "")?.[1] || "export";
  const url = URL.createObjectURL(await response.blob());
  const link = el("a", { href: url, download: name });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function actions(layout) {
  const copy = (key, message) => () => {
    const data = state.exportPreview;
    if (!current()?.columns.length) { notify("This layout has no columns yet. Add a column first.", true); return; }
    if (!data) { notify("The preview is still being updated. Try again in a moment.", true); return; }
    if (!data.row_count) { notify("There are no rows to copy for this selection.", true); return; }
    copyText(data[key], message);
  };
  const copyButton = (text, key, message, style = "ghost") => el("button", { type: "button", class: style,
    "data-needs-preview": "1", disabled: !state.exportPreview, onclick: copy(key, message) }, text);
  const fileAction = (text, format) => el("button", { type: "button", class: "ghost", "data-needs-save": "1",
    disabled: state.exportDirty, onclick: async () => {
      const query = selectionQuery();
      query.set("layout", layout.id);
      query.set("format", format);
      try { await download(`/api/exports/download?${query}`); } catch (error) { notify(error.message, true); }
    } }, text);
  return el("div", { class: "action-row" },
    copyButton("Copy table", "tsv", "Table copied with its headings. Paste it into your spreadsheet.", "primary"),
    copyButton("Copy rows only", "tsv_rows_only", "Rows copied without headings. Paste them under your sheet's headings."),
    fileAction("Download Excel", "xlsx"), fileAction("Download CSV", "csv"),
    el("span", { id: "export-save-note", class: "small muted", hidden: !state.exportDirty, text: "Save the layout to download it." }));
}

export function renderExport() {
  const panel = document.getElementById("panel-export-layouts");
  if (!state.exports) return;
  const layout = current();
  state.exportPreview = null;
  panel.replaceChildren(
    el("div", { class: "section-head" }, el("div", {}, el("h3", { id: "export-layouts-title", text: "Funder sheet" }),
      el("p", { class: "muted", text: "Choose the columns of your funder's sheet, then copy the rows and paste them into it." }))),
    picker(),
    layout ? layoutOptions(layout) : null,
    layout ? columnsEditor(layout) : null,
    selectionBox(),
    layout ? el("section", { class: "card" }, el("h4", { text: "Preview" }), actions(layout),
      el("p", { id: "export-preview-status", class: "small muted", role: "status", "aria-live": "polite",
        text: "Loading the preview…" }),
      el("div", { id: "export-preview" })) : null,
    saveBar());
  if (layout) schedulePreview();
}
