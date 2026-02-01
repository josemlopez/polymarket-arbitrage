Sistema de Arbitraje Polymarket
Arquitectura General
┌─────────────────────────────────────────────────────────────────────────────┐
│                              CAPA DE DATOS                                   │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                             │
│   ┌──────────────┐    ┌──────────────┐    ┌──────────────┐                │
│   │  Polymarket  │    │   Polygon    │    │   Precio     │                │
│   │     API      │    │   RPC Node   │    │   Feeds      │                │
│   └──────┬───────┘    └──────┬───────┘    └──────┬───────┘                │
│          │                   │                   │                         │
│          ▼                   ▼                   ▼                         │
│   ┌─────────────────────────────────────────────────────────────────┐     │
│   │                     DATA INGESTION SERVICE                       │     │
│   │  • Market metadata    • On-chain events    • Real-time prices   │     │
│   └─────────────────────────────────────────────────────────────────┘     │
│                                    │                                       │
│                                    ▼                                       │
│   ┌─────────────────────────────────────────────────────────────────┐     │
│   │                        POSTGRESQL + TIMESCALEDB                  │     │
│   │  • markets    • conditions    • prices    • trades    • events  │     │
│   └─────────────────────────────────────────────────────────────────┘     │
│                                                                             │
└─────────────────────────────────────────────────────────────────────────────┘
                                     │
                                     ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                           CAPA DE ANÁLISIS                                   │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                             │
│   ┌──────────────────────┐         ┌──────────────────────┐               │
│   │  DEPENDENCY DETECTOR │         │   ARBITRAGE ENGINE   │               │
│   │                      │         │                      │               │
│   │  • Embeddings        │         │  • VWAP Calculator   │               │
│   │  • Clustering        │ ──────► │  • IP Solver         │               │
│   │  • LLM Reasoning     │         │  • Opportunity Scorer│               │
│   │                      │         │                      │               │
│   └──────────────────────┘         └──────────────────────┘               │
│                                              │                             │
│                                              ▼                             │
│                              ┌──────────────────────────┐                 │
│                              │   OPPORTUNITY REGISTRY   │                 │
│                              │   • Active opportunities │                 │
│                              │   • Historical record    │                 │
│                              └──────────────────────────┘                 │
│                                                                             │
└─────────────────────────────────────────────────────────────────────────────┘
                                     │
                                     ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                          CAPA DE EJECUCIÓN                                   │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                             │
│   ┌──────────────────────┐         ┌──────────────────────┐               │
│   │   EXECUTION ENGINE   │         │    PAPER TRADING     │               │
│   │                      │         │                      │               │
│   │  • Order Builder     │ ──────► │  • Simulated fills   │               │
│   │  • Risk Manager      │         │  • Slippage model    │               │
│   │  • Position Tracker  │         │  • P&L tracking      │               │
│   │                      │         │                      │               │
│   └──────────────────────┘         └──────────────────────┘               │
│                                              │                             │
│                                              ▼                             │
│                              ┌──────────────────────────┐                 │
│                              │      LIVE TRADING        │                 │
│                              │   (pequeñas cantidades)  │                 │
│                              │   • Real orders          │                 │
│                              │   • Real P&L             │                 │
│                              └──────────────────────────┘                 │
│                                                                             │
└─────────────────────────────────────────────────────────────────────────────┘
                                     │
                                     ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                          CAPA DE MONITOREO                                   │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                             │
│   ┌────────────┐  ┌────────────┐  ┌────────────┐  ┌────────────┐         │
│   │  Grafana   │  │  Alertas   │  │   Logs     │  │  Reports   │         │
│   │ Dashboards │  │  Discord   │  │  Loki      │  │  Diarios   │         │
│   └────────────┘  └────────────┘  └────────────┘  └────────────┘         │
│                                                                             │
└─────────────────────────────────────────────────────────────────────────────┘

Módulo 1: Data Ingestion
1.1 Fuentes de datos
FuenteQué obtenemosMétodoFrecuenciaPolymarket APIMetadata de mercados, condiciones, descripcionesRESTCada 5 minPolymarket CLOB APIOrder book en tiempo real, tradesWebSocketContinuoPolygon RPC (Alchemy)Eventos on-chain históricos y nuevoseth_getLogs + WebSocketContinuo
1.2 Esquema de base de datos
sql-- Mercados
CREATE TABLE markets (
    id UUID PRIMARY KEY,
    polymarket_id VARCHAR(66) NOT NULL UNIQUE,
    question TEXT NOT NULL,
    description TEXT,
    end_date TIMESTAMPTZ,
    resolution_source TEXT,
    is_neg_risk BOOLEAN DEFAULT FALSE,
    topic VARCHAR(50),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- Condiciones (cada mercado tiene 1 o más)
CREATE TABLE conditions (
    id UUID PRIMARY KEY,
    market_id UUID REFERENCES markets(id),
    polymarket_condition_id VARCHAR(66) NOT NULL UNIQUE,
    token_id VARCHAR(66) NOT NULL,
    outcome TEXT NOT NULL,  -- "Republican wins PA"
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- Precios (TimescaleDB hypertable)
CREATE TABLE prices (
    time TIMESTAMPTZ NOT NULL,
    condition_id UUID REFERENCES conditions(id),
    yes_price DECIMAL(10,6),
    no_price DECIMAL(10,6),
    yes_volume DECIMAL(20,6),
    no_volume DECIMAL(20,6),
    block_number BIGINT
);
SELECT create_hypertable('prices', 'time');

-- Dependencias detectadas
CREATE TABLE dependencies (
    id UUID PRIMARY KEY,
    market_a_id UUID REFERENCES markets(id),
    market_b_id UUID REFERENCES markets(id),
    valid_outcomes JSONB NOT NULL,  -- matriz de outcomes válidos
    dependency_type VARCHAR(50),     -- 'implication', 'mutual_exclusion', etc
    confidence DECIMAL(5,4),
    detected_at TIMESTAMPTZ DEFAULT NOW(),
    llm_model VARCHAR(100),
    llm_reasoning TEXT
);

-- Oportunidades de arbitraje detectadas
CREATE TABLE arbitrage_opportunities (
    id UUID PRIMARY KEY,
    opportunity_type VARCHAR(50) NOT NULL,  -- 'single_condition', 'market_rebalancing', 'combinatorial'
    detected_at TIMESTAMPTZ NOT NULL,
    conditions JSONB NOT NULL,  -- array de condition_ids involucradas
    prices_snapshot JSONB NOT NULL,
    expected_profit_per_dollar DECIMAL(10,6),
    max_profit_at_liquidity DECIMAL(20,6),
    status VARCHAR(20) DEFAULT 'detected',  -- 'detected', 'executing', 'executed', 'expired'
    executed_at TIMESTAMPTZ,
    actual_profit DECIMAL(20,6)
);

-- Trades ejecutados (paper y real)
CREATE TABLE trades (
    id UUID PRIMARY KEY,
    opportunity_id UUID REFERENCES arbitrage_opportunities(id),
    condition_id UUID REFERENCES conditions(id),
    side VARCHAR(10) NOT NULL,  -- 'YES', 'NO'
    action VARCHAR(10) NOT NULL,  -- 'BUY', 'SELL'
    amount DECIMAL(20,6) NOT NULL,
    price DECIMAL(10,6) NOT NULL,
    is_paper BOOLEAN DEFAULT TRUE,
    polymarket_order_id VARCHAR(100),
    executed_at TIMESTAMPTZ,
    fill_price DECIMAL(10,6),
    status VARCHAR(20)
);

-- Eventos on-chain (raw)
CREATE TABLE onchain_events (
    id UUID PRIMARY KEY,
    block_number BIGINT NOT NULL,
    block_timestamp TIMESTAMPTZ NOT NULL,
    transaction_hash VARCHAR(66) NOT NULL,
    log_index INT NOT NULL,
    event_type VARCHAR(50) NOT NULL,  -- 'OrderFilled', 'PositionSplit', 'PositionsMerge'
    raw_data JSONB NOT NULL,
    processed BOOLEAN DEFAULT FALSE
);
SELECT create_hypertable('onchain_events', 'block_timestamp');
```

### **1.3 Servicios de ingesta**
```
services/
├── market_sync/
│   ├── __init__.py
│   ├── polymarket_client.py      # Wrapper del py-clob-client
│   ├── market_fetcher.py         # Sync periódico de metadata
│   └── topic_classifier.py       # Embeddings + clasificación
│
├── price_feed/
│   ├── __init__.py
│   ├── websocket_client.py       # Conexión CLOB WebSocket
│   ├── vwap_calculator.py        # VWAP por ventana de bloques
│   └── price_writer.py           # Escribe a TimescaleDB
│
└── onchain_sync/
    ├── __init__.py
    ├── alchemy_client.py         # Conexión a Polygon RPC
    ├── event_decoder.py          # Decodifica eventos del contrato
    ├── historical_backfill.py    # Carga histórico
    └── realtime_listener.py      # Escucha nuevos bloques
```

---

## **Módulo 2: Dependency Detection**

### **2.1 Pipeline**
```
┌─────────────────┐     ┌─────────────────┐     ┌─────────────────┐
│   Mercados      │     │   Clustering    │     │  LLM Analysis   │
│   Activos       │────►│   por Topic     │────►│  de Pares       │
│                 │     │   + Fecha       │     │                 │
└─────────────────┘     └─────────────────┘     └─────────────────┘
                                                        │
                                                        ▼
                        ┌─────────────────┐     ┌─────────────────┐
                        │   Dependency    │◄────│   Validación    │
                        │   Registry      │     │   Lógica        │
                        └─────────────────┘     └─────────────────┘
2.2 Prompt para Claude
pythonDEPENDENCY_DETECTION_PROMPT = """
You are analyzing two prediction markets to determine if they have logical dependencies.

## Market A: {market_a_question}
Conditions:
{market_a_conditions}

## Market B: {market_b_question}  
Conditions:
{market_b_conditions}

## Task
Determine ALL logically possible combinations of outcomes. 

Rules:
1. Exactly ONE condition in Market A must be TRUE
2. Exactly ONE condition in Market B must be TRUE
3. A combination is INVALID if it creates a logical contradiction

## Output Format
Return ONLY valid JSON, no explanation:

{{
  "is_dependent": true/false,
  "valid_outcomes": [
    {{"A1": true, "A2": false, "B1": true, "B2": false}},
    ...
  ],
  "dependency_explanation": "brief explanation of the logical relationship"
}}

If the markets are completely independent (all n×m combinations valid), set is_dependent: false.
"""
```

### **2.3 Estructura del módulo**
```
analysis/
├── dependencies/
│   ├── __init__.py
│   ├── embedder.py              # Genera embeddings con Mistral
│   ├── clusterer.py             # Agrupa por topic + fecha
│   ├── pair_generator.py        # Genera pares candidatos
│   ├── llm_analyzer.py          # Llama a Claude API
│   ├── validator.py             # Valida JSON y lógica
│   └── dependency_store.py      # Persiste a DB

Módulo 3: Arbitrage Detection
3.1 Tipos de arbitraje a detectar
pythonclass ArbitrageType(Enum):
    SINGLE_CONDITION = "single_condition"      # YES + NO < $1 o > $1
    MARKET_REBALANCING = "market_rebalancing"  # Σ YES ≠ $1 en NegRisk
    COMBINATORIAL = "combinatorial"            # Entre mercados dependientes
3.2 Detectores
python# Detector de arbitraje single condition
class SingleConditionDetector:
    """
    Detecta cuando YES + NO ≠ $1 para una condición.
    
    Ejemplo:
        YES "Trump wins" = $0.55
        NO "Trump wins" = $0.40
        SUM = $0.95 < $1.00
        → Arbitraje: comprar ambos por $0.95, garantizado $1.00
        → Profit: $0.05 por dólar
    """
    
    def detect(self, condition_id: UUID) -> Optional[ArbitrageOpportunity]:
        prices = self.get_current_prices(condition_id)
        
        sum_price = prices.yes + prices.no
        
        if sum_price < 0.98:  # Long arbitrage (comprar ambos)
            return ArbitrageOpportunity(
                type=ArbitrageType.SINGLE_CONDITION,
                direction="LONG",
                profit_per_dollar=1.0 - sum_price,
                positions=[
                    Position(condition_id, "YES", "BUY"),
                    Position(condition_id, "NO", "BUY")
                ]
            )
        elif sum_price > 1.02:  # Short arbitrage (vender ambos)
            return ArbitrageOpportunity(
                type=ArbitrageType.SINGLE_CONDITION,
                direction="SHORT",
                profit_per_dollar=sum_price - 1.0,
                positions=[
                    Position(condition_id, "YES", "SELL"),
                    Position(condition_id, "NO", "SELL")
                ]
            )
        
        return None


# Detector de arbitraje market rebalancing
class MarketRebalancingDetector:
    """
    Detecta cuando Σ YES ≠ $1 en un mercado NegRisk.
    
    Ejemplo mercado "Who wins PA?":
        YES "Republican" = $0.55
        YES "Democrat" = $0.40
        YES "Third party" = $0.02
        SUM = $0.97 < $1.00
        → Arbitraje: comprar todos los YES
        → Profit: $0.03 por dólar
    """
    
    def detect(self, market_id: UUID) -> Optional[ArbitrageOpportunity]:
        conditions = self.get_market_conditions(market_id)
        
        # Filtrar condiciones con probabilidad > 2% (ignorar dust)
        active_conditions = [c for c in conditions if c.yes_price > 0.02]
        
        sum_yes = sum(c.yes_price for c in active_conditions)
        
        if sum_yes < 0.98:  # Long
            return ArbitrageOpportunity(
                type=ArbitrageType.MARKET_REBALANCING,
                direction="LONG",
                profit_per_dollar=1.0 - sum_yes,
                positions=[
                    Position(c.id, "YES", "BUY") for c in active_conditions
                ]
            )
        elif sum_yes > 1.02:  # Short
            return ArbitrageOpportunity(
                type=ArbitrageType.MARKET_REBALANCING,
                direction="SHORT",
                profit_per_dollar=sum_yes - 1.0,
                positions=[
                    Position(c.id, "NO", "BUY") for c in active_conditions
                ]
            )
        
        return None


# Detector de arbitraje combinatorial
class CombinatorialDetector:
    """
    Detecta arbitraje entre mercados con dependencias lógicas.
    
    Requiere resolver un Integer Program para encontrar la estrategia óptima.
    """
    
    def detect(self, dependency: Dependency) -> Optional[ArbitrageOpportunity]:
        market_a = self.get_market(dependency.market_a_id)
        market_b = self.get_market(dependency.market_b_id)
        
        # Construir el IP
        problem = self.build_ip(market_a, market_b, dependency.valid_outcomes)
        
        # Resolver
        solution = self.solver.solve(problem)
        
        if solution.profit_per_dollar > 0.05:
            return ArbitrageOpportunity(
                type=ArbitrageType.COMBINATORIAL,
                profit_per_dollar=solution.profit_per_dollar,
                positions=solution.positions
            )
        
        return None
3.3 Integer Programming para Combinatorial
pythonfrom scipy.optimize import linprog
import numpy as np

class CombinatorialIPSolver:
    """
    Resuelve el problema de arbitraje combinatorial usando programación lineal.
    
    El problema:
        - Tenemos precios p_i para cada condición
        - Tenemos outcomes válidos V (matriz binaria)
        - Queremos encontrar posiciones δ que maximicen profit garantizado
        
    Formulación:
        max min_{v ∈ V} (δ · v - cost(δ))
        
    Donde cost(δ) = Σ p_i * |δ_i| (simplificado)
    """
    
    def solve(self, market_a, market_b, valid_outcomes, prices):
        n_a = len(market_a.conditions)
        n_b = len(market_b.conditions)
        n_total = n_a + n_b
        
        # Variables: δ_i para cada condición (puede ser negativo = short)
        # Añadimos variable auxiliar z para el min over outcomes
        
        # Convertir valid_outcomes a matriz numpy
        V = np.array(valid_outcomes)  # shape: (n_outcomes, n_total)
        
        # El problema LP:
        # max z
        # s.t. z <= δ · v_k - cost(δ)  para cada outcome k
        
        # Usamos HiGHS o similar
        # ...implementación detallada...
        
        return Solution(positions=optimal_positions, profit=optimal_profit)
```

---

## **Módulo 4: Execution Engine**

### **4.1 Flujo de ejecución**
```
Oportunidad Detectada
        │
        ▼
┌───────────────────┐
│  Risk Check       │
│  • Max position   │
│  • Liquidity ok?  │
│  • Spread ok?     │
└───────────────────┘
        │
        ▼
┌───────────────────┐
│  Order Builder    │
│  • Calcular sizes │
│  • Limit prices   │
│  • Slippage adj   │
└───────────────────┘
        │
        ├─────────────────────┐
        ▼                     ▼
┌───────────────────┐  ┌───────────────────┐
│  Paper Trading    │  │  Live Trading     │
│  • Simular fill   │  │  • Real orders    │
│  • Track P&L      │  │  • Track fills    │
└───────────────────┘  └───────────────────┘
        │                     │
        └──────────┬──────────┘
                   ▼
           ┌───────────────────┐
           │  Position Tracker │
           │  • Open positions │
           │  • Realized P&L   │
           │  • Unrealized P&L │
           └───────────────────┘
4.2 Paper Trading con datos reales
pythonclass PaperTradingEngine:
    """
    Simula ejecución usando el order book real.
    
    NO hace órdenes reales, pero usa los precios y liquidez
    reales para simular cómo habría sido el fill.
    """
    
    def __init__(self, polymarket_client):
        self.client = polymarket_client
        self.positions = {}
        self.trades = []
        self.balance = Decimal("10000.00")  # Balance inicial simulado
    
    def execute_opportunity(self, opportunity: ArbitrageOpportunity):
        """Simula la ejecución de todas las posiciones del arbitraje."""
        
        fills = []
        total_cost = Decimal("0")
        
        for position in opportunity.positions:
            # Obtener order book real
            orderbook = self.client.get_orderbook(position.condition_id)
            
            # Calcular fill simulado
            fill = self.simulate_fill(
                orderbook=orderbook,
                side=position.side,
                action=position.action,
                amount=self.calculate_position_size(opportunity)
            )
            
            fills.append(fill)
            total_cost += fill.cost
        
        # Registrar trade
        trade = PaperTrade(
            opportunity_id=opportunity.id,
            fills=fills,
            total_cost=total_cost,
            expected_profit=opportunity.profit_per_dollar * total_cost,
            executed_at=datetime.utcnow()
        )
        
        self.trades.append(trade)
        self.update_positions(fills)
        
        return trade
    
    def simulate_fill(self, orderbook, side, action, amount):
        """
        Simula un fill caminando por el order book real.
        
        Esto es realista porque usa la liquidez real disponible.
        """
        
        if action == "BUY":
            book_side = orderbook.asks if side == "YES" else orderbook.bids
        else:
            book_side = orderbook.bids if side == "YES" else orderbook.asks
        
        remaining = amount
        total_cost = Decimal("0")
        fills = []
        
        for level in book_side:
            price = Decimal(str(level.price))
            available = Decimal(str(level.size))
            
            fill_amount = min(remaining, available)
            fill_cost = fill_amount * price
            
            fills.append(Fill(price=price, amount=fill_amount))
            total_cost += fill_cost
            remaining -= fill_amount
            
            if remaining <= 0:
                break
        
        if remaining > 0:
            # No hay suficiente liquidez
            return PartialFill(fills=fills, unfilled=remaining)
        
        vwap = total_cost / amount
        return CompleteFill(vwap=vwap, total_cost=total_cost, fills=fills)
4.3 Live Trading (cantidades pequeñas)
pythonclass LiveTradingEngine:
    """
    Ejecución real con cantidades pequeñas.
    
    IMPORTANTE: Empezar con $1-5 por trade para validar
    que el sistema funciona antes de escalar.
    """
    
    def __init__(self, polymarket_client, config):
        self.client = polymarket_client
        self.max_position_usd = config.max_position_usd  # e.g., $10
        self.max_daily_loss_usd = config.max_daily_loss_usd  # e.g., $50
        
    def execute_opportunity(self, opportunity: ArbitrageOpportunity):
        """Ejecuta órdenes reales en Polymarket."""
        
        # Safety checks
        if not self.risk_check(opportunity):
            return ExecutionResult(status="REJECTED", reason="Risk check failed")
        
        orders = []
        
        for position in opportunity.positions:
            # Construir orden
            order = self.build_order(position, opportunity)
            
            # Enviar a Polymarket
            result = self.client.create_order(
                token_id=position.token_id,
                side=order.side,
                price=order.price,
                size=order.size
            )
            
            orders.append(OrderResult(
                position=position,
                order_id=result.order_id,
                status=result.status
            ))
        
        return ExecutionResult(
            status="SUBMITTED",
            orders=orders,
            submitted_at=datetime.utcnow()
        )
    
    def risk_check(self, opportunity):
        """Verificaciones de seguridad antes de ejecutar."""
        
        estimated_cost = sum(
            self.estimate_cost(p) for p in opportunity.positions
        )
        
        # Check 1: No exceder max position
        if estimated_cost > self.max_position_usd:
            return False
        
        # Check 2: No exceder daily loss
        if self.daily_pnl + estimated_cost < -self.max_daily_loss_usd:
            return False
        
        # Check 3: Spread no es demasiado amplio
        for position in opportunity.positions:
            spread = self.get_spread(position)
            if spread > 0.05:  # 5%
                return False
        
        # Check 4: Hay suficiente liquidez
        for position in opportunity.positions:
            liquidity = self.get_liquidity(position)
            if liquidity < estimated_cost * 2:
                return False
        
        return True

Módulo 5: Monitoreo
5.1 Métricas a trackear
pythonMETRICS = {
    # Data pipeline
    "markets_synced_total": Counter,
    "conditions_synced_total": Counter,
    "prices_ingested_total": Counter,
    "onchain_events_processed_total": Counter,
    
    # Dependency detection
    "pairs_analyzed_total": Counter,
    "dependencies_found_total": Counter,
    "llm_calls_total": Counter,
    "llm_latency_seconds": Histogram,
    
    # Arbitrage detection
    "opportunities_detected_total": Counter,  # por tipo
    "opportunities_profit_per_dollar": Histogram,
    "opportunities_max_profit_usd": Histogram,
    
    # Execution
    "trades_executed_total": Counter,  # paper vs live
    "trades_profit_usd": Histogram,
    "trades_slippage_percent": Histogram,
    
    # System
    "websocket_connected": Gauge,
    "last_block_processed": Gauge,
    "db_size_bytes": Gauge,
}
5.2 Alertas
yaml# alertmanager config
alerts:
  - name: high_profit_opportunity
    condition: opportunity.profit_per_dollar > 0.10
    channels: [discord, telegram]
    message: "🚨 High profit opportunity: {profit}% on {market}"
    
  - name: websocket_disconnected
    condition: websocket_connected == 0 for 1m
    channels: [discord]
    message: "⚠️ Polymarket WebSocket disconnected"
    
  - name: no_opportunities_detected
    condition: rate(opportunities_detected_total) == 0 for 1h
    channels: [discord]
    message: "ℹ️ No opportunities detected in last hour"
```

---

## **Estructura del proyecto**
```
polymarket-arbitrage/
├── docker-compose.yml
├── .env.example
├── README.md
│
├── config/
│   ├── settings.py
│   ├── logging.yaml
│   └── alerts.yaml
│
├── src/
│   ├── __init__.py
│   │
│   ├── ingestion/
│   │   ├── __init__.py
│   │   ├── polymarket_client.py
│   │   ├── market_sync.py
│   │   ├── price_feed.py
│   │   ├── onchain_sync.py
│   │   └── vwap.py
│   │
│   ├── analysis/
│   │   ├── __init__.py
│   │   ├── embeddings.py
│   │   ├── clustering.py
│   │   ├── dependency_detector.py
│   │   ├── llm_client.py
│   │   └── prompts.py
│   │
│   ├── arbitrage/
│   │   ├── __init__.py
│   │   ├── detectors/
│   │   │   ├── single_condition.py
│   │   │   ├── market_rebalancing.py
│   │   │   └── combinatorial.py
│   │   ├── ip_solver.py
│   │   └── opportunity_scorer.py
│   │
│   ├── execution/
│   │   ├── __init__.py
│   │   ├── order_builder.py
│   │   ├── risk_manager.py
│   │   ├── paper_trading.py
│   │   ├── live_trading.py
│   │   └── position_tracker.py
│   │
│   ├── storage/
│   │   ├── __init__.py
│   │   ├── models.py
│   │   ├── repositories.py
│   │   └── migrations/
│   │
│   └── monitoring/
│       ├── __init__.py
│       ├── metrics.py
│       └── alerting.py
│
├── scripts/
│   ├── backfill_historical.py
│   ├── run_dependency_scan.py
│   └── analyze_opportunities.py
│
├── tests/
│   ├── unit/
│   ├── integration/
│   └── fixtures/
│
└── notebooks/
    ├── 01_data_exploration.ipynb
    ├── 02_dependency_analysis.ipynb
    └── 03_backtest_results.ipynb

Plan de implementación por semanas
SemanaFocoEntregableValidación1InfraestructuraDocker, DB, configPostgres + TimescaleDB corriendo2Data PipelineMarket sync + pricesDatos fluyendo, comparar con API3On-chain syncEventos históricosReplicar dataset del paper4Dependency detectionLLM pipelineEncontrar dependencias conocidas5Arbitrage detection3 detectoresDetectar oportunidades en histórico6Paper tradingSimulación realistaBacktest con P&L7Live tradingEjecución pequeñaTrades reales de $1-58MonitoreoDashboard + alertasSistema 24/7

Presupuesto estimado
ConceptoCosto mensualAlchemy API (Polygon)$0 (free tier: 300M compute units)Claude API (dependencias)~$30 one-time, ~$5/mes ongoingVPS/Cloud (si no usas tu servidor)$0 (usamos tu hardware)Polymarket trading (para tests)$50-100 capitalTotal~$35-135

¿Empezamos con la semana 1? Puedo generar el docker-compose.yml y los scripts de setup inicial.quiero que TODO se guarde en base de datos para poder despues analizarlo desde puntos de vista distintos y ejecutar otras decisiones sobre esos datos, asi que cualquier dato, por tonto que sea que se pueda guardar, deberiamos guardarlo. MEjor tenerlo y no necesitarlo que necesitarlo y no tenerlo. Esa parte del sistema no la veo en tu plan, o se me ha pasado. De momento me interesa SOLO el paper trading para verificar todo esto con la realidad. El Live trading lo meteremos mas tarde10:22Rediseñó exhaustivamente la arquitectura de datos para capturar cada métrica posible.El usuario quiere:

Guardar TODOS los datos posibles - cualquier cosa que pueda ser útil después
Solo paper trading por ahora, nada de live trading
Quiere poder analizar los datos desde diferentes perspectivas después

Tengo que revisar mi plan y expandir significativamente la capa de datos para capturar todo. Voy a pensar en qué datos podrían ser útiles:
Datos de mercado:

Snapshots completos del order book (no solo VWAP)
Todos los trades individuales
Cambios de metadata de mercados
Historial de resoluciones

Datos de análisis:

Cada llamada al LLM (input, output, latencia, tokens usados)
Cada embedding generado
Cada clustering realizado
Cada par evaluado (incluso los independientes)

Datos de detección:

Cada scan de arbitraje (incluso cuando no encuentra nada)
Snapshots de precios en el momento de detección
Razones de por qué una oportunidad no se tomó

Datos de ejecución (paper):

Cada decisión de trading
Estado del order book en el momento
Fills simulados detallados
P&L por trade, por día, por tipo

Datos de sistema:

Logs estructurados
Métricas de rendimiento
Errores y excepciones
Latencias de cada operación

Voy a rediseñar el esquema de base de datos para ser mucho más exhaustivo.Tienes razón, el esquema de datos estaba muy conservador. Vamos a rediseñarlo para capturar todo.

Filosofía de datos: Capturar todo, decidir después
PRINCIPIO: Si un dato existe, lo guardamos.
           Si una decisión se toma, guardamos el contexto completo.
           Si algo falla, guardamos por qué.

Esquema de base de datos exhaustivo
1. Datos de Polymarket (Raw)
sql-- ============================================
-- CAPA RAW: Datos tal cual vienen de las APIs
-- ============================================

-- Snapshots completos de la API de mercados
CREATE TABLE raw_market_snapshots (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    fetched_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    polymarket_id VARCHAR(100) NOT NULL,
    raw_json JSONB NOT NULL,  -- El JSON completo sin procesar
    api_response_time_ms INT,
    http_status_code INT
);
CREATE INDEX idx_raw_market_snapshots_polymarket_id ON raw_market_snapshots(polymarket_id);
CREATE INDEX idx_raw_market_snapshots_fetched_at ON raw_market_snapshots(fetched_at DESC);

-- Snapshots completos del order book
CREATE TABLE raw_orderbook_snapshots (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    captured_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    condition_id VARCHAR(100) NOT NULL,
    token_id VARCHAR(100) NOT NULL,
    side VARCHAR(10) NOT NULL,  -- 'YES' or 'NO'
    bids JSONB NOT NULL,  -- Array completo de bids [{price, size}, ...]
    asks JSONB NOT NULL,  -- Array completo de asks [{price, size}, ...]
    best_bid DECIMAL(20,10),
    best_ask DECIMAL(20,10),
    spread DECIMAL(20,10),
    total_bid_liquidity DECIMAL(30,10),
    total_ask_liquidity DECIMAL(30,10),
    mid_price DECIMAL(20,10),
    api_response_time_ms INT
);
SELECT create_hypertable('raw_orderbook_snapshots', 'captured_at');
CREATE INDEX idx_raw_orderbook_condition ON raw_orderbook_snapshots(condition_id, captured_at DESC);

-- Todos los trades del WebSocket (cada trade individual)
CREATE TABLE raw_trades (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    received_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    polymarket_trade_id VARCHAR(100),
    condition_id VARCHAR(100) NOT NULL,
    token_id VARCHAR(100) NOT NULL,
    side VARCHAR(10) NOT NULL,
    price DECIMAL(20,10) NOT NULL,
    size DECIMAL(30,10) NOT NULL,
    maker_address VARCHAR(66),
    taker_address VARCHAR(66),
    transaction_hash VARCHAR(66),
    block_number BIGINT,
    raw_json JSONB
);
SELECT create_hypertable('raw_trades', 'received_at');
CREATE INDEX idx_raw_trades_condition ON raw_trades(condition_id, received_at DESC);
CREATE INDEX idx_raw_trades_maker ON raw_trades(maker_address);
CREATE INDEX idx_raw_trades_taker ON raw_trades(taker_address);

-- Eventos on-chain raw (sin procesar)
CREATE TABLE raw_onchain_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    received_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    block_number BIGINT NOT NULL,
    block_timestamp TIMESTAMPTZ,
    block_hash VARCHAR(66),
    transaction_hash VARCHAR(66) NOT NULL,
    transaction_index INT,
    log_index INT NOT NULL,
    contract_address VARCHAR(66) NOT NULL,
    event_signature VARCHAR(66),
    event_name VARCHAR(100),
    raw_topics JSONB,
    raw_data TEXT,
    decoded_data JSONB,
    gas_used BIGINT,
    gas_price BIGINT,
    processing_status VARCHAR(20) DEFAULT 'pending'
);
SELECT create_hypertable('raw_onchain_events', 'received_at');
CREATE INDEX idx_raw_onchain_block ON raw_onchain_events(block_number);
CREATE INDEX idx_raw_onchain_tx ON raw_onchain_events(transaction_hash);
CREATE INDEX idx_raw_onchain_event ON raw_onchain_events(event_name);

-- Respuestas HTTP raw de cualquier API call
CREATE TABLE raw_api_responses (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    requested_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    responded_at TIMESTAMPTZ,
    api_name VARCHAR(100) NOT NULL,  -- 'polymarket', 'alchemy', 'coingecko', etc
    endpoint VARCHAR(500) NOT NULL,
    method VARCHAR(10) NOT NULL,
    request_headers JSONB,
    request_body JSONB,
    response_status INT,
    response_headers JSONB,
    response_body JSONB,
    response_time_ms INT,
    error_message TEXT,
    retry_count INT DEFAULT 0
);
SELECT create_hypertable('raw_api_responses', 'requested_at');
CREATE INDEX idx_raw_api_name ON raw_api_responses(api_name, requested_at DESC);
2. Datos procesados (Normalized)
sql-- ============================================
-- CAPA PROCESADA: Datos normalizados y limpios
-- ============================================

-- Mercados (estado actual + historial de cambios)
CREATE TABLE markets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    polymarket_id VARCHAR(100) NOT NULL UNIQUE,
    question TEXT NOT NULL,
    description TEXT,
    category VARCHAR(100),
    end_date TIMESTAMPTZ,
    resolution_source TEXT,
    resolution_date TIMESTAMPTZ,
    resolved_outcome VARCHAR(100),
    is_neg_risk BOOLEAN DEFAULT FALSE,
    is_active BOOLEAN DEFAULT TRUE,
    volume_total DECIMAL(30,10),
    liquidity_total DECIMAL(30,10),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    first_seen_at TIMESTAMPTZ DEFAULT NOW(),
    last_seen_at TIMESTAMPTZ DEFAULT NOW(),
    metadata JSONB  -- Cualquier otro campo que venga de la API
);

-- Historial de cambios en mercados
CREATE TABLE market_changes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    market_id UUID REFERENCES markets(id),
    changed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    field_changed VARCHAR(100) NOT NULL,
    old_value TEXT,
    new_value TEXT,
    change_source VARCHAR(50)  -- 'api_sync', 'onchain_event', 'manual'
);
SELECT create_hypertable('market_changes', 'changed_at');

-- Condiciones
CREATE TABLE conditions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    market_id UUID REFERENCES markets(id),
    polymarket_condition_id VARCHAR(100) NOT NULL UNIQUE,
    token_id_yes VARCHAR(100) NOT NULL,
    token_id_no VARCHAR(100) NOT NULL,
    outcome_description TEXT NOT NULL,
    resolved BOOLEAN DEFAULT FALSE,
    resolved_to BOOLEAN,  -- TRUE si resolvió a YES, FALSE si a NO
    resolution_date TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    first_seen_at TIMESTAMPTZ DEFAULT NOW()
);

-- Precios agregados (VWAP, OHLC, etc por ventana de tiempo)
CREATE TABLE price_candles (
    time TIMESTAMPTZ NOT NULL,
    condition_id UUID NOT NULL REFERENCES conditions(id),
    interval VARCHAR(10) NOT NULL,  -- '1s', '1m', '5m', '1h', '1d'
    
    -- YES side
    yes_open DECIMAL(20,10),
    yes_high DECIMAL(20,10),
    yes_low DECIMAL(20,10),
    yes_close DECIMAL(20,10),
    yes_vwap DECIMAL(20,10),
    yes_volume DECIMAL(30,10),
    yes_trade_count INT,
    
    -- NO side
    no_open DECIMAL(20,10),
    no_high DECIMAL(20,10),
    no_low DECIMAL(20,10),
    no_close DECIMAL(20,10),
    no_vwap DECIMAL(20,10),
    no_volume DECIMAL(30,10),
    no_trade_count INT,
    
    -- Derived
    sum_price DECIMAL(20,10),  -- yes_close + no_close
    spread DECIMAL(20,10),
    
    PRIMARY KEY (condition_id, interval, time)
);
SELECT create_hypertable('price_candles', 'time');

-- Liquidez por nivel de precio (para análisis de depth)
CREATE TABLE liquidity_snapshots (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    captured_at TIMESTAMPTZ NOT NULL,
    condition_id UUID REFERENCES conditions(id),
    side VARCHAR(10) NOT NULL,
    
    -- Liquidez a diferentes distancias del mid
    liquidity_at_1pct DECIMAL(30,10),
    liquidity_at_2pct DECIMAL(30,10),
    liquidity_at_5pct DECIMAL(30,10),
    liquidity_at_10pct DECIMAL(30,10),
    total_liquidity DECIMAL(30,10),
    
    -- Niveles de precio
    levels_count INT,
    best_price DECIMAL(20,10),
    worst_price DECIMAL(20,10)
);
SELECT create_hypertable('liquidity_snapshots', 'captured_at');
3. Datos de análisis (LLM, Embeddings, Clustering)
sql-- ============================================
-- CAPA DE ANÁLISIS: Todo lo que genera el sistema
-- ============================================

-- Embeddings de texto
CREATE TABLE embeddings (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    source_type VARCHAR(50) NOT NULL,  -- 'market_question', 'condition_outcome', 'description'
    source_id UUID NOT NULL,  -- market_id o condition_id
    source_text TEXT NOT NULL,
    model_name VARCHAR(100) NOT NULL,
    model_version VARCHAR(50),
    embedding_dimension INT NOT NULL,
    embedding VECTOR(1024),  -- pgvector, ajustar dimensión según modelo
    tokens_used INT,
    processing_time_ms INT
);
CREATE INDEX idx_embeddings_source ON embeddings(source_type, source_id);
CREATE INDEX idx_embeddings_vector ON embeddings USING ivfflat (embedding vector_cosine_ops);

-- Clustering runs
CREATE TABLE clustering_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    
    -- Configuración
    algorithm VARCHAR(50) NOT NULL,  -- 'kmeans', 'dbscan', 'hierarchical'
    parameters JSONB NOT NULL,
    embedding_model VARCHAR(100),
    
    -- Filtros aplicados
    market_filters JSONB,  -- {topic: 'politics', end_date_range: [...]}
    markets_count INT,
    conditions_count INT,
    
    -- Resultados
    clusters_count INT,
    silhouette_score DECIMAL(10,6),
    status VARCHAR(20),
    error_message TEXT
);

-- Asignaciones de cluster
CREATE TABLE cluster_assignments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    clustering_run_id UUID REFERENCES clustering_runs(id),
    market_id UUID REFERENCES markets(id),
    cluster_id INT NOT NULL,
    distance_to_centroid DECIMAL(20,10),
    assignment_confidence DECIMAL(10,6)
);

-- Pares de mercados evaluados (TODOS, no solo dependientes)
CREATE TABLE market_pairs_evaluated (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    evaluated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    market_a_id UUID REFERENCES markets(id),
    market_b_id UUID REFERENCES markets(id),
    
    -- Por qué se evaluó este par
    evaluation_reason VARCHAR(100),  -- 'same_cluster', 'same_topic_date', 'manual'
    clustering_run_id UUID REFERENCES clustering_runs(id),
    
    -- Resultado
    is_dependent BOOLEAN,
    dependency_type VARCHAR(50),  -- 'implication', 'mutual_exclusion', 'partial', null
    
    -- Para análisis posterior de falsos negativos/positivos
    manually_verified BOOLEAN DEFAULT FALSE,
    manual_verdict BOOLEAN,
    verified_by VARCHAR(100),
    verified_at TIMESTAMPTZ
);
CREATE INDEX idx_pairs_markets ON market_pairs_evaluated(market_a_id, market_b_id);
CREATE INDEX idx_pairs_dependent ON market_pairs_evaluated(is_dependent) WHERE is_dependent = TRUE;

-- Llamadas al LLM (TODAS, con contexto completo)
CREATE TABLE llm_calls (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    called_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    
    -- Contexto
    purpose VARCHAR(100) NOT NULL,  -- 'dependency_detection', 'market_analysis', etc
    related_entity_type VARCHAR(50),
    related_entity_id UUID,
    market_pair_id UUID REFERENCES market_pairs_evaluated(id),
    
    -- Request
    model_name VARCHAR(100) NOT NULL,
    model_version VARCHAR(50),
    system_prompt TEXT,
    user_prompt TEXT NOT NULL,
    full_messages JSONB,  -- Array completo de messages
    temperature DECIMAL(5,3),
    max_tokens INT,
    other_parameters JSONB,
    
    -- Response
    response_text TEXT,
    response_json JSONB,  -- Si parseamos como JSON
    finish_reason VARCHAR(50),
    
    -- Métricas
    prompt_tokens INT,
    completion_tokens INT,
    total_tokens INT,
    latency_ms INT,
    estimated_cost_usd DECIMAL(10,6),
    
    -- Status
    status VARCHAR(20),  -- 'success', 'error', 'timeout', 'rate_limited'
    error_type VARCHAR(100),
    error_message TEXT,
    retry_count INT DEFAULT 0
);
SELECT create_hypertable('llm_calls', 'called_at');
CREATE INDEX idx_llm_purpose ON llm_calls(purpose);
CREATE INDEX idx_llm_model ON llm_calls(model_name);
CREATE INDEX idx_llm_status ON llm_calls(status);

-- Dependencias detectadas (las que SÍ son dependientes)
CREATE TABLE dependencies (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    detected_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    market_pair_id UUID REFERENCES market_pairs_evaluated(id),
    market_a_id UUID REFERENCES markets(id),
    market_b_id UUID REFERENCES markets(id),
    
    -- Detalle de la dependencia
    valid_outcomes JSONB NOT NULL,  -- Matriz de outcomes válidos
    invalid_outcomes JSONB,  -- Matriz de outcomes inválidos (para referencia)
    total_possible_outcomes INT,
    valid_outcomes_count INT,
    
    -- Clasificación
    dependency_strength DECIMAL(10,6),  -- 1 - (valid/total)
    dependency_type VARCHAR(50),
    
    -- LLM que lo detectó
    llm_call_id UUID REFERENCES llm_calls(id),
    llm_reasoning TEXT,
    llm_confidence DECIMAL(10,6),
    
    -- Estado
    is_active BOOLEAN DEFAULT TRUE,  -- FALSE si los mercados cerraron
    expired_at TIMESTAMPTZ
);
CREATE INDEX idx_dependencies_markets ON dependencies(market_a_id, market_b_id);
CREATE INDEX idx_dependencies_active ON dependencies(is_active) WHERE is_active = TRUE;
4. Datos de detección de arbitraje
sql-- ============================================
-- CAPA DE ARBITRAJE: Oportunidades detectadas
-- ============================================

-- Scans de arbitraje (cada vez que corremos el detector)
CREATE TABLE arbitrage_scans (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    
    -- Configuración del scan
    scan_type VARCHAR(50) NOT NULL,  -- 'full', 'incremental', 'targeted'
    detector_types JSONB,  -- ['single_condition', 'market_rebalancing', 'combinatorial']
    
    -- Scope
    markets_scanned INT,
    conditions_scanned INT,
    dependencies_checked INT,
    
    -- Resultados
    opportunities_found INT,
    opportunities_above_threshold INT,
    
    -- Performance
    duration_ms INT,
    
    -- Estado
    status VARCHAR(20),
    error_message TEXT
);

-- Cada oportunidad detectada (incluso las que no ejecutamos)
CREATE TABLE arbitrage_opportunities (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    detected_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    scan_id UUID REFERENCES arbitrage_scans(id),
    
    -- Tipo
    opportunity_type VARCHAR(50) NOT NULL,
    direction VARCHAR(10),  -- 'LONG', 'SHORT'
    
    -- Entidades involucradas
    conditions_involved JSONB NOT NULL,  -- Array de condition_ids
    markets_involved JSONB NOT NULL,  -- Array de market_ids
    dependency_id UUID REFERENCES dependencies(id),  -- Si es combinatorial
    
    -- Snapshot de precios en el momento de detección
    price_snapshot JSONB NOT NULL,  -- {condition_id: {yes: x, no: y}, ...}
    orderbook_snapshot_ids JSONB,  -- Referencias a raw_orderbook_snapshots
    
    -- Cálculos
    profit_per_dollar DECIMAL(20,10) NOT NULL,
    max_profit_at_current_liquidity DECIMAL(30,10),
    min_liquidity_available DECIMAL(30,10),
    estimated_slippage DECIMAL(20,10),
    net_profit_after_slippage DECIMAL(20,10),
    
    -- Posiciones recomendadas
    recommended_positions JSONB NOT NULL,  -- [{condition_id, side, action, size}, ...]
    
    -- Decisión
    meets_threshold BOOLEAN,
    threshold_used DECIMAL(20,10),
    decision VARCHAR(20),  -- 'EXECUTE', 'SKIP', 'MONITOR'
    decision_reason TEXT,
    
    -- Estado
    status VARCHAR(20) DEFAULT 'detected',
    expired_at TIMESTAMPTZ,
    
    -- Para análisis posterior
    block_number_detected BIGINT,
    seconds_since_last_trade INT
);
SELECT create_hypertable('arbitrage_opportunities', 'detected_at');
CREATE INDEX idx_arb_type ON arbitrage_opportunities(opportunity_type);
CREATE INDEX idx_arb_profit ON arbitrage_opportunities(profit_per_dollar DESC);
CREATE INDEX idx_arb_status ON arbitrage_opportunities(status);

-- Por qué NO ejecutamos una oportunidad (para aprender)
CREATE TABLE opportunity_rejections (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    opportunity_id UUID REFERENCES arbitrage_opportunities(id),
    rejected_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    
    rejection_reason VARCHAR(100) NOT NULL,
    rejection_details JSONB,
    
    -- Contexto en el momento del rechazo
    current_prices JSONB,
    current_liquidity JSONB,
    position_status JSONB,  -- Posiciones abiertas que podrían afectar
    
    -- Para análisis de "qué hubiera pasado"
    hypothetical_outcome JSONB  -- Se llena después cuando el mercado resuelve
);
5. Datos de Paper Trading
sql-- ============================================
-- CAPA DE PAPER TRADING: Simulación realista
-- ============================================

-- Sesiones de paper trading
CREATE TABLE paper_trading_sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ended_at TIMESTAMPTZ,
    
    -- Configuración
    initial_balance DECIMAL(30,10) NOT NULL,
    max_position_size DECIMAL(30,10),
    max_daily_loss DECIMAL(30,10),
    slippage_model VARCHAR(50),
    slippage_parameters JSONB,
    
    -- Estado actual
    current_balance DECIMAL(30,10),
    total_pnl DECIMAL(30,10),
    total_trades INT,
    winning_trades INT,
    losing_trades INT,
    
    -- Status
    is_active BOOLEAN DEFAULT TRUE
);

-- Trades de paper trading
CREATE TABLE paper_trades (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id UUID REFERENCES paper_trading_sessions(id),
    opportunity_id UUID REFERENCES arbitrage_opportunities(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    
    -- Estado del trade
    status VARCHAR(20) DEFAULT 'pending',  -- 'pending', 'filled', 'partial', 'cancelled'
    
    -- Resultado agregado
    total_cost DECIMAL(30,10),
    expected_payout DECIMAL(30,10),
    expected_profit DECIMAL(30,10),
    
    -- Cuando se resuelve
    resolved_at TIMESTAMPTZ,
    actual_payout DECIMAL(30,10),
    actual_profit DECIMAL(30,10),
    
    -- Análisis
    slippage_experienced DECIMAL(20,10),
    execution_quality_score DECIMAL(10,6)
);

-- Legs individuales de cada paper trade
CREATE TABLE paper_trade_legs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    paper_trade_id UUID REFERENCES paper_trades(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    
    -- Qué compramos/vendemos
    condition_id UUID REFERENCES conditions(id),
    side VARCHAR(10) NOT NULL,  -- 'YES', 'NO'
    action VARCHAR(10) NOT NULL,  -- 'BUY', 'SELL'
    
    -- Orden
    intended_size DECIMAL(30,10) NOT NULL,
    intended_price DECIMAL(20,10),
    
    -- Fill simulado
    filled_size DECIMAL(30,10),
    average_fill_price DECIMAL(20,10),
    total_cost DECIMAL(30,10),
    
    -- Detalle del fill (cómo caminamos el order book)
    fill_details JSONB,  -- [{price, size, cumulative}, ...]
    
    -- Order book en el momento
    orderbook_snapshot_id UUID,
    
    -- Timing
    simulated_at TIMESTAMPTZ
);

-- Balance histórico (para gráficos)
CREATE TABLE paper_balance_history (
    time TIMESTAMPTZ NOT NULL,
    session_id UUID REFERENCES paper_trading_sessions(id),
    balance DECIMAL(30,10) NOT NULL,
    unrealized_pnl DECIMAL(30,10),
    realized_pnl DECIMAL(30,10),
    open_positions_count INT,
    open_positions_value DECIMAL(30,10)
);
SELECT create_hypertable('paper_balance_history', 'time');

-- Posiciones abiertas de paper trading
CREATE TABLE paper_positions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id UUID REFERENCES paper_trading_sessions(id),
    condition_id UUID REFERENCES conditions(id),
    
    -- Posición
    side VARCHAR(10) NOT NULL,
    size DECIMAL(30,10) NOT NULL,
    average_entry_price DECIMAL(20,10) NOT NULL,
    total_cost DECIMAL(30,10) NOT NULL,
    
    -- Estado
    opened_at TIMESTAMPTZ NOT NULL,
    closed_at TIMESTAMPTZ,
    is_open BOOLEAN DEFAULT TRUE,
    
    -- P&L
    current_price DECIMAL(20,10),
    unrealized_pnl DECIMAL(30,10),
    realized_pnl DECIMAL(30,10),
    
    -- Resolución
    resolved BOOLEAN DEFAULT FALSE,
    resolution_payout DECIMAL(30,10)
);
CREATE INDEX idx_paper_positions_open ON paper_positions(session_id, is_open) WHERE is_open = TRUE;
6. Datos de sistema y auditoría
sql-- ============================================
-- CAPA DE SISTEMA: Logs, errores, métricas
-- ============================================

-- Logs estructurados (todo lo que loguea el sistema)
CREATE TABLE system_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    logged_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    
    -- Clasificación
    level VARCHAR(20) NOT NULL,  -- 'DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL'
    logger_name VARCHAR(200),
    module VARCHAR(200),
    function_name VARCHAR(200),
    line_number INT,
    
    -- Contenido
    message TEXT NOT NULL,
    extra_data JSONB,
    
    -- Contexto
    correlation_id UUID,  -- Para agrupar logs relacionados
    request_id UUID,
    
    -- Error details
    exception_type VARCHAR(200),
    exception_message TEXT,
    stack_trace TEXT
);
SELECT create_hypertable('system_logs', 'logged_at');
CREATE INDEX idx_logs_level ON system_logs(level, logged_at DESC);
CREATE INDEX idx_logs_correlation ON system_logs(correlation_id) WHERE correlation_id IS NOT NULL;

-- Métricas del sistema (series temporales)
CREATE TABLE system_metrics (
    time TIMESTAMPTZ NOT NULL,
    metric_name VARCHAR(200) NOT NULL,
    metric_type VARCHAR(20) NOT NULL,  -- 'counter', 'gauge', 'histogram'
    value DECIMAL(30,10) NOT NULL,
    labels JSONB,
    
    PRIMARY KEY (metric_name, time)
);
SELECT create_hypertable('system_metrics', 'time');

-- Estado de conexiones
CREATE TABLE connection_status (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    checked_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    
    connection_name VARCHAR(100) NOT NULL,  -- 'polymarket_ws', 'alchemy_ws', 'postgres'
    is_connected BOOLEAN NOT NULL,
    latency_ms INT,
    last_message_at TIMESTAMPTZ,
    reconnect_count INT,
    error_message TEXT
);
SELECT create_hypertable('connection_status', 'checked_at');

-- Cambios de configuración
CREATE TABLE config_changes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    changed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    
    config_key VARCHAR(200) NOT NULL,
    old_value JSONB,
    new_value JSONB,
    changed_by VARCHAR(100),
    change_reason TEXT
);

-- Jobs y tareas programadas
CREATE TABLE scheduled_jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_name VARCHAR(200) NOT NULL,
    
    -- Programación
    schedule_cron VARCHAR(100),
    next_run_at TIMESTAMPTZ,
    last_run_at TIMESTAMPTZ,
    
    -- Última ejecución
    last_run_duration_ms INT,
    last_run_status VARCHAR(20),
    last_run_result JSONB,
    last_run_error TEXT,
    
    -- Estado
    is_enabled BOOLEAN DEFAULT TRUE
);

-- Ejecuciones de jobs
CREATE TABLE job_executions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id UUID REFERENCES scheduled_jobs(id),
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    
    -- Resultado
    status VARCHAR(20),
    result JSONB,
    error_message TEXT,
    
    -- Métricas
    duration_ms INT,
    items_processed INT,
    
    -- Logs asociados
    correlation_id UUID
);
SELECT create_hypertable('job_executions', 'started_at');
7. Análisis retrospectivo
sql-- ============================================
-- CAPA DE ANÁLISIS RETROSPECTIVO
-- ============================================

-- Qué hubiera pasado si hubiéramos ejecutado
CREATE TABLE hypothetical_outcomes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    calculated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    
    opportunity_id UUID REFERENCES arbitrage_opportunities(id),
    
    -- Escenario
    scenario_type VARCHAR(50),  -- 'executed_immediately', 'executed_delayed_1m', etc
    assumed_slippage DECIMAL(20,10),
    assumed_position_size DECIMAL(30,10),
    
    -- Resultado hipotético
    hypothetical_cost DECIMAL(30,10),
    hypothetical_payout DECIMAL(30,10),
    hypothetical_profit DECIMAL(30,10),
    
    -- Comparación con decisión real
    actual_decision VARCHAR(20),
    profit_missed DECIMAL(30,10),  -- Si no ejecutamos pero era rentable
    loss_avoided DECIMAL(30,10)   -- Si no ejecutamos y habría sido pérdida
);

-- Análisis de wallets conocidas (arbitrageurs del paper)
CREATE TABLE known_wallets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    address VARCHAR(66) NOT NULL UNIQUE,
    
    label VARCHAR(200),
    wallet_type VARCHAR(50),  -- 'arbitrageur', 'market_maker', 'retail', 'unknown'
    
    -- Estadísticas observadas
    first_seen_at TIMESTAMPTZ,
    last_seen_at TIMESTAMPTZ,
    total_trades INT,
    total_volume DECIMAL(30,10),
    estimated_pnl DECIMAL(30,10),
    
    -- Notas
    notes TEXT
);

-- Trades de wallets conocidas (para aprender de ellas)
CREATE TABLE known_wallet_trades (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    wallet_id UUID REFERENCES known_wallets(id),
    observed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    
    -- El trade
    raw_trade_id UUID REFERENCES raw_trades(id),
    onchain_event_id UUID REFERENCES raw_onchain_events(id),
    
    -- Contexto en el momento
    market_prices_snapshot JSONB,
    
    -- Análisis
    was_arbitrage BOOLEAN,
    arbitrage_type VARCHAR(50),
    estimated_profit DECIMAL(30,10)
);
```

---

## **Estructura actualizada del proyecto**
```
polymarket-arbitrage/
├── docker-compose.yml
├── .env.example
├── alembic.ini
│
├── config/
│   ├── settings.py           # Toda la configuración
│   ├── logging_config.py     # Setup de logging estructurado
│   └── constants.py          # Constantes del sistema
│
├── src/
│   ├── __init__.py
│   │
│   ├── db/
│   │   ├── __init__.py
│   │   ├── session.py        # SQLAlchemy session
│   │   ├── models/           # SQLAlchemy models (uno por tabla)
│   │   │   ├── __init__.py
│   │   │   ├── raw.py        # raw_* tables
│   │   │   ├── markets.py
│   │   │   ├── analysis.py
│   │   │   ├── arbitrage.py
│   │   │   ├── paper_trading.py
│   │   │   └── system.py
│   │   └── repositories/     # Data access layer
│   │       ├── __init__.py
│   │       ├── base.py
│   │       ├── markets.py
│   │       ├── prices.py
│   │       └── ...
│   │
│   ├── ingestion/
│   │   ├── __init__.py
│   │   ├── base.py           # Base class con logging a DB
│   │   ├── polymarket/
│   │   │   ├── client.py
│   │   │   ├── market_sync.py
│   │   │   ├── orderbook_sync.py
│   │   │   └── websocket.py
│   │   └── onchain/
│   │       ├── client.py
│   │       ├── event_decoder.py
│   │       └── sync.py
│   │
│   ├── analysis/
│   │   ├── __init__.py
│   │   ├── embeddings/
│   │   │   ├── generator.py
│   │   │   └── storage.py
│   │   ├── clustering/
│   │   │   ├── runner.py
│   │   │   └── algorithms.py
│   │   └── dependencies/
│   │       ├── detector.py
│   │       ├── llm_client.py
│   │       └── validator.py
│   │
│   ├── arbitrage/
│   │   ├── __init__.py
│   │   ├── scanner.py        # Orquesta los detectores
│   │   ├── detectors/
│   │   │   ├── base.py
│   │   │   ├── single_condition.py
│   │   │   ├── market_rebalancing.py
│   │   │   └── combinatorial.py
│   │   ├── scorer.py         # Puntúa oportunidades
│   │   └── decision.py       # Decide si ejecutar
│   │
│   ├── paper_trading/
│   │   ├── __init__.py
│   │   ├── engine.py         # Motor principal
│   │   ├── fill_simulator.py # Simula fills realistas
│   │   ├── position_manager.py
│   │   └── pnl_tracker.py
│   │
│   ├── monitoring/
│   │   ├── __init__.py
│   │   ├── metrics.py
│   │   ├── health_checks.py
│   │   └── alerting.py
│   │
│   └── utils/
│       ├── __init__.py
│       ├── logging.py        # Custom logger que guarda a DB
│       ├── correlation.py    # Correlation ID tracking
│       └── timing.py         # Decoradores para medir tiempo
│
├── migrations/
│   └── versions/             # Alembic migrations
│
├── scripts/
│   ├── setup_db.py
│   ├── backfill_historical.py
│   └── run_analysis.py
│
└── tests/

Plan revisado (solo paper trading)
SemanaFocoTablas principalesValidación1DB + InfraestructuraTodas las tablas creadasMigrations corren, pgvector funciona2Raw data ingestionraw_* tablesDatos fluyendo, snapshots guardándose3Data processingmarkets, conditions, price_candlesDatos normalizados correctos4Dependency detectionembeddings, llm_calls, dependenciesEncontrar dependencias conocidas5Arbitrage detectionarbitrage_* tablesDetectar oportunidades en histórico6Paper tradingpaper_* tablesSimular trades con fills realistas7Backtestinghypothetical_outcomesP&L histórico calculado8DashboardGrafana queriesVisualización de todo



hablemos de la parte matematica, sobre todo de la 3. como detectamos que un market esta relacionado de alguna manera con el otro, para saber que preguntarle al LLM?

10:32

Desglosó embeddings, similaridad coseno y clustering para filtrar mercados relacionados.
11s





Buena pregunta. El LLM es caro y lento. No podemos preguntarle por cada par posible. Necesitamos filtrar primero.

El problema de escala
17,218 condiciones en el dataset del paper

Pares posibles = n × (n-1) / 2 = 148,180,653 pares

Si cada llamada LLM cuesta $0.01 y tarda 2 segundos:
  - Costo: $1.48 millones
  - Tiempo: 9.4 años

Obviamente imposible.
La estrategia de filtrado (del paper)
El paper usa una cascada de filtros, cada uno más caro pero más preciso:

148M pares posibles
       │
       ▼ Filtro 1: Misma fecha de resolución
   ~500K pares
       │
       ▼ Filtro 2: Mismo topic
   ~50K pares
       │
       ▼ Filtro 3: Similaridad semántica > threshold
   ~2,500 pares
       │
       ▼ LLM: Análisis lógico
   ~1,576 dependientes (según el LLM)
       │
       ▼ Validación manual
   13 explotables confirmados
Filtro 1: Fecha de resolución
Esto es lógico puro, no matemático:

Si Market A resuelve el 5 de noviembre
Y Market B resuelve el 15 de diciembre

→ No pueden tener dependencia lógica directa
  (el outcome de A ya se conoce antes de que B resuelva)
Implementación:

python
def same_resolution_window(market_a, market_b, window_hours=24):
    """Dos mercados deben resolver aproximadamente al mismo tiempo."""
    delta = abs(market_a.end_date - market_b.end_date)
    return delta.total_seconds() < window_hours * 3600
```

**Coste:** O(1) por par, básicamente gratis.

---

## **Filtro 2: Mismo topic**

El paper usa embeddings para clasificar mercados en topics:
```
Topics de Polymarket: Politics, Sports, Crypto, Economy, Culture, Technology, Twitter
Matemática: Clasificación por similaridad coseno

python
import numpy as np

def cosine_similarity(vec_a, vec_b):
    """Similaridad coseno entre dos vectores."""
    dot = np.dot(vec_a, vec_b)
    norm_a = np.linalg.norm(vec_a)
    norm_b = np.linalg.norm(vec_b)
    return dot / (norm_a * norm_b)

def classify_topic(market_question, topic_embeddings, embedding_model):
    """Clasifica un mercado en el topic más cercano."""
    
    # Generar embedding de la pregunta
    question_emb = embedding_model.encode(market_question)
    
    # Comparar con cada topic
    similarities = {}
    for topic, topic_emb in topic_embeddings.items():
        similarities[topic] = cosine_similarity(question_emb, topic_emb)
    
    # Retornar el topic con mayor similaridad
    return max(similarities, key=similarities.get)
```

**Ejemplo:**
```
Market: "Will Trump win Pennsylvania?"
Embeddings de topics:
  - "Politics" → similarity = 0.89
  - "Sports"   → similarity = 0.12
  - "Crypto"   → similarity = 0.08

→ Clasificado como "Politics"
```

**Coste:** O(n × k) donde n = mercados, k = topics. Muy barato.

---

## **Filtro 3: Similaridad semántica entre mercados**

Aquí es donde se pone interesante. Queremos encontrar pares de mercados que "hablen de lo mismo".

### **El espacio de embeddings**

Un embedding convierte texto en un vector de alta dimensión (típicamente 768-1024 dimensiones) donde textos semánticamente similares están cerca.
```
"Will Trump win Pennsylvania?"     → [0.12, -0.34, 0.56, ..., 0.23]  (1024 dims)
"Will GOP win PA by 5+ points?"    → [0.14, -0.31, 0.54, ..., 0.21]  (1024 dims)
"Will Bitcoin reach $100k?"        → [-0.45, 0.67, -0.12, ..., 0.89] (1024 dims)

Distancia(Trump-PA, GOP-PA) = 0.08  ← Cerca, probablemente relacionados
Distancia(Trump-PA, Bitcoin) = 1.45  ← Lejos, no relacionados
```

### **Similaridad coseno vs distancia euclidiana**

Para embeddings normalizados, usamos **similaridad coseno**:
```
                    A · B
cos(θ) = ─────────────────────
          ||A|| × ||B||

Rango: [-1, 1]
  - 1.0  = idénticos
  - 0.0  = ortogonales (sin relación)
  - -1.0 = opuestos
```

**¿Por qué coseno y no euclidiana?**
```
Euclidiana mide magnitud + dirección
Coseno mide solo dirección

Para semántica, nos importa la dirección (el "significado"),
no la magnitud (que puede variar por longitud de texto).
Búsqueda eficiente de vecinos cercanos
Con 17K mercados, calcular todas las similaridades es O(n²) = 296M operaciones.

Solución: Approximate Nearest Neighbors (ANN)

python
# Usando FAISS (Facebook AI Similarity Search)
import faiss

def build_similarity_index(embeddings):
    """Construye índice para búsqueda rápida de vecinos."""
    
    dimension = embeddings.shape[1]  # e.g., 1024
    
    # Índice con producto interno (equivalente a coseno para vectores normalizados)
    index = faiss.IndexFlatIP(dimension)
    
    # Normalizar embeddings
    faiss.normalize_L2(embeddings)
    
    # Añadir al índice
    index.add(embeddings)
    
    return index

def find_similar_markets(index, query_embedding, k=10, threshold=0.7):
    """Encuentra los k mercados más similares por encima del threshold."""
    
    faiss.normalize_L2(query_embedding.reshape(1, -1))
    
    # Buscar k vecinos más cercanos
    similarities, indices = index.search(query_embedding.reshape(1, -1), k)
    
    # Filtrar por threshold
    results = []
    for sim, idx in zip(similarities[0], indices[0]):
        if sim >= threshold:
            results.append((idx, sim))
    
    return results
```

**Complejidad:** O(n log n) en lugar de O(n²). Para 17K mercados, esto es ~100x más rápido.

---

## **El problema: Similaridad ≠ Dependencia lógica**

Aquí está la trampa. Dos mercados pueden ser muy similares semánticamente pero NO tener dependencia lógica:
```
Market A: "Will Trump win Pennsylvania?"
Market B: "Will Trump win Michigan?"

Similaridad semántica: 0.95 (muy alta)
Dependencia lógica: NINGUNA (son estados independientes)
```

Por otro lado:
```
Market A: "Will Trump win Pennsylvania?"
Market B: "Will GOP win Pennsylvania by 5+ points?"

Similaridad semántica: 0.82 (alta)
Dependencia lógica: SÍ (B=TRUE implica A=TRUE)
Por eso necesitamos el LLM: La similaridad semántica filtra candidatos, pero solo el razonamiento lógico puede determinar dependencia real.

Señales adicionales de posible dependencia
Más allá de la similaridad pura, hay patrones que sugieren dependencia:

1. Entidades compartidas
python
import spacy

nlp = spacy.load("en_core_web_sm")

def extract_entities(text):
    """Extrae entidades nombradas del texto."""
    doc = nlp(text)
    return {
        'persons': [ent.text for ent in doc.ents if ent.label_ == 'PERSON'],
        'orgs': [ent.text for ent in doc.ents if ent.label_ == 'ORG'],
        'gpes': [ent.text for ent in doc.ents if ent.label_ == 'GPE'],  # Lugares
        'dates': [ent.text for ent in doc.ents if ent.label_ == 'DATE'],
    }

def entity_overlap(market_a, market_b):
    """Calcula solapamiento de entidades entre dos mercados."""
    
    entities_a = extract_entities(market_a.question)
    entities_b = extract_entities(market_b.question)
    
    # Unir todas las entidades
    all_a = set(entities_a['persons'] + entities_a['orgs'] + entities_a['gpes'])
    all_b = set(entities_b['persons'] + entities_b['orgs'] + entities_b['gpes'])
    
    if not all_a or not all_b:
        return 0.0
    
    # Jaccard similarity
    intersection = len(all_a & all_b)
    union = len(all_a | all_b)
    
    return intersection / union
```

**Ejemplo:**
```
Market A: "Will Trump win Pennsylvania?"
  Entities: {Trump, Pennsylvania}

Market B: "Will Harris win Pennsylvania?"
  Entities: {Harris, Pennsylvania}

Overlap: {Pennsylvania} / {Trump, Harris, Pennsylvania} = 1/3 = 0.33

Market C: "Will GOP win Pennsylvania by 5+?"
  Entities: {GOP, Pennsylvania}

Overlap A-C: {Pennsylvania} / {Trump, GOP, Pennsylvania} = 1/3 = 0.33
Hmm, el overlap es igual. Necesitamos más señales.

2. Patrones lingüísticos de implicación
Ciertas estructuras sugieren dependencia:

python
IMPLICATION_PATTERNS = [
    # "X by Y margin" implica "X wins"
    (r"(.+) by (\d+)\+? points?", r"\1"),
    
    # "X wins championship" implica "X reaches final"
    (r"(.+) wins? (?:the )?championship", r"\1 reaches? final"),
    
    # "X and Y" implica "X" y "Y" por separado
    (r"(.+) and (.+) both", [r"\1", r"\2"]),
]

def detect_linguistic_implication(market_a, market_b):
    """Detecta si el texto de A sugiere implicación con B."""
    
    for pattern, implies_pattern in IMPLICATION_PATTERNS:
        match_a = re.search(pattern, market_a.question, re.IGNORECASE)
        if match_a:
            implied = match_a.expand(implies_pattern)
            if implied.lower() in market_b.question.lower():
                return True, pattern
    
    return False, None
3. Números y comparaciones
python
def extract_numeric_conditions(text):
    """Extrae condiciones numéricas del texto."""
    
    patterns = [
        r'(\d+)\+?\s*points?',           # "5+ points"
        r'more than\s*(\d+)',             # "more than 3"
        r'at least\s*(\d+)',              # "at least 2"
        r'(\d+)\s*or more',               # "3 or more"
        r'over\s*(\d+)',                  # "over 50%"
        r'under\s*(\d+)',                 # "under 10"
    ]
    
    conditions = []
    for pattern in patterns:
        matches = re.findall(pattern, text, re.IGNORECASE)
        conditions.extend(matches)
    
    return conditions
Si Market A tiene "wins" y Market B tiene "wins by 5+", la presencia de números sugiere una relación de refinamiento.

El pipeline completo de candidatos
python
class DependencyCandidateFinder:
    
    def __init__(self, embedding_model, similarity_threshold=0.75):
        self.embedding_model = embedding_model
        self.similarity_threshold = similarity_threshold
        self.faiss_index = None
        
    def find_candidates(self, markets):
        """Encuentra pares candidatos para análisis LLM."""
        
        candidates = []
        
        # Paso 1: Agrupar por fecha de resolución
        by_date = self.group_by_resolution_date(markets)
        
        for date, date_markets in by_date.items():
            
            # Paso 2: Agrupar por topic dentro de cada fecha
            by_topic = self.group_by_topic(date_markets)
            
            for topic, topic_markets in by_topic.items():
                
                # Paso 3: Calcular embeddings
                embeddings = self.compute_embeddings(topic_markets)
                
                # Paso 4: Construir índice FAISS
                index = self.build_faiss_index(embeddings)
                
                # Paso 5: Para cada mercado, encontrar vecinos cercanos
                for i, market in enumerate(topic_markets):
                    neighbors = self.find_neighbors(index, embeddings[i], k=20)
                    
                    for j, similarity in neighbors:
                        if j <= i:  # Evitar duplicados
                            continue
                            
                        market_b = topic_markets[j]
                        
                        # Paso 6: Scoring adicional
                        score = self.compute_candidate_score(
                            market, market_b, similarity
                        )
                        
                        if score >= self.similarity_threshold:
                            candidates.append(CandidatePair(
                                market_a=market,
                                market_b=market_b,
                                semantic_similarity=similarity,
                                candidate_score=score,
                                reason=self.explain_candidate(market, market_b)
                            ))
        
        # Ordenar por score descendente
        candidates.sort(key=lambda x: x.candidate_score, reverse=True)
        
        return candidates
    
    def compute_candidate_score(self, market_a, market_b, semantic_sim):
        """Combina múltiples señales en un score único."""
        
        # Peso base: similaridad semántica
        score = semantic_sim * 0.5
        
        # Bonus por entidades compartidas
        entity_overlap = self.compute_entity_overlap(market_a, market_b)
        score += entity_overlap * 0.2
        
        # Bonus por patrones de implicación
        has_implication, _ = self.detect_implication_pattern(market_a, market_b)
        if has_implication:
            score += 0.2
        
        # Bonus si uno tiene condiciones numéricas y otro no
        nums_a = self.extract_numeric_conditions(market_a.question)
        nums_b = self.extract_numeric_conditions(market_b.question)
        if (nums_a and not nums_b) or (nums_b and not nums_a):
            score += 0.1  # Posible relación de refinamiento
        
        return min(score, 1.0)
    
    def explain_candidate(self, market_a, market_b):
        """Genera explicación de por qué este par es candidato."""
        
        reasons = []
        
        sim = self.compute_semantic_similarity(market_a, market_b)
        reasons.append(f"Semantic similarity: {sim:.2f}")
        
        overlap = self.compute_entity_overlap(market_a, market_b)
        if overlap > 0:
            reasons.append(f"Entity overlap: {overlap:.2f}")
        
        has_impl, pattern = self.detect_implication_pattern(market_a, market_b)
        if has_impl:
            reasons.append(f"Implication pattern detected: {pattern}")
        
        return "; ".join(reasons)
Visualización del espacio de mercados
Para entender mejor qué está pasando, podemos proyectar los embeddings a 2D:

python
from sklearn.manifold import TSNE
import matplotlib.pyplot as plt

def visualize_market_space(markets, embeddings, dependencies):
    """Visualiza mercados en 2D, coloreados por topic, con dependencias."""
    
    # Reducir dimensionalidad
    tsne = TSNE(n_components=2, random_state=42, perplexity=30)
    coords_2d = tsne.fit_transform(embeddings)
    
    # Colores por topic
    topic_colors = {
        'Politics': 'red',
        'Sports': 'blue',
        'Crypto': 'orange',
        'Economy': 'green',
        'Culture': 'purple',
        'Technology': 'cyan',
        'Twitter': 'pink',
    }
    
    fig, ax = plt.subplots(figsize=(15, 15))
    
    # Plotear cada mercado
    for i, market in enumerate(markets):
        color = topic_colors.get(market.topic, 'gray')
        ax.scatter(coords_2d[i, 0], coords_2d[i, 1], c=color, alpha=0.5, s=20)
    
    # Dibujar líneas entre mercados dependientes
    for dep in dependencies:
        idx_a = markets.index(dep.market_a)
        idx_b = markets.index(dep.market_b)
        ax.plot(
            [coords_2d[idx_a, 0], coords_2d[idx_b, 0]],
            [coords_2d[idx_a, 1], coords_2d[idx_b, 1]],
            'k-', alpha=0.3, linewidth=0.5
        )
    
    ax.set_title("Market Embedding Space (t-SNE)")
    plt.savefig("market_space.png", dpi=150)
```

---

## **Resumen del flujo matemático**
```
┌─────────────────────────────────────────────────────────────┐
│                     17,218 MERCADOS                          │
└─────────────────────────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────┐
│  FILTRO 1: Fecha de resolución                              │
│  Matemática: |date_a - date_b| < 24 horas                   │
│  Costo: O(1)                                                │
└─────────────────────────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────┐
│  FILTRO 2: Mismo topic                                      │
│  Matemática: argmax_t(cos(emb_market, emb_topic_t))         │
│  Costo: O(n × k)                                            │
└─────────────────────────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────┐
│  FILTRO 3: Embeddings + similaridad coseno                  │
│                                                             │
│  1. Encode: text → R^1024                                   │
│     emb = model.encode(market.question)                     │
│                                                             │
│  2. Normalizar: emb = emb / ||emb||                         │
│                                                             │
│  3. Similaridad: cos(a,b) = a · b  (ya normalizados)        │
│                                                             │
│  4. ANN search: FAISS IndexFlatIP para O(n log n)           │
│                                                             │
│  Costo: O(n log n)                                          │
└─────────────────────────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────┐
│  FILTRO 4: Scoring multi-señal                              │
│                                                             │
│  score = 0.5 × semantic_sim                                 │
│        + 0.2 × entity_overlap (Jaccard)                     │
│        + 0.2 × has_implication_pattern                      │
│        + 0.1 × numeric_refinement                           │
│                                                             │
│  Candidato si score > 0.75                                  │
└─────────────────────────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────┐
│  ~2,500 CANDIDATOS → LLM                                    │
│                                                             │
│  El LLM hace el razonamiento lógico real:                   │
│  "¿Qué combinaciones de outcomes son posibles?"             │
└─────────────────────────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────┐
│  ~1,576 DEPENDIENTES (según LLM)                            │
│  ~13 EXPLOTABLES (verificación manual)                      │
└─────────────────────────────────────────────────────────────┘
¿Quieres que profundicemos en alguna parte específica? Por ejemplo:

La matemática de los embeddings (cómo transformers generan representaciones)
FAISS y approximate nearest neighbors
El scoring multi-señal y cómo calibrar los pesos
de momento queda claro. En que parte del sistema hacemos esto? en que capa?

10:35

Localizó el proceso en la capa de análisis del sistema.




Vamos a ubicarlo claramente en la arquitectura.

El flujo completo por capas
┌─────────────────────────────────────────────────────────────────────────────┐
│                           CAPA DE INGESTION                                  │
│                                                                             │
│   Lee de: Polymarket API, Polygon RPC                                       │
│   Escribe a: raw_*, markets, conditions, prices                             │
│                                                                             │
│   ┌─────────────────┐    ┌─────────────────┐    ┌─────────────────┐        │
│   │  Market Sync    │    │  Price Feed     │    │  OnChain Sync   │        │
│   │                 │    │                 │    │                 │        │
│   │  • Cada 5 min   │    │  • WebSocket    │    │  • Cada bloque  │        │
│   │  • Metadata     │    │  • Orderbooks   │    │  • Events       │        │
│   └────────┬────────┘    └────────┬────────┘    └────────┬────────┘        │
│            │                      │                      │                  │
│            ▼                      ▼                      ▼                  │
│   ┌─────────────────────────────────────────────────────────────────┐      │
│   │                         POSTGRESQL                               │      │
│   │  raw_market_snapshots, raw_orderbook_snapshots, raw_trades,     │      │
│   │  raw_onchain_events, markets, conditions, price_candles         │      │
│   └─────────────────────────────────────────────────────────────────┘      │
└─────────────────────────────────────────────────────────────────────────────┘
                                     │
                                     │ Trigger: Nuevo mercado detectado
                                     │          o Scan programado
                                     ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                      CAPA DE ANÁLISIS (DEPENDENCIAS)                         │
│                                                                             │
│   src/analysis/dependencies/                                                │
│                                                                             │
│   ┌─────────────────────────────────────────────────────────────────┐      │
│   │  PASO 1: Embedding Generator                                     │      │
│   │  src/analysis/embeddings/generator.py                           │      │
│   │                                                                  │      │
│   │  Lee: markets.question, conditions.outcome_description          │      │
│   │  Escribe: embeddings                                            │      │
│   │  Ejecuta: Al detectar mercado nuevo sin embedding               │      │
│   │  Modelo: Mistral-Embed (API) o local                            │      │
│   └─────────────────────────────────────────────────────────────────┘      │
│                                     │                                       │
│                                     ▼                                       │
│   ┌─────────────────────────────────────────────────────────────────┐      │
│   │  PASO 2: Topic Classifier                                        │      │
│   │  src/analysis/clustering/topic_classifier.py                    │      │
│   │                                                                  │      │
│   │  Lee: embeddings                                                │      │
│   │  Escribe: markets.topic                                         │      │
│   │  Ejecuta: Después de generar embedding                          │      │
│   │  Matemática: argmax cosine similarity vs topic embeddings       │      │
│   └─────────────────────────────────────────────────────────────────┘      │
│                                     │                                       │
│                                     ▼                                       │
│   ┌─────────────────────────────────────────────────────────────────┐      │
│   │  PASO 3: Candidate Finder                                        │      │
│   │  src/analysis/dependencies/candidate_finder.py                  │      │
│   │                                                                  │      │
│   │  Lee: markets, embeddings                                       │      │
│   │  Escribe: market_pairs_evaluated (con is_dependent=NULL)        │      │
│   │  Ejecuta: Job programado (cada hora) o al añadir mercados       │      │
│   │                                                                  │      │
│   │  Lógica:                                                        │      │
│   │    1. Agrupar por end_date ± 24h                                │      │
│   │    2. Agrupar por topic                                         │      │
│   │    3. FAISS ANN search (cosine > 0.7)                           │      │
│   │    4. Multi-signal scoring                                      │      │
│   │    5. Filtrar score > threshold                                 │      │
│   └─────────────────────────────────────────────────────────────────┘      │
│                                     │                                       │
│                                     ▼                                       │
│   ┌─────────────────────────────────────────────────────────────────┐      │
│   │  PASO 4: LLM Dependency Analyzer                                 │      │
│   │  src/analysis/dependencies/llm_analyzer.py                      │      │
│   │                                                                  │      │
│   │  Lee: market_pairs_evaluated (donde is_dependent IS NULL)       │      │
│   │  Escribe: llm_calls, market_pairs_evaluated, dependencies       │      │
│   │  Ejecuta: Job programado o bajo demanda                         │      │
│   │                                                                  │      │
│   │  Lógica:                                                        │      │
│   │    1. Tomar batch de pares pendientes                           │      │
│   │    2. Llamar Claude API con prompt estructurado                 │      │
│   │    3. Parsear respuesta JSON                                    │      │
│   │    4. Validar lógica (exactamente 1 TRUE por mercado)           │      │
│   │    5. Si dependiente → insertar en dependencies                 │      │
│   │    6. Actualizar market_pairs_evaluated.is_dependent            │      │
│   └─────────────────────────────────────────────────────────────────┘      │
│                                                                             │
└─────────────────────────────────────────────────────────────────────────────┘
                                     │
                                     │ Las dependencias detectadas alimentan
                                     │ el detector de arbitraje combinatorial
                                     ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                      CAPA DE ARBITRAJE                                       │
│                                                                             │
│   src/arbitrage/                                                            │
│                                                                             │
│   ┌─────────────────────────────────────────────────────────────────┐      │
│   │  Arbitrage Scanner                                               │      │
│   │  src/arbitrage/scanner.py                                       │      │
│   │                                                                  │      │
│   │  Lee: price_candles, dependencies, conditions                   │      │
│   │  Escribe: arbitrage_scans, arbitrage_opportunities              │      │
│   │  Ejecuta: Continuamente (cada segundo) o por evento de precio   │      │
│   │                                                                  │      │
│   │  Detectores:                                                    │      │
│   │    • SingleConditionDetector (YES + NO ≠ $1)                    │      │
│   │    • MarketRebalancingDetector (Σ YES ≠ $1)                     │      │
│   │    • CombinatorialDetector (usa dependencies)  ◄── USA ESTO     │      │
│   └─────────────────────────────────────────────────────────────────┘      │
│                                                                             │
└─────────────────────────────────────────────────────────────────────────────┘
Estructura de archivos para la capa de análisis
src/analysis/
│
├── __init__.py
│
├── embeddings/
│   ├── __init__.py
│   ├── generator.py          # Genera embeddings para textos nuevos
│   ├── models.py             # Wrappers para diferentes modelos (Mistral, OpenAI, local)
│   └── storage.py            # Lee/escribe de tabla embeddings
│
├── clustering/
│   ├── __init__.py
│   ├── topic_classifier.py   # Clasifica mercados en topics
│   ├── similarity_index.py   # Wrapper de FAISS
│   └── algorithms.py         # K-means, DBSCAN si los necesitamos
│
├── dependencies/
│   ├── __init__.py
│   ├── candidate_finder.py   # Filtros 1-4: encuentra pares candidatos
│   ├── signals.py            # Extracción de señales (entities, patterns, numbers)
│   ├── scorer.py             # Combina señales en score
│   ├── llm_analyzer.py       # Llama al LLM para análisis lógico
│   ├── llm_prompts.py        # Prompts estructurados
│   ├── validator.py          # Valida respuestas del LLM
│   └── orchestrator.py       # Orquesta todo el pipeline
│
└── jobs/
    ├── __init__.py
    ├── embedding_job.py      # Job: generar embeddings pendientes
    ├── candidate_job.py      # Job: encontrar nuevos candidatos
    └── llm_analysis_job.py   # Job: analizar candidatos con LLM
Flujo de datos entre tablas
                    INGESTION
                        │
                        ▼
┌─────────────────────────────────────┐
│            markets                   │
│  • polymarket_id                    │
│  • question          ◄──────────────┼─── Texto para embedding
│  • topic (NULL inicialmente)        │
│  • end_date                         │
└─────────────────────────────────────┘
                        │
          ┌─────────────┴─────────────┐
          │                           │
          ▼                           ▼
┌──────────────────────┐    ┌──────────────────────┐
│     embeddings       │    │     conditions       │
│  • source_type       │    │  • market_id         │
│  • source_id ────────┼────│  • outcome_desc ─────┼─── Texto para embedding
│  • embedding (vector)│    │                      │
└──────────────────────┘    └──────────────────────┘
          │
          │ FAISS index + filtering
          ▼
┌─────────────────────────────────────┐
│      market_pairs_evaluated         │
│  • market_a_id                      │
│  • market_b_id                      │
│  • evaluation_reason                │
│  • is_dependent (NULL → pendiente)  │◄─── Candidatos sin analizar
└─────────────────────────────────────┘
          │
          │ LLM analysis
          ▼
┌─────────────────────────────────────┐
│          llm_calls                  │
│  • market_pair_id                   │
│  • prompt                           │
│  • response_json                    │
│  • tokens, cost, latency            │
└─────────────────────────────────────┘
          │
          │ Si is_dependent = TRUE
          ▼
┌─────────────────────────────────────┐
│        dependencies                 │
│  • market_a_id                      │
│  • market_b_id                      │
│  • valid_outcomes (JSONB)           │◄─── Usado por CombinatorialDetector
│  • llm_call_id                      │
│  • is_active                        │
└─────────────────────────────────────┘
          │
          │ Alimenta
          ▼
┌─────────────────────────────────────┐
│   CombinatorialDetector             │
│   (src/arbitrage/detectors/)        │
│                                     │
│   Para cada dependency activa:      │
│     1. Obtener precios actuales     │
│     2. Verificar si hay arbitraje   │
│     3. Calcular posiciones óptimas  │
└─────────────────────────────────────┘
Timing: ¿Cuándo se ejecuta cada parte?
┌────────────────────────────────────────────────────────────────────────────┐
│                           TIEMPO                                            │
├────────────────────────────────────────────────────────────────────────────┤
│                                                                            │
│  CONTINUO (cada segundo):                                                  │
│    • Price Feed (WebSocket)                                                │
│    • Arbitrage Scanner (single condition, market rebalancing)              │
│                                                                            │
│  CADA BLOQUE (~2 segundos):                                                │
│    • OnChain Sync                                                          │
│    • VWAP calculation                                                      │
│                                                                            │
│  CADA 5 MINUTOS:                                                           │
│    • Market Sync (nuevos mercados)                                         │
│    • Embedding generation (para mercados nuevos)                           │
│    • Topic classification (para mercados nuevos)                           │
│                                                                            │
│  CADA HORA:                                                                │
│    • Candidate Finder (buscar nuevos pares candidatos)                     │
│    • LLM Analysis (analizar candidatos pendientes, batch de ~50)           │
│    • Actualizar índice FAISS                                               │
│                                                                            │
│  CADA DÍA:                                                                 │
│    • Limpiar dependencias expiradas (mercados cerrados)                    │
│    • Recalcular embeddings si hay nuevo modelo                             │
│    • Generar reports                                                       │
│                                                                            │
│  BAJO DEMANDA:                                                             │
│    • Análisis manual de pares específicos                                  │
│    • Re-análisis de falsos negativos                                       │
│                                                                            │
└────────────────────────────────────────────────────────────────────────────┘
El orquestador
python
# src/analysis/dependencies/orchestrator.py

class DependencyOrchestrator:
    """
    Orquesta todo el pipeline de detección de dependencias.
    
    Puede correrse como job programado o bajo demanda.
    """
    
    def __init__(
        self,
        embedding_generator: EmbeddingGenerator,
        topic_classifier: TopicClassifier,
        candidate_finder: CandidateFinder,
        llm_analyzer: LLMAnalyzer,
        db_session: Session,
    ):
        self.embedding_generator = embedding_generator
        self.topic_classifier = topic_classifier
        self.candidate_finder = candidate_finder
        self.llm_analyzer = llm_analyzer
        self.db = db_session
        
    async def run_full_pipeline(self, market_ids: list[UUID] = None):
        """
        Ejecuta el pipeline completo para mercados específicos o todos los nuevos.
        """
        
        correlation_id = uuid4()
        log.info(f"Starting dependency pipeline", correlation_id=correlation_id)
        
        # Paso 1: Generar embeddings pendientes
        markets_without_embeddings = await self.get_markets_without_embeddings(market_ids)
        
        for market in markets_without_embeddings:
            await self.embedding_generator.generate_for_market(market)
            await self.topic_classifier.classify(market)
        
        log.info(f"Generated embeddings for {len(markets_without_embeddings)} markets")
        
        # Paso 2: Encontrar candidatos
        new_candidates = await self.candidate_finder.find_new_candidates(market_ids)
        
        log.info(f"Found {len(new_candidates)} new candidate pairs")
        
        # Paso 3: Guardar candidatos
        for candidate in new_candidates:
            await self.save_candidate(candidate)
        
        # Paso 4: Analizar con LLM (en batches)
        pending_pairs = await self.get_pending_pairs(limit=50)
        
        for pair in pending_pairs:
            result = await self.llm_analyzer.analyze(pair)
            await self.save_analysis_result(pair, result)
            
            if result.is_dependent:
                await self.create_dependency(pair, result)
        
        log.info(f"Analyzed {len(pending_pairs)} pairs with LLM")
        
        return DependencyPipelineResult(
            embeddings_generated=len(markets_without_embeddings),
            candidates_found=len(new_candidates),
            pairs_analyzed=len(pending_pairs),
            dependencies_found=sum(1 for p in pending_pairs if p.is_dependent),
        )
    
    async def run_incremental(self):
        """
        Versión incremental: solo procesa lo nuevo desde última ejecución.
        Diseñada para correr cada hora.
        """
        
        # Solo mercados creados en última hora
        recent_markets = await self.get_recent_markets(hours=1)
        
        if recent_markets:
            await self.run_full_pipeline(market_ids=[m.id for m in recent_markets])
        
        # Analizar candidatos pendientes
        pending = await self.get_pending_pairs(limit=50)
        
        for pair in pending:
            result = await self.llm_analyzer.analyze(pair)
            await self.save_analysis_result(pair, result)
```

---

## **Diagrama resumen**
```
┌──────────────────────────────────────────────────────────────────┐
│                                                                  │
│                     CAPA DE INGESTION                            │
│                     (Datos crudos)                               │
│                                                                  │
└──────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌──────────────────────────────────────────────────────────────────┐
│                                                                  │
│                     CAPA DE ANÁLISIS                             │
│                     (Detección de dependencias)                  │
│                                                                  │
│   ┌────────────┐  ┌────────────┐  ┌────────────┐  ┌──────────┐  │
│   │ Embeddings │─►│  Clustering │─►│ Candidates │─►│   LLM    │  │
│   │            │  │  + FAISS   │  │  Scoring   │  │ Analysis │  │
│   └────────────┘  └────────────┘  └────────────┘  └──────────┘  │
│         │               │               │               │        │
│         ▼               ▼               ▼               ▼        │
│   ┌──────────────────────────────────────────────────────────┐  │
│   │                     POSTGRESQL                            │  │
│   │  embeddings │ market_pairs_evaluated │ llm_calls │ deps  │  │
│   └──────────────────────────────────────────────────────────┘  │
│                                                                  │
└──────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌──────────────────────────────────────────────────────────────────┐
│                                                                  │
│                     CAPA DE ARBITRAJE                            │
│                     (Usa dependencies para combinatorial)        │
│                                                                  │
└──────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌──────────────────────────────────────────────────────────────────┐
│                                                                  │
│                     CAPA DE PAPER TRADING                        │
│                     (Simula ejecución)                           │
│                                                                  │
└──────────────────────────────────────────────────────────────────┘

