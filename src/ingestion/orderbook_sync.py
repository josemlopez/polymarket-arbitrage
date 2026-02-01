"""Periodic orderbook snapshot ingestion."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Iterable, Optional, Sequence

from sqlalchemy import select

from src.db.models import Condition, Market, OrderbookSnapshot
from src.db.session import async_session_factory
from src.ingestion.polymarket_client import PolymarketClient
from src.utils.logging import get_logger, setup_logging

logger = get_logger(__name__)


def _to_decimal(value: object) -> Optional[Decimal]:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None


def _best_price(levels: Sequence[dict]) -> Optional[Decimal]:
    if not levels:
        return None
    return _to_decimal(levels[0].get("price"))


def _sum_liquidity(levels: Iterable[dict], best_price: Optional[Decimal], pct: Decimal, side: str) -> Decimal:
    if best_price is None:
        return Decimal("0")
    if side == "bid":
        threshold = best_price * (Decimal("1") - pct)
        keep = lambda price: price >= threshold
    else:
        threshold = best_price * (Decimal("1") + pct)
        keep = lambda price: price <= threshold

    total = Decimal("0")
    for level in levels:
        price = _to_decimal(level.get("price"))
        size = _to_decimal(level.get("size"))
        if price is None or size is None:
            continue
        if keep(price):
            total += size
    return total


def _compute_metrics(orderbook: dict) -> tuple[Optional[Decimal], Optional[Decimal], Optional[Decimal], Optional[Decimal]]:
    bids = orderbook.get("bids") or []
    asks = orderbook.get("asks") or []

    best_bid = _best_price(bids)
    best_ask = _best_price(asks)

    pct_1 = Decimal("0.01")
    pct_5 = Decimal("0.05")

    has_any = best_bid is not None or best_ask is not None
    liquidity_1 = (
        _sum_liquidity(bids, best_bid, pct_1, "bid")
        + _sum_liquidity(asks, best_ask, pct_1, "ask")
        if has_any
        else None
    )
    liquidity_5 = (
        _sum_liquidity(bids, best_bid, pct_5, "bid")
        + _sum_liquidity(asks, best_ask, pct_5, "ask")
        if has_any
        else None
    )

    return best_bid, best_ask, liquidity_1, liquidity_5


async def _load_active_conditions() -> list[tuple]:
    """Load conditions prioritizing those with detected opportunities."""
    async with async_session_factory() as session:
        # First: conditions with opportunities (most important)
        from src.db.models import Opportunity
        opp_stmt = (
            select(Condition.id, Condition.token_id_yes, Condition.token_id_no)
            .join(Opportunity, Opportunity.condition_id == Condition.id)
            .distinct()
        )
        opp_result = await session.execute(opp_stmt)
        opp_conditions = list(opp_result.all())

        # Second: other active conditions (sample)
        other_stmt = (
            select(Condition.id, Condition.token_id_yes, Condition.token_id_no)
            .join(Market, Market.id == Condition.market_id)
            .where(Market.is_active.is_(True))
            .where(Condition.id.notin_([c[0] for c in opp_conditions]) if opp_conditions else True)
            .limit(200)
        )
        other_result = await session.execute(other_stmt)
        other_conditions = list(other_result.all())

        return opp_conditions + other_conditions


async def _snapshot_token(
    session,
    condition_id,
    token_id: str,
    side: str,
    client: PolymarketClient,
) -> None:
    orderbook = await client.get_orderbook(token_id)
    captured_at = datetime.now(timezone.utc)

    best_bid, best_ask, liquidity_1, liquidity_5 = _compute_metrics(orderbook)

    snapshot = OrderbookSnapshot(
        captured_at=captured_at,
        condition_id=condition_id,
        side=side,
        bids=orderbook.get("bids") or [],
        asks=orderbook.get("asks") or [],
        best_bid=best_bid,
        best_ask=best_ask,
        liquidity_1pct=liquidity_1,
        liquidity_5pct=liquidity_5,
    )
    session.add(snapshot)


async def sync_orderbooks(interval_seconds: int = 10) -> None:
    while True:
        loop = asyncio.get_running_loop()
        started = loop.time()
        try:
            conditions = await _load_active_conditions()
            if not conditions:
                logger.info("No active conditions found.")
        except Exception:
            logger.exception("Failed to load active conditions")
            await asyncio.sleep(interval_seconds)
            continue

        async with PolymarketClient() as client:
            async with async_session_factory() as session:
                for condition_id, token_yes, token_no in conditions:
                    try:
                        await _snapshot_token(
                            session,
                            condition_id,
                            token_yes,
                            "YES",
                            client,
                        )
                        await _snapshot_token(
                            session,
                            condition_id,
                            token_no,
                            "NO",
                            client,
                        )
                    except Exception:
                        logger.exception(
                            "Failed to snapshot orderbook for condition %s",
                            condition_id,
                        )
                        continue

                try:
                    await session.commit()
                except Exception:
                    logger.exception("Failed to commit orderbook snapshots")
                    await session.rollback()

        elapsed = loop.time() - started
        sleep_for = max(0.0, interval_seconds - elapsed)
        if sleep_for:
            await asyncio.sleep(sleep_for)


async def _main() -> None:
    setup_logging()
    await sync_orderbooks()


if __name__ == "__main__":
    asyncio.run(_main())
