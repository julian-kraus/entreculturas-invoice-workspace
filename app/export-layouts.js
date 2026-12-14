import {
  api, askConfirm, authHeaders, bindTranslation, button, clipboardTable, clone, confirmLeave, copyText, el, notify, projectUrl, state
} from "./workspace.js";
import { serverError, t } from "./i18n.js";

const SORTS = [["budget_line,invoice_date", "export_sort_budget"], ["invoice_date", "export_sort_date"],
  ["selection", "export_sort_selection"]];
const LOCALES = [["es", "export_numbers_spanish"], ["en", "export_numbers_english"]];
const FORMATS = [["", "export_format_automatic"], ["text", "export_format_read"], ["date", "export_format_date"], ["number", "export_format_number"],
  ["percent", "export_format_percent"]];
const CELL_LIMIT = 32767;
let previewRequest = 0;
let previewTimer = null;
let editingLayout = false;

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
function savedLayout(layout) { return state.exportSaved.find(item => item.id === layout.id) || null; }

function sourceInfo(source) {
  if (source.startsWith("constant:")) return { label: t("export_fixed_text"), available: true };
  return state.exports.sources.find(s => s.source === source) || { label: t("export_unknown_source"), available: false };
}

// Picker labels describe built-in sources; saved column headings remain unchanged.
function sourceLabel(info) {
  if (info.source === "blank") return t("export_source_blank");
  const builtIn = /^(field:(supplier|invoice_number|invoice_date|total_local|currency|description|payment_date|payment_method)|computed:(order_number|budget_line|type_name|total_eur|share_percent|imputed_eur|funder_amount|other_amount|payment|status))$/;
  return builtIn.test(info.source || "") ? t(`export_source_${info.source.replace(":", "_")}`) : info.label;
}

const sheetVisible = () => state.tab === "export";

export async function loadExports({ keepView = false } = {}) {
  if (!keepView) editingLayout = false;
  const project = state.current;
  const [data, config, invoices] = await Promise.all([api("GET", "/api/exports", undefined, project), api("GET", "/api/config", undefined, project),
    api("GET", "/api/invoices", undefined, project)]);
  if (!sheetVisible() || state.current !== project) return;
  state.exports = data;
  state.exportTypes = config.invoice_types;
  state.invoices = invoices;
  state.exportDraft = clone(data.layouts);
  state.exportSaved = clone(data.layouts);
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
    if (flag) flag.textContent = t("export_dirty");
    for (const action of document.querySelectorAll("[data-needs-save]")) action.disabled = true;
    document.getElementById("export-save-note")?.removeAttribute("hidden");
    schedulePreview();
  }
}

function options(list, value) {
  return list.map(([key, message]) => {
    const option = el("option", { value: key, selected: key === value });
    return bindTranslation(option, () => { option.textContent = t(message); });
  });
}

// ---------- layout picker ----------
function picker() {
  const layout = current();
  const label = (tag, key, attrs = {}) => {
    const node = el(tag, attrs);
    return bindTranslation(node, () => { node.textContent = t(key); });
  };
  const action = (key, onclick) => {
    const node = button("", onclick);
    return bindTranslation(node, () => { node.textContent = t(key); });
  };
  const select = el("select", { id: "export-layout-select", onchange: () => {
    selectLayout(select.value);
    document.getElementById("export-layout-select")?.focus();
  } },
    state.exportDraft.map(l => el("option", { value: l.id, text: l.name, selected: l.id === state.exportLayout })));
  const add = (base) => {
    const name = uniqueName(base ? t("export_layout_copy", { name: base.name }) : t("export_new_layout"));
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
    if (!(await askConfirm(() => t("export_delete_confirm", { name: layout.name, history: saved ? t("export_delete_history") : "" }), () => t("export_delete_title")))) return;
    state.exportDraft = state.exportDraft.filter(l => l !== layout);
    state.exportLayout = state.exportDraft[0]?.id ?? null;
    markDirty(true);
    document.getElementById("export-layout-select")?.focus();
  };
  const file = el("input", { type: "file", accept: ".json", hidden: true, onchange: () => importLayout(file) });
  const saved = layout && !state.exportUnsaved.has(layout.id);
  const management = el("details", { class: "layout-management", onkeydown: event => {
    if (event.key === "Escape" && management.open) {
      event.stopPropagation();
      management.open = false;
      management.querySelector("summary")?.focus();
    }
  } },
    label("summary", "export_manage_layouts"),
    el("div", { class: "action-row" },
      action("export_new_layout", () => add(null)),
      layout ? action("export_duplicate_layout", () => add(layout)) : null,
      layout ? action("export_delete_layout", remove) : null,
      saved ? label("button", "export_download_layout", { type: "button", class: "ghost", "data-needs-save": "1", disabled: state.exportDirty,
        onclick: () => download(`/api/exports/layout-file?${new URLSearchParams({ layout: layout.id })}`, {}).catch(error => notify(() => error.translation ? error.translation() : error.message, true)) }) : null,
      action("export_import_layout", () => file.click()), file));
  return el("div", { class: "layout-picker" },
    el("div", { class: "toolbar" },
      state.exportDraft.length ? el("label", { class: "inline" }, label("span", "export_layout_label"), select) : label("p", "export_no_layouts", { class: "muted" }),
      !editingLayout ? action("export_edit_layout", () => { editingLayout = true; renderExport(); document.getElementById("export-layouts-title")?.focus(); }) : null),
    editingLayout ? management : null);

}

// A layout file from a colleague or another project: added to the draft, saved with Save changes.
async function importLayout(input) {
  const chosen = input.files[0];
  input.value = "";
  if (!chosen) return;
  try {
    let file;
    try { file = JSON.parse(await chosen.text()); } catch { throw new Error(t("export_import_invalid")); }
    const { layout, unavailable } = await api("POST", "/api/exports/import", { file });
    if (state.exportDraft.some(l => l.id === layout.id)) layout.id = layoutId(layout.name);
    state.exportDraft.push(layout);
    state.exportUnsaved.add(layout.id);
    state.exportLayout = layout.id;
    markDirty(true);
    notify(() => t("export_import_success", { name: layout.name, missing: unavailable.length ? t("export_import_missing", { columns: unavailable.map(h => h || t("export_import_unnamed")).join(", ") }) : "" }), Boolean(unavailable.length));
    document.getElementById("export-layout-name")?.focus();
  } catch (error) { notify(() => error.translation ? error.translation() : error.message, true); }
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
  const sorts = SORTS.some(([key]) => key === sortValue) ? SORTS : [...SORTS, [sortValue, "export_sort_saved"]];
  const sort = el("select", { onchange: () => { layout.sort = sort.value ? sort.value.split(",") : []; markDirty(); } },
    options(sorts, sortValue));
  const locale = el("select", { onchange: () => { layout.locale = locale.value; markDirty(); } },
    options(LOCALES, layout.locale || "es"));
  const label = (key, control) => {
    const text = el("span");
    bindTranslation(text, () => { text.textContent = t(key); });
    return el("label", {}, text, control);
  };
  return el("div", { class: "card" }, el("div", { class: "grid2" },
    label("export_layout_name", name), label("export_sort_rows", sort), label("export_numbers", locale)));
}

function columnRow(layout, column, index) {
  const columns = layout.columns;
  const info = sourceInfo(column.source);
  const title = () => column.header || t("export_column_number", { number: index + 1 });
  const translated = (tag, key, attrs = {}) => {
    const node = el(tag, attrs);
    return bindTranslation(node, () => { node.textContent = t(key); });
  };
  const named = (node, key, params) => bindTranslation(node, () => node.setAttribute("aria-label", t(key, params())));
  const header = el("input", { value: column.header ?? "", maxlength: "200",
    oninput: () => { column.header = header.value; markDirty(); } });
  named(header, "export_column_heading_name", () => ({ number: index + 1 }));
  const format = el("select", { onchange: () => { if (format.value) column.format = format.value; else delete column.format; markDirty(); } },
    options(FORMATS, column.format || ""));
  named(format, "export_column_format_name", () => ({ name: title() }));
  const move = (step, key) => {
    const node = el("button", { type: "button", class: "ghost",
      disabled: index + step < 0 || index + step >= columns.length, "data-move": `${index + step}:${step}`,
      onclick: () => {
        columns.splice(index + step, 0, columns.splice(index, 1)[0]);
        markDirty(true);
        const again = document.querySelector(`#export-columns li:nth-child(${index + step + 1}) [data-move$=":${step}"]`);
        (again && !again.disabled ? again : document.querySelector(`#export-columns li:nth-child(${index + step + 1}) input`))?.focus();
      } });
    return bindTranslation(node, () => { node.textContent = t(key); node.setAttribute("aria-label", t("export_column_action_name", { action: t(key), name: title() })); });
  };
  let what = el("span", { class: "source" });
  bindTranslation(what, () => { what.textContent = sourceLabel(info); });
  if (column.source.startsWith("constant:")) {
    const text = el("input", { value: column.source.slice(9), maxlength: "200",
      oninput: () => { column.source = `constant:${text.value}`; markDirty(); } });
    named(text, "export_column_fixed_name", () => ({ name: title() }));
    what = el("label", { class: "inline" }, translated("span", "export_column_fixed"), text);
  }
  const remove = el("button", { type: "button", class: "ghost",
    onclick: () => { columns.splice(index, 1); markDirty(true); document.getElementById("export-add-source")?.focus(); } });
  bindTranslation(remove, () => { remove.textContent = t("export_column_remove"); remove.setAttribute("aria-label", t("export_column_action_name", { action: t("export_column_remove"), name: title() })); });
  const actions = el("div", { class: "action-row column-actions" }, move(-1, "export_column_move_up"), move(1, "export_column_move_down"), remove);
  named(actions, "export_column_actions", () => ({ name: title() }));
  return el("li", { class: "export-column" },
    el("label", {}, translated("span", "export_column_heading"), header),
    el("div", { class: "column-source" },
      translated("span", "export_column_source", { class: "column-source-label" }), what,
      info.available ? null : translated("span", "export_column_unavailable", { class: "warning-text small" })),
    el("label", {}, translated("span", "export_column_format"), format), actions);
}

function columnsEditor(layout) {
  const choices = state.exports.sources.filter(s => s.available && s.source !== "blank" && !s.source.startsWith("constant:"));
  const label = (tag, key, attrs = {}) => {
    const node = el(tag, attrs);
    return bindTranslation(node, () => { node.textContent = t(key); });
  };
  const action = (key, onclick) => {
    const node = button("", onclick);
    return bindTranslation(node, () => { node.textContent = t(key); });
  };
  const source = el("select", { id: "export-add-source" },
    choices.map(s => {
      const option = el("option", { value: s.source });
      return bindTranslation(option, () => { option.textContent = sourceLabel(s); });
    }));
  bindTranslation(source, () => source.setAttribute("aria-label", t("export_column_select")));
  const push = (column) => { layout.columns.push(column); markDirty(true); document.getElementById("export-add-source")?.focus(); };
  return el("section", { class: "card" }, label("h4", "export_columns"),
    layout.columns.length ? el("ol", { id: "export-columns", class: "export-columns" },
      layout.columns.map((column, index) => columnRow(layout, column, index)))
      : label("p", "export_columns_empty", { class: "muted" }),
    el("div", { class: "toolbar" }, source,
      action("export_column_add", () => {
        const selected = choices.find(s => s.source === source.value);
        push({ header: selected ? sourceLabel(selected) : "", source: source.value });
      }),
      action("export_column_add_empty", () => push({ header: "", source: "blank" })),
      action("export_column_add_fixed", () => push({ header: "", source: "constant:" }))));
}

function saveBar() {
  const flag = el("span", { id: "export-dirty-flag", class: "dirty" });
  bindTranslation(flag, () => { flag.textContent = state.exportDirty ? t("export_dirty") : ""; });
  const discard = button("", async () => { if (await confirmLeave()) { state.exportDirty = false; await loadExports({ keepView: true }); } });
  bindTranslation(discard, () => { discard.textContent = t("export_discard"); });
  const save = button("", saveLayouts, "primary");
  bindTranslation(save, () => { save.textContent = t("export_save_changes"); });
  return el("div", { class: "savebar" },
    flag, discard, save);
}

async function saveLayouts() {
  const panel = document.getElementById("panel-export-layouts");
  const project = state.current;
  const submitted = clone(state.exportDraft);
  panel.inert = true;
  try {
    const { changes } = await api("PUT", "/api/exports", { value: submitted, expected: state.exportSaved }, project);
    if (state.current !== project || !sheetVisible()) return;
    state.exportDirty = false;
    state.exportUnsaved = new Set();
    if (state.exportLayout) localStorage.setItem(storageKey(), state.exportLayout);
    notify(() => changes ? t("export_saved") : t("export_unchanged"));
    await loadExports({ keepView: true });
  } catch (error) { notify(() => error.translation ? error.translation() : error.message, true); }
  finally { panel.inert = false; }
}

// ---------- selection ----------
export function selectionBody() {
  const s = state.exportSelection;
  if (s.mode === "ids") return { invoices: [...state.exportPick], include_drafts: !!s.includeDrafts };
  if (s.mode === "filter") {
    return Object.fromEntries(Object.entries({ include_drafts: !!s.includeDrafts, type_id: s.type, date_from: s.from, date_to: s.to }).filter(([, v]) => v));
  }
  return { include_drafts: !!s.includeDrafts };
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
  const translated = (tag, key, params = {}) => {
    const node = el(tag);
    return bindTranslation(node, () => { node.textContent = t(key, params); });
  };
  const radio = (mode, key, params = {}) => el("label", { class: "radio" },
    el("input", { type: "radio", name: "export-mode", value: mode, checked: s.mode === mode,
      onchange: () => { s.mode = mode; renderExport(); focusMode(mode); } }), translated("span", key, params));
  const type = el("select", { onchange: () => { s.type = type.value; schedulePreview(); } },
    el("option", { value: "" }),
    state.exportTypes.map(t => el("option", { value: t.id, text: t.name, selected: t.id === s.type })));
  bindTranslation(type.options[0], () => { type.options[0].textContent = t("export_all_types"); });
  const date = (key, label) => el("label", {}, translated("span", label), el("input", { type: "date", value: s[key],
    onchange: (event) => { s[key] = event.target.value; schedulePreview(); } }));
  const names = new Map(state.invoices.map(i => [i.id, i.file]));
  const picked = [...state.exportPick].filter(id => names.has(id));
  const clear = button("", () => { state.exportPick.clear(); renderExport(); focusMode("ids"); });
  bindTranslation(clear, () => { clear.textContent = t("export_clear_selection"); });
  return el("fieldset", { class: "card" }, translated("legend", "export_invoices"),
    radio("all", "export_all_invoices"), radio("filter", "export_filter"),
    s.mode === "filter" ? el("div", { class: "grid2" }, el("label", {}, translated("span", "export_invoice_type"), type),
      date("from", "export_date_from"), date("to", "export_date_to")) : null,
    radio("ids", "export_selected", { count: picked.length }),
    s.mode === "ids" ? el("div", {},
      state.invoices.map(invoice => el("label", { class: "radio" },
        el("input", { type: "checkbox", checked: state.exportPick.has(invoice.id), onchange: event => {
          if (event.target.checked) state.exportPick.add(invoice.id); else state.exportPick.delete(invoice.id);
          renderExport();
        } }), invoice.file)),
      picked.length ? clear : null) : null,
    el("label", { class: "radio" }, el("input", { type: "checkbox", checked: !!s.includeDrafts,
      onchange: event => { s.includeDrafts = event.target.checked; renderExport(); } }), translated("span", "export_include_drafts")));
}

// ---------- preview and actions ----------
// Copy only what the current draft and selection give: forget the old preview until the new one arrives.
function setCopyEnabled(enabled) {
  for (const action of document.querySelectorAll("[data-needs-preview]")) action.disabled = !enabled;
}

// Drafts are scoped to this project, layout and selection, and survive a page refresh.
function rowsKey(layout) {
  return `export-rows:${JSON.stringify([state.current, layout.id, selectionBody()])}`;
}

function readRowsDraft(key) {
  try { return JSON.parse(sessionStorage.getItem(key) || "null"); } catch { return null; }
}

window.addEventListener("beforeunload", event => {
  try {
    if (Object.keys(sessionStorage).some(key => key.startsWith("export-rows:"))) event.preventDefault();
  } catch { /* Storage is unavailable. */ }
});

function schedulePreview() {
  state.exportPreview = null;
  previewRequest++;
  setCopyEnabled(false);
  clearTimeout(previewTimer);
  previewTimer = setTimeout(() => loadPreview().catch(error => notify(() => error.translation ? error.translation() : error.message, true)), 300);
}

async function loadPreview() {
  const project = state.current;
  const box = document.getElementById("export-preview");
  const status = document.getElementById("export-preview-status");
  const layout = current();
  if (!box || !status || !layout) return;
  const request = ++previewRequest;
  if (!layout.columns.length) {
    box.replaceChildren();
    status.className = "small muted";
    bindTranslation(status, () => { status.textContent = t("export_preview_add_column"); });
    return;
  }
  let data;
  try {
    data = await api("POST", "/api/exports/rows", { layout, saved_layout: savedLayout(layout), selection: selectionBody() }, project);
  } catch (error) {
    if (request === previewRequest && state.current === project) {
      box.replaceChildren();
      status.className = "small warning-text";
      bindTranslation(status, () => { status.textContent = error.translation ? error.translation() : error.message; });
    }
    return;
  }
  if (request !== previewRequest || !sheetVisible() || state.current !== project) return;
  const key = rowsKey(layout);
  const draft = readRowsDraft(key);
  const original = clone(data.rows);
  const compatible = !draft || (JSON.stringify(draft.layoutSignature) === JSON.stringify(data.layout_signature) && JSON.stringify(draft.rowIds) === JSON.stringify(data.row_ids) && JSON.stringify(draft.original) === JSON.stringify(original) &&
    JSON.stringify(draft.headers) === JSON.stringify(data.headers));
  data.original = original;
  data.draftKey = key;
  data.staleDraft = !compatible;
  if (compatible && draft) data.rows = draft.rows;
  state.exportPreview = data;
  setCopyEnabled(compatible);
  status.className = "small muted";
  bindTranslation(status, () => {
    const left = data.left_out ? ` · ${t("export_preview_left_out", { count: data.left_out })}` : "";
    status.textContent = `${t("export_preview_rows", { count: data.row_count })} ${t("export_preview_invoices", { count: data.invoice_count })}${left}`;
  });
  const reset = button(t("export_reset_edits"), () => { sessionStorage.removeItem(key); loadPreview(); });
  bindTranslation(reset, () => { reset.textContent = t("export_reset_edits"); });
  const copyPrevious = button(t("export_copy_previous"), () => copyText(clipboardTable(draft, true), () => t("export_previous_copied")));
  bindTranslation(copyPrevious, () => { copyPrevious.textContent = t("export_copy_previous"); });
  const explanation = el("p", { class: "small muted" });
  bindTranslation(explanation, () => { explanation.textContent = t(compatible ? "export_preview_edit" : "export_preview_stale"); });
  const cellInput = (node, i, j) => bindTranslation(node, () => node.setAttribute("aria-label", t("export_preview_cell", { column: data.headers[j] || t("export_preview_column", { number: j + 1 }), row: i + 1 })));
  box.replaceChildren(...[
    explanation,
    !compatible ? copyPrevious : null,
    draft ? reset : null,
    ...(data.left_out_invoices || []).map(item => {
      const notice = el("p", { class: "small warning-text" });
      const keys = { "not checked yet": "export_reason_unchecked", "review not confirmed": "export_reason_unconfirmed" };
      return bindTranslation(notice, () => { notice.textContent = `${item.filename}: ${keys[item.reason] ? t(keys[item.reason]) : item.reason}`; });
    }),
    el("div", { id: "export-invoice-pdfs", class: "action-row" }),
    el("div", { class: "table-wrap" }, el("table", { class: "plain", "aria-labelledby": "export-preview-status" },
      el("thead", {}, el("tr", {}, data.headers.map(h => el("th", { scope: "col", text: h })))),
      el("tbody", {}, data.rows.map((row, i) => el("tr", {}, row.map((cell, j) => el("td", {},
        cellInput(el("input", { type: "text", value: cell, maxlength: String(CELL_LIMIT), disabled: !compatible,
          onbeforeinput: event => {
            const input = event.target;
            if (event.data && input.value.length - (input.selectionEnd - input.selectionStart) + event.data.length > CELL_LIMIT) {
              event.preventDefault();
              notify(() => t("export_cell_limit"), true);
            }
          },
          onpaste: event => {
            const input = event.target;
            const text = event.clipboardData?.getData("text") || "";
            if (input.value.length - (input.selectionEnd - input.selectionStart) + text.length > CELL_LIMIT) {
              event.preventDefault();
              notify(() => t("export_paste_limit"), true);
            }
          },
          oninput: event => {
            const previous = data.rows[i][j];
            data.rows[i][j] = event.target.value;
            try {
              sessionStorage.setItem(key, JSON.stringify({ headers: data.headers, layoutSignature: data.layout_signature, rowIds: data.row_ids, original, rows: data.rows }));
              if (!reset.isConnected) box.insertBefore(reset, box.lastChild);
            } catch {
              data.rows[i][j] = previous;
              event.target.value = previous;
              notify(() => t("export_storage_error"), true);
            }
          } }), i, j))))))))
  ].filter(Boolean));
  const pdfs = document.getElementById("export-invoice-pdfs");
  for (const id of new Set(data.row_ids.map(row => row[0]))) {
    const name = state.invoices.find(item => item.id === id)?.file || id;
    const pdf = button("", () => download(`/api/export/invoice-pdf/${encodeURIComponent(id)}`, {}).catch(error => notify(() => error.translation ? error.translation() : error.message, true)));
    bindTranslation(pdf, () => { pdf.textContent = `${t("export_results_pdf")}: ${name}`; });
    pdfs.append(pdf);
  }
}

async function download(path, body) {
  // Protected downloads need POST: browsers send no Origin on a same-origin GET.
  const options = { method: "POST", headers: { ...authHeaders(), "Content-Type": "application/json" }, body: JSON.stringify(body ?? {}) };
  const response = await fetch(projectUrl(path), options);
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

function actions(layout) {
  const copy = (key, message) => async () => {
    const data = state.exportPreview;
    if (!current()?.columns.length) { notify(() => t("export_no_columns"), true); return; }
    if (!data) { notify(() => t("export_preview_updating"), true); return; }
    if (!data.row_count) { notify(() => t("export_no_rows"), true); return; }
    try {
      const project = state.current;
      const response = await fetch(projectUrl("/api/exports/download", project), { method: "POST",
        headers: { ...authHeaders(), "Content-Type": "application/json" }, body: JSON.stringify({ layout, saved_layout: savedLayout(layout),
          selection: selectionBody(), format: key, original: data.original, rows: data.rows,
          row_ids: data.row_ids, layout_signature: data.layout_signature }) });
      if (!response.ok) {
        const error = await response.json().catch(() => ({}));
        const translation = () => error.error ? serverError(error.error) : t("export_download_failed", { status: response.status });
        throw Object.assign(new Error(translation()), { translation });
      }
      const text = await response.text();
      if (state.exportPreview !== data || state.current !== project) return;
      copyText(text, message);
    } catch (error) { notify(() => t("export_check_data_error", { error: error.translation ? error.translation() : error.message }), true); }
  };
  const copyButton = (label, key, message, style = "ghost") => {
    const node = el("button", { type: "button", class: style,
      "data-needs-preview": "1", disabled: !state.exportPreview, onclick: copy(key, message) });
    bindTranslation(node, () => { node.textContent = t(label); });
    return node;
  };
  const fileAction = (label, format) => {
    const node = el("button", { type: "button", class: "ghost", "data-needs-preview": "1",
    disabled: !state.exportPreview, onclick: async () => {
      const data = state.exportPreview;
      if (!data || data.staleDraft) return;
      try { await download("/api/exports/download", { layout, saved_layout: savedLayout(layout), selection: selectionBody(), format, original: data.original, rows: data.rows, row_ids: data.row_ids, layout_signature: data.layout_signature }); } catch (error) { notify(() => error.translation ? error.translation() : error.message, true); }
    } });
    bindTranslation(node, () => { node.textContent = t(label); });
    return node;
  };
  const note = el("span", { id: "export-save-note", class: "small muted", hidden: !state.exportDirty });
  bindTranslation(note, () => { note.textContent = t("export_save_to_download"); });
  return el("div", { class: "action-row" },
    copyButton("export_copy_headings", "tsv", () => t("export_headings_copied"), "primary"),
    copyButton("export_copy_rows", "tsv_rows_only", () => t("export_rows_copied")),
    fileAction("export_download_excel", "xlsx"), fileAction("export_download_csv", "csv"), note);
}

export function renderExport() {
  try { sessionStorage.setItem(`export-selection:${state.current}`, JSON.stringify({ selection: state.exportSelection, ids: [...state.exportPick] })); } catch { /* Storage is unavailable. */ }
  const panel = document.getElementById("panel-export-layouts");
  if (!state.exports) return;
  const layout = current();
  state.exportPreview = null;
  const back = async event => {
    if (!editingLayout) {
      event.currentTarget.dispatchEvent(new CustomEvent("back-to-export", { bubbles: true }));
      return;
    }
    if (state.exportDirty && !(await confirmLeave())) return;
    if (state.exportDirty) {
      await loadExports();
    } else {
      editingLayout = false;
      renderExport();
    }
    document.getElementById("export-layouts-title")?.focus();
  };
  const label = (tag, key, attrs = {}) => {
    const node = el(tag, attrs);
    return bindTranslation(node, () => { node.textContent = t(key); });
  };
  const backButton = el("button", { type: "button", class: "ghost back-button", text: "←", onclick: back });
  bindTranslation(backButton, () => { const name = t("export_back_export"); backButton.setAttribute("aria-label", name); backButton.title = name; });
  panel.replaceChildren(...[
    editingLayout ? el("div", { class: "section-head" }, backButton,
      el("div", {}, label("h3", "export_edit_heading", { id: "export-layouts-title", tabindex: "-1" }),
      label("p", "export_edit_description", { class: "muted" }))) : null,
    picker(),
    ...(editingLayout ? [layout ? layoutOptions(layout) : null, layout ? columnsEditor(layout) : null, saveBar()] : [
      selectionBox(),
      layout ? el("section", { class: "card" }, label("h4", "export_preview_title"), actions(layout),
        label("p", "export_preview_loading", { id: "export-preview-status", class: "small muted", role: "status", "aria-live": "polite" }),
        el("div", { id: "export-preview" })) : null,
    ])].filter(Boolean));
  if (layout && !editingLayout) schedulePreview();
}
