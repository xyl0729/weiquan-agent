from contextlib import closing
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import create_app
from app.retrieval.database import rebuild_database
from app.retrieval.schema import SeedBundle, StatuteSeed
from tests.test_pipeline import make_pipeline


def expanded_database(path):
    bundle = SeedBundle(statutes=[StatuteSeed(
        law_name='中华人民共和国旅游法', law_short='旅游法', article_no='第一条',
        article_num=1, content='第一条 旅游查询测试正文。',
        effective_date='2013-10-01', source_url='https://flk.npc.gov.cn/detail?id=synthetic',
    )])
    rebuild_database(bundle, path)
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("INSERT INTO metadata VALUES ('verification_mode','machine_verified')")


def test_library_defaults_to_consultation_corpus_and_can_be_separate(tmp_path):
    core = tmp_path / 'core.db'
    library = tmp_path / 'expanded.db'
    settings = Settings(_env_file=None, statutes_db_path=core)
    assert settings.law_library_database_path == core
    settings = Settings(_env_file=None, statutes_db_path=core, law_library_db_path=library)
    assert settings.statute_database_path == core
    assert settings.law_library_database_path == library


@pytest.mark.parametrize(('mode', 'seed_path', 'override', 'installed', 'expected'), [
    ('local', 'data/statutes.db', 'custom-library.db', True, 'custom-library.db'),
    ('local', 'custom-seed.db', None, True, 'custom-seed.db'),
    ('test', 'data/statutes.db', None, True, 'data/statutes.db'),
    ('local', 'data/statutes.db', None, False, 'data/statutes.db'),
])
def test_default_settings_respect_library_override_and_seed_isolation(
    tmp_path, monkeypatch, mode, seed_path, override, installed, expected,
):
    monkeypatch.setattr('app.config.PROJECT_ROOT', tmp_path)
    monkeypatch.setitem(Settings.model_config, 'env_file', None)
    monkeypatch.setenv('DEPLOYMENT_MODE', mode)
    monkeypatch.setenv('STATUTES_DB_PATH', seed_path)
    monkeypatch.delenv('LAW_LIBRARY_DB_PATH', raising=False)
    if override is not None:
        monkeypatch.setenv('LAW_LIBRARY_DB_PATH', override)
    if installed:
        library = tmp_path / 'data/law-library.db'
        library.parent.mkdir()
        expanded_database(library)

    assert get_settings.__wrapped__().law_library_database_path == tmp_path / expected


def test_law_query_uses_expanded_library_without_changing_consultation_path(tmp_path):
    pipeline, _ = make_pipeline(tmp_path)
    original = pipeline.settings.statute_database_path
    library = tmp_path / 'expanded.db'
    expanded_database(library)
    settings = pipeline.settings.model_copy(update={'law_library_db_path': library})
    pipeline.settings = settings
    with TestClient(create_app(settings, pipeline=pipeline)) as client:
        result = client.get('/api/tools/laws', params={'q': '旅游'})
        assert result.status_code == 200
        data = result.json()
        assert data['total_statutes'] == 1
        assert data['items'][0]['ref'] == '旅游法.第一条'
        assert data['verification_mode'] == 'machine_verified'
        assert '机器核验' in data['warning']
        assert pipeline.settings.statute_database_path == original
        assert client.get('/ready').json()['checks']['law_library'] == 'ok'


def test_missing_expanded_library_is_not_silently_replaced_with_old97(tmp_path):
    pipeline, _ = make_pipeline(tmp_path)
    missing = tmp_path / 'missing-expanded.db'
    settings = pipeline.settings.model_copy(update={'law_library_db_path': missing})
    pipeline.settings = settings
    with TestClient(create_app(settings, pipeline=pipeline)) as client:
        result = client.get('/api/tools/laws')
        assert result.status_code == 503
        assert result.json()['detail']['code'] == 'law_library_unavailable'
        assert client.get('/ready').json()['checks']['law_library'] == 'unavailable'
    assert not missing.exists()


def test_no_library_override_keeps_existing_queries(tmp_path):
    pipeline, _ = make_pipeline(tmp_path)
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        data = client.get('/api/tools/laws').json()
        assert data['total_statutes'] > 1
        assert data['verification_mode'] == 'maintained_seed'
