"""Exercise the real release script against synthetic, non-network commands."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.deps import get_active_settings
from app.main import create_app
from tests.test_config import production_values
from tests.test_pipeline import make_pipeline

ROOT = Path(__file__).resolve().parents[1]


def release(tmp_path, failure=''):
    bash = shutil.which('bash')
    if not bash:
        candidate = Path('C:/Program Files/Git/bin/bash.exe')
        if candidate.is_file():
            bash = str(candidate)
    if not bash:
        pytest.skip('bash unavailable')
    scripts = tmp_path / 'release/deploy/scripts'
    scripts.mkdir(parents=True)
    shutil.copyfile(ROOT / 'deploy/scripts/deploy.sh', scripts / 'deploy.sh')
    for name in ('preflight', 'smoke', 'rollback'):
        (scripts / f'{name}.sh').write_text(
            f'#!/usr/bin/env bash\nprintf "{name}\\n" >> "$CALL_LOG"\n', encoding='utf-8', newline='\n')
    fakebin = tmp_path / 'bin'; fakebin.mkdir()
    docker = fakebin / 'docker'
    docker.write_text('''#!/usr/bin/env bash
printf '%s\n' "$*" >> "$CALL_LOG"
if [[ "$*" == *check_platform_providers.py* ]]; then
  if [[ "$FAIL_PROVIDER_CHECK" == pre && "$*" == *'run --rm --no-deps app'* ]]; then exit 1; fi
  if [[ "$FAIL_PROVIDER_CHECK" == runtime && "$*" == *'exec -T app'* ]]; then exit 1; fi
fi
if [[ "$*" == *'exec -T postgres'* ]]; then printf 'yes\n'; fi
''', encoding='utf-8', newline='\n')
    docker.chmod(0o755)
    state = tmp_path / 'state'; state.mkdir()
    (state / 'current-image').write_text('weiquan:old', encoding='utf-8')
    log = tmp_path / 'calls.log'
    env = {key: value for key, value in os.environ.items()
           if key.upper() in {'PATH', 'SYSTEMROOT', 'TEMP', 'TMP', 'HOME'}}
    env.update(PATH=str(fakebin) + os.pathsep + env.get('PATH', ''),
        IMAGE_REF='weiquan:new', RELEASE_STATE_DIR=state.as_posix(),
        CALL_LOG=log.as_posix(), FAIL_PROVIDER_CHECK=failure)
    result = subprocess.run([bash, (scripts / 'deploy.sh').as_posix()], env=env,
        text=True, capture_output=True, timeout=20)
    return result, log.read_text(encoding='utf-8').splitlines(), state


def test_missing_second_provider_stops_before_database_changes(tmp_path):
    result, calls, state = release(tmp_path, 'pre')
    assert result.returncode != 0
    assert 'platform_providers_unconfigured' in result.stderr
    assert not any('up -d --no-recreate postgres' in call or 'alembic' in call for call in calls)
    assert (state / 'current-image').read_text() == 'weiquan:old'


def test_successful_release_checks_both_and_refreshes_application_environment(tmp_path):
    result, calls, state = release(tmp_path)
    assert result.returncode == 0, result.stderr
    checks = [call for call in calls if 'check_platform_providers.py' in call]
    assert len(checks) == 2
    assert all('--require deepseek --require qwen' in call for call in checks)
    assert 'run --rm --no-deps app' in checks[0] and 'exec -T app' in checks[1]
    assert any('up -d --no-deps --force-recreate app' in call for call in calls)
    assert (state / 'current-image').read_text().strip() == 'weiquan:new'


def test_runtime_catalog_configuration_failure_uses_existing_rollback(tmp_path):
    result, calls, state = release(tmp_path, 'runtime')
    assert result.returncode != 0 and 'rollback' in calls
    assert (state / 'current-image').read_text() == 'weiquan:old'


@pytest.mark.parametrize('default', ['deepseek', 'qwen'])
def test_production_api_exposes_both_available_choices_with_one_default(tmp_path, default):
    pipeline, _ = make_pipeline(tmp_path / 'local')
    (tmp_path / 'production').mkdir()
    values = production_values(tmp_path / 'production')
    values.update(llm_provider=default, qwen_api_key='synthetic-qwen-key')
    settings = Settings(**values)
    app = create_app(pipeline.settings, pipeline=pipeline)
    app.dependency_overrides[get_active_settings] = lambda: settings
    with TestClient(app) as client:
        response = client.get('/api/providers')
    assert response.status_code == 200
    entries = response.json()['providers']
    assert {p['id'] for p in entries} == {'deepseek', 'qwen', 'qwen_flash', 'qwen_glm', 'qwen_kimi'}
    assert all(p['available'] for p in entries)
    assert [p['id'] for p in entries if p['is_default']] == [default]
    assert 'synthetic-qwen-key' not in response.text
