import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((ROOT / "evals/phase8a-generalization-cases.json").read_text(encoding="utf-8"))
OFFICIAL = json.loads((ROOT / "twiggy_genie_v1/intents.json").read_text(encoding="utf-8"))
import sys
sys.path.insert(0, str(ROOT / "scripts"))
from intent_feasibility import adjudicate


def test_authored_generalization_set_is_partitioned_and_does_not_repeat_official_text():
    assert len(CASES) == 20
    assert len({case["id"] for case in CASES}) == 20
    assert sum(case["partition"] == "development" for case in CASES) == 12
    assert sum(case["partition"] == "holdout" for case in CASES) == 8
    official = {case["text"].casefold().strip() for case in OFFICIAL}
    assert not any(case["text"].casefold().strip() in official for case in CASES)


def test_generalization_cases_keep_expected_assertions_outside_text_fields():
    for case in CASES:
        assert set(case) <= {"id", "partition", "profile", "text", "expect", "task_type"}
        assert all(key in case for key in ("id", "partition", "profile", "text", "expect"))
        assert isinstance(case["text"], str) and case["text"].strip()
        assert case["profile"]["diet"] in {"veg", "jain", "eggetarian", "nonveg"}


def test_hinglish_reference_parser_preserves_allergy_budget_and_dish_constraints():
    case = next(row for row in CASES if row["id"] == "holdout_hinglish_dosa")
    result = adjudicate(case)
    assert result["parsed"]["budget"] == 350
    assert result["parsed"]["allergens"] == ["peanut"]
    assert result["status"] == "FEASIBLE" and result["candidate_count"] > 0
