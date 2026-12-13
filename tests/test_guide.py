"""The bilingual handover guide and first-use introduction."""
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_guide_sections_and_local_resources():
    guides = [(ROOT / f'guide/{lang}.md').read_text() for lang in ('en', 'es')]
    sections = [re.findall(r'^## .+$', text, flags=re.MULTILINE) for text in guides]
    assert len(sections[0]) == len(sections[1]) == 10
    for text in guides:
        for target in re.findall(r'\]\(([^)]+)\)', text):
            if not target.startswith(('https://', 'http://')):
                assert (ROOT / 'guide' / target.split('#', 1)[0]).is_file(), target


def test_guide_and_intro_in_browser():
    playwright = pytest.importorskip('playwright.sync_api')
    with playwright.sync_playwright() as api:
        try:
            browser = api.chromium.launch()
        except playwright.Error as error:
            if "Executable doesn't exist" in str(error):
                pytest.skip('Playwright Chromium is not installed')
            raise
        browser.close()
    script = r'''
import sys, tempfile, threading
from pathlib import Path
sys.path.insert(0, str(Path('tools').resolve()))
import screenshots
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as temporary:
    screenshots.seed(Path(temporary))
    http = screenshots.server.ThreadingHTTPServer(('127.0.0.1', 0), screenshots.server.Handler)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as api:
            browser = api.chromium.launch()
            page = browser.new_page(viewport={'width': 400, 'height': 850})
            page.add_init_script("localStorage.setItem('workspace-language', 'en')")
            page.goto(f'http://127.0.0.1:{http.server_port}/?project=synthetic', wait_until='networkidle')
            welcome = page.locator('main [data-welcome]')
            assert welcome.is_visible()
            welcome.locator('[data-welcome-dismiss]').click()
            page.reload(wait_until='networkidle')
            assert not welcome.is_visible()
            page.locator('#tab-help').click()
            page.locator('#guide-content').get_by_text('What the workspace does', exact=True).wait_for()
            assert page.locator('#guide-content img').count() == 1
            assert page.locator('#guide-content a[target="_blank"]').count() >= 2
            page.locator('#show-intro').click()
            assert welcome.is_visible()
            page.locator('#language-select').select_option('es')
            page.locator('#guide-content').get_by_text('Qué hace el espacio de trabajo', exact=True).wait_for()
            page.locator('#guide-content').get_by_role('heading', name='Si no puedes usar la página local').wait_for()
            # README links are local rendered HTML, work offline, and resolve section anchors.
            page.locator('#guide-content').get_by_role('link', name='procedimiento de recuperación del README').click()
            page.locator('#guide-content').get_by_role('heading', name='Backup, update and recovery').wait_for()
            assert page.url.endswith('#backup-update-and-recovery')
            assert page.locator('#backup-update-and-recovery').evaluate('(node) => node.getBoundingClientRect().top') < 500
            assert 'Project setup → Project details' in page.locator('#guide-content').inner_text()
            page.locator('#show-guide').click()
            page.locator('#guide-content').get_by_role('heading', name='What the workspace does').wait_for()
            # Untrusted markup in a guide is rendered as text, never executed.
            page.route('**/guide/en.md', lambda route: route.fulfill(status=200, content_type='text/plain', body='# Test guide\n\n<script>window.guideInjected = true</script>\n\n[bad](javascript:alert(1))'))
            page.locator('#language-select').select_option('en')
            page.locator('#guide-content').get_by_role('heading', name='Test guide').wait_for()
            assert page.evaluate('window.guideInjected') is None
            assert page.locator('#guide-content script').count() == 0
            assert page.locator('#guide-content a[href^="javascript:"]').count() == 0
            # The first-use guide opens separately and preserves a partially entered project.
            fresh = browser.new_context()
            start = fresh.new_page()
            start.route('**/api/state', lambda route: route.fulfill(status=200, content_type='application/json', body='{"current":null,"projects":[]}'))
            start.goto(f'http://127.0.0.1:{http.server_port}/', wait_until='networkidle')
            dialog = start.locator('#new-project-dialog')
            assert dialog.is_visible()
            dialog.locator('#new-project-name').fill('Unfinished project')
            with start.expect_popup() as popup_info:
                dialog.locator('[data-welcome-help]').click()
            popup = popup_info.value
            popup.locator('#guide-content h4').first.wait_for()
            assert dialog.is_visible()
            assert dialog.locator('#new-project-name').input_value() == 'Unfinished project'
            fresh.close()
            browser.close()
    finally:
        http.shutdown()
        thread.join()
        http.server_close()
'''
    subprocess.run([sys.executable, '-c', script], cwd=ROOT, check=True, timeout=100)
