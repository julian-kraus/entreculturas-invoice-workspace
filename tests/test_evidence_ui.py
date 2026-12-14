"""Evidence controls operate on a disposable invoice and preserve reviewer choices."""
import re
import threading
from pathlib import Path

import pytest
from test_project_workflow import api, workspace, image_upload, complete_reading
import common
import results
import server


def test_page_only_and_keyboard_mark_edit_persist(api):
    pw = pytest.importorskip('playwright.sync_api')
    api('/api/project/create', {'name': 'Evidence UI'})
    slug = 'evidence-ui'
    api(f'/api/invoices/upload?project={slug}', image_upload('Receipt.png'))
    reading = complete_reading(slug, {'supplier': {'value': 'Example', 'status': 'found', 'page': 1,
                                                    'unmarked_reason': 'The text could not be boxed'}})
    results.save(slug, 'receipt', reading)
    http = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    try:
        with pw.sync_playwright() as playwright:
            try:
                browser = playwright.chromium.launch()
            except pw.Error as exc:
                if "Executable doesn't exist" in str(exc):
                    pytest.skip('Playwright Chromium is not installed')
                raise
            page = browser.new_page()
            page.add_init_script("localStorage.setItem('workspace-language', 'en')")
            page.set_default_timeout(5000)
            page.goto(f'http://127.0.0.1:{http.server_port}/', wait_until='networkidle')
            page.get_by_text('Receipt.png', exact=False).first.click()
            page.get_by_role('button', name='Extracted values', exact=True).click()
            card = page.locator('.value-card').filter(has_text='Example').first
            assert 'Page 1, not marked' in card.inner_text()
            card.get_by_role('button', name='Add mark').click()
            dialog = page.get_by_role('dialog', name='Add mark for Supplier')
            dialog.get_by_text('Adjust coordinates').click()
            for label, value in zip(['Left', 'Top', 'Right', 'Bottom'], ['10', '10', '30', '30']):
                dialog.get_by_label(f'{label} percentage').fill(value)
            viewport = dialog.get_by_label('Document page. Scroll to view the page.')
            viewport.focus()
            viewport.press('ArrowRight')
            viewport.press('Shift+ArrowDown')
            assert float(dialog.get_by_label('Left percentage').input_value()) == 11
            assert float(dialog.get_by_label('Bottom percentage').input_value()) == 31
            dialog.get_by_role('button', name='Use this location').click()
            with page.expect_response(lambda response: '/api/result/receipt/review' in response.url and response.request.method == 'POST') as submitted:
                page.get_by_role('button', name='Save draft', exact=True).click()
            assert submitted.value.ok
            page.reload(wait_until='networkidle')
            page.get_by_text('Receipt.png', exact=False).first.click()
            page.get_by_role('button', name='Extracted values', exact=True).click()
            card = page.locator('.value-card').filter(has_text='Example').first
            assert 'Page 1 · #' in card.inner_text()
            card.get_by_role('button', name='Move mark').click()
            page.get_by_role('button', name='Remove mark', exact=True).click()
            with page.expect_response(lambda response: '/api/result/receipt/review' in response.url and response.request.method == 'POST') as submitted:
                page.get_by_role('button', name='Save draft', exact=True).click()
            assert submitted.value.ok
            saved = common.load_json(common.result_path(slug, 'receipt'))
            assert saved['review']['evidence']['fields']['supplier']['page'] is None
            assert saved['review']['evidence']['fields']['supplier']['box'] is None
            browser.close()
    finally:
        http.shutdown()
        thread.join(timeout=3)
        http.server_close()


def test_supplier_mark_can_be_added_and_removed(api):
    pw = pytest.importorskip('playwright.sync_api')
    api('/api/project/create', {'name': 'Supplier evidence'})
    slug = 'supplier-evidence'
    api(f'/api/invoices/upload?project={slug}', image_upload('Receipt.png'))
    reading = complete_reading(slug)
    reading['supplier_invoices'] = [{'fields': {'supplier': {'value': 'Vendor', 'status': 'found', 'page': 1,
                                                             'unmarked_reason': 'Blurred'}}}]
    results.save(slug, 'receipt', reading)
    http = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    try:
        with pw.sync_playwright() as playwright:
            try:
                browser = playwright.chromium.launch()
            except pw.Error as exc:
                if "Executable doesn't exist" in str(exc):
                    pytest.skip('Playwright Chromium is not installed')
                raise
            page = browser.new_page()
            page.add_init_script("localStorage.setItem('workspace-language', 'en')")
            page.set_default_timeout(10000)
            page.goto(f'http://127.0.0.1:{http.server_port}/', wait_until='networkidle')
            page.get_by_text('Receipt.png', exact=False).first.click()
            page.get_by_role('button', name='Extracted values', exact=True).click()
            card = page.locator('.value-card').filter(has_text='Vendor').first
            assert 'Page 1, not marked' in card.inner_text()
            card.get_by_role('button', name='Add mark').click()
            dialog = page.get_by_role('dialog', name='Add mark for Supplier')
            dialog.get_by_text('Adjust coordinates').click()
            for label, value in zip(['Left', 'Top', 'Right', 'Bottom'], ['10', '10', '30', '30']):
                dialog.get_by_label(f'{label} percentage').fill(value)
            dialog.get_by_role('button', name='Use this location').click()
            with page.expect_response(lambda response: '/api/result/receipt/review' in response.url and response.request.method == 'POST') as submitted:
                page.get_by_role('button', name='Save draft', exact=True).click()
            assert submitted.value.ok
            saved = common.load_json(common.result_path(slug, 'receipt'))
            assert saved['review']['evidence']['supplier_fields']['0']['supplier']['box'] == [0.1, 0.1, 0.3, 0.3]
            page.reload(wait_until='networkidle')
            page.get_by_text('Receipt.png', exact=False).first.click()
            page.get_by_role('button', name='Extracted values', exact=True).click()
            card = page.locator('.value-card').filter(has_text='Vendor').first
            card.get_by_role('button', name='Move mark').click()
            page.get_by_role('button', name='Remove mark', exact=True).click()
            with page.expect_response(lambda response: '/api/result/receipt/review' in response.url and response.request.method == 'POST') as submitted:
                page.get_by_role('button', name='Save draft', exact=True).click()
            assert submitted.value.ok
            saved = common.load_json(common.result_path(slug, 'receipt'))
            assert saved['review']['evidence']['supplier_fields']['0']['supplier']['box'] is None
            browser.close()
    finally:
        http.shutdown()
        thread.join(timeout=3)
        http.server_close()


def test_shared_marks_match_location_and_unmarked_rule_does_not_claim_supplier_mark(api):
    pw = pytest.importorskip('playwright.sync_api')
    api('/api/project/create', {'name': 'Shared evidence'})
    slug = 'shared-evidence'
    api(f'/api/invoices/upload?project={slug}', image_upload('Receipt.png'))
    box = [0.1, 0.1, 0.3, 0.3]
    reading = complete_reading(slug, {'supplier': {'value': 'Vendor', 'status': 'found', 'page': 1, 'box': box}})
    results.save(slug, 'receipt', reading)
    http = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    try:
        with pw.sync_playwright() as playwright:
            try:
                browser = playwright.chromium.launch()
            except pw.Error as exc:
                if "Executable doesn't exist" in str(exc):
                    pytest.skip('Playwright Chromium is not installed')
                raise
            page = browser.new_page()
            page.add_init_script("localStorage.setItem('workspace-language', 'en')")
            page.set_default_timeout(10000)
            def detail(route):
                response = route.fetch()
                data = response.json()
                data['result']['rule_results'] = [
                    {'rule_id': 'R', 'name': 'Supplier rule', 'outcome': 'failed', 'severity': 'error',
                     'message': 'Page only', 'evidence': {'page': 1, 'unmarked_reason': 'Not boxed'}},
                    {'rule_id': 'S', 'name': 'Removed location', 'outcome': 'unclear', 'severity': 'warning',
                     'message': 'No location', 'evidence': {'page': None, 'box': None, 'unmarked_reason': 'Removed by reviewer'}},
                ]
                data['result']['visual'] = {'S': {'page': 1}}
                data['marks'] = [{'number': 1, 'page': 1, 'box': box, 'kind': 'failed',
                                  'rule_id': 'R', 'label': 'Supplier rule · supplier invoice 1'}]
                route.fulfill(response=response, json=data)
            page.route('**/api/result/receipt?*', detail)
            page.goto(f'http://127.0.0.1:{http.server_port}/', wait_until='networkidle')
            page.get_by_text('Receipt.png', exact=False).first.click()
            rule = page.locator('.finding').filter(has_text='Supplier rule').first
            assert 'Page 1, not marked · Not boxed' in rule.inner_text()
            assert 'Page 1 · #1' not in rule.inner_text()
            removed = page.locator('.finding').filter(has_text='Removed location').first
            assert 'No location · Removed by reviewer' in removed.inner_text()
            page.get_by_role('button', name='Extracted values', exact=True).click()
            field = page.locator('.value-card').filter(has_text='Vendor').first
            assert 'Page 1 · #1' in field.inner_text()
            browser.close()
    finally:
        http.shutdown()
        thread.join(timeout=3)
        http.server_close()


DOM_INSERT = re.compile(r'\.(?:replaceChildren|append|prepend|before|after|replaceWith)\(')


def _top_level_arguments(source, start):
    """Split a call's arguments at depth 0; nested brackets and strings are blanked."""
    args, current, depth, index = [], [], 1, start
    while True:
        char = source[index]
        if char in '"\'`':
            end = index + 1
            while source[end] != char:
                end += 2 if source[end] == '\\' else 1
            if depth == 1:
                current.append('""')
            index = end + 1
            continue
        if char in '([{':
            depth += 1
        elif char in ')]}':
            depth -= 1
            if depth == 0:
                args.append(''.join(current).strip())
                return args
        elif char == ',' and depth == 1:
            args.append(''.join(current).strip())
            current = []
            index += 1
            continue
        if depth == 1 or (depth == 2 and char in '([{'):
            current.append(char)
        index += 1


def test_native_dom_insertions_never_receive_null():
    # Native append and replaceChildren render null and undefined as text,
    # so optional children must be filtered out first.
    app = Path(__file__).resolve().parents[1] / 'app'
    problems = []
    for path in sorted(app.glob('*.js')):
        source = path.read_text()
        for match in DOM_INSERT.finditer(source):
            for arg in _top_level_arguments(source, match.end()):
                if arg.startswith('...'):
                    continue
                if re.search(r':\s*(?:null|undefined)\s*$', arg) or re.search(r'\?\.\s*\w+\s*$', arg):
                    line = source.count('\n', 0, match.start()) + 1
                    problems.append(f'{path.name}:{line}: {arg}')
    assert not problems, problems
