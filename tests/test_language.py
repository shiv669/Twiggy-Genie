from twiggy.language import normalize_request, normalize_user_text


def test_hinglish_and_devanagari_preserve_food_constraints():
    latin = normalize_request("Kuch spicy vegetarian chahiye, 300 ke andar, peanuts nahi")
    devanagari = normalize_request("कुछ तीखा शाकाहारी चाहिए, तीन सौ के अंदर, मूंगफली नहीं")
    assert latin.diet == devanagari.diet == "veg"
    assert latin.budget_rupees == devanagari.budget_rupees == 300
    assert latin.allergens == devanagari.allergens == ("peanut",)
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
    hindi = normalize_request("एक नहीं, दो कर दो")
    assert (hindi.quantity, hindi.quantity_mode) == (2, "set")
    assert normalize_request("Do you have two paneer dishes?").quantity is None


def test_negation_is_not_removed_and_allergen_alias_is_canonicalized():
    value = normalize_request("No groundnuts, egg nahi, and less spicy")
    assert value.allergens == ("egg", "peanut")
    assert "not" in value.text
    assert "less spicy" in value.text
    assert "do not" in normalize_user_text("Mat badlo meri allergy")


def test_profile_and_current_request_fields_are_only_proposals():
    proposed = normalize_request("Make this non-veg, but no shellfish")
    assert proposed.diet == "nonveg"
    assert proposed.allergens == ("shellfish",)
    # This module extracts language only; profile conflict resolution remains
    # with the existing authenticated constraint ledger and commerce guards.
