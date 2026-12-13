"""Contracts for the workspace translation catalogs."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def test_inbox_severity_choices_are_defined_locally():
    source = (ROOT / 'app/project-setup.js').read_text()
    section = source.split('function proposedInput(', 1)[1].split('function correctionLine(', 1)[0]
    assert '[["error"], ["warning"]]' in section
    assert 'SEVERITIES' not in section

def test_new_export_column_uses_localized_source_label():
    source = (ROOT / 'app/export-layouts.js').read_text()
    section = source.split('function columnsEditor(layout)', 1)[1].split('async function saveLayouts()', 1)[0]
    assert 'header: selected ? sourceLabel(selected) : ""' in section

def test_review_and_new_item_save_notices_follow_language():
    review = (ROOT / 'app/invoice-review.js').read_text()
    setup = (ROOT / 'app/project-setup.js').read_text()
    for key in ('review_saved_confirmed', 'review_saved_draft'):
        assert f't("{key}")' in review
    for key in ('setup_added_rule', 'setup_added_field', 'setup_added_type'):
        assert f't("{key}")' in setup
    for language in ('en', 'es'):
        catalog = json.loads((ROOT / f'app/locales/{language}.json').read_text())
        assert {'review_saved_confirmed', 'review_saved_draft', 'setup_added_rule',
                'setup_added_field', 'setup_added_type'} <= catalog.keys()

def test_confirmed_rule_metadata_updates_with_language():
    source = (ROOT / 'app/project-setup.js').read_text()
    section = source.split('function ruleRow(', 1)[1].split('function rulesView()', 1)[0]
    assert 'bindTranslation(metadata,' in section
    assert 'setup_check_method_${rule.check}' in section
    assert 'setup_check_error' in section and 'setup_check_warning' in section
    assert 'CHECK_LABEL[rule.check]' not in section

def test_inbox_validation_and_decision_notices_are_translated():
    source = (ROOT / 'app/project-setup.js').read_text()
    keys = ('setup_rule_name_required', 'setup_rule_field_required',
            'setup_rule_confirmed_notice', 'setup_rule_rejected_notice',
            'setup_change_approved_notice', 'setup_change_rejected_notice',
            'setup_inbox_confirmed_count', 'setup_inbox_attention_count')
    for key in keys:
        assert f't("{key}"' in source
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())

def test_rule_editor_dirty_actions_follow_selected_language():
    source = (ROOT / 'app/project-setup.js').read_text()
    section = source.split('function ruleEditor(', 1)[1].split('function typeName(', 1)[0]
    for key in ('setup_unsaved', 'setup_discard', 'setup_done'):
        assert f't("{key}")' in section

def test_proposal_choice_labels_follow_selected_language():
    source = (ROOT / 'app/project-setup.js').read_text()
    section = source.split('function proposedInput(', 1)[1].split('function correctionLine(', 1)[0]
    assert 'setup_field_kind_${value}' in section
    assert 'setup_check_error' in section and 'setup_check_warning' in section
    assert 'bindTranslation(option,' in section

def test_tip_source_follows_language_and_preserves_invoice_id():
    source = (ROOT / 'app/project-setup.js').read_text()
    section = source.split('function learningsView()', 1)[1].split('function projectView()', 1)[0]
    assert 't("setup_tip_source"' in section
    assert 't("setup_tip_manual")' in section
    assert 'l.source_invoice' in section
    for language in ('en', 'es'):
        catalog = json.loads((ROOT / f'app/locales/{language}.json').read_text())
        assert {'setup_tip_source', 'setup_tip_manual'} <= catalog.keys()

def test_inbox_proposal_explanations_and_delete_actions_use_catalogs():
    source = (ROOT / 'app/project-setup.js').read_text()
    for key in ('setup_based_on', 'setup_basis_about', 'setup_basis_other',
                'setup_basis_tips', 'setup_deleted', 'setup_delete_label',
                'setup_proposal_current', 'setup_proposal_proposed', 'setup_proposal_empty'):
        assert f'"{key}"' in source
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())


def test_inbox_heading_and_actions_follow_language():
    source = (ROOT / 'app/project-setup.js').read_text()
    section = source.split('function inboxView()', 1)[1]
    for key in ('setup_inbox_heading', 'setup_inbox_confirm_all', 'setup_inbox_empty_type', 'setup_inbox_empty'):
        assert f'"{key}"' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert 'bindTranslation(' in section


def test_inbox_decision_and_stale_dialogs_use_catalogs():
    source = (ROOT / 'app/project-setup.js').read_text()
    for key in ('setup_inbox_confirm_prompt', 'setup_inbox_scope_type', 'setup_inbox_scope_all',
                'setup_inbox_confirm_all', 'setup_inbox_review_latest', 'setup_inbox_replace_draft',
                'setup_inbox_use_latest'):
        assert f'"{key}"' in source
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())


def test_new_item_dialog_translates_controls_without_replacing_inputs():
    source = (ROOT / 'app/project-setup.js').read_text()
    section = source.split('function newItemInputs(', 1)[1].split('function openAddDialog(', 1)[0]
    for key in ('setup_type_name', 'setup_type_budget', 'setup_type_description',
                'setup_type_look_for', 'setup_field_kind', 'setup_field_required', 'setup_field_hint'):
        assert f'"{key}"' in section
    assert 'bindTranslation(' in section


def test_new_item_dialog_actions_follow_language():
    source = (ROOT / 'app/project-setup.js').read_text()
    section = source.split('function openAddDialog(', 1)[1].split('function typesView()', 1)[0]
    assert 't("setup_add_action")' in section
    assert 't("cancel")' in section
    for language in ('en', 'es'):
        assert 'setup_add_action' in json.loads((ROOT / f'app/locales/{language}.json').read_text())


def test_add_item_dialog_uses_existing_translation_keys():
    source = (ROOT / 'app/project-setup.js').read_text()
    section = source.split('function openAddDialog(', 1)[1].split('function typesView()', 1)[0]
    assert 'ADD_LABELS[' not in section
    assert 'ADD_LABEL_KEYS[part]' in section


def test_rule_check_settings_translate_without_replacing_controls():
    source = (ROOT / 'app/project-setup.js').read_text()
    section = source.split('function ruleInputs(', 1)[1].split('function ruleEditor(', 1)[0]
    keys = ('setup_check_types', 'setup_check_every_type', 'setup_check_field',
            'setup_check_choose_field', 'setup_check_method', 'setup_check_apply_to',
            'setup_check_bundle', 'setup_check_supplier', 'setup_check_enabled',
            'setup_check_if_fails', 'setup_check_summary')
    for language in ('en', 'es'):
        catalog = json.loads((ROOT / f'app/locales/{language}.json').read_text())
        assert all(key in catalog for key in keys)
    for key in keys:
        assert f'"{key}"' in section
    assert 'bindTranslation(' in section
    assert 'input.value =' not in section


def test_rule_editor_basic_labels_follow_language_without_resetting_edits():
    source = (ROOT / 'app/project-setup.js').read_text()
    section = source.split('function ruleInputs(', 1)[1].split('function ruleEditor(', 1)[0]
    for key in ('setup_rule_name', 'setup_rule_requirement', 'setup_rule_where', 'setup_rule_source_input'):
        assert f'"{key}"' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert 'bindTranslation(' in section
    assert 'input.value =' not in section


def test_project_details_labels_follow_language_without_resetting_edits():
    source = (ROOT / 'app/project-setup.js').read_text()
    section = source.split('function projectView()', 1)[1].split('// ---------- proposals', 1)[0]
    keys = ('setup_project_name', 'setup_project_funder', 'setup_project_start',
            'setup_project_end', 'setup_project_currencies', 'setup_project_local_currency',
            'setup_project_reporting_currency', 'setup_project_exchange_rate',
            'setup_project_rate_help', 'setup_project_rate_empty', 'setup_project_local_fallback',
            'setup_project_pending', 'setup_project_information', 'setup_project_information_help')
    for key in keys:
        assert f'"{key}"' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert 'bindTranslation(' in section
    assert 'input.value =' not in section


def test_project_tips_follow_language_without_resetting_edits():
    source = (ROOT / 'app/project-setup.js').read_text()
    section = source.split('function learningsView()', 1)[1].split('function projectView()', 1)[0]
    for key in ('setup_tip_label', 'setup_tip_active', 'setup_tip_request',
                'setup_tip_request_help', 'setup_tip_help', 'setup_tip_empty'):
        assert f'"{key}"' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert 'bindTranslation(' in section
    assert 'textarea.value =' not in section


def test_invoice_type_editor_labels_follow_language_without_resetting_drafts():
    source = (ROOT / 'app/project-setup.js').read_text()
    section = source.split('function typesView()', 1)[1].split('function fieldsView()', 1)[0]
    for key in ('setup_type_name', 'setup_type_budget', 'setup_type_description',
                'setup_type_look_for', 'setup_type_enabled', 'setup_type_help'):
        assert f'"{key}"' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert 'bindTranslation(' in section
    assert 'input.value =' not in section


def test_setup_filter_and_unapplied_edits_follow_language():
    source = (ROOT / 'app/project-setup.js').read_text()
    section = source.split('function filterBar()', 1)[1].split('function guidelinesView()', 1)[0]
    assert 't("export_invoice_type")' in section
    assert 'bindTranslation(' in section
    assert 'select[aria-label=' not in section
    notice = source.split('function setupNotice(', 1)[1].split('export function clearSetup()', 1)[0]
    assert 't("setup_unapplied_edits")' in notice
    for language in ('en', 'es'):
        catalog = json.loads((ROOT / f'app/locales/{language}.json').read_text())
        assert 'export_invoice_type' in catalog
        assert 'setup_unapplied_edits' in catalog


def test_setup_add_controls_follow_language():
    source = (ROOT / 'app/project-setup.js').read_text()
    section = source.split('function addButton(', 1)[1].split('function newItem(', 1)[0]
    for key in ('setup_add_invoice_type', 'setup_add_field', 'setup_add_rule', 'setup_add_field_requires_type'):
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert section.count('bindTranslation(') >= 2
    assert 'ADD_LABELS[part]' not in section


def test_confirmed_rule_list_uses_translations():
    source = (ROOT / 'app/project-setup.js').read_text()
    for key in ('setup_rule_edit', 'setup_rule_no_description', 'setup_rule_source',
                'setup_rule_reason', 'setup_rule_hint', 'setup_rules_confirmed',
                'setup_rules_empty_type', 'setup_rules_empty'):
        assert f'"{key}"' in source

def test_setup_detection_status_labels_follow_language():
    source = (ROOT / 'app/project-setup.js').read_text()
    section = source.split('function renderDetectionStatus()', 1)[1].split('window.addEventListener("rule-detection"', 1)[0]
    for key in ('setup_detection_check_help', 'setup_detection_add_help', 'setup_detection_check',
                'setup_detection_add', 'setup_detection_pending', 'setup_detection_inbox',
                'setup_detection_retry', 'setup_detection_dismiss'):
        assert f't("{key}"' in section
        for language in ('en', 'es'):
            catalog = json.loads((ROOT / f'app/locales/{language}.json').read_text())
            assert key in catalog or key + '.other' in catalog
    assert 'bindTranslation(node,' in section


def test_review_confirmation_uses_translated_labels():
    source = (ROOT / 'app/invoice-review.js').read_text()
    section = source.split('async function submitReview(', 1)[1]
    for key in ('review_confirm_prompt', 'review_confirm_corrections',
                'review_confirm_lines', 'review_confirm_tip', 'review_confirm_supplier', 'review_empty_value'):
        assert f't("{key}"' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert 'outcomeLabel(decision || rule.check_outcome || rule.outcome)' in section


def test_spanish_delete_impact_translates_and_preserves_names():
    import shutil
    import subprocess
    import pytest

    if not shutil.which('node'):
        pytest.skip('Node is needed to execute the JavaScript translation module')

    source = (ROOT / 'app/i18n.js').read_text()
    catalogs = {lang: json.loads((ROOT / f'app/locales/{lang}.json').read_text()) for lang in ('en', 'es')}
    script = '''
globalThis.fetch = async path => ({ok: true, json: async () => C[path.includes('/en.') ? 'en' : 'es']});
globalThis.localStorage = {getItem: () => 'es', setItem() {}};
globalThis.document = {documentElement: {}, getElementById: () => ({addEventListener() {}}), querySelectorAll: () => []};
globalThis.window = {dispatchEvent() {}};
globalThis.CustomEvent = class {};
''' + source.replace('export function ', 'function ') + '''
console.log(deleteImpact('The invoice file.'));
console.log(deleteImpact("The rule 'Factura de Ana' checks this field. Change or delete that rule first."));
console.log(deleteImpact('2 checked invoices were read with this field.'));
console.log(deleteImpact('Unknown message.'));
setLanguage('en');
console.log(deleteImpact('The invoice file.'));
setLanguage('es');
console.log(deleteImpact('The invoice file.'));
for (const [key, template] of Object.entries(C.en)) {
  if (!key.startsWith('delete_impact_')) continue;
  const message = template.replace('{count}', '2').replace('{name}', 'Ana').replace('{names}', "'Ana', 'Bob'");
  if (deleteImpact(message) === message) throw new Error(`Untranslated impact: ${key}`);
}
'''
    result = subprocess.run(['node', '--input-type=module', '-e', 'const C = ' + json.dumps(catalogs) + ';\n' + script], capture_output=True, text=True, check=True)
    lines = result.stdout.splitlines()
    assert lines[0] == 'El archivo de la factura.'
    assert 'Factura de Ana' in lines[1] and 'checks this field' not in lines[1]
    assert '2' in lines[2] and 'checked invoices' not in lines[2]
    assert lines[3] == 'Unknown message.'
    assert lines[4:] == ['The invoice file.', 'El archivo de la factura.']
    workspace = (ROOT / 'app/workspace.js').read_text()
    assert 'deleteImpact(text)' in workspace
    assert 'impact.blocked.map(impactLine)' in workspace
    assert 'lines.map(impactLine)' in workspace


def test_catalogs_have_matching_keys_and_placeholders():
    en = json.loads((ROOT / 'app/locales/en.json').read_text())
    es = json.loads((ROOT / 'app/locales/es.json').read_text())
    assert en.keys() == es.keys()
    for key in en:
        assert set(re.findall(r'\{(\w+)\}', en[key])) == set(re.findall(r'\{(\w+)\}', es[key])), key


def test_identical_catalog_messages_have_consistent_translations():
    en = json.loads((ROOT / 'app/locales/en.json').read_text())
    es = json.loads((ROOT / 'app/locales/es.json').read_text())
    for source, target in ((en, es), (es, en)):
        translations = {}
        for key, message in source.items():
            assert message not in translations or translations[message] == target[key], (message, key)
            translations[message] = target[key]


def test_literal_translation_keys_exist():
    catalog = json.loads((ROOT / 'app/locales/en.json').read_text())
    for path in (ROOT / 'app').glob('*.js'):
        for key in re.findall(r'\bt\(["\']([^"\']+)["\']', path.read_text()):
            assert key in catalog or any(k.startswith(key + ".") for k in catalog), (path, key)


def test_static_binding_keys_exist():
    catalog = json.loads((ROOT / 'app/locales/en.json').read_text())
    html = (ROOT / 'app/index.html').read_text()
    keys = re.findall(r'data-i18n="([^"]+)"', html)
    for bindings in re.findall(r'data-i18n-attr="([^"]+)"', html):
        keys.extend(part.split(':', 1)[1].strip() for part in bindings.split(';'))
    assert set(keys) <= catalog.keys()


def test_only_known_catalogs_are_served():
    import sys
    import threading
    from urllib.error import HTTPError
    from urllib.request import urlopen

    sys.path.insert(0, str(ROOT / 'app'))
    import server
    http = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    try:
        base = f'http://127.0.0.1:{http.server_port}'
        for language in ('en', 'es'):
            with urlopen(f'{base}/locales/{language}.json') as response:
                assert json.load(response) == json.loads((ROOT / f'app/locales/{language}.json').read_text())
        try:
            urlopen(f'{base}/locales/other.json')
        except HTTPError as error:
            assert error.code in (403, 404)
        else:
            raise AssertionError('Unknown catalog was served')
    finally:
        http.shutdown()
        thread.join()
        http.server_close()


def test_html_text_and_accessible_attributes_are_bound():
    from html.parser import HTMLParser

    class Audit(HTMLParser):
        def __init__(self):
            super().__init__()
            self.stack = []
            self.errors = []

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            inherited = bool(self.stack and self.stack[-1][1])
            bound = inherited or 'data-i18n' in attrs or tag in {'script', 'style', 'title'} or attrs.get('class') == 'brand'
            attr_bindings = dict(part.strip().split(':', 1) for part in attrs.get('data-i18n-attr', '').split(';') if ':' in part)
            for name in ('aria-label', 'title', 'placeholder'):
                if attrs.get(name) and name not in attr_bindings:
                    self.errors.append((self.getpos(), name, attrs[name]))
            if tag not in {'input', 'meta', 'link', 'br', 'img', 'hr'}:
                self.stack.append((tag, bound))

        def handle_endtag(self, tag):
            if self.stack and self.stack[-1][0] == tag:
                self.stack.pop()

        def handle_data(self, data):
            if data.strip() and not (self.stack and self.stack[-1][1]):
                self.errors.append((self.getpos(), 'text', data.strip()))

    audit = Audit()
    audit.feed((ROOT / 'app/index.html').read_text())
    assert not audit.errors, audit.errors


def test_main_workflow_server_errors_have_catalog_entries():
    catalog = json.loads((ROOT / 'app/locales/en.json').read_text())
    for key in ('server_project_name', 'server_file_empty', 'server_file_large',
                'server_file_unreadable', 'server_setup_changed', 'server_review_pending'):
        assert key in catalog


def test_common_review_and_export_errors_are_translated():
    catalog = json.loads((ROOT / 'app/locales/en.json').read_text())
    messages = (
        'This invoice has not been checked yet.',
        'The proposed result changed. Reload it and compare again.',
        'Choose Save draft or Confirm review.',
        'Choose Excel or CSV.',
        'The export layout changed elsewhere. Reload the layouts before continuing. Your table edits remain in this browser tab.',
        'This rule changed. Reopen Project setup to review the latest version.',
    )
    for message in messages:
        assert any(key.startswith('server_') and value == message for key, value in catalog.items()), message


def test_proposal_request_uses_language_at_copy_time():
    source = (ROOT / 'app/app.js').read_text()
    assert 'projectPropose.onclick = () => copyText(t("proposal_request", { project }), () => t("request_copied"))' in source


def test_additional_main_workflow_errors_have_translations():
    catalog = json.loads((ROOT / 'app/locales/en.json').read_text())
    for message in (
        'Select the items to review.',
        'This item changed since you opened it. Close this and try again.',
        'Tick the box to confirm what else is deleted.',
        'The export layouts changed elsewhere. Discard and reload before saving again.',
        'Choose one starting setup for your project.',
    ):
        assert any(key.startswith('server_') and value == message for key, value in catalog.items()), message




def test_dynamic_shell_messages_keep_translation_recipes():
    workspace = (ROOT / 'app/workspace.js').read_text()
    app = (ROOT / 'app/app.js').read_text()
    assert 'translateMessage(message)' in workspace
    assert 'translateMessage(yesLabel)' in workspace
    assert 'translateMessage(result.error)' in workspace
    assert 'renderProjectResult' in app
    assert 'window.addEventListener("language-change", renderProjectResult)' in app


def test_unknown_server_errors_do_not_match_object_prototype_properties():
    import shutil
    import subprocess
    import pytest

    if not shutil.which('node'):
        pytest.skip('Node is needed to execute the JavaScript fallback')

    source = (ROOT / 'app/i18n.js').read_text()
    function = source[source.index('export function serverError('):source.index('\nexport function translateMessage(')].replace('export function', 'function', 1)
    catalog = json.loads((ROOT / 'app/locales/en.json').read_text())
    script = f'const catalogs = {{en: {json.dumps(catalog)}}}; const t = key => `translated:${{key}}`; {function}\nconsole.log(serverError("toString")); console.log(serverError("The file is empty."));'
    result = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True)
    assert result.stdout.splitlines() == ['toString', 'translated:server_file_empty']


def test_user_text_is_not_translated_by_matching_a_rendered_message():
    import shutil
    import subprocess
    import pytest

    if not shutil.which('node'):
        pytest.skip('Node is needed to execute the JavaScript translation module')
    source = (ROOT / 'app/i18n.js').read_text()
    script = '''
globalThis.fetch = async path => ({ok: true, json: async () => ({example: path.includes('/en.') ? 'Name: {name}' : 'Nombre: {name}'})});
globalThis.localStorage = {getItem: () => 'en', setItem: () => {}};
globalThis.document = {documentElement: {}, getElementById: () => ({addEventListener() {}}), querySelectorAll: () => []};
globalThis.window = {dispatchEvent() {}};
globalThis.CustomEvent = class {};
''' + source.replace('export function ', 'function ') + '''
const userText = t('example', {name: 'Alice'});
const recipe = () => t('example', {name: 'Bob'});
setLanguage('es');
console.log(translateMessage(userText));
console.log(translateMessage(recipe));
'''
    result = subprocess.run(['node', '--input-type=module', '-e', script], capture_output=True, text=True, check=True)
    assert result.stdout.splitlines() == ['Name: Alice', 'Nombre: Bob']


def test_copy_notification_keeps_translation_recipe():
    app = (ROOT / 'app/app.js').read_text()
    workspace = (ROOT / 'app/workspace.js').read_text()
    assert 'copyText(t("proposal_request", { project }), () => t("request_copied"))' in app
    assert 'copyText(request, () => t("request_copied"))' in workspace


def test_api_errors_keep_translation_recipe_for_notices():
    workspace = (ROOT / 'app/workspace.js').read_text()
    app = (ROOT / 'app/app.js').read_text()
    assert 'translation: () => serverError(data.error)' in workspace
    assert 'notify(() => error.translation ? error.translation() : error.message, true)' in app


def test_screen_error_notices_keep_translation_recipes():
    for name in ('invoice-review.js', 'project-setup.js', 'workspace-exports.js', 'export-layouts.js'):
        source = (ROOT / 'app' / name).read_text()
        assert not re.search(r'notify\((?:error|err)\.message, true\)', source), name


def test_upload_errors_keep_translation_recipes():
    workspace = (ROOT / 'app/workspace.js').read_text()
    assert 'error: error.translation || error.message' in workspace
    assert 'translation: () => t("file_read_error", { name: file.name })' in workspace


def test_project_validation_errors_keep_translation_recipes():
    app = (ROOT / 'app/app.js').read_text()
    assert 'translation: () => t("choose_guideline_files")' in app
    assert 'translation: () => t("setup_read_error")' in app


def test_project_context_errors_keep_translation_recipes():
    source = (ROOT / 'app/workspace.js').read_text()
    assert 'translation: () => t("error_no_project")' in source
    assert source.count('translation: () => t("error_changed")') >= 2


def test_project_refresh_notice_keeps_translation_recipe():
    source = (ROOT / 'app/app.js').read_text()
    assert 'notify(() => t("project_refresh_error", { error: error.translation ? error.translation() : error.message }), true)' in source


def javascript_ui_literals(source):
    patterns = (
        r"(?:textContent|innerText|placeholder|title)\s*\+?=\s*[\"']([^\"']+)[\"']",
        r"\[\s*[\"'](?:textContent|innerText|placeholder|title|ariaLabel|ariaDescription)[\"']\s*\]\s*\+?=\s*[\"']([^\"']+)[\"']",
        r"\.(?:ariaLabel|ariaDescription)\s*=\s*[\"']([^\"']+)[\"']",
        r"\b(?:ariaLabel|ariaDescription|placeholder|title)\s*:\s*[\"']([^\"']+)[\"']",
        r"(?:textContent|innerText|placeholder|title)\s*=\s*`([^`$]+)`",
        r"setAttribute\(\s*[\"'](?:aria-label|aria-description|title|placeholder)[\"']\s*,\s*[\"']([^\"']+)[\"']",
        r"el\(\s*[\"'][^\"']+[\"']\s*,\s*\{[^{}]*\}\s*,\s*[\"']([^\"']+)[\"']",
        r"\.(?:append|prepend|replaceChildren|createTextNode)\(\s*[\"']([^\"']+)[\"']",
        r"\bel\(\s*[\"'][^\"']+[\"']\s*,\s*[\"']([^\"']+)[\"']",
        r"\.(?:append|prepend|replaceChildren)\(\s*\w+\s*,\s*[\"']([^\"']+)[\"']",
        r"\.(?:append|prepend|replaceChildren)\(\s*(?:\w+\s*,\s*){2,}[\"']([^\"']+)[\"']",
        r"\.(?:append|prepend|replaceChildren)\(\s*\w+\([^()]*\)\s*,\s*[\"']([^\"']+)[\"']",
        r"setAttribute\(\s*[\"'](?:aria-label|aria-description|title|placeholder)[\"']\s*,\s*`([^`$]+)`",
        r"\.(?:innerHTML|outerHTML)\s*=\s*[\"']([^\"']+)[\"']",
        r"\.(?:innerHTML|outerHTML)\s*=\s*`([^`$]+)`",
        r"\.insertAdjacent(?:HTML|Text)\(\s*[\"'][^\"']+[\"']\s*,\s*[\"']([^\"']+)[\"']",
        r"\b(?:notify|askConfirm|button)\(\s*[\"']([^\"']+)[\"']",
        r"\b(?:notify|askConfirm|button)\(\s*\(\s*\)\s*=>\s*[\"']([^\"']+)[\"']",
        r"\baskConfirm\(\s*\w+\s*,\s*[\"']([^\"']+)[\"']",
        r"\b(?:alert|confirm|prompt)\(\s*[\"']([^\"']+)[\"']",
        r"\bnew\s+Error\(\s*[\"']([^\"']+)[\"']",
        r"\bradioGroup\(\s*(?:\w+|`[^`]*`)\s*,\s*[\"']([^\"']+)[\"']",
    )
    matches = [match for pattern in patterns for match in re.findall(pattern, source)]
    # Both branches of a conditional can supply visible or accessible text.
    conditional = (r'''(?:\b(?:textContent|innerText|placeholder|title|ariaLabel|ariaDescription)\s*=|'''
                   r'''setAttribute\(\s*["'](?:aria-label|aria-description|title|placeholder)["']\s*,)'''
                   r'''\s*!?[\w.]+\s*\?\s*["']([^"']+)["']\s*:\s*["']([^"']+)["']''')
    for first, second in re.findall(conditional, source):
        matches.extend((first, second))
    object_conditional = (r'''(?:\b(?:text|placeholder|title|ariaLabel|ariaDescription)|'''
                          r'''["'](?:aria-label|aria-description|placeholder|title)["'])\s*:\s*'''
                          r'''!?[\w.]+\s*\?\s*["']([^"']+)["']\s*:\s*["']([^"']+)["']''')
    for first, second in re.findall(object_conditional, source):
        matches.extend((first, second))
    # Object attributes can use interpolated templates just like DOM assignments.
    object_template = (r'''(?:\b(?:text|placeholder|title|ariaLabel|ariaDescription)|'''
                       r'''["'](?:aria-label|aria-description|placeholder|title)["'])\s*:\s*`([^`]*)`''')
    for template in re.findall(object_template, source):
        parts = re.split(r'\$\{[^}]*\}', template)
        matches.extend(part.strip() for part in parts if re.search(r'[A-Za-z]', part))
    # Text between interpolations is just as visible as a prefix or suffix.
    template_sink = (r'''(?:\b(?:textContent|innerText|placeholder|title)\s*=|'''
                     r'''setAttribute\(\s*["'](?:aria-label|aria-description|title|placeholder)["']\s*,|'''
                     r'''\b(?:notify|askConfirm|button|alert|confirm|prompt)\()\s*`([^`]*)`''')
    for template in re.findall(template_sink, source):
        parts = re.split(r'\$\{[^}]*\}', template)
        if len(parts) > 2:
            matches.extend(part.strip() for part in parts[1:-1] if re.search(r'[A-Za-z]', part))
    # Literal words before an interpolation are still interface text.
    matches.extend(match.strip() for match in re.findall(
        r'(?:textContent|innerText|placeholder|title)\s*=\s*`([^`$]*[A-Za-z][^`$]*)\$\{', source
    ))
    matches.extend(match.strip() for match in re.findall(
        r'(?:textContent|innerText|placeholder|title)\s*=\s*`\$\{[^}]*\}([^`$]*[A-Za-z][^`$]*)`', source
    ))
    matches.extend(match.strip() for match in re.findall(
        r'setAttribute\(\s*["\'](?:aria-label|aria-description|title|placeholder)["\']\s*,\s*`([^`$]*[A-Za-z][^`$]*)\$\{', source
    ))
    matches.extend(match.strip() for match in re.findall(
        r'setAttribute\(\s*["\'](?:aria-label|aria-description|title|placeholder)["\']\s*,\s*`\$\{[^}]*\}([^`$]*[A-Za-z][^`$]*)`', source
    ))
    matches.extend(match.strip() for match in re.findall(
        r'\b(?:notify|askConfirm|button|alert|confirm|prompt)\(\s*`([^`$]*[A-Za-z][^`$]*)\$\{', source
    ))
    matches.extend(match.strip() for match in re.findall(
        r'\b(?:notify|askConfirm|button|alert|confirm|prompt)\(\s*`\$\{[^}]*\}([^`$]*[A-Za-z][^`$]*)`', source
    ))
    matches.extend(match.strip() for match in re.findall(
        r'\bnew\s+Error\(\s*`([^`$]*[A-Za-z][^`$]*)\$\{', source
    ))
    matches.extend(match.strip() for match in re.findall(
        r'\bnew\s+Error\(\s*`\$\{[^}]*\}([^`$]*[A-Za-z][^`$]*)`', source
    ))
    # Inspect literal text between tags even when the template also interpolates data.
    for template in re.findall(r'\.(?:innerHTML|outerHTML)\s*=\s*`([^`]*)`', source):
        if '${' not in template:
            continue  # The complete literal is already checked above.
        template = re.sub(r'\$\{[^}]*\}', '', template)
        matches.extend(text.strip() for text in re.findall(r'>([^<>]+)<', template)
                       if re.search(r'[A-Za-z]', text))
        matches.extend(value.strip() for value in re.findall(
            r'''\b(?:aria-label|aria-description|placeholder|title)\s*=\s*["']([^"']+)["']''', template
        ) if re.search(r'[A-Za-z]', value))
    return list(dict.fromkeys(matches))


def test_javascript_ui_audit_detects_common_literal_forms():
    assert javascript_ui_literals('node.append(makeNode(), "Untranslated")') == ['Untranslated']
    examples = (
        'node.textContent = "Untranslated"',
        'node.setAttribute("aria-label", "Untranslated")',
        'el("span", {}, "Untranslated")',
        'node.append("Untranslated")',
        'document.createTextNode("Untranslated")',
        'el("span", "Untranslated")',
        'node.append(existing, "Untranslated")',
        'node.textContent = `Untranslated`',
        'node.textContent = `Untranslated ${name}`',
        'node.textContent = `${name} Untranslated`',
        'node.setAttribute("aria-description", "Untranslated")',
        'node.setAttribute("aria-label", `Untranslated ${name}`)',
        'node["textContent"] = "Untranslated"',
        'node["ariaLabel"] = "Untranslated"',
        'el("input", { ariaLabel: "Untranslated" })',
        'el("input", { ariaDescription: "Untranslated" })',
        'el("input", { placeholder: "Untranslated" })',
        'el("input", { title: "Untranslated" })',
        'node.setAttribute("aria-label", `Untranslated`)',
        'node.innerHTML = "<span>Untranslated</span>"',
        'node.insertAdjacentHTML("beforeend", "<span>Untranslated</span>")',
    )
    for example in examples:
        assert javascript_ui_literals(example) == ["<span>Untranslated</span>" if '<span>' in example else "Untranslated"]


def test_javascript_ui_audit_detects_interpolated_dialog_messages():
    for example in ('notify(`Untranslated ${name}`)',
                    'askConfirm(`Untranslated ${name}`)',
                    'button(`Untranslated ${name}`)'):
        assert javascript_ui_literals(example) == ['Untranslated']


def test_javascript_ui_audit_detects_callback_dialog_messages():
    for example in ('notify(() => "Untranslated")',
                    'askConfirm(() => "Untranslated")',
                    'button(() => "Untranslated")'):
        assert javascript_ui_literals(example) == ['Untranslated']


def test_javascript_ui_audit_detects_interpolated_error_messages():
    assert javascript_ui_literals('throw new Error(`Untranslated ${name}`)') == ['Untranslated']
    assert javascript_ui_literals('throw new Error("Untranslated")') == ['Untranslated']


def test_javascript_ui_audit_detects_more_dialog_and_accessibility_literals():
    for example in ('notify("Untranslated")',
                    'node.setAttribute("aria-label", `${name} Untranslated`)',
                    'askConfirm(`${name} Untranslated`)'):
        assert javascript_ui_literals(example) == ['Untranslated']


def test_javascript_ui_audit_detects_additional_dom_text_sinks():
    for example in ('node.outerHTML = "Untranslated"',
                    'node.insertAdjacentText("beforeend", "Untranslated")',
                    'throw new Error(`${name} Untranslated`)'):
        assert javascript_ui_literals(example) == ['Untranslated']


def test_javascript_ui_audit_detects_template_html():
    assert javascript_ui_literals('node.innerHTML = `<span>Untranslated</span>`') == ['<span>Untranslated</span>']


def test_javascript_ui_audit_detects_interpolated_html_text():
    assert javascript_ui_literals('node.innerHTML = `<span>Untranslated ${name}</span>`') == ['Untranslated']


def test_javascript_ui_audit_detects_accessible_html_attributes():
    for source in ('node.innerHTML = `<input aria-label="Untranslated ${name}">`',
                   'node.innerHTML = `<input placeholder="Untranslated">${name}`'):
        assert javascript_ui_literals(source) == ['Untranslated']


def test_unnamed_rule_actions_use_its_id():
    source = (ROOT / 'app/project-setup.js').read_text()
    assert 'original.name || "this rule"' not in source
    assert 'rule.name || "this rule"' not in source


def test_javascript_ui_audit_detects_native_dialog_messages():
    for example in ('alert("Untranslated")', 'window.confirm("Untranslated")',
                    'prompt("Untranslated")', 'alert(`Untranslated ${name}`)',
                    'confirm(`${name} Untranslated`)'):
        assert javascript_ui_literals(example) == ['Untranslated']


def test_javascript_ui_audit_detects_confirmation_titles():
    assert javascript_ui_literals('askConfirm(message, "Untranslated")') == ['Untranslated']


def test_javascript_ui_audit_detects_radio_group_labels():
    assert javascript_ui_literals('radioGroup(name, "Untranslated", choices, value, callback)') == ['Untranslated']


def test_javascript_ui_audit_detects_appended_text():
    for example in ('node.textContent += "Untranslated"',
                    'node.innerText += "Untranslated"',
                    'node["textContent"] += "Untranslated"',
                    'node["innerText"] += "Untranslated"'):
        assert javascript_ui_literals(example) == ['Untranslated']


def test_javascript_ui_audit_detects_later_appended_text():
    assert javascript_ui_literals('node.append(first, second, "Untranslated")') == ['Untranslated']


def test_javascript_ui_audit_detects_conditional_text():
    for source in ('node.textContent = ready ? "Ready" : "Waiting"',
                   'node.setAttribute("aria-label", ready ? "Ready" : "Waiting")'):
        assert javascript_ui_literals(source) == ['Ready', 'Waiting']


def test_javascript_ui_audit_detects_conditional_object_labels():
    for source in ('el("span", { text: ready ? "Ready" : "Waiting" })',
                   'el("input", { "aria-label": ready ? "Ready" : "Waiting" })'):
        assert javascript_ui_literals(source) == ['Ready', 'Waiting']


def test_javascript_ui_audit_detects_template_object_labels():
    for source in ('el("input", { ariaLabel: `Untranslated ${name}` })',
                   'el("input", { "aria-label": `Untranslated ${name}` })',
                   'el("input", { placeholder: `${name} Untranslated` })'):
        assert javascript_ui_literals(source) == ['Untranslated']


def test_javascript_ui_audit_detects_text_between_interpolations():
    for source in ('node.textContent = `${first} Untranslated ${last}`',
                   'node.setAttribute("aria-label", `${first} Untranslated ${last}`)',
                   'notify(`${first} Untranslated ${last}`)'):
        assert javascript_ui_literals(source) == ['Untranslated']


def test_setup_validation_and_download_errors_are_localized():
    setup = (ROOT / 'app/project-setup.js').read_text()
    exports = (ROOT / 'app/export-layouts.js').read_text()
    assert 't("setup_invalid_value", { key, name: item.target_name || item.name })' in setup
    assert 't("export_download_failed", { status: response.status })' in exports
    for locale in ('en', 'es'):
        catalog = json.loads((ROOT / 'app/locales' / f'{locale}.json').read_text())
        assert '{key}' in catalog['setup_invalid_value'] and '{name}' in catalog['setup_invalid_value']
        assert '{status}' in catalog['export_download_failed']


def test_duplicate_export_warning_follows_language():
    setup = (ROOT / 'app/project-setup.js').read_text()
    assert 't("setup_duplicate_export", { type: typeName, column: exportKeyLabel(key) })' in setup
    assert 'bindTranslation(warning, refreshExport)' in setup
    for locale in ('en', 'es'):
        catalog = json.loads((ROOT / 'app/locales' / f'{locale}.json').read_text())
        assert '{type}' in catalog['setup_duplicate_export']
        assert '{column}' in catalog['setup_duplicate_export']


def test_shell_javascript_has_no_literal_ui_labels():
    # Other screen modules are translated in subsequent epic tasks. Server error
    # lookup keys are intentionally English because they match the API response.
    pattern = re.compile(
        r'''(?:\btext\s*:|["'](?:aria-label|placeholder|title)["']\s*:|'''
        r'''\b(?:notify|askConfirm|button)\s*\()\s*["'`]([^"'`]+)["'`]'''
    )
    assert pattern.search('el("span", { text: "Untranslated" })')
    assert pattern.search('notify("Untranslated")')
    for name in ('app.js', 'workspace.js'):
        source = (ROOT / 'app' / name).read_text()
        assert not pattern.findall(source), name


def test_all_javascript_modules_have_no_literal_ui_labels():
    # Server error lookup keys are English because they match the API response.
    pattern = re.compile(
        r'''(?:\btext\s*:|["'](?:aria-label|placeholder|title)["']\s*:|'''
        r'''\b(?:notify|askConfirm|button)\s*\()\s*["'`]([^"'`]+)["'`]'''
    )
    assert pattern.search('el("span", { text: "Untranslated" })')
    assert pattern.search('notify("Untranslated")')
    # Symbols, product names and interpolations containing only stored data.
    allowlist = {'←', '›', '−', '+', '100%', 'Claude Code', 'Codex', 'EUR',
                 '${key}: ${changeText(value)}', '${f.label} (${f.name})',
                 '${f.type_id} · ${f.name}'}
    for path in (ROOT / 'app').glob('*.js'):
        assert not [label for label in pattern.findall(path.read_text()) + javascript_ui_literals(path.read_text()) if label not in allowlist], path.name


def test_export_layout_management_messages_use_catalogs():
    source = (ROOT / 'app/export-layouts.js').read_text()
    for key in ('export_delete_confirm', 'export_delete_history', 'export_delete_title',
                'export_import_invalid', 'export_import_missing', 'export_import_unnamed',
                'export_import_success', 'export_saved', 'export_unchanged'):
        assert f't("{key}"' in source
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())


def test_invoice_review_statuses_keep_translation_recipes():
    source = (ROOT / 'app/invoice-review.js').read_text()
    for key in ('invoice_reviewed', 'invoice_draft_saved', 'invoice_awaiting_confirmation',
                'invoice_rules_checked', 'invoice_duplicate_name_error'):
        assert f't("{key}"' in source
        for language in ('en', 'es'):
            catalog = json.loads((ROOT / f'app/locales/{language}.json').read_text())
            assert key in catalog or f'{key}.other' in catalog


def test_new_project_dialog_has_its_own_language_selector():
    html = (ROOT / 'app/index.html').read_text()
    dialog = html.split('<dialog id="new-project-dialog"', 1)[1].split('</dialog>', 1)[0]
    assert 'data-language-select' in dialog


def test_resetting_new_project_form_keeps_language_selector_in_sync():
    source = (ROOT / 'app/app.js').read_text()
    reset = source.split('function resetProjectDialog()', 1)[1].split('let projectBusy', 1)[0]
    assert 'projectForm.reset();' in reset
    assert 'select.value = locale()' in reset


def test_plural_falls_back_to_other_when_category_is_missing():
    import shutil
    import subprocess
    import pytest

    if not shutil.which('node'):
        pytest.skip('Node is needed to execute the JavaScript translation module')
    source = (ROOT / 'app/i18n.js').read_text()
    script = '''
globalThis.fetch = async () => ({ok: true, json: async () => ({'items.other': '{count} items'})});
globalThis.localStorage = {getItem: () => 'en', setItem: () => {}};
globalThis.document = {documentElement: {}, getElementById: () => ({addEventListener() {}}), querySelectorAll: () => []};
globalThis.window = {dispatchEvent() {}};
globalThis.CustomEvent = class {};
''' + source.replace('export function ', 'function ') + "\nconsole.log(t('items', {count: 1}));\n"
    result = subprocess.run(['node', '--input-type=module', '-e', script], capture_output=True, text=True, check=True)
    assert result.stdout.strip() == '1 items'


def test_invoice_rule_status_uses_current_language():
    source = (ROOT / 'app/invoice-rules-status.js').read_text()
    assert 'bindTranslation' in source
    for key in ('rule_status_running', 'rule_status_failed', 'rule_status_retry',
                'rule_status_dismiss', 'rule_status_pending', 'rule_status_review',
                'rule_status_load_failed', 'rule_status_try_again'):
        assert f'"{key}"' in source
        for lang in ('en', 'es'):
            catalog = json.loads((ROOT / f'app/locales/{lang}.json').read_text())
            assert key in catalog or key + '.other' in catalog


def test_history_view_uses_translated_interface_labels():
    source = (ROOT / 'app/workspace-tools.js').read_text()
    for key in ('history_details', 'history_loading', 'history_empty', 'history_choose_project', 'history_value_empty'):
        assert f'"{key}"' in source
        for lang in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{lang}.json').read_text())


def test_history_project_detail_names_follow_language():
    import shutil
    import subprocess
    import pytest

    if not shutil.which('node'):
        pytest.skip('Node is needed to execute the history formatter')
    source = (ROOT / 'app/workspace-tools.js').read_text()
    formatter = source[source.index('const HISTORY_NAMES'):source.index('export function historyRow')].replace('export function ', 'function ')
    catalogs = {lang: json.loads((ROOT / f'app/locales/{lang}.json').read_text()) for lang in ('en', 'es')}
    script = 'const C = ' + json.dumps(catalogs) + '; let lang = "en"; const t = key => C[lang][key];\n' + formatter + '''
const entry = {action: 'project edited', detail: {notes: 'Información original'}};
console.log(historyDetails(entry)[0]);
lang = 'es';
console.log(historyDetails(entry)[0]);
'''
    result = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True)
    assert result.stdout.splitlines() == ['project information: Información original', 'información del proyecto: Información original']


def test_assistant_settings_bind_translations_without_reloading_draft():
    source = (ROOT / 'app/workspace-tools.js').read_text()
    for key in ('settings_loading', 'settings_unsaved', 'settings_save', 'settings_saving',
                'settings_job_reading', 'settings_job_rules', 'settings_job_other',
                'settings_model_label', 'settings_effort_label'):
        assert f'"{key}"' in source
        for lang in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{lang}.json').read_text())
    assert 'bindTranslation(node' in source
    assert 'node.value = value' in source


def test_funder_selection_labels_follow_language_without_rebuilding_inputs():
    source = (ROOT / 'app/export-layouts.js').read_text()
    section = source.split('function selectionBox()', 1)[1].split('// ---------- preview and actions', 1)[0]
    assert 'bindTranslation' in source
    for key in ('export_all_types', 'export_invoices', 'export_all_invoices', 'export_filter',
                'export_invoice_type', 'export_date_from', 'export_date_to', 'export_selected',
                'export_clear_selection', 'export_include_drafts'):
        assert f'"{key}"' in section
        for lang in ('en', 'es'):
            catalog = json.loads((ROOT / f'app/locales/{lang}.json').read_text())
            assert key in catalog or key + '.other' in catalog


def test_export_layout_picker_binds_interface_labels():
    source = (ROOT / 'app/export-layouts.js').read_text()
    section = source.split('function picker()', 1)[1].split('async function importLayout', 1)[0]
    for key in ('export_manage_layouts', 'export_new_layout', 'export_duplicate_layout',
                'export_delete_layout', 'export_download_layout', 'export_import_layout',
                'export_layout_label', 'export_no_layouts', 'export_edit_layout'):
        assert f'"{key}"' in section
        for lang in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{lang}.json').read_text())
    assert 'bindTranslation' in section


def test_export_column_editor_binds_static_labels():
    source = (ROOT / 'app/export-layouts.js').read_text()
    section = source.split('function columnsEditor(layout)', 1)[1].split('async function saveLayouts()', 1)[0]
    for key in ('export_columns', 'export_columns_empty', 'export_column_add',
                'export_column_add_empty', 'export_column_add_fixed', 'export_column_select',
                'export_dirty', 'export_discard', 'export_save_changes'):
        assert f'"{key}"' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert 'bindTranslation' in section


def test_invoice_export_link_opens_unified_export_with_localized_name():
    source = (ROOT / 'app/invoice-review.js').read_text()
    section = source.split('function renderDetail(', 1)[1].split('function evidenceHeading(', 1)[0]
    assert '"invoice_export"' in section
    assert 'bindTranslation(' in section
    for language in ('en', 'es'):
        assert 'invoice_export' in json.loads((ROOT / f'app/locales/{language}.json').read_text())

def test_individual_invoice_export_labels_follow_language():
    source = (ROOT / 'app/workspace-exports.js').read_text()
    section = source.split('function invoiceExports(', 1)[1].split('function historyExportOptions(', 1)[0]
    for key in ('export_individual_results', 'export_check_first', 'export_choose_invoice',
                'export_checked_invoice', 'export_invoice_description'):
        assert f'"{key}"' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert 'bindTranslation' in section


def test_invoice_csv_headings_follow_language_and_preserve_invoice_content():
    import shutil
    import subprocess
    import pytest

    if not shutil.which('node'):
        pytest.skip('Node is needed to execute the export formatter')
    source = (ROOT / 'app/workspace-exports.js').read_text()
    formatter = source[source.index('function reviewLabel('):source.index('function resultsText(')]
    catalogs = {lang: json.loads((ROOT / f'app/locales/{lang}.json').read_text()) for lang in ('en', 'es')}
    script = 'const C = ' + json.dumps(catalogs) + '; let lang = "en"; const t = key => C[lang][key]; const resultLabel = x => x; const spreadsheetLiteral = x => x;\n' + formatter + '''
const data = {project_name: 'Proyecto original', project: 'p', file: 'Factura.pdf', invoice: 'i', invoice_type: '', status: 'ok', review_status: 'confirmed', checked_at: '', reviewed_at: '', rules_checked: 1, findings: [], fields: [{id: 'f', name: 'Importe original', status: 'ok', value: '12', corrected: true}]};
console.log(resultsCsv(data));
lang = 'es';
console.log(resultsCsv(data));
'''
    result = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True)
    assert '"Project","Project ID"' in result.stdout
    assert '"Proyecto","ID del proyecto"' in result.stdout
    assert result.stdout.count('Proyecto original') == 2
    assert result.stdout.count('Importe original') == 2


def test_copied_invoice_results_follow_language_and_preserve_content():
    import shutil
    import subprocess
    import pytest

    if not shutil.which('node'):
        pytest.skip('Node is needed to execute the export formatter')
    source = (ROOT / 'app/workspace-exports.js').read_text()
    formatter = source[source.index('function reviewLabel('):source.index('async function loadInvoiceOptions')]
    catalogs = {lang: json.loads((ROOT / f'app/locales/{lang}.json').read_text()) for lang in ('en', 'es')}
    script = 'const C = ' + json.dumps(catalogs) + '; let lang = "en"; const t = (key, p = {}) => Object.entries(p).reduce((s, [k, v]) => s.replaceAll(`{${k}}`, v), C[lang][key]); const resultLabel = x => x; const when = x => x;\n' + formatter + '''
const data = {project_name: 'Proyecto original', project: 'p', file: 'Factura.pdf', invoice: 'i', invoice_type: '', status: 'ok', review_status: 'confirmed', checked_at: '', reviewed_at: '', rules_checked: 0, findings: [], fields: [{name: 'Importe original', status: 'ok', value: '12', corrected: true}]};
console.log(resultsText(data));
lang = 'es';
console.log(resultsText(data));
'''
    result = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True)
    assert 'Invoice: Factura.pdf (i)' in result.stdout
    assert 'Factura: Factura.pdf (i)' in result.stdout
    assert 'Reglas comprobadas: 0' in result.stdout
    assert result.stdout.count('Importe original') == 2


def test_chat_requests_are_translated_at_copy_time():
    workspace = (ROOT / 'app/workspace.js').read_text()
    invoice = (ROOT / 'app/invoice-review.js').read_text()
    setup = (ROOT / 'app/project-setup.js').read_text()
    assert 'typeof request === "function" ? request() : request' in workspace
    assert 'typeof request === "function" ? request() : request' in invoice
    for key in ('chat_check_many', 'chat_check_one', 'chat_recheck', 'chat_finding', 'chat_invoice_context', 'chat_mark'):
        assert f'"{key}"' in invoice
    for key in ('chat_propose_rules', 'chat_improvements'):
        assert f'"{key}"' in setup
    for lang in ('en', 'es'):
        catalog = json.loads((ROOT / f'app/locales/{lang}.json').read_text())
        for key in ('chat_check_many', 'chat_check_one', 'chat_recheck', 'chat_finding', 'chat_invoice_context', 'chat_mark', 'chat_propose_rules', 'chat_improvements'):
            assert key in catalog


def test_prompt_button_uses_the_language_at_click_time():
    import shutil
    import subprocess
    import pytest

    if not shutil.which('node'):
        pytest.skip('Node is needed to execute the prompt button')
    source = (ROOT / 'app/workspace.js').read_text()
    function = source[source.index('export function promptButton('):source.index('\nexport async function uploadFiles(')].replace('export function', 'function', 1)
    script = '''
let language = 'en';
const t = key => language + ':' + key;
const button = (label, action) => action;
const copyText = (request, message) => console.log(request, message());
''' + function + '''
const click = promptButton('Copy', () => t('request'));
language = 'es';
click();
'''
    result = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True)
    assert result.stdout.strip() == 'es:request es:request_copied'


def test_export_column_row_translates_controls_and_accessible_names():
    source = (ROOT / 'app/export-layouts.js').read_text()
    section = source.split('function columnRow(', 1)[1].split('function columnsEditor(', 1)[0]
    for key in ('export_column_heading', 'export_column_format', 'export_column_fixed',
                'export_column_source', 'export_column_unavailable', 'export_column_move_up',
                'export_column_move_down', 'export_column_remove', 'export_column_actions'):
        assert f'"{key}"' in section
        for lang in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{lang}.json').read_text())
    assert 'bindTranslation' in section


def test_invoice_export_actions_use_live_translations():
    source = (ROOT / 'app/workspace-exports.js').read_text()
    section = source.split('async function loadInvoiceOptions', 1)[1].split('// The invoice', 1)[0]
    for key in ('export_loading_invoice', 'export_check_invoice', 'export_results_pdf',
                'export_csv', 'export_copy_results', 'export_results_copied',
                'export_copy_register', 'export_register_copied', 'export_previous_pdf',
                'export_historical_warning'):
        assert f'"{key}"' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert 'bindTranslation' in section


def test_project_export_sections_bind_interface_labels():
    source = (ROOT / 'app/workspace-exports.js').read_text()
    for key in ('export_history_select', 'export_history_title', 'export_feedback_counts',
                'export_feedback_preview', 'export_project_results',
                'export_setup_title', 'export_project_loading'):
        assert f'"{key}"' in source
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())


def test_register_copy_notice_is_localized_at_copy_time():
    source = (ROOT / 'app/workspace-exports.js').read_text()
    section = source.split('async function loadInvoiceOptions', 1)[1].split('function invoiceExports(', 1)[0]
    assert 'copyText(data.register_row, () => t("export_register_copied"))' in section
    for language in ('en', 'es'):
        assert 'export_register_copied' in json.loads((ROOT / f'app/locales/{language}.json').read_text())

def test_export_preview_edit_controls_and_validation_are_translated():
    source = (ROOT / 'app/export-layouts.js').read_text()
    section = source.split('async function loadPreview()', 1)[1].split('async function download(', 1)[0]
    for key in ('export_reset_edits', 'export_copy_previous', 'export_previous_copied',
                'export_cell_limit', 'export_paste_limit', 'export_storage_error'):
        assert f't("{key}"' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())


def test_export_layout_options_bind_labels_and_preserve_draft():
    source = (ROOT / 'app/export-layouts.js').read_text()
    section = source.split('function layoutOptions(layout)', 1)[1].split('function columnRow(', 1)[0]
    for key in ('export_layout_name', 'export_sort_rows', 'export_numbers', 'export_sort_saved'):
        assert f'"{key}"' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert 'bindTranslation' in section
    assert 'layout.name = name.value' in section


def test_funder_preview_actions_use_live_translations():
    source = (ROOT / 'app/export-layouts.js').read_text()
    section = source.split('function actions(layout)', 1)[1].split('export function renderExport()', 1)[0]
    for key in ('export_copy_headings', 'export_copy_rows', 'export_download_excel',
                'export_download_csv', 'export_save_to_download', 'export_no_columns',
                'export_preview_updating', 'export_no_rows', 'export_check_data_error'):
        assert f'"{key}"' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert 'bindTranslation' in section


def test_funder_preview_and_navigation_use_live_translations():
    source = (ROOT / 'app/export-layouts.js').read_text()
    for key in ('export_preview_title', 'export_preview_loading', 'export_preview_edit',
                'export_preview_stale', 'export_preview_cell',
                'export_back_export', 'export_edit_heading'):
        assert f'"{key}"' in source
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert 'bindTranslation' in source[source.index('async function loadPreview()'):source.index('async function download(')]
    for key in ('export_preview_rows', 'export_preview_invoices', 'export_preview_left_out'):
        assert f'"{key}"' in source
        for language in ('en', 'es'):
            assert key + '.other' in json.loads((ROOT / f'app/locales/{language}.json').read_text())


def test_feedback_and_history_exports_bind_interface_labels():
    source = (ROOT / 'app/workspace-exports.js').read_text()
    section = source.split('function historyExportOptions(', 1)[1].split('function historyExports(', 1)[0]
    for key in ('export_history_download', 'export_history_instructions', 'export_history_document',
                'export_feedback_title', 'export_feedback_description', 'export_feedback_privacy',
                'export_feedback_contents', 'export_feedback_download', 'export_feedback_current',
                'export_feedback_reviewed', 'export_feedback_corrected', 'export_feedback_findings',
                'export_feedback_tips', 'export_feedback_proposals', 'export_feedback_approved'):
        assert f'"{key}"' in section
        for language in ('en', 'es'):
            catalog = json.loads((ROOT / f'app/locales/{language}.json').read_text())
            assert key in catalog or key + '.other' in catalog
    for index in range(1, 7):
        assert f'"export_feedback_item_{index}"' in section


def test_invoice_list_loading_and_failure_messages_follow_language():
    source = (ROOT / 'app/invoice-review.js').read_text()
    section = source.split('export async function loadInvoices(', 1)[1].split('export function displayInvoiceView', 1)[0]
    for key in ('invoice_list_loading', 'invoice_list_load_failed', 'rule_status_try_again'):
        assert f'"{key}"' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert section.count('bindTranslation(') >= 3


def test_invoice_check_handoff_uses_live_translations():
    source = (ROOT / 'app/invoice-review.js').read_text()
    for key in ('check_inbox_first', 'check_inbox_hint', 'check_chat_hint',
                'check_inbox_error', 'check_copy_one', 'check_copy_again'):
        assert f't("{key}"' in source
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert 'bindTranslation(control,' in source


def test_empty_invoice_list_follows_language():
    source = (ROOT / 'app/invoice-review.js').read_text()
    section = source.split('function renderInvoiceList(', 1)[1].split('const groups =', 1)[0]
    for key in ('invoice_list_empty_count', 'invoice_list_empty_help'):
        assert f't("{key}")' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert section.count('bindTranslation(') >= 2


def test_populated_invoice_list_binds_localized_labels():
    source = (ROOT / 'app/invoice-review.js').read_text()
    section = source.split('function renderInvoiceList(', 1)[1].split('function selectInvoice(', 1)[0]
    for key in ('invoice_queue_review', 'invoice_queue_pending', 'invoice_queue_confirmed',
                'invoice_list_summary', 'invoice_select_export', 'invoice_action_open',
                'invoice_queue_empty_review', 'invoice_queue_empty_pending', 'invoice_queue_empty_confirmed'):
        assert f'"{key}"' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert 'bindTranslation(' in section


def test_evidence_viewer_labels_follow_language():
    source = (ROOT / 'app/invoice-review.js').read_text()
    section = source.split('function viewer(', 1)[1].split('function collectReview(', 1)[0]
    for key in ('evidence_no_pages', 'evidence_invoice_page', 'evidence_return_mark',
                'evidence_page_count', 'evidence_viewer_label'):
        assert f'"{key}"' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert section.count('bindTranslation(') >= 4


def test_evidence_location_follows_language():
    source = (ROOT / 'app/invoice-review.js').read_text()
    section = source.split('function evidenceHeading(', 1)[1].split('function editEvidence(', 1)[0]
    assert 't("evidence_location"' in section
    assert 'bindTranslation(label,' in section
    for language in ('en', 'es'):
        catalog = json.loads((ROOT / f'app/locales/{language}.json').read_text())
        for key in ('evidence_location', 'evidence_no_location', 'evidence_not_found',
                    'evidence_not_checked', 'evidence_not_marked'):
            assert key in catalog and f'"{key}"' in section


def test_review_box_labels_follow_language_without_losing_tip():
    source = (ROOT / 'app/invoice-review.js').read_text()
    section = source.split('function reviewBox(', 1)[1].split('function viewer(', 1)[0]
    for key in ('review_tip_placeholder', 'review_heading', 'review_explanation',
                'review_add_tip', 'review_tip_saved', 'review_save_draft', 'review_confirm'):
        assert f'"{key}"' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert 'bindTranslation(' in section
    assert 'tip.value =' not in section


def test_invoice_header_and_unchecked_view_follow_language():
    source = (ROOT / 'app/invoice-review.js').read_text()
    section = source.split('function invoiceHeader(', 1)[1].split('function confirmedValue(', 1)[0]
    for key in ('invoice_back', 'invoice_delete', 'invoice_deleted', 'invoice_loading'):
        assert f'"{key}"' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert section.count('bindTranslation(') >= 3


def test_invoice_detail_navigation_and_questions_follow_language():
    source = (ROOT / 'app/invoice-review.js').read_text()
    section = source.split('function renderDetail(', 1)[1].split('function evidenceHeading(', 1)[0]
    for key in ('invoice_export', 'invoice_unchecked_help', 'invoice_questions',
                'invoice_findings', 'invoice_values', 'invoice_allocations',
                'invoice_review_content', 'invoice_review_rules'):
        assert f'"{key}"' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert section.count('bindTranslation(') >= 7


def test_candidate_review_actions_use_catalogs():
    source = (ROOT / 'app/invoice-review.js').read_text()
    for key in ('candidate_accept', 'candidate_dirty', 'candidate_accept_confirm',
                'candidate_accept_title', 'candidate_accepted', 'candidate_discard',
                'candidate_discard_confirm', 'candidate_discard_title', 'candidate_continue'):
        assert f't("{key}")' in source
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())


def test_review_empty_states_are_live_translations():
    source = (ROOT / 'app/invoice-review.js').read_text()
    for key in ('review_no_rules', 'review_no_fields'):
        assert re.search(r'bindTranslation\(\w+,\s*\(\)\s*=>\s*\{[^}]*t\("' + key + r'"\)', source)
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())


def test_newer_invoice_notice_follows_language():
    source = (ROOT / 'app/invoice-review.js').read_text()
    assert 't("invoice_newer_result")' in source
    assert re.search(r'bindTranslation\(notice,\s*\(\)\s*=>', source)
    for language in ('en', 'es'):
        assert 'invoice_newer_result' in json.loads((ROOT / f'app/locales/{language}.json').read_text())


def test_setup_loading_and_failure_follow_language():
    source = (ROOT / 'app/project-setup.js').read_text()
    section = source.split('export async function loadSetup()', 1)[1].split('function pendingCount()', 1)[0]
    for key in ('setup_loading', 'setup_load_failed', 'setup_retry'):
        assert f't("{key}")' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert section.count('bindTranslation(') >= 3


def test_setup_save_bar_follows_language_and_preserves_draft():
    source = (ROOT / 'app/project-setup.js').read_text()
    section = source.split('function saveBar(', 1)[1].split('function ', 1)[0]
    for key in ('setup_unsaved', 'setup_done', 'setup_discard', 'setup_save', 'setup_saved', 'setup_unchanged', 'setup_edit_rule'):
        assert f't("{key}")' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert section.count('bindTranslation(') >= 4


def test_guideline_controls_follow_language_without_rebuilding_setup():
    source = (ROOT / 'app/project-setup.js').read_text()
    section = source.split('function guidelinesView()', 1)[1].split('function renderDetectionStatus()', 1)[0]
    for key in ('setup_guidelines_title', 'setup_guidelines_privacy', 'setup_guidelines_existing',
                'setup_guidelines_add_source', 'setup_guidelines_add', 'setup_guidelines_copy'):
        assert f't("{key}")' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert section.count('bindTranslation(') >= 4
    assert 'event.target.textContent === "Dismiss"' not in section


def test_evidence_editor_translates_controls_without_rebuilding_draft():
    source = (ROOT / 'app/invoice-review.js').read_text()
    section = source.split('function editEvidence(', 1)[1].split('function findingCard(', 1)[0]
    for key in ('mark_move', 'mark_title', 'mark_instructions', 'mark_page',
                'mark_document_alt', 'mark_viewport', 'mark_zoom', 'mark_adjust',
                'mark_coordinates_help', 'mark_cancel', 'mark_use'):
        assert f'"{key}"' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert 'bindTranslation(' in section
    assert 'bindTranslation(dialog,' in section


def test_candidate_explanation_and_fingerprint_warning_follow_language():
    source = (ROOT / 'app/invoice-review.js').read_text()
    for key in ('candidate_exports_explanation', 'candidate_no_changes',
                'candidate_inspect_evidence', 'review_missing_fingerprint'):
        assert f'"{key}"' in source
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert 'bindTranslation(node, () =>' in source


def test_candidate_evidence_outcomes_follow_language():
    source = (ROOT / 'app/invoice-review.js').read_text()
    section = source.split('function candidatePanel(', 1)[1].split('function translatedText(', 1)[0]
    assert 'outcomeLabel(r.outcome)' in section
    assert 'bindTranslation(item,' in section


def test_value_editor_controls_follow_language_and_preserve_draft():
    source = (ROOT / 'app/invoice-review.js').read_text()
    section = source.split('function valueEditor(', 1)[1].split('function fieldsTable(', 1)[0]
    for key in ('value_editor_label', 'value_editor_edit', 'value_editor_correct',
                'value_editor_instructions', 'value_editor_cancel'):
        assert f't("{key}"' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert section.count('bindTranslation(') >= 2
    assert 'input.value =' not in section


def test_finding_reason_controls_follow_language_without_resetting_draft():
    source = (ROOT / 'app/invoice-review.js').read_text()
    section = source.split('function findingCard(', 1)[1].split('function findingsList(', 1)[0]
    for key in ('finding_decision', 'finding_reason_label', 'finding_reason_required',
                'finding_reason_placeholder', 'finding_edit_reason', 'finding_reset',
                'finding_copy_question'):
        assert f't("{key}"' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert 'bindTranslation(card,' in section


def test_finding_explanations_follow_language_and_preserve_messages():
    source = (ROOT / 'app/invoice-review.js').read_text()
    section = source.split('function findingCard(', 1)[1].split('function findingsList(', 1)[0]
    for key in ('finding_assistant_message', 'finding_assistant_selected', 'finding_current_check'):
        assert f't("{key}"' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert 'rule.ai_message' in section and 'rule.check_message' in section


def test_extracted_values_translate_labels_without_replacing_inputs():
    source = (ROOT / 'app/invoice-review.js').read_text()
    section = source.split('function fieldsTable(', 1)[1].split('// ---------- expense lines', 1)[0]
    for key in ('field_correct_label', 'field_supplier_correct_label', 'field_no_value',
                'field_original_value', 'field_corrected', 'field_uncertain', 'field_supplier_heading'):
        assert f't("{key}"' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert 'bindTranslation(card,' in section
    assert 'input.value =' not in section


def test_expense_allocation_labels_follow_language_without_resetting_draft():
    source = (ROOT / 'app/invoice-review.js').read_text()
    section = source.split('function expenseView(', 1)[1].split('function reviewBox(', 1)[0]
    for key in ('allocation_intro', 'allocation_currency', 'allocation_description',
                'allocation_amount', 'allocation_project_percent', 'allocation_funder_percent',
                'allocation_add', 'allocation_remove', 'allocation_update', 'allocation_single'):
        assert f't("{key}"' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert 'bindTranslation(section,' in section


def test_field_setup_labels_follow_language_without_resetting_edits():
    source = (ROOT / 'app/project-setup.js').read_text()
    section = source.split('function fieldsView()', 1)[1].split('function tipLabel(', 1)[0]
    for key in ('setup_field_label', 'setup_field_kind', 'setup_field_export',
                'setup_field_not_exported', 'setup_field_required', 'setup_field_enabled',
                'setup_field_hint', 'setup_field_help', 'setup_field_empty',
                'setup_field_standard', 'setup_field_customize', 'setup_field_choose_type'):
        assert f'"{key}"' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert 'bindTranslation(' in section
    assert 'input.value =' not in section


def test_setup_item_actions_follow_language_without_replacing_controls():
    source = (ROOT / 'app/project-setup.js').read_text()
    section = source.split('function decisionButtons(', 1)[1].split('function rowError(', 1)[0]
    for key in ('setup_reject', 'setup_confirm', 'setup_approve', 'setup_save_first',
                'setup_switched_on', 'setup_switched_off', 'setup_switch_on',
                'setup_switch_on_label', 'setup_off'):
        assert f'"{key}"' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert section.count('bindTranslation(') >= 3


def test_proposal_basis_explanations_follow_language():
    source = (ROOT / 'app/project-setup.js').read_text()
    section = source.split('function correctionLine(', 1)[1].split('function translatedText(', 1)[0]
    for key in ('setup_basis_rule_correction', 'setup_basis_field_correction',
                'setup_basis_summary', 'setup_basis_corrections', 'setup_basis_tips_count'):
        assert f'"{key}"' in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert 'bindTranslation(' in section


def test_candidate_comparison_labels_follow_language():
    source = (ROOT / 'app/invoice-review.js').read_text()
    section = source.split('function candidatePanel(', 1)[1].split('function translatedText(', 1)[0]
    for key in ('candidate_type', 'candidate_status', 'candidate_reason', 'candidate_summary',
                'candidate_questions', 'candidate_note', 'candidate_evidence', 'candidate_location',
                'candidate_no_location', 'candidate_supplier', 'candidate_suppliers',
                'candidate_change', 'candidate_confirmed', 'candidate_pending',
                'candidate_title_draft', 'candidate_title_recheck', 'candidate_title_pending'):
        assert key in section
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())
    assert 'bindTranslation(comparison,' in section


def test_export_source_and_empty_preview_use_translations():
    source = (ROOT / 'app/export-layouts.js').read_text()
    for key in ('export_fixed_text', 'export_unknown_source', 'export_preview_add_column'):
        assert f't("{key}")' in source
        for language in ('en', 'es'):
            assert key in json.loads((ROOT / f'app/locales/{language}.json').read_text())


def test_export_result_labels_follow_language_and_preserve_unknown_values():
    import shutil
    import subprocess
    import pytest
    if not shutil.which('node'):
        pytest.skip('Node is needed to execute export label formatting')
    source = (ROOT / 'app/workspace-exports.js').read_text()
    function = source.split('function resultLabel(', 1)[1].split('\nfunction reviewLabel(', 1)[0]
    catalogs = {lang: json.loads((ROOT / f'app/locales/{lang}.json').read_text()) for lang in ('en', 'es')}
    script = 'const C = ' + json.dumps(catalogs) + '; let lang = "es"; const t = key => C[lang][key] || key;\nfunction resultLabel(' + function + '''
console.log(resultLabel("passes"));
console.log(resultLabel("failed"));
console.log(resultLabel("found"));
console.log(resultLabel("Custom status"));
lang = "en"; console.log(resultLabel("failed"));
'''
    result = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True)
    assert result.stdout.splitlines() == ['Cumple', 'Incorrecto', 'Encontrado', 'Custom status', 'Failed']


def test_setup_inbox_row_descriptions_use_translation_recipes():
    source = (ROOT / 'app/project-setup.js').read_text()
    assert 'return t("setup_check_every_type")' in source
    assert 't("setup_inbox_new_rule"' in source
    assert 't("setup_inbox_change_project")' in source
    assert 't("setup_inbox_change_kind"' in source


def test_selected_invoice_export_label_uses_catalog():
    source = (ROOT / 'app/invoice-review.js').read_text()
    assert 't("invoice_export_selected", { count: state.exportPick.size })' in source


def test_invoice_status_pills_and_all_types_follow_language():
    review = (ROOT / 'app/invoice-review.js').read_text()
    setup = (ROOT / 'app/project-setup.js').read_text()
    assert 'statusPill(inv.status)' in review
    assert 'statusPill(result.status)' in review
    assert 't("invoice_confirmed_result")' in review
    assert 'bindTranslation(option,' in setup.split('function typeOptions(', 1)[1].split('function focusRuleRow(', 1)[0]


def test_new_export_layout_names_follow_language():
    source = (ROOT / 'app/export-layouts.js').read_text()
    section = source.split('const add = (base)', 1)[1].split('const remove =', 1)[0]
    assert 't("export_layout_copy"' in section
    assert 't("export_new_layout")' in section


def test_export_source_picker_translates_catalog_labels_without_changing_headers():
    source = (ROOT / 'app/export-layouts.js').read_text()
    assert 'sourceLabel(s)' in source
    assert 'sourceLabel(info)' in source
    assert 'header: selected ? sourceLabel(selected) : ""' in source
    for language in ('en', 'es'):
        catalog = json.loads((ROOT / f'app/locales/{language}.json').read_text())
        for name in ('field_supplier', 'field_invoice_number', 'field_invoice_date', 'field_total_local',
                     'field_currency', 'field_description', 'field_payment_date', 'field_payment_method',
                     'computed_order_number', 'computed_budget_line', 'computed_type_name', 'computed_total_eur',
                     'computed_share_percent', 'computed_imputed_eur', 'computed_funder_amount',
                     'computed_other_amount', 'computed_payment', 'computed_status'):
            assert f'export_source_{name}' in catalog


def test_export_source_labels_translate_only_builtin_picker_sources():
    import shutil
    import subprocess
    import pytest
    if not shutil.which('node'):
        pytest.skip('Node is needed to execute export label formatting')
    source = (ROOT / 'app/export-layouts.js').read_text()
    function = source.split('function sourceLabel(', 1)[1].split('\n}', 1)[0]
    catalogs = {lang: json.loads((ROOT / f'app/locales/{lang}.json').read_text()) for lang in ('en', 'es')}
    script = 'const C = ' + json.dumps(catalogs) + '; let lang = "es"; const t = key => C[lang][key] || key;\nfunction sourceLabel(' + function + '''
}
console.log(sourceLabel({source: "field:supplier", label: "Supplier"}));
console.log(sourceLabel({source: "custom:field", label: "Nombre original"}));
lang = "en"; console.log(sourceLabel({source: "field:supplier", label: "Supplier"}));
'''
    result = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True)
    assert result.stdout.splitlines() == ['Proveedor', 'Nombre original', 'Supplier']


def test_remaining_review_translation_regressions():
    import shutil
    import subprocess
    import pytest
    if not shutil.which('node'):
        pytest.skip('Node is needed to execute formatting')
    catalogs = {lang: json.loads((ROOT / f'app/locales/{lang}.json').read_text()) for lang in ('en', 'es')}
    source = (ROOT / 'app/export-layouts.js').read_text()
    label = source.split('function sourceLabel(', 1)[1].split('\n}', 1)[0]
    review = (ROOT / 'app/invoice-review.js').read_text()
    decimal = review.split('function decimalComma(', 1)[1].split('\n}', 1)[0]
    history = (ROOT / 'app/workspace-tools.js').read_text()
    assert 'historyAction(entry.action)' in history
    setup = (ROOT / 'app/project-setup.js').read_text()
    assert 'serverError(first.error)' in setup
    assert 'serverError(error.error)' in setup
    script = 'const C = ' + json.dumps(catalogs) + '; let lang = "es"; const locale = () => lang; const t = key => C[lang][key] || key;\nfunction sourceLabel(' + label + '\n}\nfunction decimalComma(' + decimal + '''
}
console.log(sourceLabel({source: "blank", label: "Empty column"}));
console.log(decimalComma("12.50"));
lang = "en"; console.log(decimalComma("12.50"));
'''
    result = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True)
    assert result.stdout.splitlines() == ['Columna vacía', '12,50', '12.50']


def test_export_copy_notices_resolve_catalog_keys_when_shown():
    source = (ROOT / 'app/export-layouts.js').read_text()
    assert '() => t("export_headings_copied")' in source
    assert '() => t("export_rows_copied")' in source
    assert 'copyText(text, message)' in source
    assert 'serverError(' in source
    assert '...authHeaders()' in source


def test_language_change_dismisses_previous_notice():
    source = (ROOT / 'app/workspace.js').read_text()
    listener = source.split('window.addEventListener("language-change", () => {', 1)[1].split('\n});', 1)[0]
    assert 'box.hidden = true' in listener
    assert 'box.textContent' not in listener


def test_history_actions_use_catalog_keys_without_literal_action_list():
    import shutil
    import subprocess
    import pytest
    if not shutil.which('node'):
        pytest.skip('Node is needed to execute the history action formatter')
    source = (ROOT / 'app/workspace-tools.js').read_text()
    formatter = source[source.index('function historyAction('):source.index('\n}', source.index('function historyAction(')) + 2]
    assert 'HISTORY_ACTIONS' not in formatter
    catalogs = {lang: json.loads((ROOT / f'app/locales/{lang}.json').read_text()) for lang in ('en', 'es')}
    script = 'const C = ' + json.dumps(catalogs) + '; const t = key => C.es[key] || key;\n' + formatter + '''
console.log(historyAction("rules exported"));
console.log(historyAction("unknown action"));
'''
    result = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True)
    assert result.stdout.splitlines() == ['Reglas exportadas', 'unknown action']


def test_allocation_comparison_and_setup_messages_retranslate():
    review = (ROOT / 'app/invoice-review.js').read_text()
    comparison = review.split('function candidatePanel(', 1)[1].split('function translatedText(', 1)[0]
    assert 'statusLabel(official.status)' in comparison
    assert 'statusLabel(proposed.status)' in comparison
    computed = review.split('function computedText(', 1)[1].split('\n}', 1)[0]
    assert 'line.display' not in computed
    for field in ('total_eur', 'imputed_eur', 'funder_amount', 'other_amount'):
        assert f'formatAllocationNumber(line.{field})' in computed
    setup = (ROOT / 'app/project-setup.js').read_text()
    notice = setup.split('function setupNotice(', 1)[1].split('export function clearSetup()', 1)[0]
    assert 'bindTranslation(' in notice
    assert 'translateMessage(text)' in notice
    detection = setup.split('function renderDetectionStatus()', 1)[1].split('window.addEventListener("rule-detection"', 1)[0]
    assert 'translatedText("p", () => serverError(message))' in detection
    for message in ('Reading guidelines and identifying rules…', 'New guidelines will be checked after the current run.',
                    'Checking the updated guidelines…', 'Detection was interrupted. Try again.',
                    'Rule detection could not complete. Try again or use the chat request.'):
        assert message in json.loads((ROOT / 'app/locales/en.json').read_text()).values()


def test_allocation_amounts_and_candidate_status_use_current_language():
    import shutil
    import subprocess
    import pytest
    if not shutil.which('node'):
        pytest.skip('Node is needed to execute formatting')
    source = (ROOT / 'app/invoice-review.js').read_text()
    formatter = source.split('function formatAllocationNumber(', 1)[1].split('\n}', 1)[0]
    computed = source.split('function computedText(', 1)[1].split('\n}', 1)[0]
    status = source.split('function statusLabel(', 1)[1].split('\n}', 1)[0]
    catalogs = {lang: json.loads((ROOT / f'app/locales/{lang}.json').read_text()) for lang in ('en', 'es')}
    script = 'const C = ' + json.dumps(catalogs) + ''';
let lang = "en"; const locale = () => lang;
const t = (key, params = {}) => (C[lang][key] || key).replace(/\\{(\\w+)\\}/g, (_, name) => params[name] ?? "");
const STATUS_KEYS = {passes: "passes", "fails rules": "fails_rules"};
const state = {detail: {expense_setup: {reporting_currency: "EUR"}}};
function formatAllocationNumber(''' + formatter + '\n}\nfunction computedText(' + computed + '\n}\nfunction statusLabel(' + status + '''
}
const line = {total_eur: "1234.56", imputed_eur: "617.28", funder_amount: "500.00", other_amount: "117.28"};
console.log(computedText(line)); console.log(statusLabel("fails rules"));
lang = "es"; console.log(computedText(line)); console.log(statusLabel("fails rules"));
'''
    result = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True).stdout.splitlines()
    assert '1,234.56' in result[0] and '617.28' in result[0] and '500.00' in result[0]
    assert result[1] == catalogs['en']['invoice_status_fails_rules']
    assert '1234,56' in result[2] and '617,28' in result[2] and '500,00' in result[2]
    assert result[3] == catalogs['es']['invoice_status_fails_rules']


def test_preview_status_rebinds_empty_and_error_states():
    source = (ROOT / 'app/export-layouts.js').read_text()
    preview = source.split('async function loadPreview()', 1)[1].split('function renderExport()', 1)[0]
    assert 'bindTranslation(status, () => { status.textContent = t("export_preview_add_column"); })' in preview
    assert 'bindTranslation(status, () => { status.textContent = error.translation ? error.translation() : error.message; })' in preview


def test_invoice_count_translation_is_scoped_to_its_project():
    source = (ROOT / 'app/invoice-review.js').read_text()
    clear = source.split('export function clearInvoices()', 1)[1].split('export async function loadInvoices', 1)[0]
    assert 'bindTranslation(count, () => { count.textContent = ""; })' in clear
    listing = source.split('function renderInvoiceList(project, scope)', 1)[1].split('const row = inv =>', 1)[0]
    assert 'project === state.current && scope === invoiceScope' in listing


def test_preview_status_changes_language_after_empty_and_failed_loads():
    import shutil
    import subprocess
    import pytest
    if not shutil.which('node'):
        pytest.skip('Node is needed to execute preview handling')
    source = (ROOT / 'app/export-layouts.js').read_text()
    function = source.split('async function loadPreview()', 1)[1].split('\n  const key = rowsKey(layout);', 1)[0]
    script = '''
let language = "en", callback, columns = [], failure = false;
const status = {}, box = {replaceChildren() {}};
const document = {getElementById: id => id === "export-preview" ? box : status};
const current = () => ({columns}); const state = {current: "project"}; const sheetVisible = () => true; let previewRequest = 0;
const t = key => language + ":" + key;
const bindTranslation = (node, render) => { callback = render; render(); };
const api = async () => { if (failure) throw {message: "English error", translation: () => language + ":error"}; };
const savedLayout = () => null, selectionBody = () => null;
async function loadPreview()''' + function + '''
}
(async () => {
 await loadPreview(); language = "es"; callback(); console.log(status.textContent);
 columns = [1]; failure = true; language = "en"; await loadPreview();
 language = "es"; callback(); console.log(status.textContent);
})().catch(error => { console.error(error); process.exitCode = 1; });
'''
    result = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True)
    assert result.stdout.splitlines() == ['es:export_preview_add_column', 'es:error']


def test_late_invoice_response_cannot_replace_current_project_count():
    import shutil
    import subprocess
    import pytest
    if not shutil.which('node'):
        pytest.skip('Node is needed to execute invoice loading')
    source = (ROOT / 'app/invoice-review.js').read_text()
    function = source.split('export async function loadInvoices(', 1)[1].split('\nexport function displayInvoiceView', 1)[0]
    script = '''
let resolveFirst, invoiceScope = 0, loadedProject = null, loadingRequest = null;
const state = {current: "first", tab: "invoices", invoices: [], selected: null};
const currentInvoiceScope = (project, scope) => project === state.current && scope === invoiceScope && state.tab === "invoices";
const list = {replaceChildren() {}}; const document = {getElementById: () => list};
const el = () => ({}), bindTranslation = () => {}, t = key => key;
const api = (method, path, body, project) => project === "first" ? new Promise(resolve => {resolveFirst = resolve;}) : Promise.resolve([{id: "second"}]);
let rendered = []; const renderInvoiceList = project => rendered.push(project);
async function loadInvoices(''' + function + '''
(async () => {
 const first = loadInvoices(); state.current = "second"; invoiceScope++;
 await loadInvoices(); resolveFirst([{id: "first"}]); await first;
 console.log(JSON.stringify({rendered, ids: state.invoices.map(i => i.id)}));
})().catch(error => {console.error(error); process.exitCode = 1;});
'''
    result = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == {'rendered': ['second'], 'ids': ['second']}
