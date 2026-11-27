"""Browser regression coverage; install Chromium or set ALPURIS_BROWSER_PATH."""
import json
import os
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def test_review_roundtrip_validation_and_simulation(tmp_path):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv('ALPURIS_BROWSER_PATH') or None)
        page = browser.new_page(viewport={'width': 390, 'height': 844})
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto((ROOT / 'static/admissions_review.html').as_uri())
        assert page.locator('#audit-table tbody tr').count() == 4
        assert page.evaluate('document.documentElement.scrollWidth') == 390
        page.locator('[data-tab=weekly]').click()
        page.locator('#note').fill('Review attribution before expanding.')
        with page.expect_download() as download:
            page.locator('#save-review').click()
        package = json.loads(download.value.path().read_text())
        page.reload()
        page.locator('#file').set_input_files({'name': 'review.json', 'mimeType': 'application/json',
                                              'buffer': json.dumps(package).encode()})
        page.wait_for_function("document.querySelector('#import-status').textContent.startsWith('Imported')")
        assert page.locator('#note').input_value() == 'Review attribution before expanding.'
        page.locator('#campus').select_option('Example Campus B')
        assert page.locator('#note').input_value() == ''
        page.locator('#campus').select_option('APS Rooma')
        assert page.locator('#note').input_value() == 'Review attribution before expanding.'
        package['dataset']['admissions'] *= 251
        page.locator('#file').set_input_files({'name': 'bad.json', 'mimeType': 'application/json',
                                              'buffer': json.dumps(package).encode()})
        page.wait_for_function("document.querySelector('#import-status').textContent.includes('2,000-row')")
        assert page.locator('#audit-table tbody tr').count() == 4
        page.locator('[data-tab=simulate]').click()
        page.locator('#runs').select_option('1000000')
        results = []
        for _ in range(2):
            page.locator('#run').click()
            page.wait_for_function("!document.querySelector('#run').disabled")
            results.append(page.locator('#sim-result').inner_text())
        assert results[0] == results[1]
        assert '10,00,000 scenarios evaluated' in results[0]
        assert not errors
        browser.close()
