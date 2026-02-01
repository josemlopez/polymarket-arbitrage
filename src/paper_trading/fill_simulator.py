"""Fill simulator that walks the orderbook to calculate VWAP and slippage."""

from decimal import Decimal
from typing import List, NamedTuple, Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Condition, OrderbookSnapshot
from src.db.session import async_session_factory


class Fill(NamedTuple):
    """A single fill at a price level."""

    price: Decimal
    size: Decimal


class FillResult(NamedTuple):
    """Result of a simulated fill."""

    vwap: Decimal  # Volume-weighted average price
    total_cost: Decimal  # Total cost of the fill
    slippage: Decimal  # Slippage as a fraction: (vwap - best_price) / best_price
    fills: List[Fill]  # List of fills at each price level
    is_complete: bool  # Whether the full amount was filled
    unfilled: Decimal  # Amount that could not be filled


class FillSimulator:
    """Simulates order fills by walking the orderbook."""

    def __init__(self, session: Optional[AsyncSession] = None):
        """Initialize the fill simulator.

        Args:
            session: Optional async session. If not provided, creates one per operation.
        """
        self._session = session

    async def _get_session(self) -> AsyncSession:
        """Get or create an async session."""
        if self._session is not None:
            return self._session
        return async_session_factory()

    async def _get_latest_orderbook(
        self, session: AsyncSession, condition_id: UUID, side: str
    ) -> Optional[OrderbookSnapshot]:
        """Get the latest orderbook snapshot for a condition and side.

        Args:
            session: Database session
            condition_id: The condition UUID
            side: 'YES' or 'NO'

        Returns:
            The latest OrderbookSnapshot or None if not found
        """
        query = (
            select(OrderbookSnapshot)
            .where(OrderbookSnapshot.condition_id == condition_id)
            .where(OrderbookSnapshot.side == side)
            .order_by(OrderbookSnapshot.captured_at.desc())
            .limit(1)
        )
        result = await session.execute(query)
        return result.scalar_one_or_none()

    def _walk_orderbook(
        self, levels: List[dict], amount: Decimal, is_buy: bool
    ) -> FillResult:
        """Walk the orderbook levels to simulate a fill.

        Args:
            levels: List of price levels [{price: str, size: str}, ...]
            amount: Amount to fill
            is_buy: True if buying (consume asks low-to-high), False if selling (consume bids high-to-low)

        Returns:
            FillResult with VWAP, slippage, and fill details
        """
        if not levels:
            return FillResult(
                vwap=Decimal("0"),
                total_cost=Decimal("0"),
                slippage=Decimal("0"),
                fills=[],
                is_complete=False,
                unfilled=amount,
            )

        # Sort levels: for buying, ascending by price; for selling, descending by price
        sorted_levels = sorted(
            levels,
            key=lambda x: Decimal(str(x["price"])),
            reverse=not is_buy,  # Descending for sells (want highest bid first)
        )

        best_price = Decimal(str(sorted_levels[0]["price"]))
        remaining = amount
        total_cost = Decimal("0")
        fills: List[Fill] = []

        for level in sorted_levels:
            if remaining <= 0:
                break

            price = Decimal(str(level["price"]))
            size = Decimal(str(level["size"]))

            fill_size = min(remaining, size)
            fill_cost = fill_size * price

            fills.append(Fill(price=price, size=fill_size))
            total_cost += fill_cost
            remaining -= fill_size

        filled_amount = amount - remaining
        is_complete = remaining <= 0

        if filled_amount > 0:
            vwap = total_cost / filled_amount
            slippage = (vwap - best_price) / best_price if best_price > 0 else Decimal("0")
        else:
            vwap = Decimal("0")
            slippage = Decimal("0")

        return FillResult(
            vwap=vwap,
            total_cost=total_cost,
            slippage=slippage,
            fills=fills,
            is_complete=is_complete,
            unfilled=max(Decimal("0"), remaining),
        )

    async def simulate_fill(
        self,
        condition_id: UUID,
        side: str,
        action: str,
        amount: float,
    ) -> FillResult:
        """Simulate filling an order by walking the orderbook.

        Args:
            condition_id: The condition UUID
            side: 'YES' or 'NO' - which token to trade
            action: 'BUY' or 'SELL'
            amount: Amount of tokens to trade

        Returns:
            FillResult with VWAP, slippage, and fill details

        Logic:
            - BUY YES -> consume asks from YES orderbook
            - SELL YES -> consume bids from YES orderbook
            - BUY NO -> consume asks from NO orderbook
            - SELL NO -> consume bids from NO orderbook
        """
        side = side.upper()
        action = action.upper()
        amount_decimal = Decimal(str(amount))

        if side not in ("YES", "NO"):
            raise ValueError(f"Invalid side: {side}. Must be 'YES' or 'NO'")
        if action not in ("BUY", "SELL"):
            raise ValueError(f"Invalid action: {action}. Must be 'BUY' or 'SELL'")

        # Determine if we need our own session
        own_session = self._session is None
        session = await self._get_session()

        try:
            orderbook = await self._get_latest_orderbook(session, condition_id, side)

            if orderbook is None:
                return FillResult(
                    vwap=Decimal("0"),
                    total_cost=Decimal("0"),
                    slippage=Decimal("0"),
                    fills=[],
                    is_complete=False,
                    unfilled=amount_decimal,
                )

            # Determine which side of the book to consume
            is_buy = action == "BUY"
            levels = orderbook.asks if is_buy else orderbook.bids

            # Handle case where levels is None or empty
            if not levels:
                return FillResult(
                    vwap=Decimal("0"),
                    total_cost=Decimal("0"),
                    slippage=Decimal("0"),
                    fills=[],
                    is_complete=False,
                    unfilled=amount_decimal,
                )

            return self._walk_orderbook(levels, amount_decimal, is_buy)
        finally:
            if own_session:
                await session.close()

    async def simulate_fill_for_first_condition(
        self,
        side: str,
        action: str,
        amount: float,
    ) -> Optional[FillResult]:
        """Simulate fill for the first condition that has an orderbook.

        This is a convenience method for testing.

        Args:
            side: 'YES' or 'NO'
            action: 'BUY' or 'SELL'
            amount: Amount to fill

        Returns:
            FillResult or None if no conditions with orderbooks exist
        """
        async with async_session_factory() as session:
            # Find any condition with an orderbook
            query = (
                select(OrderbookSnapshot.condition_id)
                .where(OrderbookSnapshot.side == side.upper())
                .order_by(OrderbookSnapshot.captured_at.desc())
                .limit(1)
            )
            result = await session.execute(query)
            condition_id = result.scalar_one_or_none()

            if condition_id is None:
                print(f"No orderbook found for side={side}")
                return None

            print(f"Using condition_id: {condition_id}")

            # Use the same session for the simulation
            self._session = session
            try:
                return await self.simulate_fill(
                    condition_id=condition_id,
                    side=side,
                    action=action,
                    amount=amount,
                )
            finally:
                self._session = None
