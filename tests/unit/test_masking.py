from commerce_hub.core.masking import mask, mask_values


def test_contacts_are_cut_and_the_rest_stays() -> None:
    text = "Олена, 067 123 45 67, olena@example.com, картка 4149 4999 1234 5678, намет за 4200 грн"
    assert mask(text) == "Олена, [phone], [email], картка [card], намет за 4200 грн"


def test_json_values_are_masked_by_name_and_by_content() -> None:
    value = {
        "first_name": "Олена", "phone": "", "items": [{"sku": "TENT-2"}],
        "summary": "Просить передзвонити на 0671234567", "quantity": 2,
    }  # fmt: skip
    assert mask_values(value) == {
        "first_name": "[personal]", "phone": "", "items": [{"sku": "TENT-2"}],
        "summary": "Просить передзвонити на [phone]", "quantity": 2,
    }  # fmt: skip


def test_the_number_of_a_parcel_is_not_a_phone() -> None:
    assert mask("ТТН 20451111111111") == "ТТН 20451111111111"
