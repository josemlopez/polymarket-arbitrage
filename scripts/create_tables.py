#!/usr/bin/env python3
"""Create all database tables and TimescaleDB hypertables."""

import asyncio
import sys
from pathlib import Path

# Add project root to path for imports
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from sqlalchemy import text

from src.db.models import Base
from src.db.session import engine


async def create_tables():
    """Create all tables using SQLAlchemy metadata."""
    print("Creating tables...")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    print("Tables created successfully.")


async def create_hypertables():
    """Convert specific tables to TimescaleDB hypertables."""
    hypertable_configs = [
        ("prices", "time"),
        ("orderbook_snapshots", "captured_at"),
        ("opportunities", "detected_at"),
        ("paper_balance", "time"),
    ]

    print("Creating hypertables...")
    for table_name, time_column in hypertable_configs:
        # Each hypertable creation in its own transaction
        async with engine.begin() as conn:
            try:
                query = text(
                    f"SELECT create_hypertable('{table_name}', '{time_column}', if_not_exists => TRUE);"
                )
                await conn.execute(query)
                print(f"  - {table_name} hypertable created (time column: {time_column})")
            except Exception as e:
                print(f"  - Warning for {table_name}: {e}")

    print("Hypertables created successfully.")


async def main():
    """Main entry point."""
    print("=" * 60)
    print("Polymarket Arbitrage System - Database Setup")
    print("=" * 60)

    try:
        await create_tables()
        await create_hypertables()
        print("=" * 60)
        print("Database setup completed successfully!")
        print("=" * 60)
    except Exception as e:
        print(f"Error during database setup: {e}")
        raise
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
