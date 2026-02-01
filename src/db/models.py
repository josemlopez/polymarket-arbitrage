"""SQLAlchemy models for the Polymarket arbitrage system."""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, relationship


class Base(DeclarativeBase):
    """Base class for all models."""

    pass


class Market(Base):
    """Polymarket market information."""

    __tablename__ = "markets"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    polymarket_id = Column(String(100), unique=True, nullable=False)
    question = Column(Text, nullable=False)
    description = Column(Text)
    end_date = Column(DateTime(timezone=True))
    is_neg_risk = Column(Boolean, default=False)  # Important for rebalancing
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), default=func.now())
    raw_json = Column(JSONB)  # Store full API response

    conditions = relationship("Condition", back_populates="market")


class Condition(Base):
    """Market conditions (outcomes) with token IDs."""

    __tablename__ = "conditions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    market_id = Column(UUID(as_uuid=True), ForeignKey("markets.id"))
    polymarket_condition_id = Column(String(100), unique=True, nullable=False)
    token_id_yes = Column(String(100), nullable=False)
    token_id_no = Column(String(100), nullable=False)
    outcome_description = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), default=func.now())

    market = relationship("Market", back_populates="conditions")


class Price(Base):
    """Price snapshots for conditions - TimescaleDB hypertable."""

    __tablename__ = "prices"

    time = Column(DateTime(timezone=True), nullable=False, primary_key=True)
    condition_id = Column(
        UUID(as_uuid=True), ForeignKey("conditions.id"), primary_key=True
    )
    yes_price = Column(Numeric(20, 10))
    no_price = Column(Numeric(20, 10))
    yes_bid = Column(Numeric(20, 10))
    yes_ask = Column(Numeric(20, 10))
    no_bid = Column(Numeric(20, 10))
    no_ask = Column(Numeric(20, 10))
    spread = Column(Numeric(20, 10))
    sum_price = Column(Numeric(20, 10))  # yes_price + no_price


class OrderbookSnapshot(Base):
    """Orderbook snapshots - TimescaleDB hypertable."""

    __tablename__ = "orderbook_snapshots"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    captured_at = Column(DateTime(timezone=True), nullable=False, primary_key=True)
    condition_id = Column(UUID(as_uuid=True), ForeignKey("conditions.id"))
    side = Column(String(10), nullable=False)  # 'YES' or 'NO'
    bids = Column(JSONB, nullable=False)
    asks = Column(JSONB, nullable=False)
    best_bid = Column(Numeric(20, 10))
    best_ask = Column(Numeric(20, 10))
    liquidity_1pct = Column(Numeric(30, 10))
    liquidity_5pct = Column(Numeric(30, 10))


class Opportunity(Base):
    """Detected arbitrage opportunities - TimescaleDB hypertable."""

    __tablename__ = "opportunities"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    detected_at = Column(DateTime(timezone=True), nullable=False, primary_key=True)
    opportunity_type = Column(
        String(50), nullable=False
    )  # 'single_condition', 'market_rebalancing'
    condition_id = Column(UUID(as_uuid=True), ForeignKey("conditions.id"), nullable=True)
    market_id = Column(UUID(as_uuid=True), ForeignKey("markets.id"), nullable=True)
    conditions_involved = Column(JSONB)  # Array of condition_ids for rebalancing
    sum_price = Column(Numeric(20, 10))
    profit_per_dollar = Column(Numeric(20, 10))
    direction = Column(String(10))  # 'LONG' or 'SHORT'
    should_execute = Column(Boolean)
    rejection_reason = Column(Text)
    status = Column(String(20), default="detected")


class PaperTrade(Base):
    """Paper trading records."""

    __tablename__ = "paper_trades"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # No FK constraint - opportunities is a hypertable with composite PK
    opportunity_id = Column(UUID(as_uuid=True))
    created_at = Column(DateTime(timezone=True), nullable=False)
    positions = Column(
        JSONB, nullable=False
    )  # [{condition_id, side, action, size, price}, ...]
    total_cost = Column(Numeric(30, 10))
    estimated_slippage = Column(Numeric(20, 10))
    resolved_at = Column(DateTime(timezone=True))
    actual_payout = Column(Numeric(30, 10))
    actual_profit = Column(Numeric(30, 10))
    status = Column(String(20), default="open")


class PaperBalance(Base):
    """Paper trading balance snapshots - TimescaleDB hypertable."""

    __tablename__ = "paper_balance"

    time = Column(DateTime(timezone=True), nullable=False, primary_key=True)
    balance = Column(Numeric(30, 10))
    open_positions_value = Column(Numeric(30, 10))
    realized_pnl = Column(Numeric(30, 10))
    unrealized_pnl = Column(Numeric(30, 10))
