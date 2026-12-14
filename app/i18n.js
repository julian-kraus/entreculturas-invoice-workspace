const catalogs = Object.fromEntries(await Promise.all(["en", "es"].map(async language => {
  const response = await fetch(`/locales/${language}.json`);
  if (!response.ok) throw new Error(`${response.status} ${response.url}`);
  return [language, await response.json()];
})));

const preferenceKey = "workspace-language";
let language;
try { language = localStorage.getItem(preferenceKey); } catch { language = null; }
if (!Object.hasOwn(catalogs, language)) language = "es";

export function locale() { return language; }

export function t(key, params = {}) {
  const category = params.count === undefined ? null : new Intl.PluralRules(language).select(params.count);
  const catalog = catalogs[language];
  const value = (category && (catalog[`${key}.${category}`] || catalog[`${key}.other`])) || catalog[key] || catalogs.en[key] || key;
  return value.replace(/\{(\w+)\}/g, (match, name) => Object.hasOwn(params, name) ? String(params[name]) : match);
}

export function serverError(message) {
  const entry = Object.entries(catalogs.en).find(([key, value]) => key.startsWith("server_") && value === message);
  return entry ? t(entry[0]) : message;
}

export function deleteImpact(message) {
  for (const [key, template] of Object.entries(catalogs.en)) {
    if (!key.startsWith("delete_impact_")) continue;
    const names = [];
    const pattern = template.split(/(\{\w+\})/).map(part => {
      const placeholder = /^\{(\w+)\}$/.exec(part);
      if (placeholder) {
        names.push(placeholder[1]);
        return placeholder[1] === "count" ? "(\\d+)" : "([\\s\\S]+)";
      }
      return part.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    }).join("");
    const match = new RegExp(`^${pattern}$`).exec(message);
    if (match) return t(key, Object.fromEntries(names.map((name, index) => [name, match[index + 1]])));
  }
  return message;
}

export function translateMessage(message) {
  return typeof message === "function" ? message() : message;
}

export function translate(root = document) {
  root.querySelectorAll("[data-i18n]").forEach(node => { node.textContent = t(node.dataset.i18n); });
  root.querySelectorAll("[data-i18n-attr]").forEach(node => {
    for (const binding of node.dataset.i18nAttr.split(";")) {
      const [attribute, key] = binding.split(":").map(part => part.trim());
      if (attribute && key) node.setAttribute(attribute, t(key));
    }
  });
}

export function setLanguage(next) {
  if (!Object.hasOwn(catalogs, next)) return;
  language = next;
  try { localStorage.setItem(preferenceKey, next); } catch { /* Storage can be unavailable. */ }
  document.documentElement.lang = next;
  document.getElementById("language-select").value = next;
  document.querySelectorAll("[data-language-select]").forEach(select => { select.value = next; });
  translate();
  window.dispatchEvent(new CustomEvent("language-change", { detail: { language: next } }));
}

setLanguage(language);
document.getElementById("language-select").addEventListener("change", event => setLanguage(event.target.value));
document.querySelectorAll("[data-language-select]").forEach(select => select.addEventListener("change", event => setLanguage(event.target.value)));
