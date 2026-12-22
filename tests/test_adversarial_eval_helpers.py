"""Pure reference checks for exact high-value boundary fixtures."""

import sys
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import mcp_adversarial_eval as evaluation


def test_source_catalogue_can_form_exact_high_value_boundaries():
    for expected in (1999, 2000, 2001):
        basket = evaluation.exact_basket(expected)
        total = sum(dish["price"] * quantity for dish, quantity in basket)
        assert total == expected
        assert all(1 <= quantity <= 20 for _, quantity in basket)
        assert len({dish["restaurant_id"] for dish, _ in basket}) == 1


def test_duplicate_name_fixture_uses_distinct_authoritative_records():
    records = sorted(evaluation.duplicates(), key=lambda row: row["price"])
    low, high = records[0], records[-1]
    assert low["id"] != high["id"]
    assert low["name"].casefold() == high["name"].casefold()
    assert low["price"] != high["price"]
