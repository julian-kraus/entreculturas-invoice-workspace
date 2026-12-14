import { api, authHeaders, bindTranslation, button, copyText, download, el, notify, projectUrl, spreadsheetLiteral, state, when } from "./workspace.js";
import { historyDetails, historyRow, loadProjectHistory } from "./workspace-tools.js";
import { t } from "./i18n.js";

const EXPORT_TEXT = {
  resultsPdf: "Download results PDF",
  workbook: "One Excel workbook with checked invoices, findings and extracted values. The table layout does not affect it.",
  setup: "Download an importable setup file to share or an Excel workbook to read. Both include invoice types, fields, rules and tips. They leave out invoices, results and guidelines and are not a backup.",
};

const invoiceSelections = new Map();
const historySelections = new Map();

function downloadLink(text, path, project) {
  if (path.startsWith("/files/")) return el("a", { class: "ghost-link", href: projectUrl(path, project), text });
  return button(text, () => download(path, undefined, project).catch(error => notify(() => error.translation ? error.translation() : error.message, true)));
}

function workbookButton(text, path, project) {
  const download = button(text, async () => {
    download.disabled = true;
    try {
      const data = await api("POST", path, undefined, project);
      window.location.href = projectUrl(data.url, project);
    } catch (error) { notify(() => error.translation ? error.translation() : error.message, true); }
    finally { download.disabled = false; }
  });
  return download;
}

function exportMessage(text) {
  return el("p", { class: "muted small", text });
}

function translatedText(node, key) {
  bindTranslation(node, () => { node.textContent = t(key); });
  return node;
}

function setupImport(project) {
  function describe(value, prefix = "") {
    if (value === null || value === undefined) return [`${prefix}: ${t("setup_import_none")}`];
    if (typeof value !== "object") return [`${prefix}: ${String(value)}`];
    return Object.entries(value).flatMap(([key, item]) =>
      describe(item, [prefix, key.replaceAll("_", " ")].filter(Boolean).join(" → ")));
  }
  const file = el("input", { type: "file", accept: ".json,application/json" });
  bindTranslation(file, () => file.setAttribute("aria-label", t("setup_import_file")));
  const previewArea = el("div", { "aria-live": "polite" });
  let generation = 0;
  file.addEventListener("change", async () => {
    const request = ++generation;
    previewArea.replaceChildren();
    if (!file.files.length) return;
    try {
      const setup = JSON.parse(await file.files[0].text());
      const preview = await api("POST", "/api/setup-merge/preview", { setup }, project);
      if (request !== generation || project !== state.current || !previewArea.isConnected) return;
      const labels = { project: "details", invoice_types: "invoice_types", fields: "fields", rules: "rules", learnings: "tips", exports: "setup_import_layouts" };
      const sections = Object.entries(preview.parts).map(([key, part]) => {
        const heading = el("h5");
        if (labels[key]) bindTranslation(heading, () => { heading.textContent = t(labels[key]); });
        else heading.textContent = key;
        return el("section", {}, heading, ...[["setup_import_additions", part.added], ["setup_import_conflicts", part.conflicts]].map(([label, items]) => {
          const count = el("strong");
          bindTranslation(count, () => { count.textContent = `${t(label)} (${items.length})`; });
          return el("div", {}, count, items.length ? el("ul", {}, items.map(item => el("li", {},
            describe(item).map(line => el("div", { text: line }))))) : null);
        }));
      });
      const apply = button("", async () => {
        apply.disabled = true;
        try {
          await api("POST", "/api/setup-merge/apply", { setup, snapshot: preview.snapshot }, project);
          previewArea.replaceChildren(translatedText(el("p", { role: "status" }), "setup_import_done"));
          file.value = "";
        } catch (error) {
          const message = el("p", { role: "alert" });
          bindTranslation(message, () => { message.textContent = `${error.message} ${t("setup_import_retry")}`; });
          previewArea.replaceChildren(message);
        }
      });
      bindTranslation(apply, () => { apply.textContent = t("setup_import_confirm"); });
      const omitted = { invoices: "invoices", results: "setup_import_results", reviews: "setup_import_reviews", "guideline files": "setup_import_guidelines", history: "history", "pending description changes": "setup_import_pending", "feedback key": "setup_import_feedback_key" };
      previewArea.replaceChildren(translatedText(el("h4"), "setup_import_preview"),
        translatedText(exportMessage(""), "setup_import_explanation"), ...sections,
        translatedText(el("h5"), "setup_import_omitted"),
        el("ul", {}, preview.omissions.map(item => omitted[item] ? translatedText(el("li"), omitted[item]) : el("li", { text: item }))), apply);
    } catch (error) {
      if (request === generation) previewArea.replaceChildren(el("p", { role: "alert", text: error.message }));
    }
  });
  return el("div", {}, translatedText(el("h4"), "setup_import_title"),
    translatedText(exportMessage(""), "setup_import_description"), file, previewArea);
}

function downloadText(text, type, filename) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const link = el("a", { href: url, download: filename });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function resultLabel(value) {
  const keys = {
    passes: "invoice_status_passes", "no applicable rules": "invoice_status_no_applicable_rules",
    "fails rules": "invoice_status_fails_rules", "needs a look": "invoice_status_needs_a_look",
    "not checked": "invoice_status_not_checked", passed: "finding_outcome_passed",
    failed: "finding_outcome_failed", unclear: "finding_outcome_unclear",
    not_applicable: "finding_outcome_not_applicable", found: "export_field_found",
    not_found: "export_field_not_found", uncertain: "field_uncertain",
  };
  return Object.hasOwn(keys, value) ? t(keys[value]) : String(value ?? "");
}

function reviewLabel(status) {
  if (status === "confirmed") return t("csv_reviewed");
  return t(status === "draft" ? "csv_draft_saved" : "csv_awaiting_confirmation");
}

function csvCell(value) {
  // Quote each cell and treat formula-like imported text as a literal in spreadsheets.
  const literal = String(spreadsheetLiteral(value));
  return '"' + literal.replaceAll('"', '""') + '"';
}

function resultsCsv(data) {
  const header = ["project", "csv_project_id", "csv_file", "csv_invoice_id", "export_invoice_type", "csv_check_status", "csv_coverage", "csv_review_status",
    "csv_checked_at", "csv_reviewed_at", "csv_rules_checked", "csv_category", "csv_item_id", "csv_item", "csv_outcome",
    "csv_value", "csv_explanation", "csv_corrected"].map(key => t(key));
  const context = [data.project_name, data.project, data.file, data.invoice, data.invoice_type, resultLabel(data.status), t(`coverage_${data.coverage?.state || "unknown"}`),
    reviewLabel(data.review_status), data.checked_at, data.reviewed_at, data.rules_checked];
  const rows = [];
  if (data.coverage?.outdated_rules?.length) rows.push([t("csv_summary"), "", t("coverage_outdated_csv"), "", "", data.coverage.outdated_rules.join(", "), ""]);
  if (!data.rules_checked) rows.push([t("csv_summary"), "", t(data.has_applicable_rules === false ? "csv_no_rules" : "csv_no_findings_coverage"), "", "", "", ""]);
  for (const finding of data.findings) {
    rows.push([t("csv_finding"), finding.id, finding.name, resultLabel(finding.outcome), "", finding.reason, ""]);
  }
  for (const field of data.fields) {
    rows.push([t("csv_extracted_value"), field.id, field.name, resultLabel(field.status), field.value, "", field.corrected ? t("csv_yes") : ""]);
  }
  if (!rows.length) rows.push([t("csv_summary"), "", t("csv_no_results"), "", "", "", ""]);
  return "\ufeff" + [header, ...rows.map(row => [...context, ...row])]
    .map(row => row.map(csvCell).join(",")).join("\r\n") + "\r\n";
}

function resultsText(data) {
  const context = [
    `${t("copied_invoice")}: ${data.file} (${data.invoice})`,
    `${t("project")}: ${data.project_name} (${data.project})`,
    data.invoice_type ? `${t("export_invoice_type")}: ${data.invoice_type}` : null,
    `${t("copied_check_result")}: ${resultLabel(data.status)}`,
    `${t("csv_coverage")}: ${t(`coverage_${data.coverage?.state || "unknown"}`)}`,
    data.coverage?.outdated_rules?.length ? t("coverage_outdated_summary", {names: data.coverage.outdated_rules.join(", ")}) : null,
    `${t("csv_review_status")}: ${reviewLabel(data.review_status)}`,
    data.checked_at ? `${t("copied_checked")}: ${when(data.checked_at)}` : null,
    data.reviewed_at ? `${t("copied_review_saved")}: ${when(data.reviewed_at)}` : null,
    `${t("csv_rules_checked")}: ${data.rules_checked}`,
  ].filter(Boolean);
  const findings = data.findings.map(finding => {
    const title = `• ${finding.name} · ${resultLabel(finding.outcome)}`;
    return finding.reason ? `${title}\n  ${finding.reason.replaceAll("\n", "\n  ")}` : title;
  });
  if (!data.rules_checked) findings.unshift(`${t(data.has_applicable_rules === false ? "csv_no_rules" : "csv_no_findings_coverage")}.`);
  const fields = data.fields.map(field =>
    `• ${field.name} · ${field.value ?? "—"} (${[resultLabel(field.status), field.corrected ? t("csv_corrected") : ""].filter(Boolean).join(", ")})`);
  return [context.join("\n"), [t("copied_rule_findings"), ...findings].join("\n"),
    fields.length ? [t("copied_extracted_values"), ...fields].join("\n") : null].filter(Boolean).join("\n\n");
}

async function loadInvoiceOptions(container, id, project, isCurrent, { confirmedRow = false, finish } = {}) {
  if (!id) {
    container.replaceChildren();
    return;
  }
  const loading = el("p", { class: "muted small", role: "status" });
  let loadingError = null;
  bindTranslation(loading, () => { loading.textContent = loadingError
    ? (loadingError.translation ? loadingError.translation() : loadingError.message)
    : t("export_loading_invoice"); });
  container.replaceChildren(loading);
  const current = () => isCurrent() && loading.isConnected;
  let data;
  try {
    data = await api("GET", `/api/export/invoice/${encodeURIComponent(id)}`, undefined, project);
  } catch (error) {
    if (current()) {
      loadingError = error;
      loading.textContent = error.translation ? error.translation() : error.message;
    }
    return;
  }
  if (!current()) return;
  if (!data.results) {
    container.replaceChildren(translatedText(exportMessage(""), "export_check_invoice"));
    return;
  }
  const actions = el("div", { class: "action-row" });
  const pdfMessage = el("div", { role: "status" });
  if (data.marked_pdf_url && data.source_available !== false) {
    const pdf = button("", async () => {
      pdf.disabled = true;
      try {
        const response = await fetch(projectUrl(data.marked_pdf_url, project), { method: "POST",
          headers: { ...authHeaders(), "Content-Type": "application/json" }, body: "{}" });
        if (!response.ok) {
          const error = await response.json().catch(() => ({}));
          throw new Error(error.error || t("export_source_unavailable"));
        }
        const url = URL.createObjectURL(await response.blob());
        const link = el("a", { href: url, download: `${id}-marked.pdf` });
        document.body.append(link); link.click(); link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        finish?.();
      } catch (error) {
        const problem = el("p");
        bindTranslation(problem, () => { problem.textContent = t("export_pdf_error", {error: error.message}); });
        pdfMessage.replaceChildren(problem);
        if (data.historical_marked_pdf_url) pdfMessage.append(translatedText(exportMessage(""), "export_historical_warning"),
          translatedText(downloadLink("", data.historical_marked_pdf_url, project), "export_previous_pdf"));
      } finally { pdf.disabled = false; }
    });
    bindTranslation(pdf, () => { pdf.textContent = t("export_results_pdf"); });
    actions.append(pdf);
  }
  actions.append(
    translatedText(button("", () => {
      downloadText(resultsCsv(data.results), "text/csv;charset=utf-8", `${id}-results.csv`);
      finish?.();
    }), "export_csv"),
    translatedText(button("", () => {
      finish?.();
      void copyText(resultsText(data.results), () => t("export_results_copied"));
    }), "export_copy_results"));
  if (data.register_row) actions.append(translatedText(button("", () => {
    void copyText(data.register_row, () => t("export_register_copied"));
  }), "export_copy_register"));
  container.replaceChildren(actions, pdfMessage);
  if (data.source_available === false && data.historical_marked_pdf_url) {
    pdfMessage.replaceChildren(translatedText(exportMessage(""), "export_missing_historical_warning"),
      translatedText(downloadLink("", data.historical_marked_pdf_url, project), "export_previous_pdf"));
  }
}

function invoiceExports(invoices, project) {
  const title = translatedText(el("h3"), "export_individual_results");
  if (!invoices.length) {
    return { section: el("section", { class: "card" }, title,
      translatedText(exportMessage(""), "export_check_first")) };
  }

  const options = el("div", { class: "export-options" });
  const loadSelected = () => loadInvoiceOptions(options, select ? select.value : invoices[0].id, project,
    () => project === state.current && state.tab === "export", { confirmedRow: true });
  const displayNames = new Map();
  for (const invoice of invoices) displayNames.set(invoice.file, (displayNames.get(invoice.file) || 0) + 1);
  const select = invoices.length > 1 ? el("select", { id: "export-invoice", onchange: () => {
    invoiceSelections.set(project, select.value);
    void loadSelected();
  } }, translatedText(el("option", { value: "", "data-placeholder": true }), "export_choose_invoice"),
  invoices.map(invoice => el("option", { value: invoice.id,
    text: displayNames.get(invoice.file) > 1 ? `${invoice.file} (${invoice.id})` : invoice.file }))) : null;
  if (select) {
    const preferred = invoiceSelections.get(project) ?? state.selected ?? "";
    select.value = invoices.some(invoice => invoice.id === preferred) ? preferred : "";
  }
  const invoiceControl = select ? el("label", { for: "export-invoice", class: "export-invoice-label" },
    translatedText(el("span"), "export_checked_invoice"), select) : el("p", { class: "muted" });
  if (!select) bindTranslation(invoiceControl, () => {
    invoiceControl.textContent = `${t("export_checked_invoice")}: ${invoices[0].file}`;
  });
  return {
    section: el("section", { class: "card" }, title,
      translatedText(exportMessage(""), "export_invoice_description"), invoiceControl, options),
    loadSelected,
  };
}

function historyExportOptions(entries, project) {
  // Count identical records from the oldest entry so new entries cannot shift an existing selection.
  const occurrences = new Map();
  const keyedEntries = entries.slice().reverse().map(entry => {
    const content = JSON.stringify(entry);
    const occurrence = (occurrences.get(content) || 0) + 1;
    occurrences.set(content, occurrence);
    return { entry, key: `${occurrence}:${content}` };
  }).reverse();
  const remembered = historySelections.get(project) || new Set();
  const selected = new Set(keyedEntries.map(({ key }) => key).filter(key => remembered.has(key)));
  historySelections.set(project, selected);
  const download = button("", () => {
    const text = keyedEntries.filter(({ key }) => selected.has(key)).map(({ entry }) =>
      [`${when(entry.at)} · ${entry.action} · ${entry.who}`, ...historyDetails(entry)].join("\n"));
    downloadText([`${t("export_history_document")} · ${project}`, ...text].join("\n\n") + "\n", "text/plain;charset=utf-8", `${project}-history.txt`);
  });
  const updateDownload = () => {
    download.disabled = selected.size === 0;
    download.textContent = t("export_history_download") + (selected.size ? ` (${selected.size})` : "");
  };
  bindTranslation(download, updateDownload);
  const rows = keyedEntries.map(({ entry, key }) => historyRow(entry,
    el("input", { type: "checkbox", checked: selected.has(key), onchange: event => {
      if (event.target.checked) selected.add(key);
      else selected.delete(key);
      updateDownload();
    } })));
  return el("div", { class: "export-options" },
    translatedText(exportMessage(""), "export_history_instructions"),
    el("div", { class: "action-row" }, download), el("ul", { class: "history" }, rows));
}

function feedbackSummary(counts) {
  return [t("export_feedback_reviewed", { count: counts.reviewed_invoices }),
    t("export_feedback_corrected", { count: counts.corrected_fields }),
    t("export_feedback_findings", { count: counts.overridden_rules }),
    t("export_feedback_tips", { count: counts.learnings }),
    `${t("export_feedback_proposals", { count: counts.proposals })} (${t("export_feedback_approved", { count: counts.approved_proposals })})`].join(" · ");
}

function feedbackExport(project) {
  const status = translatedText(el("p", { class: "muted small", role: "status" }), "export_feedback_loading");
  api("GET", "/api/feedback/summary", undefined, project)
    .then(counts => bindTranslation(status, () => { status.textContent = t("export_feedback_current", { summary: feedbackSummary(counts) }); }))
    .catch(error => bindTranslation(status, () => { status.textContent = error.translation ? error.translation() : error.message; }));
  return el("section", { class: "card" }, translatedText(el("h3"), "export_feedback_title"),
    translatedText(exportMessage(""), "export_feedback_description"),
    translatedText(exportMessage(""), "export_feedback_privacy"), status,
    el("details", {}, translatedText(el("summary"), "export_feedback_contents"),
      el("ul", { class: "small" }, ["export_feedback_item_1", "export_feedback_item_2", "export_feedback_item_3",
        "export_feedback_item_4", "export_feedback_item_5", "export_feedback_item_6"].map(key => translatedText(el("li"), key)))),
    el("div", { class: "action-row" }, translatedText(downloadLink("", "/api/export/feedback.json", project), "export_feedback_download")));
}

function historyExports(project) {
  const options = el("div");
  const history = el("details", { ontoggle: () => {
    if (history.open) void loadProjectHistory(options, project, entries => historyExportOptions(entries, project));
  } }, translatedText(el("summary"), "export_history_select"), options);
  return el("section", { class: "card" }, translatedText(el("h3"), "export_history_title"), history);
}

function feedbackExports(project) {
  const details = el("details");
  const preview = el("div", { class: "export-options" });
  details.append(translatedText(el("summary"), "export_feedback_preview"), preview);
  details.addEventListener("toggle", async () => {
    if (!details.open) return;
    const loading = translatedText(el("p", { role: "status" }), "export_feedback_loading");
    preview.replaceChildren(loading);
    try {
      const feedback = await api("GET", "/api/export/feedback", undefined, project);
      if (!loading.isConnected || state.current !== project || !details.open) return;
      const content = JSON.stringify(feedback, null, 2) + "\n";
      preview.replaceChildren(
        el("pre", { text: content }),
        translatedText(button("", () => downloadText(content, "application/json;charset=utf-8", "feedback-counts.json")), "export_feedback_download_counts"));
    } catch (error) {
      if (loading.isConnected) loading.textContent = error.message;
    }
  });
  return el("section", { class: "card" }, translatedText(el("h3"), "export_feedback_counts"),
    translatedText(exportMessage(""), "export_feedback_counts_description"),
    details);
}

export async function loadExports() {
  const panel = document.getElementById("export-body");
  const project = state.current;
  if (!project) {
    panel.replaceChildren(translatedText(el("p", { class: "empty" }), "export_project_choose"));
    return;
  }

  const loading = translatedText(el("p", { class: "muted", role: "status" }), "export_project_loading");
  panel.replaceChildren(loading);
  let invoices = [];
  let errorMessage;
  try {
    invoices = (await api("GET", "/api/invoices", undefined, project)).filter(invoice => invoice.revision);
  } catch (error) { errorMessage = error.message; }
  if (project !== state.current || state.tab !== "export" || !loading.isConnected) return;

  const reportButton = translatedText(workbookButton("", "/api/report", project), "export_project_workbook");
  reportButton.disabled = !invoices.length;
  const invoiceOptions = errorMessage ? null : invoiceExports(invoices, project);
  panel.replaceChildren(...[
    el("section", { class: "card" }, translatedText(el("h3"), "export_project_results"),
      errorMessage ? exportMessage(errorMessage) : translatedText(exportMessage(""), invoices.length ? "export_project_description" : "export_project_empty"),
      el("div", { class: "action-row" }, reportButton)),
    invoiceOptions?.section,
    el("section", { class: "card" }, translatedText(el("h3"), "export_setup_title"),
      translatedText(exportMessage(""), "export_setup_description"),
      el("div", { class: "action-row" },
        translatedText(downloadLink("", "/api/export/setup.json", project), "export_setup_json"),
        translatedText(downloadLink("", "/api/export/rules.zip", project), "export_rules_zip"),
        translatedText(workbookButton("", "/api/export/setup.xlsx", project), "export_setup_workbook")), setupImport(project)),
    feedbackExports(project), feedbackExport(project), historyExports(project)].filter(Boolean));
  await invoiceOptions?.loadSelected?.();
}
