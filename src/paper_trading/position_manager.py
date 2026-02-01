"""Position manager for paper trading."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from decimal import Decimal
from typing import Iterable, List, Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import PaperTrade, Price
from src.db.session import async_session_factory


class PositionManager:
    """Manage paper trading positions and balances."""

    def __init__(self, initial_balance: Decimal = Decimal("10000"), session: Optional[AsyncSession] = None):
        self._initial_balance = Decimal(str(initial_balance))
        self._session = session

    @property
    def initial_balance(self) -> Decimal:
        return self._initial_balance

    async def _get_session(self) -> AsyncSession:
        if self._session is not None:
            return self._session
        return async_session_factory()

    @staticmethod
    def _to_decimal(value) -> Decimal:
        if isinstance(value, Decimal):
            return value
        return Decimal(str(value))

    @staticmethod
    def _normalize_position(position: dict) -> dict:
        """Normalize a position dict to JSON-serializable types."""
        return {
            "condition_id": str(position["condition_id"]),
            "side": str(position["side"]).upper(),
            "action": str(position["action"]).upper(),
            "size": str(Decimal(str(position["size"]))),
            "price": str(Decimal(str(position["price"]))),
        }

    async def open_position(self, opportunity_id: UUID, fills: Iterable[dict]) -> PaperTrade:
        """Open a paper trade for the given fills and return the PaperTrade record."""
        positions = [self._normalize_position(fill) for fill in fills]

        total_cost = Decimal("0")
        for position in positions:
            size = Decimal(position["size"])
            price = Decimal(position["price"])
            action = position["action"].upper()
            if action == "BUY":
                total_cost += size * price
            elif action == "SELL":
                total_cost -= size * price
            else:
                raise ValueError(f"Invalid action: {action}")

        trade = PaperTrade(
            opportunity_id=opportunity_id,
            created_at=datetime.now(timezone.utc),
            positions=positions,
            total_cost=total_cost,
            status="open",
        )

        own_session = self._session is None
        session = await self._get_session()
        try:
            session.add(trade)
            await session.commit()
            await session.refresh(trade)
            return trade
        finally:
            if own_session:
                await session.close()

    async def close_position(self, trade_id: UUID, resolved_price: Decimal) -> PaperTrade:
        """Close a paper trade and update realized P&L."""
        resolved_price = self._to_decimal(resolved_price)

        own_session = self._session is None
        session = await self._get_session()
        try:
            result = await session.execute(
                select(PaperTrade).where(PaperTrade.id == trade_id)
            )
            trade = result.scalar_one_or_none()
            if trade is None:
                raise ValueError(f"PaperTrade not found: {trade_id}")
            if trade.status == "closed":
                return trade

            total_payout = Decimal("0")
            for position in trade.positions:
                size = Decimal(str(position["size"]))
                side = str(position["side"]).upper()
                action = str(position["action"]).upper()

                payout_price = resolved_price if side == "YES" else Decimal("1") - resolved_price
                payout = size * payout_price
                if action == "BUY":
                    total_payout += payout
                elif action == "SELL":
                    total_payout -= payout
                else:
                    raise ValueError(f"Invalid action: {action}")

            total_cost = self._to_decimal(trade.total_cost or Decimal("0"))
            actual_profit = total_payout - total_cost

            trade.actual_payout = total_payout
            trade.actual_profit = actual_profit
            trade.resolved_at = datetime.now(timezone.utc)
            trade.status = "closed"

            await session.commit()
            await session.refresh(trade)
            return trade
        finally:
            if own_session:
                await session.close()

    async def get_open_positions(self) -> List[PaperTrade]:
        """Return all open paper trades."""
        own_session = self._session is None
        session = await self._get_session()
        try:
            result = await session.execute(
                select(PaperTrade).where(PaperTrade.status == "open")
            )
            return list(result.scalars().all())
        finally:
            if own_session:
                await session.close()

    async def get_balance(self) -> Decimal:
        """Return current cash balance based on recorded trades."""
        own_session = self._session is None
        session = await self._get_session()
        try:
            result = await session.execute(select(PaperTrade))
            trades = result.scalars().all()
            total_cost = Decimal("0")
            total_payout = Decimal("0")
            for trade in trades:
                total_cost += self._to_decimal(trade.total_cost or Decimal("0"))
                if trade.status == "closed":
                    total_payout += self._to_decimal(trade.actual_payout or Decimal("0"))
            return self._initial_balance - total_cost + total_payout
        finally:
            if own_session:
                await session.close()

    async def get_realized_pnl(self) -> Decimal:
        """Return total realized P&L from closed trades."""
        own_session = self._session is None
        session = await self._get_session()
        try:
            result = await session.execute(
                select(PaperTrade).where(PaperTrade.status == "closed")
            )
            realized = Decimal("0")
            for trade in result.scalars().all():
                realized += self._to_decimal(trade.actual_profit or Decimal("0"))
            return realized
        finally:
            if own_session:
                await session.close()

    async def get_open_positions_value(self) -> Decimal:
        """Return mark-to-market value of open positions."""
        own_session = self._session is None
        session = await self._get_session()
        try:
            open_trades_result = await session.execute(
                select(PaperTrade).where(PaperTrade.status == "open")
            )
            open_trades = open_trades_result.scalars().all()
            value = Decimal("0")
            for trade in open_trades:
                for position in trade.positions:
                    size = Decimal(str(position["size"]))
                    side = str(position["side"]).upper()
                    action = str(position["action"]).upper()
                    condition_id = UUID(str(position["condition_id"]))

                    current_price = await self._get_latest_price(session, condition_id, side)
                    if current_price is None:
                        current_price = Decimal(str(position["price"]))
                    position_value = current_price * size
                    if action == "BUY":
                        value += position_value
                    elif action == "SELL":
                        value -= position_value
                    else:
                        raise ValueError(f"Invalid action: {action}")
            return value
        finally:
            if own_session:
                await session.close()

    async def get_unrealized_pnl(self) -> Decimal:
        """Return unrealized P&L from open trades."""
        own_session = self._session is None
        session = await self._get_session()
        try:
            open_trades_result = await session.execute(
                select(PaperTrade).where(PaperTrade.status == "open")
            )
            open_trades = open_trades_result.scalars().all()
            unrealized = Decimal("0")
            for trade in open_trades:
                for position in trade.positions:
                    size = Decimal(str(position["size"]))
                    entry_price = Decimal(str(position["price"]))
                    side = str(position["side"]).upper()
                    action = str(position["action"]).upper()
                    condition_id = UUID(str(position["condition_id"]))

                    current_price = await self._get_latest_price(session, condition_id, side)
                    if current_price is None:
                        current_price = entry_price
                    if action == "BUY":
                        unrealized += (current_price - entry_price) * size
                    elif action == "SELL":
                        unrealized += (entry_price - current_price) * size
                    else:
                        raise ValueError(f"Invalid action: {action}")
            return unrealized
        finally:
            if own_session:
                await session.close()

    async def _get_latest_price(
        self, session: AsyncSession, condition_id: UUID, side: str
    ) -> Optional[Decimal]:
        """Fetch the latest price for the given condition and side."""
        result = await session.execute(
            select(Price)
            .where(Price.condition_id == condition_id)
            .order_by(Price.time.desc())
            .limit(1)
        )
        price_snapshot = result.scalar_one_or_none()
        if price_snapshot is None:
            return None

        side = side.upper()
        if side == "YES":
            return self._to_decimal(price_snapshot.yes_price) if price_snapshot.yes_price is not None else None
        if side == "NO":
            return self._to_decimal(price_snapshot.no_price) if price_snapshot.no_price is not None else None
        raise ValueError(f"Invalid side: {side}")


async def _main() -> None:
    pm = PositionManager()
    balance = await pm.get_balance()
    print(f"Current balance: {balance}")


if __name__ == "__main__":
    asyncio.run(_main())
