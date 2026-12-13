import { serverError, t } from "./i18n.js";
import { api, bindTranslation, button, dismissRuleDetectionFailure, el, reconcileCopiedProposal, startRuleDetection, state } from "./workspace.js";

function translated(node, render) {
  return bindTranslation(node, () => { node.textContent = render(); });
}

let requestNumber = 0;
let previousDisplay = "";

// Viewing this summary only reads status. It never starts detection.
export async function loadInvoiceRulesStatus(project, openRules) {
  const request = ++requestNumber;
  const panel = document.getElementById("invoice-rules-status");
  if (!panel || !project || state.current !== project || state.tab !== "invoices") return;
  try {
    const [proposals, detection] = await Promise.all([
      api("GET", "/api/proposals", undefined, project),
      api("GET", "/api/rule-detection/status", undefined, project),
    ]);
    if (request !== requestNumber || state.current !== project || state.tab !== "invoices") return;
    const count = proposals.rules.length + proposals.changes.length;
    const copied = reconcileCopiedProposal(project, count, detection.status);
    document.dispatchEvent(new CustomEvent("invoice-inbox-status", { detail: { project, count } }));
    const display = JSON.stringify([project, count, detection.status, detection.message, copied]);
    const hasVisibleStatus = copied || count > 0 || detection.status === "running" || detection.status === "failed";
    if (panel.dataset.display === display && previousDisplay === display &&
        (panel.childNodes.length || !hasVisibleStatus)) return;
    previousDisplay = display;
    panel.dataset.display = display;
    const contents = [];
    if (copied) contents.push(translated(el("p"), () => t("request_not_started")));
    if (detection.status === "running") {
      contents.push(translated(el("p"), () => detection.message ? serverError(detection.message) : t("rule_status_running")));
    } else if (detection.status === "failed") {
      contents.push(translated(el("p"), () => detection.message ? serverError(detection.message) : t("rule_status_failed")),
        translated(button("", () => startRuleDetection(project)), () => t("rule_status_retry")),
        translated(button("", async () => {
          await dismissRuleDetectionFailure(project);
          await loadInvoiceRulesStatus(project, openRules);
        }), () => t("rule_status_dismiss")));
    }
    if (count) {
      contents.push(translated(el("p"), () => t("rule_status_pending", { count })),
        translated(button("", () => openRules("inbox")), () => t("rule_status_review")));
    }
    panel.replaceChildren(...contents);
    panel.hidden = !contents.length;
  } catch (error) {
    if (request !== requestNumber || state.current !== project || state.tab !== "invoices") return;
    panel.dataset.display = "";
    panel.hidden = false;
    panel.replaceChildren(translated(el("p"), () => t("rule_status_load_failed", { error: error.translation ? error.translation() : error.message })),
      translated(button("", () => loadInvoiceRulesStatus(project, openRules)), () => t("rule_status_try_again")));
  }
}
