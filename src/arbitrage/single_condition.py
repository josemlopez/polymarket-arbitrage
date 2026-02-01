"""Single condition arbitrage detector.

Detects arbitrage when YES + NO prices don't sum to $1.
- If sum < threshold_low (e.g., 0.98): LONG opportunity (buy both, guaranteed profit)
- If sum > threshold_high (e.g., 1.02): SHORT opportunity (sell both, guaranteed profit)
"""
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional
from src.utils.logging import get_logger

logger = get_logger(__name__)


@dataclass
class SingleConditionOpportunity:
    """Represents a single condition arbitrage opportunity."""
    opportunity_type: str = "single_condition"
    condition_id: str = ""
    direction: str = ""  # 'LONG' or 'SHORT'
    yes_price: Decimal = Decimal("0")
    no_price: Decimal = Decimal("0")
    sum_price: Decimal = Decimal("0")
    profit_per_dollar: Decimal = Decimal("0")


class SingleConditionDetector:
    """Detector for single condition arbitrage opportunities."""

    def __init__(
        self,
        threshold_low: float = 0.98,
        threshold_high: float = 1.02,
    ):
        """
        Args:
            threshold_low: Sum below this triggers LONG (default 0.98)
            threshold_high: Sum above this triggers SHORT (default 1.02)
        """
        self.threshold_low = Decimal(str(threshold_low))
        self.threshold_high = Decimal(str(threshold_high))

    def detect(
        self,
        condition_id: str,
        yes_price: float,
        no_price: float,
    ) -> Optional[SingleConditionOpportunity]:
        """
        Detect single condition arbitrage opportunity.

        Args:
            condition_id: The condition identifier
            yes_price: Current YES price (0-1)
            no_price: Current NO price (0-1)

        Returns:
            SingleConditionOpportunity if found, None otherwise
        """
        yes_dec = Decimal(str(yes_price))
        no_dec = Decimal(str(no_price))
        sum_price = yes_dec + no_dec

        if sum_price < self.threshold_low:
            # LONG opportunity: buy both YES and NO
            # Profit = 1 - sum_price per dollar invested
            profit = Decimal("1") - sum_price
            logger.info(
                f"LONG opportunity: condition={condition_id}, "
                f"sum={sum_price}, profit={profit}"
            )
            return SingleConditionOpportunity(
                condition_id=condition_id,
                direction="LONG",
                yes_price=yes_dec,
                no_price=no_dec,
                sum_price=sum_price,
                profit_per_dollar=profit,
            )

        elif sum_price > self.threshold_high:
            # SHORT opportunity: sell both YES and NO
            # Profit = sum_price - 1 per dollar invested
            profit = sum_price - Decimal("1")
            logger.info(
                f"SHORT opportunity: condition={condition_id}, "
                f"sum={sum_price}, profit={profit}"
            )
            return SingleConditionOpportunity(
                condition_id=condition_id,
                direction="SHORT",
                yes_price=yes_dec,
                no_price=no_dec,
                sum_price=sum_price,
                profit_per_dollar=profit,
            )

        return None
