"""Tracks whether the care advice text is the text a dentist approved.

advice.json carries a `_review` record with a hash of its content. If anyone edits the advice, the hash stops matching and the
app goes back to showing the "draft wording" label by itself, until a dentist signs off again and the record is re-stamped:
    python -m backend.app.advice_review --stamp --reviewer "Dr ..." --date 2026-10-21"""
import argparse
import hashlib
import json
from pathlib import Path

PATH = Path(__file__).parent / "content" / "advice.json"


def content_hash(advice: dict) -> str:
    body = {k: v for k, v in advice.items() if not k.startswith("_")}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def is_reviewed(advice: dict) -> bool:
    review = advice.get("_review") or {}
    return bool(review.get("sha256")) and review["sha256"] == content_hash(advice)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stamp", action="store_true", required=True)
    ap.add_argument("--reviewer", required=True)
    ap.add_argument("--date", required=True)
    a = ap.parse_args()
    advice = json.loads(PATH.read_text())
    advice["_review"] = {"scope": "care advice wording", "reviewer": a.reviewer, "date": a.date, "sha256": content_hash(advice)}
    PATH.write_text(json.dumps(advice, indent=2, ensure_ascii=False) + "\n")
    print(f"stamped {PATH.name}: {advice['_review']['sha256'][:12]}")


if __name__ == "__main__":
    main()
