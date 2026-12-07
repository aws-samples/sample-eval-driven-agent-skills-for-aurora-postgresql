"""Trusted authored catalog and server-side storefront pricing."""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from importlib.resources import files
from typing import Any, cast

MONEY = Decimal("0.01")
FEATURED_PROMO_CODE = "GAMEDAY40"
FEATURED_PROMO_RATE = Decimal("0.40")


def _money(value: Decimal) -> Decimal:
    return value.quantize(MONEY, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class CheckoutLine:
    dish_id: str
    qty: int


@dataclass(frozen=True)
class CatalogDish:
    id: str
    kitchen_id: str
    name: str
    category: str
    price: Decimal


@dataclass(frozen=True)
class PricedLine:
    dish_id: str
    qty: int
    unit_price: Decimal
    line_total: Decimal


@dataclass(frozen=True)
class PricedOrder:
    lines: tuple[PricedLine, ...]
    subtotal: Decimal
    discount: Decimal
    total: Decimal


def _load_catalog() -> dict[str, Any]:
    resource = files("workshop_backend").joinpath("storefront_catalog.json")
    payload = json.loads(resource.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("storefront catalog must be a JSON object")
    return cast(dict[str, Any], payload)


_CATALOG = _load_catalog()
_DISHES = {
    str(raw["id"]): CatalogDish(
        id=str(raw["id"]),
        kitchen_id=str(raw["kitchenId"]),
        name=str(raw["name"]),
        category=str(raw["category"]),
        price=_money(Decimal(str(raw["price"]))),
    )
    for raw in _CATALOG["dishes"]
}


def catalog_entry(dish_id: str) -> CatalogDish | None:
    return _DISHES.get(dish_id)


def price_order(lines: Iterable[CheckoutLine], promo_code: str | None) -> PricedOrder:
    accepted = list(lines)
    if not 1 <= len(accepted) <= 20:
        raise ValueError("an order must contain between 1 and 20 distinct lines")

    normalized_promo = promo_code.strip().upper() if promo_code else None
    if normalized_promo not in {None, FEATURED_PROMO_CODE}:
        raise ValueError(f"unsupported promotion {normalized_promo!r}")

    seen: set[str] = set()
    priced: list[PricedLine] = []
    for line in accepted:
        if line.dish_id in seen:
            raise ValueError(f"duplicate dish {line.dish_id!r}")
        seen.add(line.dish_id)
        if not 1 <= line.qty <= 20:
            raise ValueError(f"quantity for {line.dish_id!r} must be between 1 and 20")
        dish = catalog_entry(line.dish_id)
        if dish is None:
            raise ValueError(f"unknown dish {line.dish_id!r}")
        line_total = _money(dish.price * line.qty)
        priced.append(
            PricedLine(
                dish_id=dish.id,
                qty=line.qty,
                unit_price=dish.price,
                line_total=line_total,
            )
        )
    subtotal = _money(sum((line.line_total for line in priced), Decimal("0")))
    discount = (
        _money(subtotal * FEATURED_PROMO_RATE)
        if normalized_promo == FEATURED_PROMO_CODE
        else Decimal("0.00")
    )
    return PricedOrder(
        lines=tuple(priced),
        subtotal=subtotal,
        discount=discount,
        total=_money(subtotal - discount),
    )
