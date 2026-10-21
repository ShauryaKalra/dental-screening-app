"""The deployment files cannot be built here (no Docker on the dev machine), so these tests hold their key promises in place."""
import re
from pathlib import Path

import pytest

from backend.healthcheck import host_header

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = (ROOT / "Dockerfile").read_text()


def test_dockerfile_runs_as_a_non_root_user_with_one_worker_and_no_access_log():
    assert re.search(r"^USER app$", DOCKERFILE, re.MULTILINE) and "useradd --system" in DOCKERFILE
    assert "--no-access-log" in DOCKERFILE and '"--workers", "1"' in DOCKERFILE
    assert "ENVIRONMENT=production" in DOCKERFILE and "SERVE_FRONTEND=true" in DOCKERFILE
    assert "HEALTHCHECK" in DOCKERFILE and "backend.healthcheck" in DOCKERFILE
    assert "COPY . " not in DOCKERFILE and "COPY ./ " not in DOCKERFILE        # never the whole repo (datasets, coursework)


def test_dockerfile_installs_the_same_torch_versions_as_the_requirements_from_the_cpu_index():
    reqs = (ROOT / "backend/requirements.txt").read_text()
    for pkg in ("torch", "torchvision"):
        wanted = re.search(rf"^{pkg}==([\d.]+)$", reqs, re.MULTILINE).group(1)
        assert f"{pkg}=={wanted}" in DOCKERFILE, pkg
    assert "download.pytorch.org/whl/cpu" in DOCKERFILE


def test_dockerignore_is_an_allowlist_that_keeps_data_and_tests_out():
    text = (ROOT / ".dockerignore").read_text().splitlines()
    assert text[1] == "*" and {"!backend/", "!ml/", "!frontend/"} <= set(text)
    for kept_out in ("backend/tests", "frontend/dist", "ml/golden/images", "ml/golden-dev", "ml/artifacts/versions"):
        assert kept_out in text
    assert not any("ANN data" in line and line.startswith("!") for line in text)


def test_compose_file_is_locked_down():
    yaml = pytest.importorskip("yaml")
    doc = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    app, retention = doc["services"]["app"], doc["services"]["retention"]
    assert app["ports"] == ["127.0.0.1:8000:8000"]                              # only the local reverse proxy can reach it
    for svc in (app, retention):
        assert svc["read_only"] is True and svc["cap_drop"] == ["ALL"] and "no-new-privileges:true" in svc["security_opt"]
        assert "dental-data:/data" in svc["volumes"]
    assert "backend.app.retention" in " ".join(retention["entrypoint"])
    assert "dental-data" in doc["volumes"]


def test_healthcheck_sends_an_allowed_host_header():
    assert host_header({}) == "localhost"
    assert host_header({"ALLOWED_HOSTS": "*"}) == "localhost"
    assert host_header({"ALLOWED_HOSTS": "dental.example,www.dental.example"}) == "dental.example"
    assert host_header({"ALLOWED_HOSTS": "*.example.org, real.example.org"}) == "real.example.org"


def test_the_docs_exist_and_the_readme_is_honest_about_the_remaining_risk():
    readme = (ROOT / "README.md").read_text().lower()
    for needle in ("not a diagnosis", "pie chart", "non-tooth", "healthy", "phone photos", "golden", "draft", "test deployment"):
        assert needle in readme, needle
    deploy = (ROOT / "docs/deploy.md").read_text().lower()
    for needle in ("allowed_hosts", "trust_proxy", "retention", "rollback", "backup", "https", "one worker", "placeholders.md"):
        assert needle in deploy, needle
