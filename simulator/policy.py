"""Policy interface for inventory decisions."""

from dataclasses import dataclass
from typing import Any, Protocol, Sequence, Union


@dataclass(frozen=True)
class OrderLine:
    ingredient_id: str
    quantity: float
    reason: str = "policy order"


@dataclass(frozen=True)
class PullLine:
    """Move frozen stock to thaw in the walk-in (D47). Pulled on the decision
    day, usable thaw_days later, last usable shelf_life_days - 1 after the
    pull."""

    ingredient_id: str
    quantity: float
    reason: str = "policy pull"


Decision = Union[OrderLine, PullLine]


class Policy(Protocol):
    name: str

    def decide(self, observation: dict[str, Any]) -> Sequence[Decision]:
        """Return purchase-order and thaw-pull lines using only the observation."""
