"""A clean checkout must install the published corpus without raw source files."""
from datetime import date
from pathlib import Path
import json
import sqlite3
import subprocess
from contextlib import closing

from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import create_app
from app.retrieval.database import rebuild_database
from app.retrieval.machine_release import install_machine_bundle
from app.retrieval.schema import load_seed_bundle
from app.tools.laws import browse_laws

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / 'data/legal_library/2026-10-25'


def test_tracked_bundle_installs_and_queries_new_domains_without_network(tmp_path, monkeypatch):
    assert BUNDLE.is_dir(), 'The deployable machine-verified artifact is missing'
    target = tmp_path / 'data/law-library.db'
    result = install_machine_bundle(BUNDLE, target, as_of=date(2026, 10, 25))
    assert result['total_articles'] == 5563
    seed = tmp_path / 'data/statutes.db'
    rebuild_database(load_seed_bundle(ROOT / 'data/seed_statutes.yaml'), seed)
    monkeypatch.setattr('app.config.PROJECT_ROOT', tmp_path)
    monkeypatch.setitem(Settings.model_config, 'env_file', None)
    monkeypatch.delenv('LAW_LIBRARY_DB_PATH', raising=False)
    monkeypatch.setenv('STATUTES_DB_PATH', './data/statutes.db')
    monkeypatch.setenv('DEPLOYMENT_MODE', 'local')
    settings = get_settings.__wrapped__()
    assert settings.statute_database_path == seed
    client = TestClient(create_app(settings))
    response = client.get('/api/tools/laws', params={'limit': 1})
    assert response.status_code == 200
    all_laws = response.json()
    assert all_laws['total_statutes'] == 5563
    assert len(all_laws['laws']) == 62
    assert all_laws['verification_mode'] == 'machine_verified'
    response = client.get('/api/tools/laws', params={'q': '旅游法', 'limit': 1})
    assert response.status_code == 200
    assert response.json()['items'][0]['law_name'] == '中华人民共和国旅游法'
    for law in ['中华人民共和国旅游法', '中华人民共和国保险法', '物业管理条例']:
        data = browse_laws(target, query='', law=law, offset=0, limit=2)
        assert data['total'] > 0, law
        assert all(row['source_url'].startswith('https://flk.npc.gov.cn/') for row in data['items'])
    with closing(sqlite3.connect(target)) as connection:
        row = connection.execute("SELECT content FROM statutes WHERE law_short='民法典' AND article_num=204").fetchone()
        assert row and '第一分编' not in row[0]
        # Verify the 6 previously missing core statutes are present in the rebuilt bundle.
        for law_short, article_no in (
            ('民事诉讼法解释', '第九十条'),
            ('民事诉讼法解释', '第九十一条'),
            ('民事诉讼证据规定', '第九十五条'),
            ('民法典合同编通则解释', '第六十四条'),
            ('民法典合同编通则解释', '第六十五条'),
            ('民法典合同编通则解释', '第六十六条'),
        ):
            found = connection.execute(
                'SELECT 1 FROM statutes WHERE law_short = ? AND article_no = ?',
                (law_short, article_no),
            ).fetchone()
            assert found is not None, f'missing {law_short}.{article_no}'
        split_laws = connection.execute(
            'SELECT law_name FROM statutes GROUP BY law_name HAVING count(DISTINCT law_short) > 1'
        ).fetchall()
        assert split_laws == []
    report = json.loads((BUNDLE / 'verification-report.json').read_text(encoding='utf-8'))
    assert report['source_candidate_articles'] == 6069
    assert report['seed_articles'] == 121
    assert report['checksum_deviations']
    assert not (BUNDLE / 'statutes.db').exists(), 'SQLite must be rebuilt, not committed'


def test_git_filters_preserve_the_exact_hashed_artifact_bytes():
    for name in ['machine-statutes.jsonl', 'verification-report.json', 'manifest.json']:
        path = BUNDLE / name
        relative = path.relative_to(ROOT).as_posix()
        raw = subprocess.check_output(['git', 'hash-object', '--no-filters', str(path)], cwd=ROOT)
        filtered = subprocess.check_output(['git', '-c', 'core.autocrlf=true', 'hash-object',
                                            '--path', relative, str(path)], cwd=ROOT)
        assert filtered == raw, f'Git checkout would invalidate the artifact hash: {relative}'
