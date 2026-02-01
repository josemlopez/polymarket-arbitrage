"""Sync Polymarket markets and conditions into the database."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.dialects.postgresql import insert as pg_insert

from src.db.models import Condition, Market
from src.db.session import async_session_factory
from src.ingestion.polymarket_client import PolymarketClient
from src.utils.logging import get_logger, setup_logging

logger = get_logger(__name__)


def _parse_end_date(value: Optional[object]) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            logger.warning("Unable to parse endDate timestamp: %s", value)
            return None
    if isinstance(value, str):
        try:
            if value.endswith("Z"):
                value = value[:-1] + "+00:00"
            return datetime.fromisoformat(value)
        except ValueError:
            logger.warning("Unable to parse endDate string: %s", value)
            return None
    return None


def _is_active_market(market: dict) -> bool:
    if "active" in market:
        return bool(market.get("active"))
    if "closed" in market:
        return not bool(market.get("closed"))
    return True


async def sync_conditions_for_market(market_data: dict, market_db_id) -> int:
    condition_id = market_data.get("conditionId") or market_data.get("condition_id")
    if not condition_id:
        logger.warning("Skipping condition sync: missing conditionId")
        return 0

    token_ids = PolymarketClient.parse_token_ids(market_data)
    if len(token_ids) < 2:
        logger.warning("Skipping condition sync for %s: missing token IDs", condition_id)
        return 0

    token_id_yes, token_id_no = token_ids[0], token_ids[1]
    outcome_description = (
        market_data.get("question")
        or market_data.get("title")
        or market_data.get("description")
        or "Unknown outcome"
    )

    stmt = (
        pg_insert(Condition)
        .values(
            market_id=market_db_id,
            polymarket_condition_id=condition_id,
            token_id_yes=token_id_yes,
            token_id_no=token_id_no,
            outcome_description=outcome_description,
        )
        .on_conflict_do_update(
            index_elements=[Condition.polymarket_condition_id],
            set_={
                "market_id": market_db_id,
                "token_id_yes": token_id_yes,
                "token_id_no": token_id_no,
                "outcome_description": outcome_description,
            },
        )
    )

    async with async_session_factory() as session:
        try:
            await session.execute(stmt)
            await session.commit()
        except Exception:
            logger.exception("Failed syncing condition %s", condition_id)
            raise

    return 1


async def sync_markets() -> int:
    total_synced = 0
    limit = 100
    offset = 0

    async with PolymarketClient() as client:
        while True:
            markets = await client.get_markets(active_only=True, limit=limit, offset=offset)
            if not markets:
                break

            for market in markets:
                polymarket_id = market.get("conditionId") or market.get("condition_id")
                if not polymarket_id:
                    logger.warning("Skipping market with missing conditionId")
                    continue

                question = market.get("question") or "Unknown question"
                description = market.get("description")
                end_date = _parse_end_date(market.get("endDate"))
                is_neg_risk = bool(market.get("negRisk", market.get("neg_risk", False)))
                is_active = _is_active_market(market)

                stmt = (
                    pg_insert(Market)
                    .values(
                        polymarket_id=polymarket_id,
                        question=question,
                        description=description,
                        end_date=end_date,
                        is_neg_risk=is_neg_risk,
                        is_active=is_active,
                        raw_json=market,
                    )
                    .on_conflict_do_update(
                        index_elements=[Market.polymarket_id],
                        set_={
                            "question": question,
                            "description": description,
                            "end_date": end_date,
                            "is_neg_risk": is_neg_risk,
                            "is_active": is_active,
                            "raw_json": market,
                        },
                    )
                    .returning(Market.id)
                )

                async with async_session_factory() as session:
                    try:
                        result = await session.execute(stmt)
                        market_db_id = result.scalar_one()
                        await session.commit()
                    except Exception:
                        logger.exception("Failed syncing market %s", polymarket_id)
                        raise

                await sync_conditions_for_market(market, market_db_id)
                total_synced += 1

            offset += limit

    logger.info("Synced %s markets", total_synced)
    return total_synced


async def _main() -> None:
    setup_logging()
    await sync_markets()


if __name__ == "__main__":
    asyncio.run(_main())
