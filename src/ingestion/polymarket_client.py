"""Async wrapper for Polymarket API with retry, rate limiting, and logging."""

import asyncio
import json
import time
from typing import List, Optional, Union

import httpx

from config.settings import settings
from src.utils.logging import get_logger

logger = get_logger(__name__)


class PolymarketAPIError(Exception):
    """Base exception for Polymarket API errors."""

    def __init__(self, message: str, status_code: Optional[int] = None):
        super().__init__(message)
        self.status_code = status_code


class RateLimitError(PolymarketAPIError):
    """Exception raised when rate limit is exceeded."""

    def __init__(self, message: str = "Rate limit exceeded"):
        super().__init__(message, status_code=429)


class PolymarketClient:
    """Async wrapper for Polymarket API with retry, rate limiting, and logging."""

    # HTTP status codes that should trigger a retry
    RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}

    def __init__(
        self,
        api_url: Optional[str] = None,
        clob_url: Optional[str] = None,
        max_retries: int = 3,
        rate_limit: float = 10.0,
    ):
        """
        Initialize the Polymarket client.

        Args:
            api_url: Gamma API URL (default from settings)
            clob_url: CLOB API URL (default from settings)
            max_retries: Number of retry attempts
            rate_limit: Max requests per second
        """
        self.api_url = api_url or settings.polymarket_api_url
        self.clob_url = clob_url or settings.polymarket_clob_url
        self.max_retries = max_retries
        self.rate_limit = rate_limit

        # Rate limiting: semaphore to limit concurrent requests
        self._semaphore = asyncio.Semaphore(int(rate_limit))
        # Track request timestamps for rate limiting
        self._request_times: List[float] = []
        self._rate_lock = asyncio.Lock()

        # HTTP client (created lazily)
        self._client: Optional[httpx.AsyncClient] = None

    async def _get_client(self) -> httpx.AsyncClient:
        """Get or create the HTTP client."""
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(30.0),
                headers={
                    "Accept": "application/json",
                    "User-Agent": "PolymarketClient/1.0",
                },
            )
        return self._client

    async def close(self) -> None:
        """Close the HTTP client."""
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    async def __aenter__(self) -> "PolymarketClient":
        """Async context manager entry."""
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        """Async context manager exit."""
        await self.close()

    async def _wait_for_rate_limit(self) -> None:
        """Wait if necessary to respect rate limit."""
        async with self._rate_lock:
            now = time.monotonic()
            # Remove timestamps older than 1 second
            self._request_times = [t for t in self._request_times if now - t < 1.0]

            if len(self._request_times) >= self.rate_limit:
                # Wait until the oldest request is more than 1 second old
                oldest = self._request_times[0]
                wait_time = 1.0 - (now - oldest)
                if wait_time > 0:
                    logger.debug(f"Rate limit: waiting {wait_time:.3f}s")
                    await asyncio.sleep(wait_time)
                    # Recompute now after sleep
                    now = time.monotonic()
                    self._request_times = [t for t in self._request_times if now - t < 1.0]

            self._request_times.append(now)

    async def _request(
        self,
        method: str,
        url: str,
        params: Optional[dict] = None,
    ) -> dict:
        """
        Make an HTTP request with retry logic and rate limiting.

        Args:
            method: HTTP method (GET, POST, etc.)
            url: Full URL to request
            params: Query parameters

        Returns:
            Parsed JSON response

        Raises:
            PolymarketAPIError: On API errors after retries exhausted
            RateLimitError: When rate limited and retries exhausted
        """
        client = await self._get_client()
        last_exception: Optional[Exception] = None

        for attempt in range(self.max_retries + 1):
            await self._wait_for_rate_limit()

            start_time = time.monotonic()
            try:
                async with self._semaphore:
                    response = await client.request(method, url, params=params)
                    duration = time.monotonic() - start_time

                    logger.info(
                        f"{method} {url} - Status: {response.status_code} - Duration: {duration:.3f}s"
                    )

                    if response.status_code == 429:
                        if attempt < self.max_retries:
                            wait_time = 2**attempt  # Exponential backoff: 1, 2, 4
                            logger.warning(
                                f"Rate limited (429). Retrying in {wait_time}s (attempt {attempt + 1}/{self.max_retries})"
                            )
                            await asyncio.sleep(wait_time)
                            continue
                        raise RateLimitError()

                    if response.status_code in self.RETRYABLE_STATUS_CODES:
                        if attempt < self.max_retries:
                            wait_time = 2**attempt
                            logger.warning(
                                f"Retryable error ({response.status_code}). Retrying in {wait_time}s (attempt {attempt + 1}/{self.max_retries})"
                            )
                            await asyncio.sleep(wait_time)
                            continue
                        raise PolymarketAPIError(
                            f"Request failed with status {response.status_code}",
                            status_code=response.status_code,
                        )

                    response.raise_for_status()
                    return response.json()

            except httpx.TimeoutException as e:
                duration = time.monotonic() - start_time
                logger.warning(
                    f"{method} {url} - Timeout after {duration:.3f}s (attempt {attempt + 1}/{self.max_retries + 1})"
                )
                last_exception = e
                if attempt < self.max_retries:
                    wait_time = 2**attempt
                    await asyncio.sleep(wait_time)
                    continue

            except httpx.HTTPStatusError as e:
                logger.error(f"{method} {url} - HTTP error: {e}")
                raise PolymarketAPIError(str(e), status_code=e.response.status_code)

            except httpx.RequestError as e:
                logger.error(f"{method} {url} - Request error: {e}")
                last_exception = e
                if attempt < self.max_retries:
                    wait_time = 2**attempt
                    await asyncio.sleep(wait_time)
                    continue

        # All retries exhausted
        raise PolymarketAPIError(
            f"Request failed after {self.max_retries + 1} attempts: {last_exception}"
        )

    @staticmethod
    def parse_token_ids(market: dict) -> List[str]:
        """
        Parse token IDs from a market dict.

        The Gamma API returns clobTokenIds as a JSON string.

        Args:
            market: Market dict from the API

        Returns:
            List of token ID strings
        """
        clob_token_ids = market.get("clobTokenIds", "")
        if not clob_token_ids:
            return []

        if isinstance(clob_token_ids, list):
            return clob_token_ids

        try:
            return json.loads(clob_token_ids)
        except (json.JSONDecodeError, TypeError):
            return []

    async def get_markets(
        self,
        active_only: bool = True,
        limit: int = 100,
        offset: int = 0,
    ) -> List[dict]:
        """
        Fetch markets from Gamma API.

        Endpoint: GET /markets

        Args:
            active_only: Filter to only active (non-closed) markets
            limit: Maximum number of markets to return
            offset: Offset for pagination

        Returns:
            List of market dicts with fields: conditionId, question, clobTokenIds, etc.
            Use parse_token_ids() to extract token IDs from a market.
        """
        params: dict[str, Union[str, int]] = {
            "limit": limit,
            "offset": offset,
        }
        if active_only:
            # Use closed=false for more reliable filtering of active markets
            params["closed"] = "false"

        url = f"{self.api_url}/markets"
        result = await self._request("GET", url, params=params)

        # The API returns a list directly
        if isinstance(result, list):
            return result
        # Or it might return a dict with data key
        return result.get("data", result.get("markets", []))

    async def get_market(self, condition_id: str) -> dict:
        """
        Fetch single market by condition_id.

        Endpoint: GET /markets/{condition_id}

        Args:
            condition_id: The unique identifier for the market

        Returns:
            Market dict with all fields
        """
        url = f"{self.api_url}/markets/{condition_id}"
        return await self._request("GET", url)

    async def get_orderbook(self, token_id: str) -> dict:
        """
        Fetch orderbook for a token from CLOB API.

        Endpoint: GET /book?token_id={token_id}

        Args:
            token_id: The token identifier

        Returns:
            Dict with bids and asks: {bids: [{price, size}, ...], asks: [{price, size}, ...]}
        """
        url = f"{self.clob_url}/book"
        params = {"token_id": token_id}
        return await self._request("GET", url, params=params)

    async def get_price(self, token_id: str, side: str = "buy") -> dict:
        """
        Fetch current price for a token.

        Endpoint: GET /price?token_id={token_id}&side={side}

        Args:
            token_id: The token identifier
            side: Order side - 'buy' or 'sell' (default: 'buy')

        Returns:
            Dict with price info: {price}
        """
        url = f"{self.clob_url}/price"
        params = {"token_id": token_id, "side": side}
        return await self._request("GET", url, params=params)

    async def get_midpoint(self, token_id: str) -> dict:
        """
        Fetch midpoint price for a token.

        Endpoint: GET /midpoint?token_id={token_id}

        Args:
            token_id: The token identifier

        Returns:
            Dict with midpoint price: {mid}
        """
        url = f"{self.clob_url}/midpoint"
        params = {"token_id": token_id}
        return await self._request("GET", url, params=params)

    async def get_spread(self, token_id: str) -> dict:
        """
        Fetch spread for a token.

        Endpoint: GET /spread?token_id={token_id}

        Args:
            token_id: The token identifier

        Returns:
            Dict with spread info: {spread}
        """
        url = f"{self.clob_url}/spread"
        params = {"token_id": token_id}
        return await self._request("GET", url, params=params)
