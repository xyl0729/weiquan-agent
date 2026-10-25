"""The actual Vue law page must expose the packaged expanded corpus."""
from datetime import date
from pathlib import Path

import pytest
from playwright.sync_api import expect

from app.retrieval.machine_release import install_machine_bundle
from tests.e2e.test_v2_production_ui import (
    local, vue_entry, browser, playwright, local_full_test_server,
)
from tests.e2e.test_v2_legal_tools import open_tool


@pytest.fixture(autouse=True)
def expanded_library(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[2]
    target = tmp_path / 'library.db'
    install_machine_bundle(root / 'data/legal_library/2026-10-25', target,
                           as_of=date(2026, 10, 25))
    original = local.Settings
    monkeypatch.setattr(local, 'Settings',
                        lambda **kwargs: original(**(kwargs | {'law_library_db_path': target})))


@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844)])
def test_expanded_corpus_is_visible_and_new_law_can_be_queried(
    local_full_test_server, browser, width, height,
):
    context = browser.new_context(viewport={'width': width, 'height': height})
    page = context.new_page()
    try:
        page.goto(local.BASE_URL)
        expect(page.locator('#live-message')).to_be_enabled()
        region = open_tool(page, '法规查询')
        expect(region.locator('.law-item-card')).not_to_have_count(0)
        response = page.request.get(local.BASE_URL + '/api/tools/laws?limit=1')
        assert response.ok and response.json()['total_statutes'] == 5562
        assert response.json()['verification_mode'] == 'machine_verified'
        region.get_by_label('条文关键词', exact=True).fill('旅游法')
        region.get_by_role('button', name='查询法规', exact=True).click()
        expect(region.locator('.law-item-card').first).to_contain_text('旅游法')
        assert region.get_by_role('link', name='权威出处').first.get_attribute('href').startswith('https://flk.npc.gov.cn/')
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    finally:
        context.close()
