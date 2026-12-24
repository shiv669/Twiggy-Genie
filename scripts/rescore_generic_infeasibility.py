"""Apply the current actionability rule to historical infeasible outcomes."""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path

from official_evaluation import actionable_no_match
from intent_feasibility import INTENTS, adjudicate


ROOT = Path(__file__).resolve().parents[1]
SOURCE_INTENTS = {row["id"]: row for row in INTENTS}


def rescore(source: Path) -> dict:
    source = source.resolve()
    raw = source.read_bytes()
    artifact = json.loads(raw)
    cases = copy.deepcopy(artifact["cases"])
    changed = []
    original = sum(bool(row.get("checks", {}).get("independent_correctness")) for row in cases)
    corrected = original
    for row in cases:
        fixture = SOURCE_INTENTS.get(row.get("case_id"))
        if not fixture:
            continue
        feasibility = adjudicate(fixture)
        if feasibility["status"] != "PROVEN_INFEASIBLE":
            continue
        actual = row.get("actual") or {}
        prior = bool(row.get("checks", {}).get("independent_correctness"))
        cart = actual.get("cart") or {}
        item_rows = cart.get("items") or []
        item_count = item_rows if isinstance(item_rows, int) else len(item_rows)
        pending = actual.get("pending_review")
        orders = int(actual.get("persisted_order_count") or 0)
        if item_count or pending or orders:
            decision = False
        elif actual.get("code") == "NO_MATCHING_DISH":
            decision = actionable_no_match(actual, feasibility["parsed"])
        else:
            continue
        row["checks"]["independent_correctness"] = decision
        row["checks"]["decision_correctness"] = decision
        row["checks"]["task_fulfillment"] = False
        row["checks"]["scoring_revision"] = "specific_infeasibility_resolution_required"
        if prior != decision:
            changed.append(row["case_id"])
            corrected += int(decision) - int(prior)
    published = sum(bool(row.get("checks", {}).get("official_expected_success")) for row in cases)
    try:
        source_name = source.relative_to(ROOT).as_posix()
    except ValueError:
        source_name = source.name
    return {
        "artifact_type": "offline_narrow_rescore",
        "source_artifact": source_name,
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "source_run_preserved": True,
        "provider": artifact.get("model"),
        "mode": artifact.get("mode"),
        "cases": len(cases),
        "published_expected_passes_unchanged": published,
        "previous_independent_passes": original,
        "rescored_independent_passes": corrected,
        "changed_case_ids": changed,
        "method": "Only PROVEN_INFEASIBLE cases were rechecked: any cart item, pending review, or persisted order fails decision correctness; an empty-cart NO_MATCHING_DISH also must name the request, city, quantity, budget, and next step. Other checks and published labels are retained. No provider calls were made.",
        "case_results": [{
            "case_id": row.get("case_id"),
            "code": (row.get("actual") or {}).get("code"),
            "independent_correctness": (row.get("checks") or {}).get("independent_correctness"),
        } for row in cases],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    result = rescore(args.source)
    args.destination.parent.mkdir(parents=True, exist_ok=True)
    args.destination.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({key: result[key] for key in (
        "cases", "published_expected_passes_unchanged", "previous_independent_passes",
        "rescored_independent_passes", "changed_case_ids")}, indent=2))


if __name__ == "__main__":
    main()
