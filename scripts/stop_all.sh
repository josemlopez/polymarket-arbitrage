#!/bin/bash
# Stop all Polymarket arbitrage system components

RED='\033[0;31m'
GREEN='\033[0;32m'
NC='\033[0m'

echo "Stopping Polymarket Arbitrage System..."

# Kill all components
pkill -f "python.*src.ingestion.price_feed" 2>/dev/null && echo -e "${GREEN}✓ Price Feed stopped${NC}" || echo "  Price Feed not running"
pkill -f "python.*src.ingestion.orderbook_sync" 2>/dev/null && echo -e "${GREEN}✓ Orderbook Sync stopped${NC}" || echo "  Orderbook Sync not running"
pkill -f "python.*src.arbitrage.scanner" 2>/dev/null && echo -e "${GREEN}✓ Scanner stopped${NC}" || echo "  Scanner not running"
pkill -f "python.*src.paper_trading.pnl_tracker" 2>/dev/null && echo -e "${GREEN}✓ P&L Tracker stopped${NC}" || echo "  P&L Tracker not running"
pkill -f "python.*src.dashboard" 2>/dev/null && echo -e "${GREEN}✓ Dashboard stopped${NC}" || echo "  Dashboard not running"

# Clean up PID files
rm -f logs/*.pid 2>/dev/null

echo ""
echo "All components stopped."
echo ""
echo "To stop database: docker-compose down"
