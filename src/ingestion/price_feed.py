"""WebSocket price feed service for real-time Polymarket prices."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from decimal import Decimal
from typing import Dict, List, Optional, Set
from uuid import UUID

import websockets
from sqlalchemy import select
from websockets.exceptions import ConnectionClosed, WebSocketException

from config.settings import settings
from src.db.models import Condition, Price
from src.db.session import async_session_factory
from src.utils.logging import get_logger, setup_logging

logger = get_logger(__name__)

# WebSocket URL for Polymarket price subscriptions
WS_URL = "wss://ws-subscriptions-clob.polymarket.com/ws/market"


class PriceFeed:
    """WebSocket price feed that receives real-time prices and saves to database."""

    def __init__(
        self,
        max_reconnect_attempts: int = 10,
        initial_backoff: float = 1.0,
        max_backoff: float = 60.0,
        max_conditions: int = 0,
    ):
        """
        Initialize the price feed.

        Args:
            max_reconnect_attempts: Maximum number of reconnection attempts (0 = infinite)
            initial_backoff: Initial backoff delay in seconds
            max_backoff: Maximum backoff delay in seconds
            max_conditions: Maximum number of conditions to subscribe to (0 = all)
        """
        self.max_reconnect_attempts = max_reconnect_attempts
        self.initial_backoff = initial_backoff
        self.max_backoff = max_backoff
        self.max_conditions = max_conditions

        self._running = False
        self._ws: Optional[websockets.WebSocketClientProtocol] = None
        self._reconnect_attempts = 0

        # Token ID -> Condition mapping
        # Maps token_id to (condition_id, is_yes_token)
        self._token_map: Dict[str, tuple[UUID, bool]] = {}

        # Current prices by condition_id
        # {condition_id: {"yes_price": Decimal, "no_price": Decimal, ...}}
        self._prices: Dict[UUID, Dict[str, Optional[Decimal]]] = {}

    async def _load_conditions(self) -> List[Condition]:
        """Load conditions from the database."""
        async with async_session_factory() as session:
            query = select(Condition)
            if self.max_conditions > 0:
                query = query.limit(self.max_conditions)
            result = await session.execute(query)
            conditions = result.scalars().all()
            return list(conditions)

    def _build_token_map(self, conditions: List[Condition]) -> Set[str]:
        """
        Build mapping from token IDs to conditions.

        Returns:
            Set of all token IDs to subscribe to
        """
        self._token_map.clear()
        self._prices.clear()
        token_ids: Set[str] = set()

        for condition in conditions:
            cond_id = condition.id

            # Initialize price tracking for this condition
            self._prices[cond_id] = {
                "yes_price": None,
                "no_price": None,
                "yes_bid": None,
                "yes_ask": None,
                "no_bid": None,
                "no_ask": None,
            }

            # Map YES token
            if condition.token_id_yes:
                self._token_map[condition.token_id_yes] = (cond_id, True)
                token_ids.add(condition.token_id_yes)

            # Map NO token
            if condition.token_id_no:
                self._token_map[condition.token_id_no] = (cond_id, False)
                token_ids.add(condition.token_id_no)

        return token_ids

    async def _subscribe(self, token_ids: Set[str]) -> None:
        """Send subscription message for token IDs."""
        if not self._ws or not token_ids:
            return

        # Convert to list for JSON serialization
        token_list = list(token_ids)

        # Send all token IDs in a single subscription message
        # The Polymarket WebSocket API only accepts ONE subscription per connection
        # Sending multiple subscription messages will trigger "INVALID OPERATION" errors
        subscribe_msg = {"type": "MARKET", "assets_ids": token_list}

        try:
            await self._ws.send(json.dumps(subscribe_msg))
            logger.info(f"Subscribed to {len(token_list)} tokens")
        except WebSocketException as e:
            logger.error(f"Failed to subscribe: {e}")
            raise

    def _parse_price_message(self, data: dict) -> None:
        """
        Parse and store price data from WebSocket message.

        The message format varies, so we adapt to different formats.
        Common format from price_changes:
        - {"asset_id": "...", "price": "0.5", "best_bid": "0.49", "best_ask": "0.51", ...}
        """
        # Try to extract asset/token ID
        asset_id = data.get("asset_id") or data.get("token_id") or data.get("market")
        if not asset_id:
            return

        # Look up condition for this token
        if asset_id not in self._token_map:
            return

        condition_id, is_yes = self._token_map[asset_id]

        # Extract price - try various field names
        # Use best_bid/best_ask midpoint as price if direct price not available
        price_str = data.get("price")
        best_bid_str = data.get("best_bid")
        best_ask_str = data.get("best_ask")

        # Calculate midpoint from bid/ask if available
        if price_str is None and best_bid_str and best_ask_str:
            try:
                bid = Decimal(str(best_bid_str))
                ask = Decimal(str(best_ask_str))
                price_str = str((bid + ask) / 2)
            except (ValueError, TypeError):
                pass

        if price_str is not None:
            try:
                price = Decimal(str(price_str))
                if is_yes:
                    self._prices[condition_id]["yes_price"] = price
                else:
                    self._prices[condition_id]["no_price"] = price
            except (ValueError, TypeError):
                pass

        # Extract bid/ask if available
        if best_bid_str is not None:
            try:
                bid = Decimal(str(best_bid_str))
                if is_yes:
                    self._prices[condition_id]["yes_bid"] = bid
                else:
                    self._prices[condition_id]["no_bid"] = bid
            except (ValueError, TypeError):
                pass

        if best_ask_str is not None:
            try:
                ask = Decimal(str(best_ask_str))
                if is_yes:
                    self._prices[condition_id]["yes_ask"] = ask
                else:
                    self._prices[condition_id]["no_ask"] = ask
            except (ValueError, TypeError):
                pass

    async def _save_price(self, condition_id: UUID) -> None:
        """Save current price snapshot to database."""
        price_data = self._prices.get(condition_id)
        if not price_data:
            return

        yes_price = price_data.get("yes_price")
        no_price = price_data.get("no_price")

        # Need at least one price to save
        if yes_price is None and no_price is None:
            return

        # Calculate sum_price
        sum_price = None
        if yes_price is not None and no_price is not None:
            sum_price = yes_price + no_price

        # Calculate spread from bid/ask
        spread = None
        yes_bid = price_data.get("yes_bid")
        yes_ask = price_data.get("yes_ask")
        if yes_bid is not None and yes_ask is not None:
            spread = yes_ask - yes_bid

        now = datetime.now(timezone.utc)

        price_record = Price(
            time=now,
            condition_id=condition_id,
            yes_price=yes_price,
            no_price=no_price,
            yes_bid=price_data.get("yes_bid"),
            yes_ask=price_data.get("yes_ask"),
            no_bid=price_data.get("no_bid"),
            no_ask=price_data.get("no_ask"),
            spread=spread,
            sum_price=sum_price,
        )

        async with async_session_factory() as session:
            try:
                session.add(price_record)
                await session.commit()
                logger.debug(
                    f"Saved price for {condition_id}: yes={yes_price}, no={no_price}, sum={sum_price}"
                )
            except Exception as e:
                logger.error(f"Failed to save price: {e}")
                await session.rollback()

    async def _handle_message(self, message: str) -> None:
        """Handle incoming WebSocket message."""
        try:
            data = json.loads(message)
        except json.JSONDecodeError:
            logger.warning(f"Invalid JSON message: {message[:100]}")
            return

        # Handle array of updates first
        if isinstance(data, list):
            for item in data:
                if isinstance(item, dict):
                    await self._process_price_item(item)
            return

        # Must be a dict at this point
        if not isinstance(data, dict):
            return

        # Handle different message types
        msg_type = data.get("type", "")

        if msg_type == "ping":
            # Respond to ping
            if self._ws:
                await self._ws.send(json.dumps({"type": "pong"}))
            return

        if msg_type == "error":
            logger.error(f"WebSocket error: {data.get('message', data)}")
            return

        if msg_type in ("subscribed", "unsubscribed", "connected"):
            logger.debug(f"WebSocket {msg_type}")
            return

        # Try to parse as price message
        await self._process_price_item(data)

    async def _process_price_item(self, data: dict) -> None:
        """Process a single price update item."""
        # Handle price_changes array format
        price_changes = data.get("price_changes", [])
        if price_changes:
            updated_conditions: Set[UUID] = set()
            for change in price_changes:
                if isinstance(change, dict):
                    self._parse_price_message(change)
                    asset_id = change.get("asset_id") or change.get("token_id")
                    if asset_id and asset_id in self._token_map:
                        condition_id, _ = self._token_map[asset_id]
                        updated_conditions.add(condition_id)
            # Save all updated conditions
            for condition_id in updated_conditions:
                await self._save_price(condition_id)
            return

        # Handle direct price message
        self._parse_price_message(data)
        asset_id = data.get("asset_id") or data.get("token_id") or data.get("market")
        if asset_id and asset_id in self._token_map:
            condition_id, _ = self._token_map[asset_id]
            await self._save_price(condition_id)

    async def _run_connection(self, token_ids: Set[str]) -> None:
        """Run a single WebSocket connection until disconnect."""
        logger.info(f"Connecting to {WS_URL}")

        try:
            async with websockets.connect(
                WS_URL,
                ping_interval=30,
                ping_timeout=10,
                close_timeout=5,
            ) as ws:
                self._ws = ws
                self._reconnect_attempts = 0
                logger.info("Connected to Polymarket WebSocket")

                # Subscribe to tokens
                await self._subscribe(token_ids)

                # Listen for messages
                async for message in ws:
                    if not self._running:
                        break
                    await self._handle_message(message)

        except ConnectionClosed as e:
            logger.warning(f"WebSocket connection closed: {e}")
        except WebSocketException as e:
            logger.error(f"WebSocket error: {e}")
        except Exception as e:
            logger.error(f"Unexpected error: {e}")
        finally:
            self._ws = None

    async def start(self) -> None:
        """Start the price feed with automatic reconnection."""
        self._running = True
        logger.info("Starting price feed...")

        # Load conditions from database
        conditions = await self._load_conditions()
        if not conditions:
            logger.warning("No conditions found in database. Nothing to subscribe to.")
            return

        logger.info(f"Loaded {len(conditions)} conditions from database")

        # Build token map
        token_ids = self._build_token_map(conditions)
        logger.info(f"Prepared {len(token_ids)} token IDs for subscription")

        # Main reconnection loop
        while self._running:
            try:
                await self._run_connection(token_ids)

                if not self._running:
                    break

                # Connection lost, attempt reconnection
                self._reconnect_attempts += 1

                if (
                    self.max_reconnect_attempts > 0
                    and self._reconnect_attempts >= self.max_reconnect_attempts
                ):
                    logger.error(
                        f"Max reconnection attempts ({self.max_reconnect_attempts}) reached"
                    )
                    break

                # Exponential backoff
                backoff = min(
                    self.initial_backoff * (2 ** (self._reconnect_attempts - 1)),
                    self.max_backoff,
                )
                logger.info(
                    f"Reconnecting in {backoff:.1f}s (attempt {self._reconnect_attempts})"
                )
                await asyncio.sleep(backoff)

            except asyncio.CancelledError:
                logger.info("Price feed cancelled")
                break
            except Exception as e:
                logger.error(f"Error in price feed: {e}")
                await asyncio.sleep(self.initial_backoff)

        logger.info("Price feed stopped")

    async def stop(self) -> None:
        """Stop the price feed."""
        logger.info("Stopping price feed...")
        self._running = False

        if self._ws:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None


async def main() -> None:
    """Main entry point for the price feed service."""
    import argparse

    parser = argparse.ArgumentParser(description="Polymarket Price Feed Service")
    parser.add_argument(
        "--max-conditions",
        type=int,
        default=0,
        help="Maximum number of conditions to subscribe to (0 = all)",
    )
    args = parser.parse_args()

    setup_logging()
    logger.info("Polymarket Price Feed Service")

    feed = PriceFeed(max_conditions=args.max_conditions)

    # Handle graceful shutdown
    loop = asyncio.get_event_loop()

    def signal_handler() -> None:
        logger.info("Shutdown signal received")
        asyncio.create_task(feed.stop())

    try:
        import signal

        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, signal_handler)
    except (NotImplementedError, ValueError):
        # Signal handlers not supported on Windows or in some environments
        pass

    try:
        await feed.start()
    except KeyboardInterrupt:
        await feed.stop()


if __name__ == "__main__":
    asyncio.run(main())
