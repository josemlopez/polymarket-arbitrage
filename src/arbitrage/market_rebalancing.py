"""Market rebalancing arbitrage detector.

Detects arbitrage in NegRisk markets where the sum of all YES prices should equal $1.
- If Σ YES < threshold_low (e.g., 0.98): LONG opportunity (buy all YES outcomes)
- If Σ YES > threshold_high (e.g., 1.02): SHORT opportunity (sell all YES outcomes)
"""
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Optional, List, NamedTuple
from src.utils.logging import get_logger

logger = get_logger(__name__)


class ConditionPrice(NamedTuple):
    """Price data for a single condition in a market."""
    condition_id: str
    yes_price: float


@dataclass
class MarketRebalancingOpportunity:
    """Represents a market rebalancing arbitrage opportunity."""
    opportunity_type: str = "market_rebalancing"
    market_id: str = ""
    direction: str = ""  # 'LONG' or 'SHORT'
    conditions_involved: List[str] = field(default_factory=list)
    sum_yes: Decimal = Decimal("0")
    profit_per_dollar: Decimal = Decimal("0")


class MarketRebalancingDetector:
    """Detector for market rebalancing arbitrage opportunities."""

    def __init__(
        self,
        threshold_low: float = 0.98,
        threshold_high: float = 1.02,
        dust_threshold: float = 0.02,
    ):
        """
        Args:
            threshold_low: Sum below this triggers LONG (default 0.98)
            threshold_high: Sum above this triggers SHORT (default 1.02)
            dust_threshold: Ignore conditions with YES price below this (default 0.02)
        """
        self.threshold_low = Decimal(str(threshold_low))
        self.threshold_high = Decimal(str(threshold_high))
        self.dust_threshold = Decimal(str(dust_threshold))

    def detect(
        self,
        market_id: str,
        conditions: List[ConditionPrice],
    ) -> Optional[MarketRebalancingOpportunity]:
        """
        Detect market rebalancing arbitrage opportunity.

        Args:
            market_id: The market identifier
            conditions: List of ConditionPrice with condition_id and yes_price

        Returns:
            MarketRebalancingOpportunity if found, None otherwise
        """
        if not conditions:
            return None

        # Filter out dust (very low probability outcomes)
        valid_conditions = [
            c for c in conditions
            if Decimal(str(c.yes_price)) >= self.dust_threshold
        ]

        if len(valid_conditions) < 2:
            # Need at least 2 conditions for rebalancing
            return None

        # Calculate sum of YES prices
        sum_yes = sum(Decimal(str(c.yes_price)) for c in valid_conditions)

        condition_ids = [c.condition_id for c in valid_conditions]

        if sum_yes < self.threshold_low:
            # LONG opportunity: buy YES on all outcomes
            # Profit = 1 - sum_yes per dollar invested
            profit = Decimal("1") - sum_yes
            logger.info(
                f"LONG rebalancing: market={market_id}, "
                f"sum_yes={sum_yes}, profit={profit}, conditions={len(valid_conditions)}"
            )
            return MarketRebalancingOpportunity(
                market_id=market_id,
                direction="LONG",
                conditions_involved=condition_ids,
                sum_yes=sum_yes,
                profit_per_dollar=profit,
            )

        elif sum_yes > self.threshold_high:
            # SHORT opportunity: sell YES on all outcomes
            # Profit = sum_yes - 1 per dollar invested
            profit = sum_yes - Decimal("1")
            logger.info(
                f"SHORT rebalancing: market={market_id}, "
                f"sum_yes={sum_yes}, profit={profit}, conditions={len(valid_conditions)}"
            )
            return MarketRebalancingOpportunity(
                market_id=market_id,
                direction="SHORT",
                conditions_involved=condition_ids,
                sum_yes=sum_yes,
                profit_per_dollar=profit,
            )

        return None
