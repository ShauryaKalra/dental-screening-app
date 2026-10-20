"""Database models and setup. SQLite in dev, Postgres in prod, schema managed by Alembic.

Privacy by construction: no table has an IP address, user agent, location, name or email column.
"""
import json
from datetime import UTC, datetime
from pathlib import Path

from alembic import command
from alembic.config import Config
from pydantic import NaiveDatetime
from sqlalchemy import Engine, UniqueConstraint, event
from sqlmodel import Field, SQLModel, create_engine

MIGRATIONS = Path(__file__).parent / "migrations"


def utcnow() -> NaiveDatetime:
    return datetime.now(UTC).replace(tzinfo=None)      # naive UTC everywhere, so SQLite and Postgres agree


class Consent(SQLModel, table=True):
    __tablename__ = "consents"
    id: str = Field(primary_key=True)
    policy_version: str
    purposes: str                                       # JSON list, e.g. ["analysis", "model_improvement"]
    created_at: NaiveDatetime = Field(default_factory=utcnow)
    withdrawn_at: NaiveDatetime | None = None

    @property
    def purpose_list(self) -> list[str]:
        return json.loads(self.purposes)


class Contribution(SQLModel, table=True):
    """An opted-in photo. Deleting one removes the row (see Tombstone); there is no soft delete of personal data."""
    __tablename__ = "contributions"
    id: str = Field(primary_key=True)
    consent_id: str = Field(foreign_key="consents.id", index=True)
    storage_key: str
    created_at: NaiveDatetime = Field(default_factory=utcnow, index=True)
    code_hash: str = Field(unique=True, index=True)      # sha256 of the deletion code; the code itself is never stored
    status: str = "pending"                              # pending, reviewed (label agreed), rejected (reviewers said unclear)
    final_label: str | None = None                       # set when status becomes reviewed; the only label training may use
    outcome: str                                         # ok, inconclusive, poor_quality
    model_version: str
    prediction: str                                      # JSON: every class with its confidence
    quality: str                                         # JSON: quality gate issue codes


class Tombstone(SQLModel, table=True):
    """Remembers only that an id existed and was deleted, so a later retrain can exclude it. No personal data."""
    __tablename__ = "tombstones"
    contribution_id: str = Field(primary_key=True)
    deleted_at: NaiveDatetime = Field(default_factory=utcnow)
    reason: str                                          # user, consent_withdrawn, retention


def _ensure_sqlite_dir(url: str) -> None:
    """A fresh install has no data folder yet; SQLite will not create it."""
    if url.startswith("sqlite:///") and url != "sqlite://":
        Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)


def make_engine(url: str) -> Engine:
    kw = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {}
    _ensure_sqlite_dir(url)
    engine = create_engine(url, **kw)
    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _fk(conn, _):                                # SQLite ignores foreign keys unless asked
            conn.execute("PRAGMA foreign_keys=ON")
    return engine


def migrate(url: str) -> None:
    """Brings the schema up to date with Alembic. The one path for dev, tests and production."""
    _ensure_sqlite_dir(url)
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(cfg, "head")


class Review(SQLModel, table=True):
    """One reviewer's label for one kept photo. Reviewers are staff, not users; their display name is not user data."""
    __tablename__ = "reviews"
    __table_args__ = (UniqueConstraint("contribution_id", "reviewer"),)
    id: str = Field(primary_key=True)
    contribution_id: str = Field(foreign_key="contributions.id", index=True)
    reviewer: str
    label: str                                           # a class, healthy, not_a_teeth_photo or unclear
    note: str = ""
    created_at: NaiveDatetime = Field(default_factory=utcnow)


class Manifest(SQLModel, table=True):
    """The exact kept photos a training run may use. Holds only random ids, so it stays valid after a photo is deleted:
    that is how a later check can say which model versions were trained on photos that have since been withdrawn."""
    __tablename__ = "manifests"
    id: str = Field(primary_key=True)
    created_at: NaiveDatetime = Field(default_factory=utcnow)
    path: str
    n_images: int
    image_ids: str                                       # JSON list of contribution ids
    config: str                                          # JSON: seed, thresholds, exclusions


class ModelVersion(SQLModel, table=True):
    __tablename__ = "model_versions"
    id: str = Field(primary_key=True)                    # the string returned as model_version in every response
    status: str                                          # champion, challenger, retired, rejected
    artifact_path: str
    classes: str                                         # JSON list
    metrics: str = "{}"                                  # JSON: golden-set metrics and the gate verdict
    manifest_id: str | None = Field(default=None, foreign_key="manifests.id")
    base_version: str | None = None
    gate_verdict: str | None = None                      # pass, recommend, reject
    notes: str = ""
    created_at: NaiveDatetime = Field(default_factory=utcnow)
    promoted_at: NaiveDatetime | None = None


class MonitorCount(SQLModel, table=True):
    """Aggregates only: how many analyses per model version, day, outcome, top class and confidence bin. No per-request rows,
    no timestamps finer than a day, no images."""
    __tablename__ = "monitor_counts"
    model_version: str = Field(primary_key=True)
    day: str = Field(primary_key=True)                   # YYYY-MM-DD
    status: str = Field(primary_key=True)                # ok, inconclusive, poor_quality
    label: str = Field(primary_key=True)                 # top class, or "" when there is none
    conf_bin: int = Field(primary_key=True)              # 0..9 (tenths of confidence), -1 when there is none
    count: int = 0
