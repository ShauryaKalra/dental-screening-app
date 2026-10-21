"""Phase 6: security headers, CORS, rate limits on every route, proxy and host handling, configuration checks,
structured logs without personal data, serving the built app, and secrets hygiene."""
import json
import logging
import re
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.logs import ALLOWED_FIELDS, JsonFormatter, scrub, setup_logging
from backend.app.main import create_app
from backend.app.security import API_CSP, APP_CSP, client_ip, config_problems

from .conftest import make_jpeg

ROOT = Path(__file__).resolve().parents[2]
PROD = {"environment": "production", "allowed_origins": ("https://dental.example",), "allowed_hosts": ("dental.example",)}


def app_for(tmp_path, **kw):
    base = {"database_url": f"sqlite:///{tmp_path / 'h.db'}", "storage_dir": tmp_path / "photos", "rate_limit_per_min": 10_000,
            "min_confidence": 0.0, "min_margin": 0.0}
    return create_app(Settings(**{**base, **kw}))


def concrete(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "a" * 32, path)


def routes(app):
    """Every (method, path) the app answers, with path parameters filled in."""
    out = []
    for r in app.routes:
        methods = getattr(r, "methods", None) or set()
        for m in sorted(methods - {"HEAD", "OPTIONS"}):
            out.append((m, concrete(r.path)))
    return out


# security headers

def check_headers(resp, path):
    h = resp.headers
    assert h["x-content-type-options"] == "nosniff", path
    assert h["referrer-policy"] == "no-referrer", path
    assert h["x-frame-options"] == "DENY", path
    assert "frame-ancestors 'none'" in h["content-security-policy"], path
    assert "geolocation=(self)" in h["permissions-policy"] and "microphone=()" in h["permissions-policy"], path
    assert h["cross-origin-opener-policy"] == "same-origin" and h["cross-origin-resource-policy"] == "same-origin", path


def test_every_route_sends_the_security_headers(tmp_path):
    app = app_for(tmp_path, reviewer_password="pw-123", session_secret="s" * 40)
    with TestClient(app) as c:
        listed = routes(app)
        assert len(listed) >= 15
        for method, path in listed:
            resp = c.request(method, path, content=b"{}" if method == "POST" else None, headers={"content-type": "application/json"})
            check_headers(resp, f"{method} {path}")
            if path.startswith("/api"):
                assert resp.headers["cache-control"] == "no-store", path
                assert resp.headers["content-security-policy"] == API_CSP, path


@pytest.mark.parametrize("make", ["not_found", "too_large", "bad_request", "rate_limited", "server_error", "method_not_allowed"])
def test_error_responses_carry_the_headers_too(tmp_path, monkeypatch, make):
    kw = {"global_rate_limit_per_min": 1} if make == "rate_limited" else {}
    app = app_for(tmp_path, **kw)
    with TestClient(app, raise_server_exceptions=False) as c:
        if make == "not_found":
            r = c.get("/api/nope")
        elif make == "too_large":
            r = c.post("/api/clinics", content=b"{" + b" " * 5000 + b"}", headers={"content-type": "application/json"})
        elif make == "bad_request":
            r = c.post("/api/clinics", json={"lat": 999})
        elif make == "rate_limited":
            c.get("/api/health")
            r = c.get("/api/health")
        elif make == "method_not_allowed":
            r = c.get("/api/analyze")
        else:
            from backend.app import main
            monkeypatch.setattr(main.quality, "check", lambda *a: 1 / 0)
            r = c.post("/api/analyze", files={"image": ("p.jpg", make_jpeg(), "image/jpeg")})
        assert r.status_code in (404, 413, 400, 429, 500, 405)
        check_headers(r, make)


def test_hsts_only_in_production(tmp_path):
    with TestClient(app_for(tmp_path)) as c:
        assert "strict-transport-security" not in c.get("/api/health").headers
    with TestClient(app_for(tmp_path, **PROD), base_url="https://dental.example") as c:
        assert c.get("/api/health").headers["strict-transport-security"] == "max-age=31536000; includeSubDomains"


def test_api_docs_are_off_in_production(tmp_path):
    with TestClient(app_for(tmp_path)) as c:
        assert c.get("/api/docs").status_code == 200
    with TestClient(app_for(tmp_path, **PROD), base_url="https://dental.example") as c:
        assert c.get("/api/docs").status_code == 404 and c.get("/api/openapi.json").status_code == 404


def test_the_app_csp_allows_nothing_third_party():
    for banned in ("http:", "https:", "*", "'unsafe-eval'", "unsafe-inline'; img", "cdn", "google"):
        assert banned not in APP_CSP.replace("style-src-attr 'unsafe-inline'", ""), banned
    for needed in ("default-src 'self'", "script-src 'self'", "object-src 'none'", "frame-ancestors 'none'", "connect-src 'self'", "font-src 'self'"):
        assert needed in APP_CSP
    assert "script-src" in APP_CSP and "'unsafe-inline'" not in APP_CSP.split("style-src-attr")[0]       # scripts and styles stay strict


# CORS

def test_cors_allows_only_the_configured_origin_and_nothing_else(tmp_path):
    with TestClient(app_for(tmp_path, allowed_origins=("https://dental.example",))) as c:
        ok = c.get("/api/health", headers={"Origin": "https://dental.example"})
        bad = c.get("/api/health", headers={"Origin": "https://evil.example"})
        assert ok.headers["access-control-allow-origin"] == "https://dental.example"
        assert "access-control-allow-origin" not in bad.headers
        assert "access-control-allow-credentials" not in ok.headers          # no cookies across origins
        pre = c.options("/api/analyze", headers={"Origin": "https://dental.example", "Access-Control-Request-Method": "POST",
                                                  "Access-Control-Request-Headers": "content-type"})
        assert pre.status_code == 200 and pre.headers["access-control-allow-origin"] == "https://dental.example"
        assert set(pre.headers["access-control-allow-methods"].replace(" ", "").split(",")) == {"GET", "POST"}
        evil_header = c.options("/api/analyze", headers={"Origin": "https://dental.example", "Access-Control-Request-Method": "POST",
                                                          "Access-Control-Request-Headers": "x-evil"})
        assert evil_header.status_code == 400                                 # a header the app never uses is refused
        evil_pre = c.options("/api/analyze", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
        assert "access-control-allow-origin" not in evil_pre.headers


def test_a_wildcard_cors_origin_is_refused_in_every_environment(tmp_path):
    for env in ("dev", "production"):
        with pytest.raises(RuntimeError, match="never \\*"):
            app_for(tmp_path, environment=env, allowed_origins=("*",))


# rate limits

def test_every_route_has_a_rate_limit(tmp_path):
    """Hit each route past a small global ceiling and expect a 429 with Retry-After. Covers reviewer, health and policy routes
    that have no limit of their own."""
    app = app_for(tmp_path, reviewer_password="pw-123", session_secret="s" * 40, global_rate_limit_per_min=4)
    seen = []
    for method, path in routes(app):
        # a fresh app per route so each route gets its own empty counter
        fresh = app_for(tmp_path, reviewer_password="pw-123", session_secret="s" * 40, global_rate_limit_per_min=4)
        with TestClient(fresh) as c:
            codes = []
            for _ in range(6):
                r = c.request(method, path, content=b"{}" if method == "POST" else None, headers={"content-type": "application/json"})
                codes.append(r.status_code)
            assert codes[:4].count(429) == 0 and codes[4] == 429 and codes[5] == 429, (method, path, codes)
            assert r.headers["retry-after"] == "60" and r.json()["error"]["code"] == "rate_limited"
        seen.append((method, path))
    assert len(seen) >= 15


def test_the_stricter_per_route_limits_still_apply(tmp_path):
    with TestClient(app_for(tmp_path, rate_limit_per_min=2, delete_rate_limit_per_min=1)) as c:
        codes = [c.post("/api/consent", json={"policy_version": "v", "purposes": ["analysis"]}).status_code for _ in range(3)]
        assert codes == [200, 200, 429]
        assert [c.post("/api/data/delete", json={"code": "0000-0000-0000-0000"}).status_code for _ in range(2)] == [422, 429]


def test_limits_are_per_client_and_a_forged_forwarded_header_is_ignored_unless_a_proxy_is_trusted(tmp_path):
    spoof = lambda i: {"X-Forwarded-For": f"203.0.113.{i}"}
    with TestClient(app_for(tmp_path, global_rate_limit_per_min=3)) as c:
        codes = [c.get("/api/health", headers=spoof(i)).status_code for i in range(5)]
        assert codes == [200, 200, 200, 429, 429]                    # a different forged address does not buy a fresh allowance
    with TestClient(app_for(tmp_path, global_rate_limit_per_min=3, trust_proxy=True)) as c:
        assert [c.get("/api/health", headers={"X-Forwarded-For": f"198.51.100.9, 203.0.113.{i}"}).status_code for i in range(5)] == [200] * 5
        assert [c.get("/api/health", headers={"X-Forwarded-For": "198.51.100.9, 203.0.113.99"}).status_code for _ in range(4)] == [200, 200, 200, 429]


def test_client_ip_takes_the_last_forwarded_entry_only_when_trusted():
    class Req:
        def __init__(self, xff, host="10.0.0.1"):
            self.headers = {"x-forwarded-for": xff} if xff else {}
            self.client = type("C", (), {"host": host})()
    assert client_ip(Req("1.1.1.1, 2.2.2.2"), False) == "10.0.0.1"
    assert client_ip(Req("1.1.1.1, 2.2.2.2"), True) == "2.2.2.2"
    assert client_ip(Req(""), True) == "10.0.0.1" and client_ip(Req("  "), True) == "10.0.0.1"


def test_the_limiter_forgets_idle_clients(tmp_path):
    from backend.app.security import RateLimiter
    lim = RateLimiter(5)
    lim.MAX_KEYS = 10
    for i in range(30):
        lim.hits[f"old-{i}"].append(0.0)                              # long idle (monotonic 0 is far in the past)
    assert lim.allow("fresh") and len(lim.hits) < 30


# trusted hosts

def test_only_listed_hosts_are_served(tmp_path):
    with TestClient(app_for(tmp_path, allowed_hosts=("dental.example",)), base_url="https://dental.example") as c:
        assert c.get("/api/health").status_code == 200
        assert c.get("/api/health", headers={"Host": "evil.example"}).status_code == 400
        check_headers(c.get("/api/health", headers={"Host": "evil.example"}), "bad host")


# configuration checks

def test_production_refuses_weak_or_dev_settings():
    weak = Settings(environment="production", allowed_origins=("http://localhost:5173",), allowed_hosts=("*",), reviewer_password="short",
                    session_secret=None, cookie_secure=False)
    text = " | ".join(config_problems(weak))
    for needle in ("localhost", "ALLOWED_HOSTS", "at least 12", "SESSION_SECRET", "COOKIE_SECURE"):
        assert needle in text
    good = Settings(**PROD, reviewer_password="a-long-enough-password", session_secret="x" * 40, cookie_secure=True)
    assert config_problems(good) == []
    assert config_problems(Settings(environment="dev", reviewer_password="short")) == []                # dev stays relaxed


def test_production_will_not_start_with_weak_settings(tmp_path):
    with pytest.raises(RuntimeError, match="Unsafe configuration"):
        app_for(tmp_path, environment="production")                                                      # localhost origin and open hosts


# structured logs

def format_all(records) -> list[dict]:
    fmt = JsonFormatter()
    return [json.loads(fmt.format(r)) for r in records if r.name.startswith("dental")]


def test_logs_are_json_with_only_named_fields_and_no_personal_data(tmp_path, caplog):
    secret_place, lat, lng = "Quetzalcoatl Nagar", 12.3456789, 98.7654321
    app = app_for(tmp_path, reviewer_password="pw-123", session_secret="s" * 40)
    with caplog.at_level(logging.DEBUG), TestClient(app, raise_server_exceptions=False) as c:
        c.post("/api/analyze", files={"image": ("my-secret-photo.jpg", make_jpeg(), "image/jpeg")}, data={"red_flag": "true"})
        c.post("/api/analyze", files={"image": ("junk.jpg", b"junk", "image/jpeg")})
        c.post("/api/clinics", json={"lat": lat, "lng": lng})
        c.post("/api/geocode", json={"query": secret_place})
        cid = c.post("/api/consent", json={"policy_version": "v", "purposes": ["analysis", "model_improvement"]}).json()["consent_id"]
        c.post("/api/analyze", files={"image": ("k.jpg", make_jpeg(seed=3), "image/jpeg")}, data={"contribute": "true", "consent_id": cid})
        c.post("/api/reviewer/login", json={"name": "Dr Rao", "password": "wrong-password-x"})
    lines = format_all(caplog.records)
    assert lines
    allowed = {"ts", "level", "logger", "msg", *ALLOWED_FIELDS}
    blob = json.dumps(lines)
    for line in lines:
        assert set(line) <= allowed, set(line) - allowed
    for forbidden in (secret_place, "12.3456", "98.7654", "my-secret-photo", "testclient", "127.0.0.1", "wrong-password-x", "Dr Rao", cid, "base64"):
        assert forbidden not in blob, forbidden
    assert not re.search(r"[A-Za-z0-9+/=]{120,}", blob)
    assert any(line["msg"] == "analysis" and re.fullmatch(r"[0-9a-f]{32}", line["request_id"]) for line in lines)


def test_log_scrubbing_and_the_field_whitelist():
    assert scrub("from 203.0.113.9 by a@b.co at 12.3456, 98.7654 " + "A" * 130) == "from [ip] by [email] at [coords] [blob]"
    rec = logging.LogRecord("dental", logging.INFO, "f", 1, "hello", None, None)
    rec.request_id, rec.password, rec.image = "r1", "hunter2", b"bytes"
    out = json.loads(JsonFormatter().format(rec))
    assert out["request_id"] == "r1" and "password" not in out and "image" not in out and "hunter2" not in json.dumps(out)


def test_setup_logging_is_idempotent_and_still_propagates():
    for _ in range(3):
        setup_logging("INFO", "json")
    handlers = [h for h in logging.getLogger("dental").handlers if getattr(h, "_dental_handler", False)]
    assert len(handlers) == 1 and logging.getLogger("dental").propagate


# serving the built app

@pytest.fixture
def dist(tmp_path):
    d = tmp_path / "dist"
    (d / "assets").mkdir(parents=True)
    (d / "index.html").write_text("<!doctype html><title>app</title>")
    (d / "assets" / "app-abc123.js").write_text("console.log(1)")
    (d / "robots.txt").write_text("User-agent: *\nDisallow: /reviewer\n")
    (tmp_path / "secret.txt").write_text("TOP SECRET")
    return d


def test_the_app_is_served_with_the_page_policy_and_sensible_caching(tmp_path, dist):
    with TestClient(app_for(tmp_path, serve_frontend=True, frontend_dir=dist)) as c:
        for page in ("/", "/privacy", "/about", "/delete-my-data", "/reviewer", "/some/deep/link"):
            r = c.get(page)
            assert r.status_code == 200 and "<title>app</title>" in r.text and r.headers["cache-control"] == "no-cache", page
            assert r.headers["content-security-policy"] == APP_CSP
            check_headers(r, page)
        js = c.get("/assets/app-abc123.js")
        assert js.status_code == 200 and "immutable" in js.headers["cache-control"] and js.headers["content-security-policy"] == APP_CSP
        assert "Disallow: /reviewer" in c.get("/robots.txt").text
        assert c.get("/api/health").json()["status"] == "ok"                  # the API is not shadowed
        r = c.get("/api/nothing-here")
        assert r.status_code == 404 and r.json()["error"]["code"] == "not_found" and r.headers["content-security-policy"] == API_CSP
        assert c.post("/privacy").status_code == 405
        head = c.head("/privacy")                                             # uptime checks and proxies use HEAD
        assert head.status_code == 200 and head.headers["content-security-policy"] == APP_CSP


def test_the_app_server_cannot_be_walked_out_of_its_folder(tmp_path, dist):
    with TestClient(app_for(tmp_path, serve_frontend=True, frontend_dir=dist)) as c:
        for evil in ("/../secret.txt", "/%2e%2e/secret.txt", "/..%2fsecret.txt", "/assets/../../secret.txt", "//etc/passwd", "/%2e%2e%2f%2e%2e%2fetc/passwd"):
            r = c.get(evil)
            assert "TOP SECRET" not in r.text and "root:" not in r.text, evil


def test_serving_the_app_needs_a_build(tmp_path):
    with pytest.raises(RuntimeError, match="npm run build"):
        app_for(tmp_path, serve_frontend=True, frontend_dir=tmp_path / "missing")


def test_the_app_is_not_served_unless_asked(tmp_path, dist):
    with TestClient(app_for(tmp_path, serve_frontend=False, frontend_dir=dist)) as c:
        assert c.get("/privacy").status_code == 404


# configuration and secrets hygiene

def env_names_read_by_config() -> set[str]:
    """Every environment variable the backend or the ml tools read."""
    names: set[str] = set()
    for f in [*(ROOT / "backend/app").rglob("*.py"), *(ROOT / "ml").glob("*.py")]:
        names |= set(re.findall(r'(?:os\.environ\.get|os\.environ\[|\b_f)\(?"([A-Z][A-Z0-9_]+)"', f.read_text()))
    return names


def env_names_documented() -> set[str]:
    text = (ROOT / ".env.example").read_text()
    return set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]+)=", text, re.MULTILINE))


def test_env_example_lists_every_setting_and_nothing_stale():
    read, documented = env_names_read_by_config(), env_names_documented()
    assert read, "no settings found: the pattern is out of date"
    assert read - documented == set(), f"missing from .env.example: {sorted(read - documented)}"
    assert documented - read == set(), f"in .env.example but not read anywhere: {sorted(documented - read)}"


def test_env_example_holds_no_real_secrets():
    text = (ROOT / ".env.example").read_text()
    for name in ("REVIEWER_PASSWORD", "SESSION_SECRET", "GOOGLE_PLACES_API_KEY"):
        line = next(line for line in text.splitlines() if re.match(rf"^#?\s*{name}=", line))
        assert re.fullmatch(rf"#?\s*{name}=\s*", line), f"{name} must be empty in .env.example"


def test_dependencies_are_pinned():
    for line in (ROOT / "backend/requirements.txt").read_text().splitlines():
        if line.strip() and not line.startswith("#") and not line.startswith("-"):
            assert "==" in line, f"not pinned: {line}"
    pkg = json.loads((ROOT / "frontend/package.json").read_text())
    for section in ("dependencies", "devDependencies"):
        for name, version in pkg[section].items():
            assert re.fullmatch(r"\d+\.\d+\.\d+", version), f"{name} is not pinned exactly: {version}"
    assert (ROOT / "frontend/package-lock.json").exists()


def test_secrets_are_ignored_and_never_printed():
    ignored = (ROOT / ".gitignore").read_text()
    for needle in (".env", "data/", "*.db", "ml/artifacts/versions/", "ml/golden/images/"):
        assert needle in ignored, needle
    cfg = Settings(reviewer_password="hunter2-password", session_secret="topsecret-session-value", google_places_api_key="AIzaFAKEKEY")
    shown = repr(cfg)
    for secret in ("hunter2-password", "topsecret-session-value", "AIzaFAKEKEY"):
        assert secret not in shown


def test_no_secret_looking_strings_are_committed():
    files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
    patterns = [re.compile(p) for p in (r"AIza[0-9A-Za-z_-]{35}", r"-----BEGIN [A-Z ]*PRIVATE KEY-----", r"\bsk-[A-Za-z0-9]{20,}", r"\bAKIA[0-9A-Z]{16}\b",
                                         r"ghp_[A-Za-z0-9]{30,}")]
    for f in files:
        p = ROOT / f
        if p.suffix in {".py", ".ts", ".tsx", ".json", ".md", ".yml", ".yaml", ".sh", ".toml", ".js", ".html", ".css", ""} and p.is_file() and p.stat().st_size < 2_000_000:
            text = p.read_text(errors="ignore")
            for pat in patterns:
                assert not pat.search(text), f"{f} looks like it contains a secret ({pat.pattern})"
