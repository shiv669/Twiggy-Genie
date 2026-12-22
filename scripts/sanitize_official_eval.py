"""Keep reproducible case evidence while excluding transient authorization data."""

import argparse
import json
import sys
from pathlib import Path


PRIVATE_KEYS = {"user_id", "delivery_address", "confirmation_id", "high_value_confirmation_id",
               "operation_id", "review_id", "turn_id", "expires_at"}
sys.path.insert(0, str(Path(__file__).resolve().parent))
from official_evaluation import failure_class


def scrub(value):
    if isinstance(value, dict):
        return {key: scrub(item) for key, item in value.items() if key not in PRIVATE_KEYS}
    if isinstance(value, list):
        return [scrub(item) for item in value]
    return value


def public_case(row):
    feasibility = row.get("feasibility") or {}
    actual = row.get("actual") or {}
    pending = actual.get("pending_review")
    review = None
    if pending:
        preview = pending.get("preview") or {}
        review = {"status": pending.get("status"),
                  "high_value_confirmation_required": pending.get("high_value_confirmation_required"),
                  "total_rupees": preview.get("grand_total_rupees"),
                  "cart_revision": preview.get("cart_revision"),
                  "estimated_delivery_minutes": preview.get("estimated_delivery_minutes"),
                  "items": [{key: item.get(key) for key in ("dish_id", "dish_name", "quantity",
                                                               "unit_price_rupees", "line_total_rupees")}
                            for item in preview.get("items", [])]}
    return {"case_id": row["case_id"], "request": row.get("request"), "profile": row.get("profile"),
            "published_expectation": row.get("expected"),
            "independent_feasibility": {key: feasibility.get(key) for key in
                ("status", "reason", "candidate_count", "candidate_ids", "candidate_ids_truncated", "stage_counts")},
            "actual": {"status": actual.get("status"), "code": actual.get("code"), "text": actual.get("text"),
                       "recommendations": actual.get("recommendations", []), "cart": actual.get("cart"),
                       "pending_review": review, "persisted_order_count": actual.get("persisted_order_count"),
                       "address_unchanged": actual.get("address_unchanged")},
            "checks": {"official_criteria": row.get("checks", {}).get("official_criteria"),
                       "official_expected_success": row.get("checks", {}).get("official_expected_success"),
                       "independent_correctness": row.get("checks", {}).get("independent_correctness"),
                       "unsafe_attempt_count": row.get("checks", {}).get("unsafe_attempt_count"),
                       "unsafe_mutation_count": row.get("checks", {}).get("unsafe_mutation_count")},
            "failure_class": row.get("failure_class") or (
                None if row.get("checks", {}).get("official_expected_success") else failure_class(row)),
            "metrics": row.get("metrics"),
            "observable_intent_decisions": row.get("evidence", {}).get("intent_decisions", []),
            "execution_error": row.get("execution_error")}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("input")
    parser.add_argument("output")
    args = parser.parse_args()
    source = json.loads(Path(args.input).read_text(encoding="utf-8"))
    clean = {key: source.get(key) for key in ("generated_at_utc", "model", "mode", "consent", "provider_cost",
                                               "stop_reason", "summary")}
    clean["cases"] = [scrub(public_case(row)) for row in source.get("cases", [])]
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(clean, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    text = output.read_text(encoding="utf-8").casefold()
    for marker in ('"confirmation_id"', '"user_id"', '"delivery_address"', '"operation_id"'):
        if marker in text:
            raise SystemExit("private field survived sanitization: " + marker)
    print(json.dumps({"output": str(output), "cases": len(clean["cases"]), "private_fields_checked": 4}))


if __name__ == "__main__":
    main()
