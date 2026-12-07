from decimal import Decimal

import pytest
from workshop_backend.storefront_catalog import CheckoutLine, catalog_entry, price_order


def test_catalog_prices_gameday40_on_the_whole_order() -> None:
    priced = price_order(
        [
            CheckoutLine(dish_id="wings-40", qty=1),
            CheckoutLine(dish_id="smash-stack", qty=2),
        ],
        "GAMEDAY40",
    )

    assert priced.subtotal == Decimal("86.00")
    assert priced.discount == Decimal("34.40")
    assert priced.total == Decimal("51.60")
    assert [line.dish_id for line in priced.lines] == ["wings-40", "smash-stack"]


def test_catalog_rejects_unknown_dishes_duplicate_lines_and_unsupported_promos() -> None:
    with pytest.raises(ValueError, match="unknown dish"):
        price_order([CheckoutLine(dish_id="not-real", qty=1)], None)

    with pytest.raises(ValueError, match="duplicate dish"):
        price_order(
            [
                CheckoutLine(dish_id="wings-40", qty=1),
                CheckoutLine(dish_id="wings-40", qty=1),
            ],
            None,
        )

    with pytest.raises(ValueError, match="unsupported promotion"):
        price_order([CheckoutLine(dish_id="wings-40", qty=1)], "WHISTLE")


@pytest.mark.parametrize("qty", [0, 21])
def test_catalog_rejects_out_of_range_quantities(qty: int) -> None:
    with pytest.raises(ValueError, match="quantity"):
        price_order([CheckoutLine(dish_id="wings-40", qty=qty)], None)


def test_catalog_contains_no_activity_shaped_fields() -> None:
    wings = catalog_entry("wings-40")

    assert wings is not None
    assert wings.price == Decimal("58.00")
    assert not hasattr(wings, "rating")
    assert not hasattr(wings, "reviews")
    assert not hasattr(wings, "minutes")
