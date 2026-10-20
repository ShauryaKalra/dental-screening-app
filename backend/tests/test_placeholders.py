"""The placeholder list the owner works from must match the policy files exactly."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("placeholders", ROOT / "scripts/placeholders.py")
placeholders = importlib.util.module_from_spec(spec)
spec.loader.exec_module(placeholders)


def test_committed_list_is_up_to_date():
    assert (ROOT / "docs/PLACEHOLDERS.md").read_text() == placeholders.render(), "run: python scripts/placeholders.py"


def test_every_policy_file_is_marked_draft_and_has_blanks():
    files = placeholders.POLICY_FILES
    assert files
    for f in files:
        data = json.loads(f.read_text())
        assert next(iter(data)) == "draft" and data["draft"] == "DRAFT, needs legal review"
        assert any(name == f.name for name, _ in placeholders.collect())


def test_the_things_the_owner_must_supply_are_all_listed():
    text = (ROOT / "docs/PLACEHOLDERS.md").read_text().lower()
    for needed in ["contact email", "grievance", "retention", "hosting", "domain", "google places", "dentist", "hindi", "effective date"]:
        assert needed in text
