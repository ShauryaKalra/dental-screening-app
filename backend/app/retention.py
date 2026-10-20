"""Run the retention job: `python -m backend.app.retention`. Schedule it daily (cron, a Kubernetes CronJob, etc.)."""
from sqlmodel import Session

from .config import Settings
from .contributions import purge_expired
from .db import make_engine, migrate
from .storage import make_storage


def main() -> int:
    cfg = Settings()
    migrate(cfg.database_url)
    storage = make_storage(cfg.storage_backend, cfg.storage_dir, cfg.s3_bucket, cfg.s3_endpoint_url, cfg.s3_region, cfg.s3_kms_key_id)
    with Session(make_engine(cfg.database_url)) as session:
        n = purge_expired(session, storage, cfg.retention_months)
    print(f"removed {n} expired photo(s)")
    return n


if __name__ == "__main__":
    main()
