from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path, PurePosixPath

import pytest
import yaml
from packaging.version import Version


ROOT = Path(__file__).resolve().parents[1]
COMPOSE_PATH = ROOT / "deploy" / "compose.production.yml"
SCRIPT_DIR = ROOT / "deploy" / "scripts"
CI_PATH = ROOT / ".github" / "workflows" / "ci.yml"
BASH_EXECUTABLE = shutil.which("bash")
if BASH_EXECUTABLE is None and os.name == "nt":
    git_bash = Path(r"C:\Program Files\Git\bin\bash.exe")
    if git_bash.is_file():
        BASH_EXECUTABLE = str(git_bash)


def _source(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_docker_image_is_pinned_non_root_and_runtime_ready() -> None:
    source = _source(ROOT / "Dockerfile")

    assert re.search(r"^FROM python:3\.11\.\d+-slim-bookworm(?:@sha256:[0-9a-f]{64})?$", source, re.M)
    assert "ARG POSTGRESQL_MAJOR=16" in source
    assert "apt.postgresql.org/pub/repos/apt" in source
    assert "postgresql-client-${POSTGRESQL_MAJOR}" in source
    assert not re.search(r"^\s*postgresql-client\s*\\?$", source, re.M)
    assert "pg_dump --version" in source
    assert source.index("postgresql-client-${POSTGRESQL_MAJOR}") < (
        source.index("pg_dump --version")
    )
    assert re.search(r"\bage\b", source)
    assert (
        "ARG PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/"
        in source
    )
    assert "ARG PIP_DEFAULT_TIMEOUT=120" in source
    assert "ARG PIP_RETRIES=10" in source
    assert '"pip==26.2.1"' in source
    assert '"setuptools==84.2.1"' in source
    assert "useradd" in source
    assert "USER 10001:10001" in source
    assert 'CMD ["python", "-m", "uvicorn"' in source
    assert '"--workers", "1"' in source
    assert "--reload" not in source


@pytest.mark.parametrize("runtime,minimum", [("node", "22.23.4"), ("python", "3.11.17")])
def test_build_and_application_images_use_audited_runtime_floors_and_digests(runtime, minimum):
    images = re.findall(r"^FROM (\S+)", _source(ROOT / "Dockerfile"), re.M)
    image = next(image for image in images if image.startswith(runtime + ":"))
    version = image.split(":", 1)[1].split("-", 1)[0]
    assert Version(version) >= Version(minimum)
    assert re.search(r"@sha256:[0-9a-f]{64}$", image)


@pytest.mark.parametrize("configuration", ["production", "integration", "ci"])
def test_database_images_share_audited_postgres_patch_and_digest(configuration):
    if configuration == "production":
        image = yaml.safe_load(_source(COMPOSE_PATH))["services"]["postgres"]["image"]
    elif configuration == "integration":
        image = yaml.safe_load(_source(ROOT / "deploy/compose.test.yml"))["services"]["postgres-test"]["image"]
    else:
        image = yaml.safe_load(_source(CI_PATH))["jobs"]["production-gates"]["services"]["postgres"]["image"]
    version = Version(image.split(":", 1)[1].split("-", 1)[0])
    assert version.major == 16
    assert version >= Version("16.15")
    assert re.search(r"@sha256:[0-9a-f]{64}$", image)


def test_shell_scripts_are_checked_out_with_linux_line_endings() -> None:
    attributes = _source(ROOT / ".gitattributes")

    assert "*.sh text eol=lf" in attributes
    for extension in ("pdf", "png", "jpg", "jpeg"):
        assert (
            f"tests/fixtures/attachments/*.{extension} -text -diff"
            in attributes
        )


def test_deploy_and_container_files_use_strict_lf_bytes() -> None:
    targets: list[Path] = [
        *sorted((ROOT / "deploy").rglob("*.sh")),
        *sorted(
            path
            for path in (ROOT / "deploy" / "systemd").glob("*")
            if path.is_file()
        ),
        *sorted(
            path
            for path in (ROOT / "deploy" / "nginx").glob("*")
            if path.is_file()
        ),
        *sorted(
            path
            for path in (ROOT / "deploy" / "logrotate").glob("*")
            if path.is_file()
        ),
        ROOT / "Dockerfile",
        COMPOSE_PATH,
        ROOT / ".env.example",
    ]
    unique_targets = sorted(set(targets))
    assert unique_targets
    crlf_files = [
        path.relative_to(ROOT).as_posix()
        for path in unique_targets
        if b"\r" in path.read_bytes()
    ]
    assert crlf_files == [], f"Files contain CR (\\r) bytes: {crlf_files}"


def test_clean_checkout_builds_statute_database_from_tracked_seed() -> None:
    dockerfile = _source(ROOT / "Dockerfile")
    workflow = _source(CI_PATH)
    gitignore = _source(ROOT / ".gitignore")
    dockerignore = _source(ROOT / ".dockerignore")

    assert (ROOT / "data" / "seed_statutes.yaml").is_file()
    assert (ROOT / "data" / "retrieval_benchmark.yaml").is_file()
    assert "data/statutes.db" in gitignore
    assert "data/statutes.db" in dockerignore
    assert ".pip-cache" in dockerignore
    assert "COPY data/statutes.db" not in dockerfile
    assert (
        "COPY data/seed_statutes.yaml /app/data/seed_statutes.yaml"
        in dockerfile
    )
    assert (
        "COPY data/retrieval_benchmark.yaml "
        "/app/data/retrieval_benchmark.yaml"
        in dockerfile
    )
    for command in (
        "python scripts/ingest_statutes.py",
        "python scripts/verify_refs.py",
        "python scripts/check_recall.py",
    ):
        assert command in dockerfile
    assert dockerfile.index("COPY data/seed_statutes.yaml") < (
        dockerfile.index("python scripts/ingest_statutes.py")
    )
    assert dockerfile.index("python scripts/ingest_statutes.py") < (
        dockerfile.index("chmod 0444 /app/data/statutes.db")
    )

    ingest = "python scripts/ingest_statutes.py"
    test_suite = "python -m pytest -q"
    assert ingest in workflow
    assert workflow.index(ingest) < workflow.index(test_suite)


def test_production_compose_is_loopback_only_and_resource_bounded() -> None:
    source = _source(COMPOSE_PATH)
    document = yaml.safe_load(source)
    services = document["services"]

    assert set(services) == {"app", "postgres"}

    app = services["app"]
    assert app["ports"] == ["127.0.0.1:8001:8001"]
    assert app["mem_limit"] == "1024m"
    assert app["read_only"] is True
    assert app["user"] == "10001:10001"
    assert app["restart"] == "unless-stopped"
    assert "--workers" in app["command"]
    assert app["command"][app["command"].index("--workers") + 1] == "1"
    assert "/live" in str(app["healthcheck"]["test"])
    attachment_target = "/app/.runtime/attachments"
    assert app["environment"]["ATTACHMENT_TEMP_DIR"] == attachment_target
    attachment_mounts = [
        mount
        for mount in app["volumes"]
        if (
            isinstance(mount, dict)
            and mount.get("source") == "/srv/weiquan/attachments"
        )
    ]
    assert len(attachment_mounts) == 1
    attachment_mount = attachment_mounts[0]
    assert attachment_mount["target"] == attachment_target
    assert attachment_mount.get("read_only", False) is False
    target_path = PurePosixPath(attachment_target)
    assert target_path.is_relative_to(PurePosixPath("/app"))
    assert not target_path.is_relative_to(PurePosixPath("/app/app/web"))

    postgres = services["postgres"]
    assert "ports" not in postgres
    assert postgres["mem_limit"] == "512m"
    assert postgres["restart"] == "unless-stopped"
    assert "pg_isready" in str(postgres["healthcheck"]["test"])
    assert any(
        mount["target"] == "/etc/postgresql/postgresql.conf"
        and mount["read_only"] is True
        for mount in postgres["volumes"]
        if isinstance(mount, dict)
    )

    assert "/etc/weiquan/weiquan.env" in source
    assert "POSTGRES_PASSWORD:" not in source
    assert "DEEPSEEK_API_KEY:" not in source
    assert "8000:" not in source


def test_postgres_configuration_matches_small_ecs_budget() -> None:
    source = _source(
        ROOT / "deploy" / "postgres" / "postgresql.conf"
    )

    for setting in (
        "max_connections = 20",
        "shared_buffers = 128MB",
        "work_mem = 4MB",
        "maintenance_work_mem = 64MB",
        "timezone = 'UTC'",
    ):
        assert setting in source
    assert "listen_addresses = '*'" in source
    assert "log_statement = 'all'" not in source


def test_weiquan_nginx_is_https_only_and_hides_internal_routes() -> None:
    source = _source(
        ROOT / "deploy" / "nginx" / "weiquan.072988.xyz.conf"
    )

    assert source.count("server_name weiquan.072988.xyz;") == 2
    assert "listen 443 ssl http2;" in source
    assert "return 301 https://$host$request_uri;" in source
    assert re.search(
        r"location \^~ /\.well-known/acme-challenge/ \{"
        r"[^}]*root /var/www/letsencrypt;"
        r"[^}]*try_files \$uri =404;",
        source,
        re.S,
    )
    assert "proxy_pass http://127.0.0.1:8001;" in source
    assert re.search(
        r"location \^~ /internal/ \{[^}]*return 404;",
        source,
        re.S,
    )
    assert "client_max_body_size 11m;" in source
    assert "weiquan.access.log" in source


def test_deploy_and_rollback_are_ordered_pinned_and_content_free() -> None:
    preflight = _source(SCRIPT_DIR / "preflight.sh")
    deploy = _source(SCRIPT_DIR / "deploy.sh")
    rollback = _source(SCRIPT_DIR / "rollback.sh")
    smoke = _source(SCRIPT_DIR / "smoke.sh")

    for source in (preflight, deploy, rollback, smoke):
        assert "set -Eeuo pipefail" in source
        assert "set -x" not in source

    for marker in (
        "docker compose",
        "config --quiet",
        "data/seed_statutes.yaml",
        "/etc/weiquan/weiquan.env",
        "nginx -t",
        "127.0.0.1:8001",
    ):
        assert marker in preflight

    assert "latest" in deploy
    assert "backup-postgres.sh" in deploy
    assert "alembic upgrade head" in deploy
    assert "smoke.sh" in deploy
    assert "POSTGRES_PROBE_ATTEMPTS=60" in deploy
    assert "POSTGRES_PROBE_INTERVAL_SECONDS=2" in deploy
    assert "for ((attempt = 1;" in deploy
    assert 'sleep "$POSTGRES_PROBE_INTERVAL_SECONDS"' in deploy
    assert "compose up -d postgres" not in deploy
    assert deploy.index(
        "compose up -d --no-recreate postgres"
    ) < deploy.index(
        "for ((attempt = 1;"
    )
    assert deploy.index("for ((attempt = 1;") < deploy.index(
        "backup-postgres.sh"
    )
    assert deploy.index("backup-postgres.sh") < deploy.index(
        "alembic upgrade head"
    )
    assert deploy.index("alembic upgrade head") < deploy.index(
        "smoke.sh"
    )
    assert "previous-image" in deploy
    assert 'IMAGE_SOURCE="${IMAGE_SOURCE:-pull}"' in deploy
    assert 'case "$IMAGE_SOURCE" in' in deploy
    assert "compose pull app postgres" in deploy
    assert "compose pull postgres" in deploy
    assert "compose build --pull app" in deploy
    assert "python scripts/verify_refs.py" in deploy

    assert '/usr/bin/bash "$SCRIPT_DIR/preflight.sh"' in deploy
    assert '/usr/bin/bash "$SCRIPT_DIR/smoke.sh"' in deploy
    assert '/usr/bin/bash "$SCRIPT_DIR/rollback.sh"' in deploy

    assert "previous-image" in rollback
    assert "alembic downgrade" not in rollback
    assert "smoke.sh" in rollback
    assert "restore-postgres.sh" not in rollback
    assert '/usr/bin/bash "$SCRIPT_DIR/preflight.sh"' in rollback
    assert '/usr/bin/bash "$SCRIPT_DIR/smoke.sh"' in rollback

    assert "/live" in smoke
    assert "/ready" in smoke
    assert "/internal/metrics" in smoke
    assert "/api/consult" not in smoke
    assert re.search(r"\bcurl\b", smoke)
    assert "-X POST" not in smoke
    assert "8000" not in deploy + rollback + smoke


@pytest.mark.skipif(BASH_EXECUTABLE is None, reason="bash unavailable")
def test_deployment_shell_scripts_parse() -> None:
    for name in ("preflight.sh", "deploy.sh", "rollback.sh", "smoke.sh"):
        result = subprocess.run(
            [BASH_EXECUTABLE, "-n", str(SCRIPT_DIR / name)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, result.stderr


def test_deployment_runbook_and_readme_cover_operator_boundaries() -> None:
    runbook = _source(
        ROOT / "docs" / "runbooks" / "deployment-and-rollback.md"
    )
    readme = _source(ROOT / "README.md")

    for marker in (
        "127.0.0.1:8001",
        "/etc/weiquan/weiquan.env",
        "IMAGE_REF",
        "preflight.sh",
        "deploy.sh",
        "rollback.sh",
        "smoke.sh",
        "ICP",
        "HTTPS",
        "DeepSeek",
        "8000",
        "IMAGE_SOURCE",
        "/srv/weiquan/current",
        "/etc/systemd/system",
        "/etc/nginx/sites-enabled",
        "/etc/logrotate.d/weiquan",
        "systemctl daemon-reload",
        "systemctl start weiquan-backup.service",
    ):
        assert marker in runbook
    assert "deploy/compose.production.yml" in readme
    assert "deployment-and-rollback.md" in readme


def test_logrotate_does_not_require_an_undeclared_host_user() -> None:
    source = _source(ROOT / "deploy" / "logrotate" / "weiquan")

    assert "copytruncate" in source
    assert "create 0600 weiquan weiquan" not in source

def _extract_nginx_block(source: str, header: str) -> str:
    pattern = re.compile(re.escape(header) + r"\s*\{")
    match = pattern.search(source)
    assert match is not None, f"Missing nginx block: {header}"
    depth = 0
    start = match.end()
    for index in range(match.end() - 1, len(source)):
        char = source[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[start:index]
    raise AssertionError(f"Unclosed nginx block: {header}")


def test_production_logs_omit_query_strings_and_compress_static_assets() -> None:
    nginx = _source(ROOT / "deploy" / "nginx" / "weiquan.072988.xyz.conf")
    assert nginx.count("{") == nginx.count("}")
    assert "log_format weiquan_safe" in nginx
    assert "$uri" in nginx.split("log_format weiquan_safe", 1)[1].split(";", 1)[0]
    assert "$request_uri" not in nginx.split("log_format weiquan_safe", 1)[1].split(";", 1)[0]
    assert "$request " not in nginx.split("log_format weiquan_safe", 1)[1].split(";", 1)[0]
    assert nginx.count("weiquan.access.log weiquan_safe;") == 2

    https_server = nginx.split("listen 443 ssl http2;", 1)[1]
    static_block = _extract_nginx_block(https_server, "location ^~ /static/")
    root_block = _extract_nginx_block(https_server, "location /")
    attachments_block = _extract_nginx_block(
        https_server, "location ^~ /api/attachments"
    )

    assert "location ^~ /static/" not in root_block
    assert "proxy_buffering off;" in root_block
    assert "proxy_buffering on;" in static_block
    for header in (
        "proxy_pass http://127.0.0.1:8001;",
        "proxy_http_version 1.1;",
        "proxy_set_header Host $host;",
        "proxy_set_header X-Real-IP $remote_addr;",
        "proxy_set_header X-Forwarded-For $remote_addr;",
        "proxy_set_header X-Forwarded-Proto https;",
        'proxy_set_header Connection "";',
    ):
        assert header in static_block
        assert header in attachments_block
        assert header in root_block

    assert "gzip on;" in static_block
    assert "gzip_vary on;" in static_block
    assert "gzip_proxied any;" in static_block
    assert "gzip_min_length 1024;" in static_block
    gzip_match = re.search(r"gzip_types\s+([^;]+);", static_block)
    assert gzip_match is not None
    gzip_mimes = set(gzip_match.group(1).split())
    assert {
        "text/javascript",
        "application/javascript",
        "text/css",
        "image/svg+xml",
        "application/json",
    }.issubset(gzip_mimes)

    assert 'add_header Strict-Transport-Security "max-age=31536000" always;' in https_server
    assert "X-Content-Type-Options" not in nginx

    assert "limit_req_zone $binary_remote_addr" in nginx
    assert "limit_conn_zone $binary_remote_addr" in nginx
    assert "limit_req_status 429;" in https_server
    assert "limit_conn_status 429;" in https_server
    for block in (static_block, attachments_block, root_block):
        assert "limit_req zone=" in block
        assert "limit_conn " in block

    timeout_match = re.search(r"proxy_read_timeout\s+(\d+)s;", attachments_block)
    assert timeout_match is not None
    assert int(timeout_match.group(1)) >= 270

    compose = _source(COMPOSE_PATH)
    assert "--no-access-log" in compose


def test_repo_ignore_and_env_example_hygiene() -> None:
    dockerignore = _source(ROOT / ".dockerignore").splitlines()
    gitignore = _source(ROOT / ".gitignore").splitlines()
    env_example = _source(ROOT / ".env.example")

    assert not (ROOT / "patch_test.py").exists()
    for entry in (
        "timeoff*.md",
        "data/law-library.db",
        "data/*.db-wal",
        "data/*.db-shm",
        "web/",
    ):
        assert entry in dockerignore
    for entry in (
        "data/law-library.db",
        "data/*.db-wal",
        "data/*.db-shm",
    ):
        assert entry in gitignore

    assert "LLM_TIMEOUT_SECONDS=45" in env_example
    assert "LLM_TOTAL_TIMEOUT_SECONDS=60" in env_example
    assert "LAW_LIBRARY_DB_PATH" in env_example
    assert "TRUSTED_PROXY_CIDRS" in env_example
