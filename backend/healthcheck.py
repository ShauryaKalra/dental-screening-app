"""Container health check: `python -m backend.healthcheck`. Exits 0 when the API answers, 1 otherwise.

The API only answers hosts listed in ALLOWED_HOSTS, so the check sends the first listed host as its Host header."""
import os
import sys
import urllib.request


def host_header(env: dict[str, str]) -> str:
    for h in (x.strip() for x in env.get("ALLOWED_HOSTS", "*").split(",")):
        if h and "*" not in h:
            return h
    return "localhost"


def main() -> int:
    port = os.environ.get("PORT", "8000")
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/health", headers={"Host": host_header(dict(os.environ))})
    try:
        with urllib.request.urlopen(req, timeout=4) as r:
            return 0 if r.status == 200 else 1
    except Exception:  # noqa: BLE001  (any failure means unhealthy)
        return 1


if __name__ == "__main__":
    sys.exit(main())
