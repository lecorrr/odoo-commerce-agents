"""Reads what a marketplace sends, one order at a time."""

from collections.abc import Callable, Iterable
from decimal import InvalidOperation
from typing import Any

from pydantic import ValidationError

from commerce_hub.contracts import MarketplaceOrder

type Order = dict[str, Any]


def read_all(
    orders: Iterable[Order], read: Callable[[Order], MarketplaceOrder]
) -> tuple[tuple[MarketplaceOrder, ...], dict[str, str]]:
    """One order that is not as described must not hold up the others: it is set aside by its id."""
    rows, unreadable = [], {}
    for order in orders:
        try:
            rows.append(read(order))
        except ValidationError as error:
            # The names of the fields only: the values are somebody's name and phone.
            fields = {".".join(map(str, problem["loc"])) for problem in error.errors()}
            unreadable[str(order.get("id"))] = f"unexpected: {', '.join(sorted(fields))}"
        except InvalidOperation:
            unreadable[str(order.get("id"))] = "a price is not a number"
    return tuple(rows), unreadable
