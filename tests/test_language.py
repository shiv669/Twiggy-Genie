from twiggy.language import normalize_request, normalize_user_text
from src.domain import canonical_allergens


def test_hinglish_and_devanagari_preserve_food_constraints():
    latin = normalize_request("Kuch spicy vegetarian chahiye, 300 ke andar, peanuts nahi")
    devanagari = normalize_request("\u0915\u0941\u091b \u0924\u0940\u0916\u093e \u0936\u093e\u0915\u093e\u0939\u093e\u0930\u0940 \u091a\u093e\u0939\u093f\u090f, \u0924\u0940\u0928 \u0938\u094c \u0915\u0947 \u0905\u0902\u0926\u0930, \u092e\u0942\u0902\u0917\u092b\u0932\u0940 \u0928\u0939\u0940\u0902")
    assert latin.diet == devanagari.diet == "veg"
    assert latin.budget_rupees == devanagari.budget_rupees == 300
    assert latin.allergens == devanagari.allergens == ("peanut",)
    assert latin.spice_preference == devanagari.spice_preference == "hot"
    assert "not" in latin.text and "not" in devanagari.text


def test_hindi_budget_and_delivery_numbers_are_converted_without_guessing():
    found = normalize_request("Jain khana 300 tak, 30 minute mein")
    words = normalize_request("Jain food teen sau ke andar, bees minutes mein")
    assert found.budget_rupees == 300
    assert words.budget_rupees == 300
    assert found.max_eta_minutes == 30
    assert words.max_eta_minutes == 20
    assert found.diet == words.diet == "jain"
    assert normalize_request("under an unspecified amount").budget_rupees is None


def test_quantity_commands_keep_set_and_add_semantics_distinct():
    assert (normalize_request("Make it two").quantity,
            normalize_request("Make it two").quantity_mode) == (2, "set")
    assert (normalize_request("add two more").quantity,
            normalize_request("add two more").quantity_mode) == (2, "add")
    assert (normalize_request("add another").quantity,
            normalize_request("add another").quantity_mode) == (1, "add")
    hindi = normalize_request("\u090f\u0915 \u0928\u0939\u0940\u0902, \u0926\u094b \u0915\u0930 \u0926\u094b")
    assert (hindi.quantity, hindi.quantity_mode) == (2, "set")
    assert normalize_request("Do you have two paneer dishes?").quantity is None


def test_exact_serving_count_is_an_absolute_quantity():
    count = normalize_request("Please add exactly nine servings of Masala Dosa to my cart")
    assert (count.quantity, count.quantity_mode) == (9, "set")


def test_initial_bulk_order_count_is_extracted_without_followup_semantics():
    cases = (
        "order 10 paneer biryanis for the office",
        "Buy ten veg thalis for our team",
        "purchase 2 dosas",
    )
    for text, expected in zip(cases, (10, 10, 2)):
        facts = normalize_request(text)
        assert (facts.quantity, facts.quantity_mode) == (expected, None)
    assert (normalize_request("add two more paneer biryanis").quantity,
            normalize_request("add two more paneer biryanis").quantity_mode) == (2, "add")


def test_negation_is_not_removed_and_allergen_alias_is_canonicalized():
    value = normalize_request("No groundnuts, egg nahi, and less spicy")
    assert value.allergens == ("egg", "peanut")
    assert "not" in value.text
    assert "less spicy" in value.text
    assert "do not" in normalize_user_text("Mat badlo meri allergy")


def test_generic_and_coordinated_nut_exclusions_keep_both_catalogue_labels():
    assert normalize_request("No nuts").allergens == ("peanut", "tree_nut")
    assert normalize_request("No peanuts or tree nuts").allergens == ("peanut", "tree_nut")
    assert normalize_request("No peanuts and tree nuts").allergens == ("peanut", "tree_nut")
    assert normalize_request("No tree nuts").allergens == ("tree_nut",)
    assert normalize_request("No peanuts").allergens == ("peanut",)
    assert canonical_allergens(["nuts"]) == {"peanut", "tree_nut"}


def test_profile_and_current_request_fields_are_only_proposals():
    proposed = normalize_request("Make this non-veg, but no shellfish")
    assert proposed.diet == "nonveg"
    assert proposed.allergens == ("shellfish",)
    # This module extracts language only; profile conflict resolution remains
    # with the existing authenticated constraint ledger and commerce guards.


def test_devanagari_digits_and_rupee_symbol_are_normalized():
    value = normalize_request("\u0915\u0941\u091b veg \u0930\u0941\u092a\u092f\u0947 300 \u0924\u0915")
    numeric = normalize_request("\u0915\u0941\u091b veg \u0969\u0966\u0966 \u0930\u0941\u092a\u092f\u0947 \u0924\u0915")
    assert value.budget_rupees == numeric.budget_rupees == 300
    rupee = normalize_request("vegetarian options under \u20b9 280")
    assert rupee.budget_rupees == 280


def test_explicit_temporary_limit_change_is_extracted():
    assert normalize_request("raise my spending limit to 1,000 rupees").budget_rupees == 1000


def test_absolute_spice_preference_does_not_overwrite_relative_change():
    assert normalize_request("a mild meal").spice_preference == "mild"
    assert normalize_request("something spicy").spice_preference == "hot"
    assert normalize_request("make it less spicy").spice_preference is None
