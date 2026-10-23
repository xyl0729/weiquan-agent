from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from app.config import Settings
from app.main import create_app

ROOT = Path(__file__).resolve().parents[1]


def test_explicit_vue_build_is_served_same_origin_with_csp(tmp_path):
    web = tmp_path / "web"
    (web / "assets").mkdir(parents=True)
    (web / "index.html").write_text('<div id="root"></div><script type="module" src="/static/assets/main.js"></script>', encoding="utf-8")
    (web / "assets" / "main.js").write_text('export const test = true;', encoding="utf-8")
    client = TestClient(create_app(Settings(_env_file=None), web_root=web))
    assert 'id="root"' in client.get("/").text
    asset = client.get("/static/assets/main.js")
    assert asset.status_code == 200
    assert "script-src 'self'" in asset.headers["content-security-policy"]
    assert "unsafe-inline" not in asset.headers["content-security-policy"]
    assert client.get("/static/js/app.js").status_code == 404
    assert client.get("/api/runtime-config").status_code == 200


def test_missing_vue_build_fails_explicitly(tmp_path):
    with pytest.raises(RuntimeError, match="build"):
        create_app(Settings(_env_file=None), web_root=tmp_path)


def test_container_builds_vue_from_lockfile_not_workstation_artifacts():
    docker = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "AS frontend-build" in docker
    assert "npm ci" in docker and "npm run build" in docker
    assert "COPY --from=frontend-build" in docker
    assert "app.vue_main:app" in docker
    ignored = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    assert "frontend/node_modules" in ignored
    assert "frontend/dist" in ignored


def test_ci_runs_vue_typecheck_tests_and_build():
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "working-directory: frontend" in ci
    for command in ("npm ci", "npm run typecheck", "node --test", "npm run build"):
        assert command in ci

def test_production_compose_does_not_override_vue_entry_with_legacy_app():
    import yaml
    compose = yaml.safe_load((ROOT / 'deploy/compose.production.yml').read_text(encoding='utf-8'))
    command = compose['services']['app']['command']
    assert 'app.vue_main:app' in command
    assert 'app.main:app' not in command
