"""A clean checkout must install the published corpus without raw source files."""
from datetime import date
from pathlib import Path
import json
import sqlite3
import subprocess
from contextlib import closing

from app.retrieval.machine_release import install_machine_bundle
from app.tools.laws import browse_laws

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / 'data/legal_library/2026-10-25'


def test_tracked_bundle_installs_and_queries_new_domains_without_network(tmp_path):
    assert BUNDLE.is_dir(), 'The deployable machine-verified artifact is missing'
    target = tmp_path / 'expanded.db'
    result = install_machine_bundle(BUNDLE, target, as_of=date(2026, 10, 25))
    assert result['total_articles'] > 5000
    all_laws = browse_laws(target, query='', law=None, offset=0, limit=1)
    assert all_laws['total_statutes'] == result['total_articles']
    assert all_laws['verification_mode'] == 'machine_verified'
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
