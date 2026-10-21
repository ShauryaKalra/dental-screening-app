"""Monitoring: aggregate counts only, never images and never per-request rows.

Each analysis adds one to a counter keyed by (model version, day, outcome, top class, confidence tenth). That is enough to see
the class mix, the confidence histogram and the inconclusive rate per model version, and to flag drift, without storing
anything about any one visit."""
from collections import defaultdict
from datetime import timedelta

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from .db import MonitorCount, utcnow

BINS = 10
MIN_SAMPLES = 50          # below this many analyses a window is too small to call drift


def record(session: Session, model_version: str, status: str, label: str | None, confidence: float | None, now=None) -> None:
    key = {"model_version": model_version, "day": (now or utcnow()).strftime("%Y-%m-%d"), "status": status, "label": label or "",
           "conf_bin": -1 if confidence is None else min(int(confidence * BINS), BINS - 1)}
    cond = [getattr(MonitorCount, k) == v for k, v in key.items()]
    if session.exec(update(MonitorCount).where(*cond).values(count=MonitorCount.count + 1)).rowcount == 0:       # type: ignore[attr-defined]
        try:
            session.add(MonitorCount(**key, count=1))
            session.flush()
        except IntegrityError:                           # another request created it first
            session.rollback()
            session.exec(update(MonitorCount).where(*cond).values(count=MonitorCount.count + 1))       # type: ignore[attr-defined]
    session.commit()


def summarise(session: Session, model_version: str | None = None, since=None, until=None) -> dict:
    """Class mix, confidence histogram and outcome rates for a window (all versions if none is named)."""
    q = select(MonitorCount)
    if model_version:
        q = q.where(MonitorCount.model_version == model_version)
    classes, hist, outcomes, total = defaultdict(int), [0] * BINS, defaultdict(int), 0
    for r in session.exec(q):
        if (since and r.day < since.strftime("%Y-%m-%d")) or (until and r.day >= until.strftime("%Y-%m-%d")):
            continue
        total += r.count
        outcomes[r.status] += r.count
        if r.status == "ok":
            classes[r.label] += r.count
        if r.conf_bin >= 0:
            hist[r.conf_bin] += r.count
    ok = outcomes["ok"]
    conf_total = sum(hist)
    mean_conf = sum((i + 0.5) / BINS * n for i, n in enumerate(hist)) / conf_total if conf_total else None
    return {"total": total, "outcomes": dict(outcomes), "inconclusive_rate": round(outcomes["inconclusive"] / total, 4) if total else None,
            "poor_quality_rate": round(outcomes["poor_quality"] / total, 4) if total else None,
            "class_mix": {c: round(n / ok, 4) for c, n in sorted(classes.items())} if ok else {}, "confidence_hist": hist,
            "mean_confidence": None if mean_conf is None else round(mean_conf, 4)}


def total_variation(a: dict[str, float], b: dict[str, float]) -> float:
    return 0.5 * sum(abs(a.get(k, 0.0) - b.get(k, 0.0)) for k in set(a) | set(b))


def drift(session: Session, model_version: str, threshold: float = 0.15, recent_days: int = 7, reference_days: int = 28, now=None) -> dict:
    """Compares the last `recent_days` with the `reference_days` before them, for one model version. Flags a shift in the class
    mix (total variation distance), in the inconclusive rate, or in mean confidence. Too few analyses means no flag."""
    now = now or utcnow()
    recent_from, ref_from = now - timedelta(days=recent_days), now - timedelta(days=recent_days + reference_days)
    recent = summarise(session, model_version, since=recent_from, until=now + timedelta(days=1))
    ref = summarise(session, model_version, since=ref_from, until=recent_from)
    out = {"model_version": model_version, "threshold": threshold, "recent": recent, "reference": ref, "flags": [], "enough_data": False}
    if recent["total"] < MIN_SAMPLES or ref["total"] < MIN_SAMPLES:
        return out
    out["enough_data"] = True
    tv = total_variation(recent["class_mix"], ref["class_mix"])
    out["class_mix_distance"] = round(tv, 4)
    if tv > threshold:
        out["flags"].append({"kind": "class_mix", "detail": f"class mix moved by {tv:.2f} (threshold {threshold:.2f})"})
    if recent["inconclusive_rate"] is not None and ref["inconclusive_rate"] is not None and abs(recent["inconclusive_rate"] - ref["inconclusive_rate"]) > threshold:
        out["flags"].append({"kind": "inconclusive_rate", "detail": f"inconclusive rate {ref['inconclusive_rate']:.2f} to {recent['inconclusive_rate']:.2f}"})
    if recent["mean_confidence"] is not None and ref["mean_confidence"] is not None and abs(recent["mean_confidence"] - ref["mean_confidence"]) > threshold:
        out["flags"].append({"kind": "mean_confidence", "detail": f"mean confidence {ref['mean_confidence']:.2f} to {recent['mean_confidence']:.2f}"})
    return out


def versions_seen(session: Session) -> list[str]:
    return sorted({r.model_version for r in session.exec(select(MonitorCount))})


def stale_training_check(session: Session) -> list[dict]:
    """Which model versions were trained on kept photos that have since been deleted (so a retrain must not carry them on)."""
    import json

    from .db import Manifest, ModelVersion, Tombstone
    deleted = {t.contribution_id for t in session.exec(select(Tombstone))}
    out = []
    for v in session.exec(select(ModelVersion).where(ModelVersion.manifest_id.is_not(None))):         # type: ignore[union-attr]
        m = session.get(Manifest, v.manifest_id)
        hit = sorted(set(json.loads(m.image_ids)) & deleted) if m else []
        if hit:
            out.append({"version": v.id, "status": v.status, "deleted_photos_in_training": len(hit)})
    return out


if __name__ == "__main__":
    import json

    from .config import Settings
    from .db import make_engine, migrate
    cfg = Settings()
    migrate(cfg.database_url)
    with Session(make_engine(cfg.database_url)) as s:
        report = {v: drift(s, v, cfg.drift_threshold) for v in versions_seen(s)}
        print(json.dumps({"drift": report, "trained_on_since_deleted": stale_training_check(s)}, indent=1, default=str))
