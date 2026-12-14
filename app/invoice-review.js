import {
  api, askConfirm, bindTranslation, button, confirmDelete, confirmLeave, copiedRequest, reconcileCopiedRequest, copyText, el, notify, pill, projectUrl, promptButton, state, when
} from "./workspace.js";
import { locale, t } from "./i18n.js";

const STATUS_KEYS = { passes: "passes", "no applicable rules": "no_applicable_rules", "fails rules": "fails_rules", "needs a look": "needs_a_look", "not checked": "not_checked" };
const OUTCOMES = ["passed", "failed", "unclear", "not_applicable"];
function statusLabel(status) {
  return Object.hasOwn(STATUS_KEYS, status) ? t(`invoice_status_${STATUS_KEYS[status]}`) : status;
}

function statusPill(status) {
  const node = pill("", status);
  return bindTranslation(node, () => { node.textContent = statusLabel(status); });
}
function confirmedResultPill() {
  const node = pill("", "reviewed");
  return bindTranslation(node, () => { node.textContent = t("invoice_confirmed_result"); });
}
const outcomeLabel = value => OUTCOMES.includes(value) ? t(`finding_outcome_${value}`) : value;
const coverageState = result => result?.coverage?.state || "unknown";
function coveragePill(result) {
  const node = pill("", coverageState(result) === "complete" ? "reviewed" : "unclear");
  return bindTranslation(node, () => { node.textContent = t(`coverage_${coverageState(result)}`); });
}
const DEFAULT_LINE = { description: null, amount: null, percent: "100", funder_percent: null };
// The expense lines being edited for the open invoice; sent with the review only when changed.
let expense = null;

let invoiceScope = 0;
let loadedProject = null;
let loadingRequest = null;
let editingCandidate = false;
let inboxStatus = { project: null, count: null };

function updateCheckButtons(project, count) {
  inboxStatus = { project, count };
  document.querySelectorAll("[data-check-request]").forEach(control => {
    if (control.dataset.checkProject !== project) return;
    control.dispatchEvent(new Event("check-status-change"));
  });
  document.querySelectorAll("[data-check-hint]").forEach(hint => {
    if (hint.dataset.checkProject !== project) return;
    hint.dispatchEvent(new Event("check-status-change"));
  });
}

document.addEventListener("invoice-inbox-status", event => {
  if (event.detail.project === state.current) updateCheckButtons(event.detail.project, event.detail.count);
});

function guardedCheckButton(label, request, project, scope, style = "ghost", ids = []) {
  const control = button(typeof label === "function" ? label() : label, async () => {
    try {
      const proposals = await api("GET", "/api/proposals", undefined, project);
      if (!control.isConnected || !currentInvoiceScope(project, scope)) return;
      const count = proposals.rules.length + proposals.changes.length;
      updateCheckButtons(project, count);
      if (count) {
        document.getElementById("invoice-detail").dispatchEvent(new CustomEvent("review-inbox"));
        return;
      }
      const snapshots = new Map(state.invoices.map(invoice => [invoice.id, invoice]));
      if (await copyText(typeof request === "function" ? request() : request, () => t("handoff_check"))) {
        ids.forEach(id => copiedRequest(project, id, JSON.stringify(snapshots.get(id) || {})));
        if (currentInvoiceScope(project, scope)) {
          renderInvoiceList(project, scope);
          updateCheckButtons(project, inboxStatus.count);
        }
      }
    } catch (error) { notify(() => t("check_inbox_error", { error: error.translation ? error.translation() : error.message }), true); }
  }, style);
  control.dataset.checkRequest = "";
  control.dataset.checkProject = project;
  const render = () => { control.textContent = inboxStatus.project === project && inboxStatus.count
    ? t("check_inbox_first") : typeof label === "function" ? label() : label; };
  control.addEventListener("check-status-change", render);
  bindTranslation(control, render);
  return control;
}
const reviewResult = () => editingCandidate ? state.detail.candidate.result : state.detail.result;

function currentInvoiceScope(project, scope) {
  return project && project === state.current && scope === invoiceScope && state.tab === "invoices";
}

export function invalidateInvoiceRequests() {
  invoiceScope++;
  loadedProject = null;
  loadingRequest = null;
  state.detailRequest++;
}

export function clearInvoices() {
  invalidateInvoiceRequests();
  inboxStatus = { project: null, count: null };
  loadedProject = null;
  loadingRequest = null;
  Object.assign(state, { invoices: [], selected: null, detail: null, listScroll: 0 });
  displayInvoiceView(false);
  document.getElementById("invoice-detail").replaceChildren();
  const count = document.getElementById("invoice-count");
  bindTranslation(count, () => { count.textContent = ""; });
  document.getElementById("invoice-list").replaceChildren();
  document.getElementById("invoice-rules-status").replaceChildren();
}

export async function loadInvoices({ poll = false } = {}) {
  const project = state.current;
  const scope = invoiceScope;
  if (!currentInvoiceScope(project, scope) || (poll && loadingRequest)) return false;
  const request = {};
  loadingRequest = request;
  const current = () => loadingRequest === request && currentInvoiceScope(project, scope);
  const list = document.getElementById("invoice-list");
  const previous = state.invoices;
  const selected = state.selected;
  if (!poll && loadedProject !== project) {
    const loading = el("p", { class: "empty", role: "status" });
    bindTranslation(loading, () => { loading.textContent = t("invoice_list_loading"); });
    list.replaceChildren(loading);
  }
  try {
    const invoices = await api("GET", "/api/invoices", undefined, project);
    if (!current()) return false;
    if (loadedProject !== project || JSON.stringify(invoices) !== JSON.stringify(previous)) {
      state.invoices = invoices;
      loadedProject = project;
      renderInvoiceList(project, scope);
    }
    const selectedItem = invoices.find(invoice => invoice.id === selected);
    if (poll && selected && selected === state.selected && state.detail) {
      const changed = selectedItem && (selectedItem.revision !== state.detail.revision ||
        selectedItem.pending_recheck !== (state.detail.candidate?.revision || null));
      if (changed && state.reviewDirty) {
        const detail = document.getElementById("invoice-detail");
        if (!detail.querySelector(".newer-result-notice")) {
          const notice = el("p", { class: "newer-result-notice", role: "status" });
          bindTranslation(notice, () => { notice.textContent = t("invoice_newer_result"); });
          detail.prepend(notice);
        }
      } else if (changed) {
        await selectInvoice(selected, true, project);
      }
    }
    return current();
  } catch (error) {
    if (!current()) return false;
    if (!poll && loadedProject !== project) {
      const retry = button(t("rule_status_try_again"), () => {
        if (currentInvoiceScope(project, scope)) return loadInvoices();
      });
      bindTranslation(retry, () => { retry.textContent = t("rule_status_try_again"); });
      const failure = el("p", { role: "status" });
      bindTranslation(failure, () => { failure.textContent = t("invoice_list_load_failed"); });
      list.replaceChildren(el("div", { class: "empty" },
        failure, retry));
    } else if (!poll) {
      notify(() => error.translation ? error.translation() : error.message, true);
    }
    return loadedProject === project;
  } finally {
    if (loadingRequest === request) loadingRequest = null;
  }
}

export function displayInvoiceView(showDetail) {
  document.getElementById("invoice-home").hidden = showDetail;
  document.getElementById("invoice-detail").hidden = !showDetail;
}

export async function backToList() {
  const project = state.current;
  const scope = invoiceScope;
  if (state.reviewDirty && !(await confirmLeave())) return;
  if (!currentInvoiceScope(project, scope)) return;
  const id = state.selected;
  Object.assign(state, { selected: null, detail: null, reviewDirty: false });
  state.detailRequest++;
  displayInvoiceView(false);
  await loadInvoices();
  if (!currentInvoiceScope(project, scope) || state.selected) return;
  document.querySelector(`[data-invoice-id="${CSS.escape(id)}"]`)?.focus({ preventScroll: true });
  window.scrollTo(0, state.listScroll);
}

function updateExportPick() {
  const known = new Set(state.invoices.map(i => i.id));
  for (const id of state.exportPick) if (!known.has(id)) state.exportPick.delete(id);
  document.getElementById("export-pick-bar").hidden = !state.exportPick.size;
  const exportButton = document.getElementById("export-selected-btn");
  bindTranslation(exportButton, () => { exportButton.textContent = t("invoice_export_selected", { count: state.exportPick.size }); });
}

export function clearExportPick() {
  state.exportPick.clear();
  for (const box of document.querySelectorAll("#invoice-list .export-check")) box.checked = false;
  updateExportPick();
}

function renderInvoiceList(project, scope) {
  state.invoices.forEach(invoice => reconcileCopiedRequest(project, invoice));
  updateCheckButtons(project, inboxStatus.count);
  updateExportPick();
  const list = document.getElementById("invoice-list");
  const focused = list.contains(document.activeElement) ? document.activeElement.dataset.invoiceId : null;
  if (!state.invoices.length) {
    const count = document.getElementById("invoice-count");
    bindTranslation(count, () => { count.textContent = project === state.current && scope === invoiceScope ? t("invoice_list_empty_count") : ""; });
    const help = el("p", { class: "empty" });
    bindTranslation(help, () => { help.textContent = t("invoice_list_empty_help"); });
    list.replaceChildren(help);
    return;
  }
  const groups = [
    { key: "review", name: "invoice_queue_review", items: state.invoices.filter(i => i.source_missing || i.result_error || i.pending_recheck || (i.has_result && i.review_status !== "confirmed")) },
    { key: "pending", name: "invoice_queue_pending", items: state.invoices.filter(i => !i.has_result && !i.result_error) },
    { key: "confirmed", name: "invoice_queue_confirmed", items: state.invoices.filter(i => !i.source_missing && i.has_result && !i.result_error && !i.pending_recheck && i.review_status === "confirmed") },
  ];
  const count = document.getElementById("invoice-count");
  bindTranslation(count, () => { count.textContent = project === state.current && scope === invoiceScope ? t("invoice_list_summary", {
    total: state.invoices.length, review: groups[0].items.length, pending: groups[1].items.length
  }) : ""; });
  const row = inv => {
    let action = "invoice_action_open";
    if (inv.source_missing) action = "invoice_source_missing_action";
    else if (inv.identity_error) action = "invoice_action_identity";
    else if (inv.result_error) action = "invoice_action_unreadable";
    else if (inv.pending_recheck) action = inv.candidate_origin === "staff_draft" ? "invoice_action_draft" :
      ["assistant_recheck", "rule_recalculation"].includes(inv.candidate_origin) ? "invoice_action_compare" : "invoice_action_pending";
    else if (copiedRequest(project, inv.id)) action = "request_not_started";
    else if (!inv.has_result) action = "invoice_action_unchecked";
    else if (inv.review_status === "draft") action = "invoice_action_continue";
    else if (inv.review_status !== "confirmed") action = "invoice_action_review";
    const pick = el("input", { type: "checkbox", class: "export-check", checked: state.exportPick.has(inv.id),
      onchange: event => {
        if (event.target.checked) state.exportPick.add(inv.id); else state.exportPick.delete(inv.id);
        updateExportPick();
      } });
    bindTranslation(pick, () => pick.setAttribute("aria-label", t("invoice_select_export", { name: inv.file })));
    const actionLabel = el("span", { class: "muted small" });
    bindTranslation(actionLabel, () => { actionLabel.textContent = t(action); });
    return el("li", { class: "pickable" }, pick,
    el("button", { type: "button", "data-invoice-id": inv.id, onclick: () => {
      if (inv.identity_error) {
        notify(() => t("invoice_duplicate_name_error"), true);
        return;
      }
      if (currentInvoiceScope(project, scope)) return selectInvoice(inv.id, false, project);
    } },
      el("span", { class: "name", text: inv.file }),
      el("span", { class: "tags" }, inv.has_result && !inv.result_error ? statusPill(inv.status) : null,
        inv.has_result && !inv.result_error && coverageState(inv) !== "complete" ? coveragePill(inv) : null,
        inv.pending_recheck && inv.reviewed ? confirmedResultPill() : null,
        actionLabel),
      el("span", { class: "chevron", "aria-hidden": true, text: "›" })));
  };
  list.replaceChildren(...groups.map(group => {
    const copy = group.key === "pending" && group.items.length ? guardedCheckButton(
      () => t("invoice_copy_request", { count: group.items.length }),
      () => t("chat_check_many", { project, invoices: group.items.map(invoice => JSON.stringify(invoice.id)).join(", ") }),
      project, scope, "primary", group.items.map(invoice => invoice.id)) : null;
    const heading = el("h3");
    const section = el("section", { class: "invoice-queue" });
    bindTranslation(section, () => {
      const name = t(group.name);
      section.setAttribute("aria-label", name);
      heading.textContent = `${name} · ${group.items.length}`;
    });
    const emptyKeys = { review: "invoice_queue_empty_review", pending: "invoice_queue_empty_pending", confirmed: "invoice_queue_empty_confirmed" };
    const empty = el("p", { class: "muted small" });
    bindTranslation(empty, () => { empty.textContent = t(emptyKeys[group.key]); });
    section.append(el("div", { class: "section-head" }, heading, copy));
    if (copy) {
      const hint = el("p", { class: "muted small", "data-check-hint": "", "data-check-project": project });
      const renderHint = () => { hint.textContent = inboxStatus.project === project && inboxStatus.count
        ? t("check_inbox_hint") : t("check_chat_hint"); };
      hint.addEventListener("check-status-change", renderHint);
      bindTranslation(hint, renderHint);
      section.append(hint);
    }
    section.append(group.items.length ? el("ul", { class: "navigation-list invoice-list" }, group.items.map(row)) : empty);
    return section;
  }));
  if (focused) list.querySelector(`[data-invoice-id="${CSS.escape(focused)}"]`)?.focus({ preventScroll: true });
}

function invoiceHeader(filename, ...actions) {
  const listButton = el("button", { type: "button", class: "ghost back-button", onclick: backToList,
    text: "←" });
  bindTranslation(listButton, () => {
    listButton.setAttribute("aria-label", t("invoice_back"));
    listButton.title = t("invoice_back");
  });
  return el("header", { class: "invoice-header" },
    el("div", { class: "back-heading" }, listButton,
      el("h2", { class: "page-title", tabindex: "-1", text: filename })),
    actions.length ? el("div", { class: "action-row" }, actions) : null);
}

function deleteInvoiceButton(id, filename) {
  const project = state.current;
  const scope = invoiceScope;
  const control = el("button", { type: "button", class: "ghost delete-item", "aria-haspopup": "dialog",
    onclick: async event => {
      const trigger = event.currentTarget;
      if (state.reviewDirty && !(await confirmLeave())) return;
      if (!currentInvoiceScope(project, scope) || state.selected !== id) return;
      try {
        const answer = await confirmDelete("invoice", id, { trigger });
        if (answer !== "deleted" || !currentInvoiceScope(project, scope)) return;
        Object.assign(state, { selected: null, detail: null, reviewDirty: false });
        state.exportPick.delete(id);
        state.detailRequest++;
        displayInvoiceView(false);
        notify(() => t("invoice_deleted", { filename }));
        await loadInvoices();
        document.getElementById("invoice-list")?.querySelector("button, a, [tabindex]")?.focus({ preventScroll: true });
      } catch (error) { notify(() => error.translation ? error.translation() : error.message, true); }
    } });
  bindTranslation(control, () => { control.textContent = t("invoice_delete"); });
  return control;
}

export async function selectInvoice(id, refresh = false, project = state.current) {
  const scope = invoiceScope;
  if (!currentInvoiceScope(project, scope)) return;
  if (id !== state.selected && state.reviewDirty && !(await confirmLeave())) return;
  if (!currentInvoiceScope(project, scope)) return;
  const request = ++state.detailRequest;
  const current = () => request === state.detailRequest && state.selected === id && currentInvoiceScope(project, scope);
  if (!refresh) {
    editingCandidate = false;
    state.listScroll = window.scrollY;
    state.reviewView = "findings";
    state.reviewDirty = false;
    window.scrollTo(0, 0);
  }
  state.selected = id;
  displayInvoiceView(true);
  const detail = document.getElementById("invoice-detail");
  const filename = state.invoices.find(invoice => invoice.id === id)?.file || id;
  if (!refresh || !state.detail) {
    const loading = el("p", { class: "empty", role: "status" });
    bindTranslation(loading, () => { loading.textContent = t("invoice_loading"); });
    detail.replaceChildren(invoiceHeader(filename), loading);
  }
  try {
    const [data, config] = await Promise.all([
      api("GET", `/api/result/${encodeURIComponent(id)}`, undefined, project),
      api("GET", "/api/config", undefined, project),
    ]);
    if (!current() || state.reviewDirty) return;
    state.detail = data;
    state.config = config;
    renderDetail(filename);
  } catch (error) {
    if (current() && !state.reviewDirty) detail.replaceChildren(invoiceHeader(filename), el("p", { class: "empty", role: "alert", text: error.message }));
  }
  if (!refresh && current() && document.activeElement === document.body) detail.querySelector(".page-title").focus({ preventScroll: true });
}

function confirmedValue(result, name) {
  const changes = result.review?.fields || {};
  return Object.hasOwn(changes, name) ? changes[name] : result.fields?.[name]?.value;
}

function candidatePanel(official, candidate, project, invoiceId, readOnly = false) {
  const proposed = candidate.result;
  const comparison = el("div");
  bindTranslation(comparison, () => {
    const differences = [];
    const fieldNames = new Set([...Object.keys(official.fields || {}), ...Object.keys(proposed.fields || {}),
      ...Object.keys(official.review?.fields || {}), ...Object.keys(proposed.review?.fields || {})]);
    const fieldLabel = name => state.config.fields.find(f => f.name === name && f.type_id === proposed.type_id)?.label || name;
    const add = (label, oldValue, newValue) => {
      if (String(oldValue ?? "") !== String(newValue ?? "")) differences.push([label, oldValue ?? "—", newValue ?? "—"]);
    };
    add(t("candidate_type"), official.type_id, proposed.type_id);
    add(t("candidate_status"), statusLabel(official.status), statusLabel(proposed.status));
    add(t("candidate_reason"), official.type_reason, proposed.type_reason);
    add(t("candidate_summary"), official.summary, proposed.summary);
    add(t("candidate_questions"), JSON.stringify(official.questions || []), JSON.stringify(proposed.questions || []));
    add(t("candidate_note"), official.review?.note, proposed.review?.note);
    const location = value => value?.page && value?.box ? t("candidate_location", { page: value.page, box: JSON.stringify(value.box) }) : value?.page ? t("candidate_page_unmarked", { page: value.page }) : t("candidate_no_location");
    for (const name of fieldNames) {
      add(fieldLabel(name), confirmedValue(official, name), confirmedValue(proposed, name));
      add(t("candidate_evidence", { name: fieldLabel(name) }),
        location(official.review?.evidence?.fields?.[name] || official.fields?.[name]),
        location(proposed.review?.evidence?.fields?.[name] || proposed.fields?.[name]));
    }
    const supplierSummary = result => (result.supplier_invoices || []).map((supplier, index) => {
      const corrections = result.review?.supplier_fields?.[String(index)] || {};
      const fields = Object.entries(supplier.fields || {}).map(([name, value]) =>
        `${fieldLabel(name)}: ${Object.hasOwn(corrections, name) ? corrections[name] ?? t("candidate_empty") : value.value ?? t("candidate_empty")}`);
      return t("candidate_supplier", { number: index + 1, page: supplier.page || t("candidate_unknown"), fields: fields.join(", ") });
    }).join(" | ");
    add(t("candidate_suppliers"), supplierSummary(official), supplierSummary(proposed));
    const previous = new Map((official.rule_results || []).map(rule => [rule.rule_id, rule]));
    for (const rule of proposed.rule_results || []) {
      const old = previous.get(rule.rule_id);
      add(rule.name, old ? outcomeLabel(old.outcome) : null, outcomeLabel(rule.outcome));
      add(t("candidate_reason_named", { name: rule.name }), old?.message, rule.message);
      add(t("candidate_evidence", { name: rule.name }),
        location(official.review?.evidence?.rules?.[rule.rule_id] || old?.evidence),
        location(proposed.review?.evidence?.rules?.[rule.rule_id] || rule.evidence));
      previous.delete(rule.rule_id);
    }
    for (const rule of previous.values()) {
      add(rule.name, outcomeLabel(rule.outcome), null);
      add(t("candidate_reason_named", { name: rule.name }), rule.message, null);
      add(t("candidate_evidence", { name: rule.name }), location(official.review?.evidence?.rules?.[rule.rule_id] || rule.evidence), null);
    }
    comparison.replaceChildren(differences.length ? el("div", { class: "table-wrap" }, el("table", { class: "plain" },
      el("thead", {}, el("tr", {}, ["candidate_change", "candidate_confirmed", "candidate_pending"].map(key => el("th", { text: t(key) })))),
      el("tbody", {}, differences.map(row => el("tr", {}, row.map(value => el("td", { text: String(value) }))))))) :
      el("p", { text: t("candidate_no_changes") }));
  });
  const revision = state.detail.revision;
  const scope = invoiceScope;
  const origin = candidate.origin;
  const title = origin === "staff_draft" ? "candidate_title_draft" :
    ["assistant_recheck", "rule_recalculation"].includes(origin) ? "candidate_title_recheck" : "candidate_title_pending";
  const accept = button(t("candidate_accept"), async () => {
    if (!currentInvoiceScope(project, scope) || state.selected !== invoiceId) return;
    if (state.reviewDirty) { notify(() => t("candidate_dirty"), true); return; }
    if (!(await askConfirm(() => t("candidate_accept_confirm"), () => t("candidate_accept_title")))) return;
    if (!currentInvoiceScope(project, scope) || state.selected !== invoiceId) return;
    accept.disabled = true;
    try {
      await api("POST", `/api/result/${encodeURIComponent(invoiceId)}/accept-recheck`, { revision, candidate_revision: candidate.revision }, project);
      if (!currentInvoiceScope(project, scope)) return;
      notify(() => t("candidate_accepted"));
      if (state.selected === invoiceId) await selectInvoice(invoiceId, true, project);
      if (currentInvoiceScope(project, scope)) await loadInvoices();
    } catch (error) {
      if (currentInvoiceScope(project, scope)) notify(() => error.translation ? error.translation() : error.message, true);
    } finally { accept.disabled = false; }
  }, "primary");
  const discard = button(t("candidate_discard"), async () => {
    if (!(await askConfirm(() => t("candidate_discard_confirm"), () => t("candidate_discard_title")))) return;
    if (!currentInvoiceScope(project, scope) || state.selected !== invoiceId) return;
    try {
      await api("POST", `/api/result/${encodeURIComponent(invoiceId)}/discard-candidate`,
        { revision, candidate_revision: candidate.revision }, project);
      editingCandidate = false;
      await selectInvoice(invoiceId, true, project);
      await loadInvoices();
    } catch (error) { notify(() => error.translation ? error.translation() : error.message, true); }
  });
  const edit = origin === "staff_draft" ? button(t("candidate_continue"), () => {
    editingCandidate = true;
    renderDetail(state.invoices.find(invoice => invoice.id === invoiceId)?.file || invoiceId);
  }, "primary") : null;
  bindTranslation(accept, () => { accept.textContent = t("candidate_accept"); });
  bindTranslation(discard, () => { discard.textContent = t("candidate_discard"); });
  if (edit) bindTranslation(edit, () => { edit.textContent = t("candidate_continue"); });
  return el("section", { class: "candidate-panel" }, translatedText("h3", title),
    translatedText("p", "candidate_exports_explanation"), comparison,
    el("details", {}, translatedText("summary", "candidate_inspect_evidence"),
      proposed.summary ? el("p", { text: proposed.summary }) : null,
      proposed.type_reason ? el("p", { text: proposed.type_reason }) : null,
      (proposed.questions || []).map(q => el("p", { text: q })),
      el("ul", {}, (proposed.rule_results || []).map(r => {
        const item = el("li");
        return bindTranslation(item, () => { item.textContent = `${r.name} · ${outcomeLabel(r.outcome)}${r.message ? " — " + r.message : ""}`; });
      })),
      !proposed.source_digest ? translatedText("p", "review_missing_fingerprint", { class: "muted small" }) : null,
      candidate.pages_error ? el("p", { class: "empty", text: candidate.pages_error }) :
        viewer(candidate.pages || [], candidate.marks || [], "recheck")),
    readOnly ? translatedText("p", "invoice_missing_readonly", { class: "small muted" }) :
      el("div", { class: "action-row" }, discard, edit, origin === "staff_draft" ? null : accept));
}

function translatedText(tag, key, attrs = {}) {
  const node = el(tag, attrs);
  bindTranslation(node, () => { node.textContent = t(key); });
  return node;
}

function copiedInvoiceHint(project, id) {
  const hint = el("p", { role: "status", "data-check-hint": "", "data-check-project": project });
  const render = () => {
    hint.hidden = !copiedRequest(project, id);
    hint.textContent = t("request_not_started");
  };
  hint.addEventListener("check-status-change", render);
  bindTranslation(hint, render);
  return hint;
}

function renderDetail(filename) {
  expense = null;
  const { candidate } = state.detail;
  const pages = editingCandidate ? candidate.pages : state.detail.pages;
  const pagesError = editingCandidate ? candidate.pages_error : state.detail.pages_error;
  const result = reviewResult();
  const marks = editingCandidate ? candidate.marks : state.detail.marks;
  const id = state.selected, project = state.current;
  const sourceMissing = Boolean(state.invoices.find(invoice => invoice.id === id)?.source_missing);
  const basePrompt = () => t("chat_invoice_context", { invoice: id, project });
  const checkRequest = candidate || sourceMissing ? null : guardedCheckButton(() => result ? t("check_copy_again") : t("check_copy_one"),
    result ? () => t("chat_recheck", { invoice: basePrompt(), revision: state.detail.revision }) :
      () => t("chat_check_one", { invoice: basePrompt() }), project, invoiceScope, "ghost", [id]);
  const exportAction = result ? el("button", { type: "button", class: "ghost", "aria-haspopup": "dialog",
    "data-export-invoice": id, "data-export-project": project }) : null;
  if (exportAction) bindTranslation(exportAction, () => { exportAction.textContent = t("invoice_export"); });
  const header = invoiceHeader(filename, ...[exportAction, checkRequest, sourceMissing ? null : deleteInvoiceButton(id, filename)].filter(Boolean));
  const copiedHint = copiedInvoiceHint(project, id);
  const container = document.getElementById("invoice-detail");
  if (!result) {
    const help = el("p");
    bindTranslation(help, () => { help.textContent = t("invoice_unchecked_help"); });
    container.replaceChildren(header, copiedHint, help, viewer(pages, []));
    return;
  }
  const type = state.config.invoice_types.find(t => t.id === result.type_id)?.name || result.type_id;
  const count = result.rules_checked ?? (result.rule_results || []).filter(r => r.rule_id !== "DUPLICATE_NUMBER").length;
  const description = el("div", { class: "invoice-description" },
    type ? el("p", { class: "invoice-type", text: type }) : null,
    result.type_reason ? el("p", { text: result.type_reason }) : null,
    result.summary ? el("p", { text: result.summary }) : null);
  const questionsHeading = el("h3", { id: "invoice-questions" });
  bindTranslation(questionsHeading, () => { questionsHeading.textContent = t("invoice_questions"); });
  const questions = result.questions?.length ? [el("section", { class: "questions", "aria-labelledby": "invoice-questions" },
    questionsHeading,
    el("ul", {}, result.questions.map(q => el("li", { text: q }))))] : [];
  const reviewStatus = result.review?.status;
  const reviewPill = pill("", reviewStatus === "confirmed" ? "reviewed" : "");
  bindTranslation(reviewPill, () => { reviewPill.textContent = reviewStatus === "confirmed" ? t("invoice_reviewed") :
    reviewStatus === "draft" ? t("invoice_draft_saved") : t("invoice_awaiting_confirmation"); });
  const checkedCount = el("span", { class: "muted small" });
  bindTranslation(checkedCount, () => { checkedCount.textContent = t("invoice_rules_checked", { count }); });
  const status = el("div", { class: "tags review-state" },
    statusPill(result.status), coveragePill(result),
    reviewPill, checkedCount);
  header.querySelector('.back-heading').append(status);
  const reviewSection = !sourceMissing && (!candidate || editingCandidate) ? reviewBox(result) : null;
  const reviewAction = reviewSection ? button("", () => {
    reviewSection.scrollIntoView({ block: "start" });
    reviewSection.querySelector("h3").focus({ preventScroll: true });
  }, "primary") : null;
  if (reviewAction) {
    bindTranslation(reviewAction, () => { reviewAction.textContent = t("review_heading"); });
    header.insertBefore(reviewAction, header.querySelector('.action-row'));
  }
  const context = el("details", { class: "invoice-context", open: "" },
    translatedText("summary", "invoice_context"), description, ...questions);
  const readOnly = sourceMissing || Boolean(candidate && !editingCandidate);
  const findings = findingsList(result, marks, pages, basePrompt, readOnly);
  const values = fieldsTable(result, marks, pages, readOnly);
  const views = { findings, values, lines: expenseView(result, readOnly) };
  const tabs = { findings: button(t("invoice_findings"), () => switchView("findings")),
    values: button(t("invoice_values"), () => switchView("values")), lines: button(t("invoice_allocations"), () => switchView("lines")) };
  bindTranslation(tabs.findings, () => { tabs.findings.textContent = t("invoice_findings"); });
  bindTranslation(tabs.values, () => { tabs.values.textContent = t("invoice_values"); });
  bindTranslation(tabs.lines, () => { tabs.lines.textContent = t("invoice_allocations"); });
  const switchView = name => {
    state.reviewView = name;
    for (const [key, view] of Object.entries(views)) {
      view.hidden = key !== name;
      tabs[key].setAttribute("aria-pressed", String(key === name));
    }
  };
  switchView(state.reviewView);
  const tabGroup = el("div", { class: "view-tabs", role: "group" }, Object.values(tabs));
  bindTranslation(tabGroup, () => { tabGroup.setAttribute("aria-label", t("invoice_review_content")); });
  const review = el("section", { class: "review-detail",
    tabindex: pages?.length ? "0" : undefined },
    tabGroup, coverageDetails(result),
    ...Object.values(views));
  bindTranslation(review, () => { review.setAttribute("aria-label", t("invoice_review_sections")); });
  if (result.status === "no applicable rules") {
    const rulesButton = button(t("invoice_review_rules"), () => {
      document.getElementById("invoice-detail").dispatchEvent(new CustomEvent("review-rules",
        { bubbles: true, detail: { typeId: result.type_id } }));
    });
    bindTranslation(rulesButton, () => { rulesButton.textContent = t("invoice_review_rules"); });
    status.append(rulesButton);
  }
  const returnToCard = mark => {
    const selector = `[data-evidence-mark="${mark.number}"]`;
    const list = state.reviewView === "findings" ? findings : values;
    const control = list.querySelector(selector) || review.querySelector(selector);
    if (!control) return;
    if (!list.contains(control)) switchView(findings.contains(control) ? "findings" : "values");
    control.focus({ preventScroll: true });
    control.scrollIntoView({ block: "nearest", inline: "nearest" });
  };
  container.replaceChildren(...[header, copiedHint, sourceMissing ? translatedText("p", "invoice_source_missing_help", { role: "status", class: "empty" }) : null, context,
    ...(!result.source_digest ? [translatedText("p", "review_missing_fingerprint", { class: "muted small" })] : []),
    ...(candidate && !editingCandidate ? [candidatePanel(result, candidate, project, id, sourceMissing)] : []),
    el("div", { class: pages?.length ? "detail-grid has-pages" : "detail-grid" },
      review, pagesError ? el("p", { class: "empty", text: pagesError }) : viewer(pages, marks, "invoice", returnToCard)), reviewSection].filter(Boolean));
}

function coverageDetails(result) {
  const coverage = result.coverage || {};
  if (coverageState(result) === "complete") return null;
  const node = el("div", { class: "small muted" });
  return bindTranslation(node, () => {
    if (coverageState(result) === "unknown") {
      node.replaceChildren(...[el("p", { text: t("coverage_unknown_help") }),
        coverage.outdated_rules?.length ? el("p", { text: t("coverage_outdated_summary", { names: coverage.outdated_rules.join(", ") }) }) : null].filter(Boolean));
      return;
    }
    const missing = [...(coverage.unchecked_fields || []).map(name => t("coverage_field_unchecked", { name })),
      ...(coverage.unjudged_visual_rules || []).map(name => t("coverage_visual_unchecked", { name })),
      ...(coverage.unjudged_rules || []).map(name => t("coverage_rule_unchecked", { name })),
      ...(coverage.outdated_rules || []).map(name => t("coverage_rule_outdated", { name }))];
    node.replaceChildren(...[el("p", { text: t("coverage_incomplete_help") }),
      missing.length ? el("ul", {}, missing.map(text => el("li", { text }))) : null].filter(Boolean));
  });
}

function evidenceHeading(card, name, mark, page, pages, location = {}) {
  const headingName = () => typeof name === "function" ? name() : name;
  const reason = location?.unmarked_reason || "";
  const locationText = () => {
    const noLocation = t(location?.status === "not_found" ? "evidence_not_found" : location?.notChecked ? "evidence_not_checked" : "evidence_no_location");
    const label = Number.isInteger(page) ? t("evidence_location", { page }) + (mark ? ` · #${mark.number}` : `, ${t("evidence_not_marked")}`) : noLocation;
    return label + (!mark && reason ? ` · ${reason}` : "");
  };
  if (!Number.isInteger(page) || !pages?.[page - 1]) {
    const label = el("span", { class: "evidence-location" });
    const heading = el("b");
    bindTranslation(heading, () => { heading.textContent = headingName(); });
    bindTranslation(label, () => { label.textContent = locationText(); });
    return el("div", { class: "evidence-heading" }, heading, label);
  }
  const targetId = mark ? `invoice-mark-${mark.number}` : `invoice-page-${page}`;
  const control = button(headingName(), () => {
    const detail = card.closest(".invoice-detail");
    const target = document.getElementById(targetId);
    if (!detail || !target) return;
    detail.querySelector(".evidence-title[aria-pressed=true]")?.setAttribute("aria-pressed", "false");
    detail.querySelector(".document-viewer .hilite")?.classList.remove("hilite");
    control.setAttribute("aria-pressed", "true");
    target.classList.add("hilite");
    target.scrollIntoView({ block: "center", inline: "nearest" });
  }, "evidence-title");
  bindTranslation(control, () => {
    control.textContent = headingName();
    control.setAttribute("aria-label", mark ? t("field_evidence_mark", { name: headingName(), page, mark: mark.number }) : t("field_evidence_page", { name: headingName(), page }));
  });
  control.setAttribute("aria-controls", targetId);
  control.setAttribute("aria-pressed", "false");
  if (mark) control.dataset.evidenceMark = mark.number;
  card.classList.add("evidence-card");
  card.addEventListener("click", event => {
    if (event.defaultPrevented || event.target.closest("a, button, label, input, select, textarea, summary, [contenteditable]")) return;
    const selection = window.getSelection();
    if (selection && !selection.isCollapsed && selection.containsNode(card, true)) return;
    control.focus({ preventScroll: true });
    control.click();
  });
  const label = el("span", { class: "evidence-location" });
  bindTranslation(label, () => { label.textContent = locationText(); });
  return el("div", { class: "evidence-heading" }, control, label);
}

function editEvidence(group, key, name, location, pages, supplierIndex = null) {
  const currentEvidence = () => supplierIndex === null ? reviewResult().review?.evidence?.[group]?.[key] :
    reviewResult().review?.evidence?.supplier_fields?.[String(supplierIndex)]?.[key];
  const assignEvidence = value => {
    const review = reviewResult().review ||= {};
    const evidence = review.evidence ||= { fields: {}, rules: {} };
    if (supplierIndex === null) (evidence[group] ||= {})[key] = value;
    else ((evidence.supplier_fields ||= {})[String(supplierIndex)] ||= {})[key] = value;
    state.reviewDirty = true;
  };
  const edit = button(t(location?.box ? "mark_move" : "mark_add"), () => {
    const saved = currentEvidence() || location;
    const originalPage = saved?.page || 1;
    const originalBox = saved?.box ? [...saved.box] : null;
    const titleKey = originalBox ? "mark_title" : "mark_add_title";
    let box = originalBox ? [...originalBox] : null;
    let zoom = 1;
    let gesture = null;
    const dialog = el("dialog", { class: "mark-editor", "aria-label": t(titleKey, { name }) },
      el("h2", { text: t(titleKey, { name }) }),
      el("p", { class: "small muted", text: t("mark_instructions") }));
    const page = el("select", { "aria-label": t("mark_page") },
      pages.map((_, i) => el("option", { value: String(i + 1), text: t("mark_page_number", { page: i + 1 }) })));
    page.value = String(originalPage);
    const canvas = el("div", { class: "mark-editor-canvas" });
    const image = el("img", { alt: t("mark_document_alt"), draggable: false });
    const rectangle = el("div", { class: "mark-editor-selection", hidden: true, "aria-hidden": "true" });
    for (const corner of ["nw", "ne", "sw", "se"]) {
      rectangle.append(el("span", { class: `mark-editor-handle ${corner}`, "data-corner": corner }));
    }
    canvas.append(image, rectangle);
    const viewport = el("div", { class: "mark-editor-viewport", tabindex: "0", "aria-label": t("mark_viewport") }, canvas);
    viewport.addEventListener("keydown", event => {
      if (!box || !["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(event.key)) return;
      event.preventDefault();
      const dx = event.key === "ArrowLeft" ? -.01 : event.key === "ArrowRight" ? .01 : 0;
      const dy = event.key === "ArrowUp" ? -.01 : event.key === "ArrowDown" ? .01 : 0;
      if (event.shiftKey) {
        box[2] = Math.max(box[0] + .002, Math.min(1, box[2] + dx));
        box[3] = Math.max(box[1] + .002, Math.min(1, box[3] + dy));
      } else {
        const x = Math.max(-box[0], Math.min(1 - box[2], dx));
        const y = Math.max(-box[1], Math.min(1 - box[3], dy));
        box = [box[0] + x, box[1] + y, box[2] + x, box[3] + y];
      }
      syncInputs(); renderBox();
    });
    const message = el("p", { class: "dialog-error", role: "status" });
    const coordinates = ["mark_left", "mark_top", "mark_right", "mark_bottom"].map(label =>
      el("input", { type: "number", min: "0", max: "100", step: "0.1", "aria-label": t("mark_percent", { label: t(label) }) }));
    const syncInputs = () => coordinates.forEach((input, i) => {
      input.value = box ? String(Math.round(box[i] * 1000) / 10) : "";
    });
    function renderBox() {
      rectangle.hidden = !box;
      if (box) Object.assign(rectangle.style, { left: `${box[0] * 100}%`, top: `${box[1] * 100}%`,
        width: `${(box[2] - box[0]) * 100}%`, height: `${(box[3] - box[1]) * 100}%` });
    }
    function loadPage() {
      image.src = projectUrl(pages[Number(page.value) - 1]);
      box = Number(page.value) === originalPage && originalBox ? [...originalBox] : null;
      syncInputs();
      renderBox();
      viewport.scrollTop = 0;
      message.textContent = "";
    }
    page.addEventListener("change", loadPage);
    function point(event) {
      const rect = image.getBoundingClientRect();
      return [Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width)),
        Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height))];
    }
    canvas.addEventListener("pointerdown", event => {
      if (event.button !== 0) return;
      event.preventDefault();
      const corner = event.target.dataset.corner;
      const start = point(event);
      gesture = { start, initial: box ? [...box] : null, mode: corner || (event.target === rectangle ? "move" : "draw") };
      if (gesture.mode === "draw") box = [start[0], start[1], start[0], start[1]];
      canvas.setPointerCapture(event.pointerId);
      renderBox();
    });
    canvas.addEventListener("pointermove", event => {
      if (!gesture) return;
      const end = point(event);
      const { start, initial, mode } = gesture;
      if (mode === "draw") box = [Math.min(start[0], end[0]), Math.min(start[1], end[1]), Math.max(start[0], end[0]), Math.max(start[1], end[1])];
      else if (mode === "move") {
        const dx = Math.max(-initial[0], Math.min(1 - initial[2], end[0] - start[0]));
        const dy = Math.max(-initial[1], Math.min(1 - initial[3], end[1] - start[1]));
        box = [initial[0] + dx, initial[1] + dy, initial[2] + dx, initial[3] + dy];
      } else {
        const oppositeX = mode.includes("w") ? initial[2] : initial[0];
        const oppositeY = mode.includes("n") ? initial[3] : initial[1];
        box = [Math.min(end[0], oppositeX), Math.min(end[1], oppositeY), Math.max(end[0], oppositeX), Math.max(end[1], oppositeY)];
      }
      syncInputs();
      renderBox();
    });
    const endGesture = () => { gesture = null; };
    canvas.addEventListener("pointerup", endGesture);
    canvas.addEventListener("pointercancel", endGesture);
    coordinates.forEach(input => input.addEventListener("input", () => {
      box = coordinates.every(item => item.value !== "") ? coordinates.map(item => Number(item.value) / 100) : null;
      renderBox();
    }));
    const zoomLabel = el("span", { text: "100%" });
    const changeZoom = amount => {
      zoom = Math.max(1, Math.min(3, zoom + amount));
      canvas.style.width = `${zoom * 100}%`;
      zoomLabel.textContent = `${Math.round(zoom * 100)}%`;
    };
    const toolbar = el("div", { class: "mark-editor-toolbar" },
      el("label", {}, t("mark_page"), page),
      el("div", { class: "mark-editor-zoom", role: "group", "aria-label": t("mark_zoom") },
        button("−", () => changeZoom(-0.5)), zoomLabel, button("+", () => changeZoom(0.5))));
    const precise = el("details", { class: "mark-editor-precise" },
      el("summary", { text: t("mark_adjust") }),
      el("p", { class: "small muted", text: t("mark_coordinates_help") }),
      el("div", { class: "grid2" }, coordinates.map((input, i) =>
        el("label", {}, `${t(["mark_left", "mark_top", "mark_right", "mark_bottom"][i])} (%)`, input))));
    const actions = el("div", { class: "mark-editor-actions" },
      button(t("mark_cancel"), () => dialog.close()),
      button(t("mark_remove"), () => {
        assignEvidence({ page: null, box: null, unmarked_reason: t("mark_removed_reason") });
        dialog.close();
        notify(() => t("mark_removed_notice"));
      }),
      button(t("mark_use"), () => {
        if (!box || box.some(v => !Number.isFinite(v) || v < 0 || v > 1) || box[2] - box[0] < .002 || box[3] - box[1] < .002) {
          message.textContent = t("mark_invalid");
          return;
        }
        assignEvidence({ page: Number(page.value), box: [...box] });
        dialog.close();
        notify(() => t("mark_changed"));
      }, "primary"));
    dialog.append(toolbar, viewport, precise, message, actions);
    bindTranslation(dialog, () => {
      dialog.setAttribute("aria-label", t(titleKey, { name }));
      dialog.querySelector("h2").textContent = t(titleKey, { name });
      dialog.querySelector("p").textContent = `${t("mark_instructions")} ${t("mark_keyboard_instructions")}`;
      page.setAttribute("aria-label", t("mark_page"));
      [...page.options].forEach((option, i) => { option.textContent = t("mark_page_number", { page: i + 1 }); });
      image.alt = t("mark_document_alt");
      viewport.setAttribute("aria-label", t("mark_viewport"));
      toolbar.querySelector("label").firstChild.textContent = t("mark_page");
      toolbar.querySelector('[role="group"]').setAttribute("aria-label", t("mark_zoom"));
      precise.querySelector("summary").textContent = t("mark_adjust");
      precise.querySelector("p").textContent = t("mark_coordinates_help");
      const keys = ["mark_left", "mark_top", "mark_right", "mark_bottom"];
      coordinates.forEach((input, i) => {
        const label = t(keys[i]);
        input.setAttribute("aria-label", t("mark_percent", { label }));
        input.parentElement.firstChild.textContent = `${label} (%)`;
      });
      actions.children[0].textContent = t("mark_cancel");
      actions.children[1].textContent = t("mark_remove");
      actions.children[2].textContent = t("mark_use");
    });
    dialog.addEventListener("close", () => { dialog.remove(); edit.focus(); }, { once: true });
    document.getElementById("invoice-detail").append(dialog);
    loadPage();
    dialog.showModal();
    viewport.focus();
  }, "link");
  bindTranslation(edit, () => { edit.textContent = t(location?.box ? "mark_move" : "mark_add"); });
  edit.setAttribute("aria-haspopup", "dialog");
  return edit;
}

function findingCard(rule, review, mark, page, pages, basePrompt, readOnly = false) {
  const card = el("li", { class: `finding ${rule.outcome}` });
  const decision = el("div", { class: "finding-outcome" });
  card.append(evidenceHeading(card, rule.name, mark, page, pages, rule.evidence || {}), decision);
  const key = rule.rule_id;
  if (readOnly) {
    const outcome = pill(outcomeLabel(rule.outcome), rule.outcome);
    bindTranslation(outcome, () => { outcome.textContent = outcomeLabel(rule.outcome); });
    decision.append(outcome);
    if (rule.message) card.append(el("p", { text: rule.message }));
    if (rule.review_reason && rule.ai_message && rule.ai_message !== rule.message) {
      const message = el("p", { class: "small muted" });
      bindTranslation(message, () => { message.textContent = t("finding_assistant_message", { message: rule.ai_message }); });
      card.append(message);
    }
  } else if (key === "DUPLICATE_NUMBER") {
    const outcome = pill(outcomeLabel(rule.outcome), rule.outcome);
    bindTranslation(outcome, () => { outcome.textContent = outcomeLabel(rule.outcome); });
    decision.append(outcome);
    if (rule.message) card.append(el("p", { text: rule.message }));
  } else {
    const automatic = rule.check_outcome || rule.ai_outcome || rule.outcome;
    const assistant = rule.ai_outcome || automatic;
    const aiMessage = rule.ai_message ?? rule.message;
    const options = OUTCOMES.map(value => el("option", { value, text: outcomeLabel(value) }));
    const select = el("select", { value: rule.outcome, "data-rule": key,
      "aria-label": t("finding_decision", { name: rule.name }) }, options);
    // Preserve an explicit legacy choice, even when it matches today's automatic result.
    select.dataset.override = review.rules?.[key] || "";
    decision.append(select);
    const original = el("p", { class: "finding-original" });
    bindTranslation(original, () => { original.textContent = t("finding_assistant_selected", { outcome: outcomeLabel(assistant), message: aiMessage ? " · " + aiMessage : "" }); });
    card.append(original);
    if (automatic !== assistant || (rule.check_message != null && rule.check_message !== aiMessage)) {
      const current = el("p");
      bindTranslation(current, () => { current.textContent = t("finding_current_check", { outcome: outcomeLabel(automatic), message: rule.check_message ? " · " + rule.check_message : "" }); });
      card.append(current);
    }
    const reason = el("textarea", { rows: 2, "data-reason": key, "aria-label": t("finding_reason_for", { name: rule.name }),
      value: review.rule_reasons?.[key] || "", placeholder: t("finding_reason_placeholder") });
    const label = el("label", { class: "finding-reason" }, t("finding_reason_label"), reason);
    const edit = button(t("finding_edit_reason"), () => {
      label.hidden = false;
      edit.hidden = true;
      reason.focus();
    }, "link");
    const reset = button(t("finding_reset"), () => {
      select.value = automatic;
      select.dataset.override = "";
      reason.value = "";
      state.reviewDirty = true;
      update();
      select.focus();
    }, "link");
    reset.dataset.resetFinding = key;
    const update = () => {
      card.classList.remove(...OUTCOMES);
      card.classList.add(select.value);
      select.className = `finding-decision ${select.value}`;
      const changed = Boolean(select.dataset.override || reason.value);
      const required = select.dataset.override && new Set([automatic, select.value]).size === 2 &&
        [automatic, select.value].every(value => value === "passed" || value === "failed");
      label.firstChild.textContent = required ? t("finding_reason_required") : t("finding_reason_label");
      reason.required = Boolean(required);
      label.hidden = !changed;
      edit.hidden = changed;
      reset.hidden = !changed;
    };
    select.addEventListener("change", () => {
      select.dataset.override = select.value === automatic ? "" : select.value;
      state.reviewDirty = true;
      update();
    });
    reason.addEventListener("input", () => {
      state.reviewDirty = true;
      reset.hidden = !reason.value && !select.dataset.override;
    });
    bindTranslation(card, () => {
      options.forEach(option => { option.textContent = outcomeLabel(option.value); });
      select.setAttribute("aria-label", t("finding_decision", { name: rule.name }));
      reason.setAttribute("aria-label", t("finding_reason_for", { name: rule.name }));
      reason.placeholder = t("finding_reason_placeholder");
      edit.textContent = t("finding_edit_reason");
      reset.textContent = t("finding_reset");
      update();
    });
    update();
    card.append(label, el("div", { class: "action-row small" }, edit, reset));
  }
  const question = promptButton(t("finding_copy_question"), () => t("chat_finding", { name: rule.name, rule: key, invoice: basePrompt(), mark: mark ? t("chat_mark", { number: mark.number, page: mark.page }) : "" }), "handoff_question");
  bindTranslation(question, () => { question.textContent = t("finding_copy_question"); });
  card.append(el("div", { class: "action-row small" },
    !readOnly && pages?.length ? editEvidence("rules", key, rule.name, rule.evidence, pages) : null,
    question));
  return card;
}

function sameEvidenceBox(mark, location) {
  return Array.isArray(location?.box) && Array.isArray(mark?.box) &&
    mark.page === location.page && mark.box.length === location.box.length &&
    mark.box.every((value, index) => value === location.box[index]);
}

function findingsList(result, marks, pages, basePrompt, readOnly = false) {
  const items = (result.rule_results || []).map(rule => {
    const mark = marks.find(m => m.rule_id === rule.rule_id && sameEvidenceBox(m, rule.evidence)) ||
      ((result.rule_results || []).filter(r => r.name === rule.name).length === 1 ?
        marks.find(m => !m.rule_id && m.label === rule.name && m.kind === rule.outcome && sameEvidenceBox(m, rule.evidence)) : null);
    const page = mark?.page ?? (rule.evidence ? rule.evidence.page : result.visual?.[rule.rule_id]?.page);
    return findingCard(rule, result.review || {}, mark, page, pages, basePrompt, readOnly);
  });
  if (!items.length) {
    const empty = el("li", { class: "empty" });
    bindTranslation(empty, () => { empty.textContent = t("review_no_rules"); });
    items.push(empty);
  }
  return el("ul", { class: "findings" }, items);
}

function valueEditor(field, input, type) {
  const editorLabel = el("span");
  const editor = el("label", { hidden: true }, editorLabel, input);
  const edit = button(t("value_editor_edit", { name: field.label }), () => {
    const heading = el("h2");
    const dialog = el("dialog", { class: "value-edit-dialog" }, heading);
    const correct = button(t("value_editor_correct"), () => {
      dialog.close();
      editor.hidden = false;
      input.focus();
    });
    correct.autofocus = true;
    const instructions = field.id ? el("button", { type: "button", class: "ghost", text: t("value_editor_instructions"),
      "data-edit-field": field.id, "data-type": type, onclick: () => dialog.close() }) : null;
    const cancel = button(t("value_editor_cancel"), () => dialog.close(), "link");
    bindTranslation(dialog, () => {
      heading.textContent = t("value_editor_edit", { name: field.label });
      dialog.setAttribute("aria-label", heading.textContent);
      correct.textContent = t("value_editor_correct");
      if (instructions) instructions.textContent = t("value_editor_instructions");
      cancel.textContent = t("value_editor_cancel");
    });
    dialog.append(el("div", { class: "value-edit-options" }, correct, instructions, cancel));
    dialog.addEventListener("close", () => dialog.remove(), { once: true });
    document.getElementById("invoice-detail").append(dialog);
    edit.focus({ preventScroll: true });
    dialog.showModal();
  }, "link");
  bindTranslation(editor, () => { editorLabel.textContent = t("value_editor_label"); });
  bindTranslation(edit, () => {
    edit.textContent = t("value_editor_action");
    edit.setAttribute("aria-label", t("value_editor_edit", { name: field.label }));
  });
  edit.setAttribute("aria-haspopup", "dialog");
  return el("div", { class: "inline-edit" }, edit, editor);
}

function fieldsTable(result, marks, pages, readOnly = false) {
  const valueCard = (field, read, value, corrected, input, editor, evidence) => {
    const valueText = el("p", { class: "field-value" });
    const originalText = corrected ? el("p", { class: "small muted" }) : null;
    const correctedPill = corrected ? pill("", "reviewed") : null;
    const uncertainPill = read.status === "uncertain" ? pill("", "unclear") : null;
    const card = el("li", { class: "value-card" }, correctedPill, valueText, originalText,
      uncertainPill, read.note ? el("p", { class: "small", text: read.note }) : null, editor, evidence);
    bindTranslation(card, () => {
      input.setAttribute("aria-label", field.labelText());
      valueText.textContent = value ?? (!corrected && !read.status ? t("evidence_not_checked") : !corrected && read.status === "uncertain" ? t("finding_outcome_unclear") : !corrected && read.status === "not_found" ? t("evidence_not_found") : t("field_no_value"));
      if (originalText) originalText.textContent = t("field_original_value", { value: read.value ?? t("field_no_value") });
      if (correctedPill) correctedPill.textContent = t("field_corrected");
      if (uncertainPill) uncertainPill.textContent = t("field_uncertain");
    });
    return card;
  };
  const original = (result.ai_original || result).fields || {};
  const previous = result.review?.fields || {};
  const configured = state.config.fields.filter(f => f.type_id === result.type_id);
  const byName = new Map(configured.map(f => [f.name, f]));
  for (const f of state.config.standard_fields || []) if (!byName.has(f.name)) byName.set(f.name, f);
  for (const name of Object.keys(original)) if (!byName.has(name)) byName.set(name, { name, label: name });
  // Switched-off fields stay saved but are not shown; they come back when switched on.
  const items = [...byName.values()].filter(f => f.enabled !== false).map(f => {
    const read = original[f.name] || {};
    const corrected = Object.hasOwn(previous, f.name);
    const value = corrected ? previous[f.name] : read.value;
    const located = result.review?.evidence?.fields?.[f.name] || read;
    const mark = marks.find(m => m.label === f.name && sameEvidenceBox(m, located)) || marks.find(m => sameEvidenceBox(m, located));
    const input = el("input", { value: value ?? "", "data-field": f.name,
      oninput: event => { state.reviewDirty = true; event.target.dataset.changed = "1"; } });
    const card = valueCard({ labelText: () => t("field_correct_label", { name: f.label }) }, read, value, corrected, input,
      !readOnly ? valueEditor(f, input, result.type_id) : null,
      !readOnly && pages?.length ? editEvidence("fields", f.name, f.label, (result.review?.evidence?.fields || {})[f.name] || read, pages) : null);
    card.prepend(evidenceHeading(card, f.label, mark, mark?.page ?? located.page, pages, { ...located, notChecked: !read.status && !corrected }));
    return card;
  });
  for (const [index, supplier] of (result.supplier_invoices || []).entries()) {
    const corrections = result.review?.supplier_fields?.[String(index)] || {};
    const supplierNames = new Set(["vendor_name", "vendor_tax_id", "vendor_address", "supplier",
      "supplier_name", "supplier_tax_id", "supplier_address", "supplier_invoice_number",
      "supplier_invoice_date", "total_amount", "currency", "item_description"]);
    for (const rule of state.config.rules || []) {
      if (rule.document_scope === "supplier_invoice" && rule.field) supplierNames.add(rule.field);
    }
    const supplierValues = new Map(
      [...byName.values()].filter(field => field.enabled !== false && supplierNames.has(field.name)).map(field => [field.name, supplier.fields?.[field.name] || {}])
    );
    for (const [name, read] of Object.entries(supplier.fields || {})) {
      if (byName.get(name)?.enabled !== false) supplierValues.set(name, read);
    }
    const entries = [...supplierValues].map(([name, read]) => {
      const field = byName.get(name) || { name, label: name };
      const corrected = Object.hasOwn(corrections, name);
      const value = corrected ? corrections[name] : read.value;
      const located = result.review?.evidence?.supplier_fields?.[String(index)]?.[name] || read;
      const mark = marks.find(m => m.label === `supplier_invoice_${index + 1}.${name}` && sameEvidenceBox(m, located)) ||
        marks.find(m => sameEvidenceBox(m, located));
      const input = el("input", { value: value ?? "", "data-supplier-index": String(index),
        "data-supplier-field": name,
        oninput: event => { state.reviewDirty = true; event.target.dataset.changed = "1"; } });
      const card = valueCard({ labelText: () => t("field_supplier_correct_label", { name: field.label, number: index + 1 }) }, read, value, corrected, input,
        !readOnly ? valueEditor({ label: field.label }, input, result.type_id) : null,
        !readOnly && pages?.length && Object.hasOwn(supplier.fields || {}, name) ? editEvidence("supplier_fields", name, field.label, located, pages, index) : null);
      card.prepend(evidenceHeading(card, () => t("field_supplier_heading", { number: index + 1, name: field.label }), mark, mark?.page ?? located.page, pages, { ...located, notChecked: !read.status && !corrected }));
      return card;
    });
    items.push(...entries);
  }
  if (!items.length) {
    const empty = el("li", { class: "empty" });
    bindTranslation(empty, () => { empty.textContent = t("review_no_fields"); });
    items.push(empty);
  }
  return el("ul", { class: "findings" }, items);
}

// ---------- expense lines ----------
function decimalComma(value) {
  if (value === null || value === undefined) return "";
  return String(value).replace(/[.,]/, locale() === "es" ? "," : ".");
}

function formatAllocationNumber(value) {
  if (value === null || value === undefined) return "";
  return new Intl.NumberFormat(locale(), { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(Number(value));
}

function computedText(line) {
  const setup = state.detail.expense_setup;
  if (!line) return t("allocation_preview_help");
  if (line.total_eur === null) {
    if (!line.paid_in_reporting_currency && !setup.exchange_rate) return t("allocation_no_rate");
    return t("allocation_no_amount");
  }
  const cur = setup.reporting_currency || "EUR";
  const split = line.funder_amount === null ? t("allocation_unsplit") : t("allocation_split", { funder: formatAllocationNumber(line.funder_amount), other: formatAllocationNumber(line.other_amount), currency: cur });
  return t("allocation_totals", { total: formatAllocationNumber(line.total_eur), charged: formatAllocationNumber(line.imputed_eur), currency: cur, split });
}

// The % still free for a new line: 100 minus the % of the lines without their own amount, which each take
// the whole invoice total. Counted in whole hundredths of a percent to stay exact. Null when nothing is left.
function percentLeft(lines) {
  const parsed = lines.filter(line => line.amount === null || line.amount === undefined || String(line.amount).trim() === "")
    .map(line => /^(\d+)(?:[.,](\d+))?$/.exec(String(line.percent ?? "").replace(/[\s%]/g, "")))
    .filter(Boolean);
  const places = Math.max(0, ...parsed.map(m => (m[2] || "").length));
  const scale = 10n ** BigInt(places);
  const used = parsed.reduce((sum, m) => sum + BigInt(m[1]) * scale + BigInt((m[2] || "").padEnd(places, "0") || "0"), 0n);
  const left = 100n * scale - used;
  if (left <= 0n) return null;
  const whole = (left / scale).toString();
  const rest = places ? (left % scale).toString().padStart(places, "0").replace(/0+$/, "") : "";
  return rest ? `${whole}.${rest}` : whole;
}

function expenseView(result, readOnly = false) {
  const setup = state.detail.expense_setup;
  const review = result.review || {};
  expense = {
    lines: (review.lines?.length ? review.lines : [DEFAULT_LINE]).map(line => ({ ...line })),
    paid: typeof review.paid_in_reporting_currency === "boolean" ? review.paid_in_reporting_currency : null,
    computed: state.detail.expense_lines, changed: false, stale: false,
  };
  const section = el("section", { class: "expense-lines" });
  const changed = (rerender = false, focusId = null) => {
    expense.changed = true;
    expense.stale = true;
    state.reviewDirty = true;
    if (rerender) { expense.computed = null; draw(); }
    else for (const text of section.querySelectorAll(".computed")) text.textContent = t("allocation_recalculate");
    // Drawing again replaces the controls: put keyboard focus back where it was.
    if (focusId) document.getElementById(focusId)?.focus();
  };
  const currency = () => {
    const paid = expense.paid ?? setup.detected_paid_in_reporting;
    const fieldset = el("fieldset"), legend = el("legend");
    const option = (value) => {
      const label = el("span");
      const input = el("input", { type: "radio", name: "paid-in", id: `paid-in-${value ? "reporting" : "local"}`, checked: paid === value,
        onchange: () => { expense.paid = value; changed(true, `paid-in-${value ? "reporting" : "local"}`); } });
      bindTranslation(label, () => {
        const rate = setup.exchange_rate ? t("allocation_rate", { rate: formatAllocationNumber(setup.exchange_rate) }) : t("allocation_no_rate_setup");
        const name = value ? t("allocation_reporting", { currency: setup.reporting_currency === "EUR" ? t("allocation_euros") : setup.reporting_currency }) :
          t("allocation_local", { currency: setup.local_currency || t("allocation_local_currency"), rate });
        label.textContent = name + (paid === value && expense.paid === null ? t("allocation_detected") : "");
      });
      return el("label", { class: "radio" }, input, label);
    };
    bindTranslation(legend, () => { legend.textContent = t("allocation_currency"); });
    fieldset.append(legend, option(false), option(true));
    return fieldset;
  };
  const lineBox = (line, index) => {
    const n = index + 1;
    const input = (key, translation, attrs = {}) => {
      const caption = el("span"), control = el("input", {
        id: `expense-line-${n}-${key}`, value: key === "description" ? line[key] ?? "" : decimalComma(line[key]), ...attrs,
        oninput: e => { line[key] = e.target.value.trim() === "" ? null : e.target.value; changed(); } });
      bindTranslation(caption, () => {
        caption.textContent = translation();
        if (key === "description") control.placeholder = setup.invoice_description || t("allocation_description_placeholder");
      });
      return el("label", {}, caption, control);
    };
    const legend = el("legend"), computed = el("p", { class: "computed small", "aria-live": "polite" });
    bindTranslation(legend, () => { legend.textContent = t("allocation_line", { count: n }); });
    bindTranslation(computed, () => { computed.textContent = expense.stale ? t("allocation_recalculate") : computedText(expense.computed?.[index]); });
    const remove = expense.lines.length > 1 ? el("button", { type: "button", class: "ghost",
      onclick: () => { expense.lines.splice(index, 1); changed(true, index > 0 ? `expense-line-${index}-description` : "expense-add-line"); } }) : null;
    if (remove) bindTranslation(remove, () => { remove.textContent = t("allocation_remove", { count: n }); remove.setAttribute("aria-label", remove.textContent); });
    return el("fieldset", { class: "expense-line" }, legend,
      input("description", () => t("allocation_description")),
      el("div", { class: "grid2" },
        input("amount", () => t("allocation_amount"), { inputmode: "decimal" }),
        input("percent", () => t("allocation_project_percent"), { inputmode: "decimal" }),
        input("funder_percent", () => t("allocation_funder_percent"), { inputmode: "decimal" })), computed, remove);
  };
  const update = button("", async () => {
    update.disabled = true;
    try {
      const body = { lines: expense.lines, fields: collectReview().fields };
      if (expense.paid !== null) body.paid_in_reporting_currency = expense.paid;
      const data = await api("POST", `/api/result/${encodeURIComponent(state.selected)}/lines-preview`, body);
      expense.computed = data.lines;
      expense.stale = false;
      draw();
    } catch (error) { notify(() => error.translation ? error.translation() : error.message, true); } finally { update.disabled = false; }
  });
  bindTranslation(update, () => { update.textContent = t("allocation_update"); });
  const draw = () => {
    const intro = el("p", { class: "small" });
    const add = el("button", { type: "button", class: "ghost", id: "expense-add-line", onclick: () => {
      expense.lines.push({ ...DEFAULT_LINE, percent: percentLeft(expense.lines) });
      changed(true, "expense-add-line");
    } });
    const single = expense.lines.length > 1 ? button("", () => {
      expense.lines = [{ ...DEFAULT_LINE }]; changed(true, "expense-add-line");
    }) : null;
    bindTranslation(intro, () => { intro.textContent = t("allocation_intro"); });
    bindTranslation(add, () => { add.textContent = t("allocation_add"); });
    if (single) bindTranslation(single, () => { single.textContent = t("allocation_single"); });
    section.replaceChildren(intro, currency(), ...expense.lines.map(lineBox), el("div", { class: "action-row" }, add, single, update));
  };
  bindTranslation(section, () => { section.setAttribute("aria-label", t("invoice_allocations")); });
  draw();
  if (readOnly) section.querySelectorAll("input, button").forEach(control => { control.disabled = true; });
  return section;
}

function reviewBox(result) {
  const tip = el("textarea", { id: "review-tip", rows: 2,
    oninput: () => { state.reviewDirty = true; } });
  const heading = el("h3", { tabindex: "-1" }), explanation = el("p", { class: "small" });
  const summary = el("summary"), labelText = el("span");
  const save = button("", () => submitReview("draft"));
  const confirm = button("", () => submitReview("confirmed"), "primary");
  const section = el("section", { class: "review-box" }, heading, explanation,
    el("details", {}, summary, el("label", {}, labelText, tip)),
    el("div", { class: "action-row" }, save, confirm));
  return bindTranslation(section, () => {
    tip.placeholder = t("review_tip_placeholder");
    heading.textContent = t("review_heading");
    explanation.textContent = t("review_explanation");
    summary.textContent = t("review_add_tip");
    labelText.textContent = t("review_tip_saved");
    save.textContent = t("review_save_draft");
    confirm.textContent = t("review_confirm");
  });
}

function viewer(pages, marks, prefix = "invoice", onMark) {
  if (!pages?.length) {
    const empty = el("p", { class: "empty" });
    return bindTranslation(empty, () => { empty.textContent = t("evidence_no_pages"); });
  }
  const frames = pages.map((src, i) => {
    const image = el("img", { src: projectUrl(src) });
    bindTranslation(image, () => { image.alt = t("evidence_invoice_page", { page: i + 1 }); });
    const frame = el("div", { class: "viewer" }, image);
    for (const mark of (marks || []).filter(m => m.page === i + 1)) {
      const [left, top, right, bottom] = mark.box;
      const label = String(mark.number);
      const number = onMark ? button(label, () => onMark(mark), "mark-number") : el("span", { class: "mark-number", text: label });
      if (onMark) bindTranslation(number, () => { number.setAttribute("aria-label", t("evidence_return_mark", { mark: label, page: mark.page })); });
      frame.append(el("div", { id: `${prefix}-mark-${mark.number}`, class: `mark ${mark.kind}`,
        style: `left:${left*100}%;top:${top*100}%;width:${(right-left)*100}%;height:${(bottom-top)*100}%` },
        number));
    }
    const caption = el("figcaption");
    bindTranslation(caption, () => { caption.textContent = t("evidence_page_count", { page: i + 1, total: pages.length }); });
    return el("figure", { id: `${prefix}-page-${i + 1}` }, caption, frame);
  });
  const section = el("section", { class: "document-viewer", tabindex: "0" }, frames);
  return bindTranslation(section, () => { section.setAttribute("aria-label", t("evidence_viewer_label")); });
}

function collectReview() {
  const result = reviewResult();
  const original = (result.ai_original || result).fields || {};
  const fields = { ...((result.review || {}).fields || {}) };
  for (const input of document.querySelectorAll("#invoice-detail input[data-field]")) {
    const name = input.dataset.field;
    const value = input.value.trim();
    const aiValue = original[name] ? (original[name].value ?? "") : "";
    if (input.dataset.changed || Object.prototype.hasOwnProperty.call(fields, name)) {
      if (String(value) === String(aiValue)) delete fields[name];
      else fields[name] = value === "" ? null : value;
    }
  }
  const supplier_fields = structuredClone(result.review?.supplier_fields || {});
  for (const input of document.querySelectorAll("#invoice-detail input[data-supplier-field]")) {
    const index = input.dataset.supplierIndex, name = input.dataset.supplierField;
    const original = result.supplier_invoices?.[Number(index)]?.fields?.[name]?.value ?? "";
    if (!input.dataset.changed && !Object.hasOwn(supplier_fields[index] || {}, name)) continue;
    if (input.value.trim() === String(original)) {
      if (supplier_fields[index]) delete supplier_fields[index][name];
    } else {
      supplier_fields[index] ||= {};
      supplier_fields[index][name] = input.value.trim() || null;
    }
    if (supplier_fields[index] && !Object.keys(supplier_fields[index]).length) delete supplier_fields[index];
  }
  const rules = {};
  for (const select of document.querySelectorAll("#invoice-detail select[data-rule]")) {
    if (select.dataset.override) rules[select.dataset.rule] = select.dataset.override;
  }
  const rule_reasons = {};
  for (const input of document.querySelectorAll("#invoice-detail textarea[data-reason]")) {
    if (input.value.trim()) rule_reasons[input.dataset.reason] = input.value.trim();
  }
  const body = { fields, supplier_fields, rules, rule_reasons, evidence: result.review?.evidence || {}, note: result.review?.note || "" };
  if (expense?.changed) {
    body.lines = expense.lines;
    if (expense.paid !== null) body.paid_in_reporting_currency = expense.paid;
  }
  return body;
}

async function submitReview(status) {
  const id = state.selected;
  const project = state.current;
  const scope = invoiceScope;
  const tip = document.getElementById("review-tip");
  const current = () => currentInvoiceScope(project, scope) && state.selected === id && tip.isConnected;
  const body = { ...collectReview(), status, revision: state.detail.revision, learning: tip.value };
  if (editingCandidate) body.candidate_revision = state.detail.candidate.revision;
  if (status === "confirmed") {
    const changes = Object.entries(body.fields).map(([key, value]) => `${key} → ${value ?? t("review_empty_value")}`);
    for (const rule of reviewResult().rule_results || []) {
      const decision = body.rules[rule.rule_id], reason = body.rule_reasons[rule.rule_id];
      if (decision || reason) changes.push(`${rule.name} → ${outcomeLabel(decision || rule.check_outcome || rule.outcome)}${reason ? " · " + reason : ""}`);
    }
    for (const [index, fields] of Object.entries(body.supplier_fields)) {
      for (const [name, value] of Object.entries(fields)) changes.push(`${t("review_confirm_supplier", { number: Number(index) + 1 })} · ${name} → ${value ?? t("review_empty_value")}`);
    }
    const note = (changes.length ? ` ${t("review_confirm_corrections", { changes: changes.join(", ") })}` : "") + (body.lines ? ` ${t("review_confirm_lines", { count: body.lines.length })}` : "");
    if (!(await askConfirm(() => t("review_confirm_prompt", { id, project }) + note + (body.learning ? ` ${t("review_confirm_tip")}` : ""), () => t("review_confirm")))) return;
  }
  if (!current()) return;
  // Keep the submitted values stable while the server publishes the result and PDF.
  const controls = [...document.querySelectorAll(
    "#invoice-detail select[data-rule], #invoice-detail [data-reason], #invoice-detail [data-reset-finding], #invoice-detail [data-field], #invoice-detail [data-supplier-field], #review-tip, #invoice-detail .review-box button")];
  if (controls.some(control => control.disabled)) return;
  // Evidence controls can also change the review. Keep the entire pane stable
  // until the submitted version has been published.
  const reviewPane = document.querySelector("#invoice-detail .review-detail");
  const wasInert = reviewPane?.inert;
  if (reviewPane) reviewPane.inert = true;
  controls.forEach(control => { control.disabled = true; });
  state.reviewDirty = true;
  try {
    await api("POST", `/api/result/${encodeURIComponent(id)}/review`, body, project);
    if (!current()) return;
    state.reviewDirty = false;
    notify(() => status === "confirmed" ? t("review_saved_confirmed") : t("review_saved_draft"));
    editingCandidate = false;
    await loadInvoices();
    if (current() && status === "confirmed") await backToList();
    else if (current()) await selectInvoice(id, true, project);
  } catch (error) {
    if (current()) notify(() => error.translation ? error.translation() : error.message, true);
  } finally {
    if (reviewPane) reviewPane.inert = wasInert;
    controls.forEach(control => { control.disabled = false; });
  }
}
