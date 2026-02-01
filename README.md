# Polymarket Arbitrage Detection System

A real-time arbitrage detection and analysis system for [Polymarket](https://polymarket.com), the largest decentralized prediction market on Polygon. This project implements the theoretical framework from academic research to empirically study market efficiency and arbitrage opportunities.

![System Architecture](resources/images/figure_1.png)

## Key Findings

Our empirical analysis of **25,696 markets** and **6+ million price observations** reveals:

| Metric                           | Value                                   |
| -------------------------------- | --------------------------------------- |
| Average YES + NO Sum             | **1.00004** (nearly perfect efficiency) |
| Detected Opportunities           | 628                                     |
| Truly Profitable (after spreads) | ~18%                                    |
| Market Rebalancing Opportunities | 0                                       |

**Main Conclusion**: Polymarket is remarkably efficient. While arbitrage opportunities exist on paper, only 18% occur in markets with sufficient liquidity (<1% spread) to be practically exploitable.

## Architecture

The system consists of four main layers:

### Data Ingestion Layer

- **Market Sync**: Fetches market metadata via REST API
- **Price Feed**: Real-time WebSocket price streaming
- **Orderbook Sync**: Periodic orderbook snapshots for liquidity analysis

### Detection Layer

- **Single Condition Detector**: Identifies when YES + NO ≠ $1
- **Market Rebalancing Detector**: Identifies when Σ YES ≠ $1 in NegRisk markets
- **Arbitrage Scanner**: Orchestrates detectors with deduplication

### Paper Trading Layer

- **Fill Simulator**: Calculates VWAP and slippage from orderbook
- **Position Manager**: Tracks simulated positions
- **P&L Tracker**: Records balance snapshots

### Storage Layer

- PostgreSQL with TimescaleDB for time-series optimization
- Hypertables for prices, orderbooks, and opportunities

## Arbitrage Types

### Single Condition Arbitrage

When the sum of YES and NO prices deviates from $1:

![Single Condition Logic](resources/diagrams/diagram_3.png)

- **LONG** (sum < $0.98): Buy both YES and NO → Guaranteed $1 payout
- **SHORT** (sum > $1.02): Sell both → Profit from overpricing

### Market Rebalancing Arbitrage

In NegRisk markets (mutually exclusive outcomes), the sum of all YES prices should equal $1:

![Market Rebalancing Logic](resources/diagrams/diagram_4.png)

## Project Structure

```
polymarket-arbitrage/
├── src/
│   ├── ingestion/
│   │   ├── polymarket_client.py   # API wrapper with retry/rate limiting
│   │   ├── market_sync.py         # Market & condition synchronization
│   │   ├── price_feed.py          # WebSocket real-time prices
│   │   └── orderbook_sync.py      # Orderbook snapshot collection
│   │
│   ├── arbitrage/
│   │   ├── scanner.py             # Main detection orchestrator
│   │   ├── single_condition.py    # YES + NO arbitrage detector
│   │   └── market_rebalancing.py  # NegRisk market detector
│   │
│   ├── paper_trading/
│   │   ├── fill_simulator.py      # VWAP & slippage calculation
│   │   ├── position_manager.py    # Position tracking
│   │   └── pnl_tracker.py         # P&L snapshots
│   │
│   ├── db/
│   │   ├── models.py              # SQLAlchemy models
│   │   └── session.py             # Async session factory
│   │
│   └── dashboard.py               # Textual TUI dashboard
│
├── config/
│   └── settings.py                # Pydantic settings
│
├── scripts/
│   └── create_tables.py           # Database initialization
│
├── resources/
│   ├── diagrams/                  # Architecture diagrams
│   ├── images/                    # Custom figures
│   └── papers/                    # Reference papers
│
├── docker-compose.yml             # PostgreSQL + TimescaleDB
├── pyproject.toml                 # Project dependencies
├── PAPER.md                       # Full academic paper (Markdown)
└── PAPER.pdf                      # Full academic paper (PDF)
```

## Database Schema

![Database ER Diagram](resources/diagrams/diagram_5.png)

### Key Tables

| Table                 | Description                      | Type       |
| --------------------- | -------------------------------- | ---------- |
| `markets`             | Market metadata (25,696 records) | Regular    |
| `conditions`          | YES/NO token pairs               | Regular    |
| `prices`              | Price time series (6M+ records)  | Hypertable |
| `orderbook_snapshots` | Orderbook depth data             | Hypertable |
| `opportunities`       | Detected arbitrage               | Hypertable |
| `paper_trades`        | Simulated executions             | Regular    |
| `paper_balance`       | P&L snapshots                    | Hypertable |

## Installation

### Prerequisites

- Python 3.10+
- Docker & Docker Compose
- PostgreSQL with TimescaleDB

### Setup

1. **Clone the repository**

   ```bash
   git clone https://github.com/yourusername/polymarket-arbitrage.git
   cd polymarket-arbitrage
   ```

2. **Start the database**

   ```bash
   docker-compose up -d
   ```

3. **Install dependencies**

   ```bash
   pip install -e .
   ```

4. **Configure environment**

   ```bash
   cp .env.example .env
   # Edit .env with your database credentials
   ```

5. **Initialize database tables**
   ```bash
   python scripts/create_tables.py
   ```

## Usage

### Sync Markets

```bash
python -m src.ingestion.market_sync
```

### Start Price Feed

```bash
python -m src.ingestion.price_feed
```

### Start Orderbook Sync

```bash
python -m src.ingestion.orderbook_sync
```

### Run Arbitrage Scanner

```bash
python -m src.arbitrage.scanner
```

### Launch Dashboard

```bash
python -m src.dashboard
```

## Data Flow

![Data Flow Pipeline](resources/diagrams/diagram_2.png)

## Results Analysis

### Opportunity Distribution by Profit Margin

| Profit Range | Count | % of Total |
| ------------ | ----- | ---------- |
| 0-5%         | 234   | 37.3%      |
| 5-10%        | 166   | 26.4%      |
| 10-20%       | 69    | 11.0%      |
| 20-50%       | 98    | 15.6%      |
| 50%+         | 62    | 9.9%       |

### Liquidity-Adjusted Profitability

| Spread Range | Opportunities | % Profitable After Costs |
| ------------ | ------------- | ------------------------ |
| <1%          | 114           | **100%**                 |
| 1-5%         | 455           | 82.4%                    |
| 5-10%        | 27            | 44.4%                    |
| 10%+         | 33            | 12.1%                    |

**Key Insight**: Only 18% of detected opportunities exist in markets with <1% spreads where profitability is guaranteed.

## Fill Simulation

![Fill Simulation Process](resources/diagrams/diagram_6.png)

The fill simulator walks the orderbook to calculate realistic execution costs:

- **VWAP**: Volume-weighted average price across multiple levels
- **Slippage**: Difference between best price and actual fill price
- **Partial Fills**: Handles insufficient liquidity scenarios

## References

This project builds upon:

1. **Saguillo et al. (2025)** - "Unravelling the Probabilistic Forest: Arbitrage in Prediction Markets" (AFT '25)
   - Found $39.5M extracted by 34 arbitrageurs
   - 73.1% from Market Rebalancing, 26.7% from Single Condition

2. **Kroer et al. (2016)** - "Arbitrage-Free Combinatorial Market Making via Integer Programming" (EC '16)
   - Theoretical foundations for arbitrage-free pricing
   - Frank-Wolfe algorithm for combinatorial markets

See `resources/papers/` for the full papers.

## Technical Details

### WebSocket Connection

```python
# Single subscription per connection (Polymarket limitation)
WS_URL = "wss://ws-subscriptions-clob.polymarket.com/ws/market"
subscribe_msg = {"type": "MARKET", "assets_ids": token_ids}
```

### Detection Thresholds

```python
THRESHOLD_LOW = 0.98   # Sum below triggers LONG
THRESHOLD_HIGH = 1.02  # Sum above triggers SHORT
DUST_THRESHOLD = 0.02  # Ignore YES prices below 2%
```

### Deduplication

```python
DEDUP_WINDOW_MINUTES = 10     # Don't re-save within 10 min
PROFIT_CHANGE_THRESHOLD = 0.005  # Unless profit changes by 0.5%
```

## Technology Stack

| Component   | Technology                  |
| ----------- | --------------------------- |
| Database    | PostgreSQL 15 + TimescaleDB |
| Backend     | Python 3.11 + asyncio       |
| ORM         | SQLAlchemy 2.0 (async)      |
| WebSocket   | websockets                  |
| HTTP Client | httpx                       |
| Dashboard   | Textual                     |
| Config      | Pydantic Settings           |

## License

MIT License - See [LICENSE](LICENSE) for details.

## Acknowledgments

- [Polymarket](https://polymarket.com) for the prediction market platform
- [py-clob-client](https://github.com/Polymarket/py-clob-client) for the official Python client
- The authors of the referenced academic papers

---

_For the complete academic analysis, see [PAPER.pdf](PAPER.pdf) or [PAPER.md](PAPER.md)._
