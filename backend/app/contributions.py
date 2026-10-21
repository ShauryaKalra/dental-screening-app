"""Consent records, opt-in photo storage, deletion by code, and the retention job."""
import hashlib
import hmac
import json
import logging
import secrets
import uuid
from collections import Counter
from datetime import timedelta

from sqlmodel import Session, select

from .db import Consent, Contribution, Review, Tombstone, utcnow
from .storage import Storage

log = logging.getLogger("dental.contributions")

PURPOSES = {"analysis", "model_improvement"}
ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"       # Crockford base32: no I, L, O or U, easy to read out or retype
CODE_CHARS = 16                                     # 80 bits: not guessable
DAYS_PER_MONTH = 30.4375


def new_deletion_code() -> str:
    raw = "".join(secrets.choice(ALPHABET) for _ in range(CODE_CHARS))
    return "-".join(raw[i:i + 4] for i in range(0, CODE_CHARS, 4))


def normalise_code(code: str) -> str:
    return "".join(c for c in code.upper() if c.isalnum()).translate(str.maketrans("ILOU", "1100"))[:CODE_CHARS * 2]


def hash_code(code: str) -> str:
    return hashlib.sha256(normalise_code(code).encode()).hexdigest()


def record_consent(session: Session, policy_version: str, purposes: list[str]) -> str:
    """Stores the policy version, purposes and a timestamp. No name, email, IP or account."""
    consent = Consent(id=uuid.uuid4().hex, policy_version=policy_version, purposes=json.dumps(sorted(set(purposes))))
    session.add(consent)
    session.commit()
    return consent.id


def may_store(session: Session, consent_id: str | None) -> bool:
    """A photo is stored only with a live consent record that includes the separate model-improvement purpose."""
    if not consent_id:
        return False
    consent = session.get(Consent, consent_id)
    return bool(consent and consent.withdrawn_at is None and "model_improvement" in consent.purpose_list)


def store_contribution(session: Session, storage: Storage, consent_id: str, jpeg: bytes, outcome: str, model_version: str,
                       predictions: list[dict], quality_codes: list[str]) -> str:
    """Saves the (EXIF-free) photo and its record, returns the deletion code. Stores no IP, location or user agent."""
    cid = uuid.uuid4().hex
    key = f"{cid}.jpg"
    code = new_deletion_code()
    storage.put(key, jpeg)
    try:
        session.add(Contribution(id=cid, consent_id=consent_id, storage_key=key, code_hash=hash_code(code), outcome=outcome,
                                 model_version=model_version, prediction=json.dumps(predictions), quality=json.dumps(quality_codes)))
        session.commit()
    except Exception:
        session.rollback()
        storage.delete(key)                          # never leave a photo that has no record
        raise
    return code


def apply_reviews(session: Session, row: Contribution, required: int, unclear: str = "unclear") -> str:
    """Decides a photo's status from its reviews. A label is agreed when at least `required` reviewers chose it AND it is a
    strict majority of all reviews, so a split vote stays pending until more reviewers weigh in. `unclear` rejects the photo."""
    labels = [r.label for r in session.exec(select(Review).where(Review.contribution_id == row.id))]
    row.status, row.final_label = "pending", None
    if labels:
        label, n = Counter(labels).most_common(1)[0]
        if n >= required and n > len(labels) - n:
            row.status, row.final_label = ("rejected", None) if label == unclear else ("reviewed", label)
    session.add(row)
    session.commit()
    return row.status


def _remove(session: Session, storage: Storage, rows: list[Contribution], reason_for: dict[str, str]) -> None:
    for row in rows:
        storage.delete(row.storage_key)              # file first: if this fails nothing changes and the user can retry
        for review in session.exec(select(Review).where(Review.contribution_id == row.id)):
            session.delete(review)                   # a reviewer's label of a deleted photo goes with it
        session.flush()                              # reviews first: they point at the photo, and there is no relationship to order by
        session.delete(row)
        session.add(Tombstone(contribution_id=row.id, reason=reason_for[row.id]))
    session.commit()


def delete_by_code(session: Session, storage: Storage, code: str) -> int | None:
    """Deletes the photo for this code and withdraws its consent, which also removes every other photo given under that
    consent from storage and from future training. Returns how many photos were removed, None if the code is unknown."""
    if len(normalise_code(code)) != CODE_CHARS:
        return None
    wanted = hash_code(code)
    found = next((r for r in session.exec(select(Contribution).where(Contribution.code_hash == wanted)) if hmac.compare_digest(r.code_hash, wanted)), None)
    if found is None:
        return None
    consent = session.get(Consent, found.consent_id)
    if consent and consent.withdrawn_at is None:
        consent.withdrawn_at = utcnow()
        session.add(consent)
    rows = list(session.exec(select(Contribution).where(Contribution.consent_id == found.consent_id)))
    _remove(session, storage, rows, {r.id: ("user" if r.id == found.id else "consent_withdrawn") for r in rows})
    return len(rows)


def purge_expired(session: Session, storage: Storage, retention_months: int, now=None) -> int:
    """The retention job: deletes opted-in photos older than the retention period. Safe to run repeatedly."""
    cutoff = (now or utcnow()) - timedelta(days=retention_months * DAYS_PER_MONTH)
    rows = list(session.exec(select(Contribution).where(Contribution.created_at < cutoff)))
    _remove(session, storage, rows, {r.id: "retention" for r in rows})
    if rows:
        log.info("retention purge", extra={"removed": len(rows)})
    return len(rows)
