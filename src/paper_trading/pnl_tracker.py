"""P&L tracker for paper trading."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import PaperBalance
from src.db.session import async_session_factory
from src.paper_trading.position_manager import PositionManager


class PnLTracker:
    """Tracks paper trading P&L snapshots."""

    def __init__(self, position_manager: PositionManager, session: Optional[AsyncSession] = None):
        self._position_manager = position_manager
        self._session = session

    async def _get_session(self) -> AsyncSession:
        if self._session is not None:
            return self._session
        return async_session_factory()

    async def record_snapshot(self) -> None:
        """Record a balance snapshot in the database."""
        balance = await self._position_manager.get_balance()
        open_positions_value = await self._position_manager.get_open_positions_value()
        realized_pnl = await self._position_manager.get_realized_pnl()
        unrealized_pnl = await self._position_manager.get_unrealized_pnl()

        snapshot = PaperBalance(
            time=datetime.now(timezone.utc),
            balance=balance,
            open_positions_value=open_positions_value,
            realized_pnl=realized_pnl,
            unrealized_pnl=unrealized_pnl,
        )

        own_session = self._session is None
        session = await self._get_session()
        try:
            session.add(snapshot)
            await session.commit()
        finally:
            if own_session:
                await session.close()

    async def run(self, interval_seconds: int = 60) -> None:
        """Continuously record snapshots at the given interval."""
        try:
            while True:
                await self.record_snapshot()
                await asyncio.sleep(interval_seconds)
        except asyncio.CancelledError:
            pass

    async def get_total_pnl(self) -> Decimal:
        """Return total P&L (realized + unrealized)."""
        realized = await self._position_manager.get_realized_pnl()
        unrealized = await self._position_manager.get_unrealized_pnl()
        return realized + unrealized

    async def get_daily_pnl(self) -> Decimal:
        """Return P&L change since start of UTC day based on snapshots."""
        start_of_day = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)

        own_session = self._session is None
        session = await self._get_session()
        try:
            latest_result = await session.execute(
                select(PaperBalance).order_by(PaperBalance.time.desc()).limit(1)
            )
            latest = latest_result.scalar_one_or_none()
            if latest is None:
                return Decimal("0")

            day_start_result = await session.execute(
                select(PaperBalance)
                .where(PaperBalance.time >= start_of_day)
                .order_by(PaperBalance.time.asc())
                .limit(1)
            )
            day_start = day_start_result.scalar_one_or_none()
            if day_start is None:
                return Decimal("0")

            latest_total = Decimal(str(latest.realized_pnl or 0)) + Decimal(
                str(latest.unrealized_pnl or 0)
            )
            start_total = Decimal(str(day_start.realized_pnl or 0)) + Decimal(
                str(day_start.unrealized_pnl or 0)
            )
            return latest_total - start_total
        finally:
            if own_session:
                await session.close()


async def _main() -> None:
    pm = PositionManager()
    tracker = PnLTracker(position_manager=pm)
    await tracker.run()


if __name__ == "__main__":
    asyncio.run(_main())
