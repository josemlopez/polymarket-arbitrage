#!/bin/bash
# Run all Polymarket arbitrage system components

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
cd "$PROJECT_DIR"

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

echo -e "${GREEN}Starting Polymarket Arbitrage System${NC}"
echo "========================================="

# Check if Docker is running
if ! docker ps &> /dev/null; then
    echo -e "${RED}Error: Docker is not running${NC}"
    exit 1
fi

# Start database if not running
if ! docker ps | grep -q polymarket_db; then
    echo -e "${YELLOW}Starting database...${NC}"
    docker-compose up -d
    sleep 3
fi

echo -e "${GREEN}Database is running${NC}"

# Create log directory
mkdir -p logs

# Function to start a component in background
start_component() {
    local name=$1
    local module=$2
    local log_file="logs/${name}.log"

    # Kill existing process if running
    pkill -f "python.*${module}" 2>/dev/null || true

    echo -e "Starting ${name}..."
    python3 -m "$module" >> "$log_file" 2>&1 &
    echo $! > "logs/${name}.pid"
    sleep 1

    if ps -p $(cat "logs/${name}.pid") > /dev/null 2>&1; then
        echo -e "  ${GREEN}✓ ${name} started (PID: $(cat logs/${name}.pid))${NC}"
    else
        echo -e "  ${RED}✗ ${name} failed to start${NC}"
        cat "$log_file" | tail -10
    fi
}

# Start all components
start_component "price_feed" "src.ingestion.price_feed"
start_component "orderbook_sync" "src.ingestion.orderbook_sync"
start_component "scanner" "src.arbitrage.scanner"
start_component "pnl_tracker" "src.paper_trading.pnl_tracker"

echo ""
echo -e "${GREEN}All components started!${NC}"
echo ""
echo "Logs are in: $PROJECT_DIR/logs/"
echo ""
echo "To view dashboard: python3 -m src.dashboard"
echo "To stop all: $SCRIPT_DIR/stop_all.sh"
echo ""

# Optionally start dashboard
if [[ "$1" == "--dashboard" ]]; then
    echo "Starting dashboard..."
    python3 -m src.dashboard
fi
