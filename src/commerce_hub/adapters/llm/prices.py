"""What tokens cost, to keep the assistant within its budget."""

from dataclasses import dataclass
from decimal import Decimal

from commerce_hub.errors import ConfigError

_MILLION = Decimal(1_000_000)


@dataclass(frozen=True, slots=True)
class Prices:
    """US dollars per million tokens."""

    fresh: Decimal
    cached: Decimal
    written_to_cache: Decimal
    output: Decimal

    def cost(self, fresh: int, cached: int, written: int, output: int) -> Decimal:
        total = (
            self.fresh * fresh
            + self.cached * cached
            + self.written_to_cache * written
            + self.output * output
        )
        return total / _MILLION


FREE = Prices(Decimal(0), Decimal(0), Decimal(0), Decimal(0))

# From the providers' price lists of December 2026. A write to the cache costs a quarter more.
_KNOWN = {
    "claude-opus-5-6": ("4", "0.20", "5", "20"),
    "claude-opus-5-5": ("4", "0.20", "5", "20"),
    "claude-sonnet-5-6": ("2", "0.10", "2.50", "10"),
    "claude-haiku-5-5": ("0.10", "0.01", "0.125", "0.50"),
    "gpt-6.2-sol": ("2", "0.10", "2.50", "10"),
    "gpt-6.1-terra": ("1", "0.05", "1.25", "5"),
    "gpt-6-luna": ("0.10", "0.01", "0.125", "0.50"),
}


def prices_for(model: str, given: str) -> Prices:
    """The configured prices, or the known ones. A wrong guess would make the budget useless."""
    parts = given.split("/") if given else _KNOWN.get(model)
    if parts is None or len(parts) != 4:
        raise ConfigError(
            f"LLM_PRICES is needed for {model}: input/cached/cache write/output in US dollars per"
            " million tokens, for example 1/0.05/1.25/5, or 0/0/0/0 for a local model"
        )
    try:
        return Prices(*(Decimal(part.strip()) for part in parts))
    except ArithmeticError as error:
        raise ConfigError(f"LLM_PRICES: «{given}» is not four numbers") from error
