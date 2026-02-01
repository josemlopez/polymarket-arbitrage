"""Arbitrage scanner orchestrating detectors and persisting opportunities."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from sqlalchemy import select, text
from datetime import timedelta

from src.arbitrage.market_rebalancing import (
    ConditionPrice,
    MarketRebalancingDetector,
)
from src.arbitrage.single_condition import SingleConditionDetector
from src.db.models import Condition, Market, Opportunity
from src.db.session import async_session_factory
from src.utils.logging import get_logger, setup_logging

logger = get_logger(__name__)


class ArbitrageScanner:
    """Orchestrates arbitrage detectors and persists opportunities."""

    # Only save new opportunity if none exists in last N minutes
    DEDUP_WINDOW_MINUTES = 10
    # Or if profit changed by more than this amount
    PROFIT_CHANGE_THRESHOLD = 0.005  # 0.5%

    def __init__(
        self,
        single_detector: Optional[SingleConditionDetector] = None,
        rebalancing_detector: Optional[MarketRebalancingDetector] = None,
    ):
        self.single_detector = single_detector or SingleConditionDetector()
        self.rebalancing_detector = rebalancing_detector or MarketRebalancingDetector()
        # In-memory cache of recent opportunities: {key: (timestamp, profit)}
        self._recent_opps: Dict[str, Tuple[datetime, float]] = {}

    def _should_save_opportunity(self, key: str, profit: float, now: datetime) -> bool:
        """Check if opportunity should be saved (not a duplicate)."""
        if key not in self._recent_opps:
            return True

        last_time, last_profit = self._recent_opps[key]
        time_diff = now - last_time

        # Save if enough time has passed
        if time_diff > timedelta(minutes=self.DEDUP_WINDOW_MINUTES):
            return True

        # Save if profit changed significantly
        if abs(profit - last_profit) > self.PROFIT_CHANGE_THRESHOLD:
            return True

        return False

    def _record_opportunity(self, key: str, profit: float, now: datetime) -> None:
        """Record that we saved an opportunity."""
        self._recent_opps[key] = (now, profit)

        # Clean old entries (older than 2x window)
        cutoff = now - timedelta(minutes=self.DEDUP_WINDOW_MINUTES * 2)
        self._recent_opps = {
            k: v for k, v in self._recent_opps.items() if v[0] > cutoff
        }

    async def _fetch_latest_prices(
        self,
        session,
    ) -> Dict[object, Dict[str, Optional[float]]]:
        latest_prices_sql = text(
            """
            SELECT DISTINCT ON (condition_id)
                condition_id,
                yes_price,
                no_price
            FROM prices
            ORDER BY condition_id, time DESC
            """
        )
        result = await session.execute(latest_prices_sql)
        rows = result.fetchall()

        latest_prices: Dict[object, Dict[str, Optional[float]]] = {}
        for row in rows:
            latest_prices[row.condition_id] = {
                "yes_price": row.yes_price,
                "no_price": row.no_price,
            }
        return latest_prices

    async def _fetch_neg_risk_conditions(
        self,
        session,
    ) -> List[Tuple[object, object]]:
        stmt = (
            select(Condition.id, Condition.market_id)
            .join(Market, Market.id == Condition.market_id)
            .where(Market.is_neg_risk.is_(True))
        )
        result = await session.execute(stmt)
        return [(row.id, row.market_id) for row in result.all()]

    async def scan_once(self) -> List[Opportunity]:
        """Run all detectors once and persist opportunities."""
        detected_at = datetime.now(timezone.utc)
        opportunities: List[Opportunity] = []

        async with async_session_factory() as session:
            try:
                latest_prices = await self._fetch_latest_prices(session)
            except Exception:
                logger.exception("Failed to fetch latest prices")
                return []

            for condition_id, prices in latest_prices.items():
                yes_price = prices.get("yes_price")
                no_price = prices.get("no_price")
                if yes_price is None or no_price is None:
                    continue
                opportunity = self.single_detector.detect(
                    condition_id=str(condition_id),
                    yes_price=yes_price,
                    no_price=no_price,
                )
                if opportunity is None:
                    continue

                # Deduplicate: only save if new or profit changed
                key = f"single:{condition_id}"
                if not self._should_save_opportunity(key, opportunity.profit_per_dollar, detected_at):
                    continue

                self._record_opportunity(key, opportunity.profit_per_dollar, detected_at)
                opportunities.append(
                    Opportunity(
                        detected_at=detected_at,
                        opportunity_type="single_condition",
                        condition_id=condition_id,
                        sum_price=opportunity.sum_price,
                        profit_per_dollar=opportunity.profit_per_dollar,
                        direction=opportunity.direction,
                        status="detected",
                    )
                )

            try:
                condition_market_pairs = await self._fetch_neg_risk_conditions(session)
            except Exception:
                logger.exception("Failed to fetch NegRisk conditions")
                return opportunities

            market_groups: Dict[str, List[ConditionPrice]] = defaultdict(list)
            for condition_id, market_id in condition_market_pairs:
                prices = latest_prices.get(condition_id)
                if not prices:
                    continue
                yes_price = prices.get("yes_price")
                if yes_price is None:
                    continue
                market_groups[market_id].append(
                    ConditionPrice(
                        condition_id=str(condition_id),
                        yes_price=yes_price,
                    )
                )

            for market_id, conditions in market_groups.items():
                opportunity = self.rebalancing_detector.detect(
                    market_id=str(market_id),
                    conditions=conditions,
                )
                if opportunity is None:
                    continue

                # Deduplicate: only save if new or profit changed
                key = f"rebalance:{market_id}"
                if not self._should_save_opportunity(key, opportunity.profit_per_dollar, detected_at):
                    continue

                self._record_opportunity(key, opportunity.profit_per_dollar, detected_at)
                opportunities.append(
                    Opportunity(
                        detected_at=detected_at,
                        opportunity_type="market_rebalancing",
                        market_id=market_id,
                        conditions_involved=opportunity.conditions_involved,
                        sum_price=opportunity.sum_yes,
                        profit_per_dollar=opportunity.profit_per_dollar,
                        direction=opportunity.direction,
                        status="detected",
                    )
                )

            if opportunities:
                try:
                    session.add_all(opportunities)
                    await session.commit()
                except Exception:
                    logger.exception("Failed to save opportunities")
                    await session.rollback()

        if opportunities:
            logger.info("Saved %s new opportunities", len(opportunities))
        else:
            logger.debug("No new opportunities (all duplicates or none found)")
        return opportunities

    async def run(self, interval_seconds: int = 5) -> None:
        """Run the scanner continuously."""
        logger.info("Starting arbitrage scanner with interval=%s", interval_seconds)
        while True:
            try:
                await self.scan_once()
            except asyncio.CancelledError:
                logger.info("Scanner cancelled")
                raise
            except Exception:
                logger.exception("Scanner iteration failed")
            await asyncio.sleep(interval_seconds)


async def _main() -> None:
    scanner = ArbitrageScanner()
    await scanner.run()


if __name__ == "__main__":
    setup_logging()
    asyncio.run(_main())
