"""The model registry: a folder of versions plus the `model_versions` table, with manual promote and one-step rollback.

Versions live in <registry_dir>/versions/<id>/model.pt. The model the API serves is chosen by configuration only:
ACTIVE_MODEL (an id) wins, then the pointer file <registry_dir>/active_model.json, then the original baseline checkpoint.
Promote and rollback write that pointer and the table. Nothing here ever runs on its own: a person runs the command."""
import json
import sys
from datetime import datetime
from pathlib import Path

from sqlmodel import Session, select

from backend.app.config import Settings
from backend.app.db import ModelVersion, utcnow
from ml.labels import NO_ADVICE
from ml.model import load_checkpoint

POINTER = "active_model.json"


class RegistryError(Exception):
    pass


def baseline_id(cfg: Settings) -> str:
    return cfg.model_version or f"{cfg.model_path.stem}-{datetime.fromtimestamp(cfg.model_path.stat().st_mtime):%Y-%m}"


def version_dir(cfg: Settings, version_id: str) -> Path:
    return Path(cfg.registry_dir) / "versions" / version_id


def read_pointer(registry_dir: Path) -> str | None:
    p = Path(registry_dir) / POINTER
    return json.loads(p.read_text()).get("version") if p.exists() else None


def write_pointer(registry_dir: Path, version_id: str) -> None:
    Path(registry_dir).mkdir(parents=True, exist_ok=True)
    tmp = Path(registry_dir) / f"{POINTER}.tmp"
    tmp.write_text(json.dumps({"version": version_id}))
    tmp.replace(Path(registry_dir) / POINTER)


def resolve_model(cfg: Settings) -> tuple[Path, str]:
    """(checkpoint path, version id) the API should serve. A bad ACTIVE_MODEL fails loudly instead of serving something else."""
    active = cfg.active_model or read_pointer(cfg.registry_dir)
    base = baseline_id(cfg)
    if not active or active in ("baseline", base):
        return cfg.model_path, base
    path = version_dir(cfg, active) / "model.pt"
    if not path.exists():
        raise RuntimeError(f"ACTIVE_MODEL {active!r} was not found at {path}")
    return path, active


def active_classes(cfg: Settings) -> list[str]:
    return load_checkpoint(resolve_model(cfg)[0])[1]


def ensure_baseline(session: Session, cfg: Settings) -> ModelVersion:
    """Registers the original checkpoint as a version, and as champion if there is none yet."""
    bid = baseline_id(cfg)
    row = session.get(ModelVersion, bid)
    if row:
        return row
    has_champion = session.exec(select(ModelVersion).where(ModelVersion.status == "champion")).first() is not None
    row = ModelVersion(id=bid, status="retired" if has_champion else "champion", artifact_path=str(cfg.model_path),
                       classes=json.dumps(load_checkpoint(cfg.model_path)[1]), notes="original course model", promoted_at=utcnow())
    session.add(row)
    session.commit()
    return row


def champion(session: Session) -> ModelVersion | None:
    return session.exec(select(ModelVersion).where(ModelVersion.status == "champion")).first()


def register_challenger(session: Session, version_id: str, artifact: Path, classes: list[str], manifest_id: str | None,
                        base_version: str | None, notes: str = "") -> ModelVersion:
    row = ModelVersion(id=version_id, status="challenger", artifact_path=str(artifact), classes=json.dumps(classes),
                       manifest_id=manifest_id, base_version=base_version, notes=notes)
    session.add(row)
    session.commit()
    return row


def check_servable(cfg: Settings, classes: list[str]) -> None:
    """Refuses a model the API could not serve: every class needs a care-advice entry, except the not-teeth class."""
    advice = json.loads(cfg.advice_path.read_text())["classes"]
    missing = sorted(set(classes) - set(advice) - NO_ADVICE)
    if missing:
        raise RegistryError(f"advice.json has no entry for: {missing}. Add reviewed advice first.")


def promote(session: Session, cfg: Settings, version_id: str, override_reason: str | None = None) -> str | None:
    """Makes a version the champion. Needs a passing gate verdict, or an explicit override reason from a person.
    Returns the id of the champion it replaced."""
    row = session.get(ModelVersion, version_id)
    if row is None:
        raise RegistryError(f"unknown version {version_id!r}")
    if row.status == "champion":
        raise RegistryError(f"{version_id} is already the champion")
    if row.gate_verdict != "pass":
        if not (override_reason and override_reason.strip()):
            raise RegistryError(f"gate verdict is {row.gate_verdict or 'missing'}. To promote anyway, give a reason with --override-gate.")
        row.notes = f"{row.notes}\npromoted over a {row.gate_verdict or 'missing'} gate verdict: {override_reason.strip()}".strip()
    check_servable(cfg, json.loads(row.classes))
    if not Path(row.artifact_path).exists():
        raise RegistryError(f"model file is missing: {row.artifact_path}")
    load_checkpoint(row.artifact_path)                                   # must actually load
    old = champion(session)
    if old:
        old.status = "retired"
        session.add(old)
    row.status, row.promoted_at = "champion", utcnow()
    session.add(row)
    session.commit()
    write_pointer(cfg.registry_dir, row.id)
    return old.id if old else None


def rollback(session: Session, cfg: Settings, to: str | None = None) -> str:
    """Goes back to the previous champion (or a named retired version). Returns the id now serving."""
    current = champion(session)
    if to is None:
        previous = session.exec(select(ModelVersion).where(ModelVersion.status == "retired", ModelVersion.promoted_at.is_not(None))   # type: ignore[union-attr]
                                .order_by(ModelVersion.promoted_at.desc())).first()                                                   # type: ignore[union-attr]
    else:
        previous = session.get(ModelVersion, to)
    if previous is None or previous.status == "champion":
        raise RegistryError("there is no earlier version to roll back to")
    if current:
        current.status, current.notes = "retired", f"{current.notes}\nrolled back".strip()
        session.add(current)
    previous.status = "champion"
    session.add(previous)
    session.commit()
    write_pointer(cfg.registry_dir, previous.id)
    return previous.id


def main(argv: list[str] | None = None) -> int:
    import argparse

    from backend.app.db import make_engine, migrate
    ap = argparse.ArgumentParser(description="Model registry: list, promote, rollback. Promotion is always a manual decision.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    p = sub.add_parser("promote")
    p.add_argument("version")
    p.add_argument("--override-gate", metavar="REASON", help="promote although the gate did not pass; the reason is recorded")
    r = sub.add_parser("rollback")
    r.add_argument("version", nargs="?")
    a = ap.parse_args(argv)
    cfg = Settings()
    migrate(cfg.database_url)
    with Session(make_engine(cfg.database_url)) as s:
        ensure_baseline(s, cfg)
        try:
            if a.cmd == "list":
                for v in s.exec(select(ModelVersion).order_by(ModelVersion.created_at)):
                    print(f"{v.status:10} {v.id:45} gate={v.gate_verdict or '-':9} classes={len(json.loads(v.classes))}")
            elif a.cmd == "promote":
                old = promote(s, cfg, a.version, a.override_gate)
                print(f"{a.version} is now champion (replaced {old}). Restart the API to serve it, or set ACTIVE_MODEL={a.version}.")
            else:
                now = rollback(s, cfg, a.version)
                print(f"rolled back: {now} is champion. Restart the API to serve it.")
        except RegistryError as e:
            print(f"refused: {e}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
