import json
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

def test_invoice_inbox_status_is_cleared_on_project_switch():
    source = (ROOT / 'app/invoice-review.js').read_text()
    section = source.split('export function clearInvoices()', 1)[1].split('export async function loadInvoices', 1)[0]
    assert 'inboxStatus = { project: null, count: null }' in section

def test_improvement_handoff_identifies_the_request():
    source = (ROOT / 'app/project-setup.js').read_text()
    section = source.split('function learningsView()', 1)[1].split('function projectView()', 1)[0]
    assert '"handoff_improvements"' in section
    for language in ('en', 'es'):
        assert 'handoff_improvements' in json.loads((ROOT / f'app/locales/{language}.json').read_text())



def test_copied_invoice_requests_are_scoped_and_persistent():
    import shutil
    import subprocess
    import pytest
    if not shutil.which('node'):
        pytest.skip('Node is needed to execute request tracking')
    source = (ROOT / 'app/workspace.js').read_text()
    function = source.split('export function copiedRequest(', 1)[1].split('\nexport ', 1)[0]
    script = '''
const values = new Map();
const localStorage = {getItem: key => values.get(key) || null, setItem: (key, value) => values.set(key, value)};
function copiedRequest(''' + function + '''
copiedRequest("alpha", "invoice-1", true);
console.log(JSON.stringify([copiedRequest("alpha", "invoice-1"), copiedRequest("beta", "invoice-1"), copiedRequest("alpha", "invoice-2")]));
copiedRequest("alpha", "invoice-1", false);
console.log(copiedRequest("alpha", "invoice-1"));
'''
    result = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True)
    assert result.stdout.splitlines() == ['[true,false,false]', 'false']


def test_direct_link_parsing_preserves_invoice_id():
    import shutil
    import subprocess
    import pytest
    if not shutil.which('node'):
        pytest.skip('Node is needed to execute link parsing')
    source = (ROOT / 'app/app.js').read_text()
    function = source.split('function directLink(', 1)[1].split('\n}', 1)[0] + '\n}'
    script = 'function directLink(' + function + '''
console.log(JSON.stringify(directLink("https://example.test/?project=one#invoice=a%20b")));
console.log(JSON.stringify(directLink("https://example.test/?project=two#inbox")));
'''
    result = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True)
    assert [json.loads(line) for line in result.stdout.splitlines()] == [
        {'project': 'one', 'view': 'invoice', 'id': 'a b'},
        {'project': 'two', 'view': 'inbox', 'id': None},
    ]


def test_hash_navigation_serializes_pending_confirmations():
    import subprocess
    if not shutil.which('node'):
        pytest.skip('Node is needed to execute link navigation')
    source = (ROOT / 'app/app.js').read_text()
    queue = source.split('let pendingDirectLink = null;', 1)[1].split('\nlet resumeProjectGuidelines', 1)[0]
    script = '''
let active = 0, maximum = 0, calls = [], release;
const window = {location: {href: 'last'}};
const history = {state: null, replaceState: () => {}};
const notify = () => {}, currentViewAddress = x => x;
async function openDirectLink(address) {
 calls.push(address); maximum = Math.max(maximum, ++active);
 if (address === 'first') await new Promise(resolve => { release = resolve; });
 active--; return true;
}
let pendingDirectLink = null;''' + queue + '''
(async () => {
 directLinksReady = true;
 const first = queueDirectLink('first');
 await queueDirectLink('middle');
 await queueDirectLink('last');
 release(); await first;
 console.log(JSON.stringify({calls, maximum}));
})().catch(error => { console.error(error); process.exitCode = 1; });
'''
    result = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == {'calls': ['first', 'last'], 'maximum': 1}


def test_inbox_navigation_preserves_or_discards_setup_edits_as_confirmed():
    import subprocess
    if not shutil.which('node'):
        pytest.skip('Node is needed to execute link navigation')
    source = (ROOT / 'app/app.js').read_text()
    function = source.split('async function openInvoiceRules(', 1)[1].split('\nfunction updateStartingSetup', 1)[0]
    script = '''
const state = {tab: 'setup', setupSub: 'rules', editRule: 'R1', setupDirty: true,
 draft: {name: 'unsaved'}, config: {name: 'saved'}};
let allow = false;
const confirmLeave = async () => allow, clone = value => ({...value});
const showTab = async () => {}, renderSetup = () => {};
const document = {querySelector: () => null};
async function openInvoiceRules(''' + function + '''
(async () => {
 await openInvoiceRules('inbox');
 console.log(JSON.stringify([state.setupSub, state.editRule, state.setupDirty, state.draft.name]));
 allow = true; await openInvoiceRules('inbox');
 console.log(JSON.stringify([state.setupSub, state.editRule, state.setupDirty, state.draft.name]));
})().catch(error => { console.error(error); process.exitCode = 1; });
'''
    result = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True)
    assert [json.loads(line) for line in result.stdout.splitlines()] == [
        ['rules', 'R1', True, 'unsaved'], ['inbox', None, False, 'saved'],
    ]


def test_hash_navigation_in_browser_with_unsaved_changes():
    import subprocess
    import sys
    playwright = pytest.importorskip('playwright.sync_api')
    with playwright.sync_playwright() as browser_api:
        try:
            browser = browser_api.chromium.launch()
        except playwright.Error as error:
            if 'Executable doesn\'t exist' in str(error):
                pytest.skip('Playwright Chromium is not installed')
            raise
        browser.close()
    script = r'''
import sys, tempfile, threading, shutil
from pathlib import Path
sys.path.insert(0, str(Path('tools').resolve()))
import screenshots
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as temporary:
    root = Path(temporary)
    screenshots.seed(root)
    invoices = root / 'projects/synthetic/invoices'
    for name in ('second-invoice', 'third-invoice'):
        shutil.copyfile(invoices / 'example-invoice.pdf', invoices / (name + '.pdf'))
    server = screenshots.server
    http = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as api:
            browser = api.chromium.launch()
            for language in ('en', 'es'):
                page = browser.new_page()
                page.add_init_script("localStorage.setItem('workspace-language', '" + language + "')")
                page.goto(f'http://127.0.0.1:{http.server_port}/?project=synthetic#invoice=example-invoice', wait_until='networkidle')
                decision = page.locator('select[data-rule]').first
                decision.wait_for()
                decision.select_option('passed')
                page.evaluate("location.hash = 'invoice=second-invoice'")
                page.locator('#confirm-dialog[open]').wait_for()
                page.evaluate("location.hash = 'invoice=third-invoice'")
                page.locator('#confirm-no').click()
                page.locator('#confirm-dialog[open]').wait_for()
                page.locator('#confirm-no').click()
                page.wait_for_function("location.hash === '#invoice=example-invoice'")
                assert decision.input_value() == 'passed'
                page.evaluate("location.hash = 'invoice=second-invoice'")
                page.locator('#confirm-dialog[open]').wait_for()
                page.locator('#confirm-yes').click()
                page.wait_for_function("document.querySelector('#invoice-detail .page-title')?.textContent.includes('second-invoice')")
                page.wait_for_load_state('networkidle')
                page.close()
            browser.close()
    finally:
        http.shutdown()
        thread.join()
        http.server_close()
'''
    subprocess.run([sys.executable, '-c', script], cwd=ROOT, check=True, timeout=90)


def test_setup_change_request_retries_uploads_and_copies_without_changing_setup():
    import subprocess
    import sys
    playwright = pytest.importorskip('playwright.sync_api')
    with playwright.sync_playwright() as browser_api:
        try:
            browser = browser_api.chromium.launch()
        except playwright.Error as error:
            if "Executable doesn't exist" in str(error):
                pytest.skip('Playwright Chromium is not installed')
            raise
        browser.close()
    script = r'''
import json, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path('tools').resolve()))
import screenshots
from playwright.sync_api import sync_playwright
for language in ('en', 'es'):
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        screenshots.seed(root)
        server = screenshots.server
        detection_calls = []
        server.detect_rules.start = lambda slug: detection_calls.append(slug)
        http = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        thread = threading.Thread(target=http.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as api:
                browser = api.chromium.launch()
                context = browser.new_context(permissions=['clipboard-read', 'clipboard-write'], viewport={'width': 400, 'height': 900})
                page = context.new_page()
                page.add_init_script("localStorage.setItem('workspace-language', '" + language + "')")
                page.goto(f'http://127.0.0.1:{http.server_port}/?project=synthetic', wait_until='networkidle')
                page.locator('#tab-setup').click()
                page.locator('[data-sub="project"]').click()
                project = root / 'projects/synthetic'
                before_rules = (project / 'rules.json').read_bytes()
                before_project = (project / 'project.json').read_bytes()
                before_files = {p.name for p in (project / 'guidelines').glob('*.txt')}
                page.get_by_role('button', name='Request setup changes' if language == 'en' else 'Solicitar cambios de configuración').click()
                dialog = page.locator('dialog[aria-labelledby="change-request-title"]')
                dialog.locator('textarea').fill('Change the invoice period')
                dialog.locator('input[type=file]').set_input_files([
                    {'name': 'good.txt', 'mimeType': 'text/plain', 'buffer': b'First source'},
                    {'name': 'retry.txt', 'mimeType': 'text/plain', 'buffer': b'Second source'},
                ])
                failed = [False]
                def intercept(route):
                    body = json.loads(route.request.post_data)
                    if body['name'] == 'retry.txt' and not failed[0]:
                        failed[0] = True
                        route.fulfill(status=400, content_type='application/json', body=json.dumps({'error': 'Temporary failure'}))
                    else:
                        route.continue_()
                page.route('**/api/guidelines/upload*', intercept)
                copy = dialog.get_by_role('button', name='Add files and copy request' if language == 'en' else 'Añadir archivos y copiar solicitud')
                copy.click()
                dialog.get_by_text('Temporary failure', exact=False).wait_for(timeout=15000)
                assert page.evaluate('navigator.clipboard.readText()') == ''
                copy.click()
                for _ in range(60):
                    time.sleep(.2)
                    text = page.evaluate('navigator.clipboard.readText()')
                    if 'retry.txt' in text:
                        break
                assert 'good.txt' in text and 'retry.txt' in text and 'synthetic' in text
                assert 'Change the invoice period' in text
                assert {p.name for p in (project / 'guidelines').glob('*.txt')} - before_files == {'good.txt', 'retry.txt'}
                assert (project / 'rules.json').read_bytes() == before_rules
                assert (project / 'project.json').read_bytes() == before_project
                assert not detection_calls
                assert dialog.evaluate('(d) => d.scrollWidth <= d.clientWidth')
                browser.close()
        finally:
            http.shutdown()
            thread.join()
            http.server_close()
'''
    subprocess.run([sys.executable, '-c', script], cwd=ROOT, check=True, timeout=120)


def test_copied_recheck_hint_waits_for_a_new_server_revision():
    source = (ROOT / 'app/invoice-review.js').read_text()
    assert 'copiedRequest(project, invoice.id, false)' not in source
    assert 'reconcileCopiedRequest(project, invoice)' in source


def test_copied_request_survives_an_existing_failure_until_server_changes():
    if not shutil.which('node'):
        pytest.skip('node is not installed')
    import subprocess
    source = (ROOT / 'app/workspace.js').read_text()
    function = source.split('export function reconcileCopiedRequest(', 1)[1].split('\nexport ', 1)[0]
    script = '''
let saved = JSON.stringify({id: "one", result_error: "unreadable", revision: 1});
function copiedRequest(project, id, value) { if (value === false) saved = false; return saved; }
function reconcileCopiedRequest(''' + function + '''
reconcileCopiedRequest("project", {id: "one", result_error: "unreadable", revision: 1});
console.log(Boolean(saved));
reconcileCopiedRequest("project", {id: "one", result_error: "new error", revision: 1});
console.log(Boolean(saved));
'''
    result = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True)
    assert result.stdout.splitlines() == ['true', 'false']


def test_proposal_copy_status_is_project_scoped_and_server_reconciled():
    if not shutil.which('node'):
        pytest.skip('node is not installed')
    import subprocess
    source = (ROOT / 'app/workspace.js').read_text()
    function = source.split('export function reconcileCopiedProposal(', 1)[1].split('\nexport ', 1)[0]
    script = '''
const values = new Map();
function copiedRequest(project, kind, value) {
 const key = project + ':' + kind;
 if (value !== undefined) values.set(key, value);
 return values.get(key) || false;
}
function reconcileCopiedProposal(''' + function + '''
copiedRequest('a', 'proposal', JSON.stringify({count: 0, status: 'idle'}));
console.log(reconcileCopiedProposal('a', 0, 'idle'));
console.log(reconcileCopiedProposal('b', 0, 'idle'));
console.log(reconcileCopiedProposal('a', 1, 'idle'));
console.log(reconcileCopiedProposal('a', 0, 'idle'));
'''
    result = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True)
    assert result.stdout.splitlines() == ['true', 'false', 'false', 'false']


def test_invoice_detail_copied_request_hint_updates_without_rerendering_draft():
    source = (ROOT / 'app/invoice-review.js').read_text()
    assert 'function copiedInvoiceHint(project, id)' in source
    assert 'copiedInvoiceHint(project, id)' in source.split('function renderDetail(', 1)[1]
    assert 'hint.hidden = !copiedRequest(project, id)' in source
    assert 'hint.addEventListener("check-status-change", render)' in source
    assert 'updateCheckButtons(project, inboxStatus.count)' in source


def test_clipboard_fallback_explains_the_handoff():
    source = (ROOT / 'app/workspace.js').read_text()
    fallback = source.split('export async function copyText(', 1)[1].split('\nexport function button', 1)[0]
    assert 'handoff_manual_copy' in fallback


def test_invoice_copy_captures_project_snapshot_before_clipboard_wait():
    source = (ROOT / 'app/invoice-review.js').read_text()
    function = source.split('function guardedCheckButton(', 1)[1].split('\nconst reviewResult', 1)[0]
    assert function.index('const snapshots =') < function.index('await copyText(')
    assert 'JSON.stringify(snapshots.get(id)' in function


def test_back_to_list_preserves_unsaved_review_when_leave_is_cancelled():
    import shutil
    import subprocess
    import pytest
    if not shutil.which('node'):
        pytest.skip('Node is needed to execute review navigation')
    source = (ROOT / 'app/invoice-review.js').read_text()
    function = source.split('export async function backToList(', 1)[1].split('\nfunction updateExportPick', 1)[0]
    script = '''
const state = {current: "one", selected: "invoice", detail: {draft: "edit"}, reviewDirty: true};
let invoiceScope = 1, loaded = false, displayed = false;
const confirmLeave = async () => false;
const currentInvoiceScope = () => true;
const displayInvoiceView = () => { displayed = true; };
const loadInvoices = async () => { loaded = true; };
async function backToList(''' + function + '''
(async () => {
 await backToList();
 console.log(JSON.stringify({selected: state.selected, detail: state.detail, dirty: state.reviewDirty, loaded, displayed}));
})().catch(error => { console.error(error); process.exitCode = 1; });
'''
    result = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == {'selected': 'invoice', 'detail': {'draft': 'edit'}, 'dirty': True, 'loaded': False, 'displayed': False}
