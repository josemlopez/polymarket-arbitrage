"""Interactive TUI Dashboard for Polymarket Arbitrage System."""

import asyncio
import subprocess
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Optional
from uuid import UUID

from textual.app import App, ComposeResult
from textual.containers import Container, Horizontal, Vertical, ScrollableContainer
from textual.widgets import (
    Header, Footer, Static, DataTable, Label, Button,
    RichLog, TabbedContent, TabPane, Rule
)
from textual.binding import Binding
from textual.screen import ModalScreen
from textual.reactive import reactive
from textual import work
from rich.text import Text
from rich.table import Table
from rich.panel import Panel
from sqlalchemy import select, func, text

from src.db.models import Market, Condition, Price, OrderbookSnapshot, Opportunity, PaperTrade, PaperBalance
from src.db.session import async_session_factory


# Component definitions
COMPONENTS = [
    ("Price Feed", "src.ingestion.price_feed", "price_feed"),
    ("Orderbook Sync", "src.ingestion.orderbook_sync", "orderbook_sync"),
    ("Arbitrage Scanner", "src.arbitrage.scanner", "scanner"),
    ("P&L Tracker", "src.paper_trading.pnl_tracker", "pnl_tracker"),
]

LOG_DIR = Path("logs")


def check_process_running(module: str) -> bool:
    """Check if a Python process with the given module name is running."""
    try:
        result = subprocess.run(
            ["pgrep", "-f", f"python.*{module}"],
            capture_output=True,
            text=True,
        )
        return result.returncode == 0
    except Exception:
        return False


def get_log_tail(log_name: str, lines: int = 50) -> str:
    """Get the last N lines of a log file."""
    log_file = LOG_DIR / f"{log_name}.log"
    if not log_file.exists():
        return f"No log file found at {log_file}"
    try:
        with open(log_file, "r") as f:
            all_lines = f.readlines()
            return "".join(all_lines[-lines:])
    except Exception as e:
        return f"Error reading log: {e}"


class OpportunityDetailScreen(ModalScreen):
    """Modal screen showing opportunity details."""

    BINDINGS = [
        Binding("escape", "dismiss", "Close"),
        Binding("q", "dismiss", "Close"),
    ]

    def __init__(self, opportunity_data: dict) -> None:
        super().__init__()
        self.opp = opportunity_data

    def compose(self) -> ComposeResult:
        with Container(id="opp-detail-container"):
            yield Static(self._build_content(), id="opp-detail-content")
            yield Button("Close [ESC]", id="close-btn", variant="primary")

    def _build_content(self) -> str:
        opp = self.opp
        lines = []
        lines.append(f"[bold cyan]═══ Opportunity Details ═══[/]\n")
        lines.append(f"[bold]ID:[/] {opp.get('id', 'N/A')}")
        lines.append(f"[bold]Type:[/] {opp.get('opportunity_type', 'N/A')}")
        lines.append(f"[bold]Direction:[/] [{'green' if opp.get('direction') == 'LONG' else 'red'}]{opp.get('direction', 'N/A')}[/]")
        lines.append(f"[bold]Detected:[/] {opp.get('detected_at', 'N/A')}")
        lines.append("")
        lines.append(f"[bold cyan]── Pricing ──[/]")
        lines.append(f"[bold]Sum Price:[/] ${float(opp.get('sum_price', 0)):.4f}")
        lines.append(f"[bold]Profit/USD:[/] [green]${float(opp.get('profit_per_dollar', 0)):.4f}[/]")
        lines.append("")
        lines.append(f"[bold cyan]── Market Info ──[/]")
        lines.append(f"[bold]Market ID:[/] {opp.get('market_id', 'N/A')}")
        lines.append(f"[bold]Condition ID:[/] {opp.get('condition_id', 'N/A')}")
        lines.append(f"[bold]Question:[/] {opp.get('question', 'N/A')[:80]}")

        if opp.get('polymarket_id'):
            lines.append("")
            lines.append(f"[bold cyan]── Links ──[/]")
            lines.append(f"[link=https://polymarket.com/event/{opp.get('polymarket_id')}]Open on Polymarket[/link]")

        if opp.get('conditions_involved'):
            lines.append("")
            lines.append(f"[bold cyan]── Conditions Involved ──[/]")
            for cond in opp.get('conditions_involved', [])[:5]:
                lines.append(f"  • {cond}")

        return "\n".join(lines)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss()


class LogViewerScreen(ModalScreen):
    """Modal screen showing component logs."""

    BINDINGS = [
        Binding("escape", "dismiss", "Close"),
        Binding("q", "dismiss", "Close"),
        Binding("r", "refresh_log", "Refresh"),
    ]

    def __init__(self, component_name: str, log_name: str) -> None:
        super().__init__()
        self.component_name = component_name
        self.log_name = log_name

    def compose(self) -> ComposeResult:
        with Container(id="log-container"):
            yield Label(f"[bold cyan]Logs: {self.component_name}[/]", id="log-title")
            yield RichLog(id="log-content", highlight=True, markup=True)
            with Horizontal(id="log-buttons"):
                yield Button("Refresh [R]", id="refresh-btn")
                yield Button("Close [ESC]", id="close-btn", variant="primary")

    def on_mount(self) -> None:
        self.refresh_log()

    def refresh_log(self) -> None:
        log_widget = self.query_one("#log-content", RichLog)
        log_widget.clear()
        log_content = get_log_tail(self.log_name, lines=100)
        for line in log_content.split("\n"):
            if "ERROR" in line or "error" in line.lower():
                log_widget.write(Text(line, style="red"))
            elif "WARNING" in line or "warning" in line.lower():
                log_widget.write(Text(line, style="yellow"))
            elif "INFO" in line:
                log_widget.write(Text(line, style="green"))
            else:
                log_widget.write(line)

    def action_refresh_log(self) -> None:
        self.refresh_log()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "refresh-btn":
            self.refresh_log()
        else:
            self.dismiss()


class SystemStatusWidget(Static):
    """Widget showing system component status."""

    def compose(self) -> ComposeResult:
        yield DataTable(id="status-table")

    def on_mount(self) -> None:
        table = self.query_one("#status-table", DataTable)
        table.add_columns("Component", "Status", "PID", "Action")
        table.cursor_type = "row"
        self.refresh_status()

    def refresh_status(self) -> None:
        table = self.query_one("#status-table", DataTable)
        table.clear()

        for name, module, log_name in COMPONENTS:
            is_running = check_process_running(module)
            status = Text("● RUNNING", style="bold green") if is_running else Text("○ STOPPED", style="bold red")

            # Try to get PID
            pid_file = LOG_DIR / f"{log_name}.pid"
            pid = "N/A"
            if pid_file.exists():
                try:
                    pid = pid_file.read_text().strip()
                except:
                    pass

            table.add_row(name, status, pid, "[View Logs]")

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if event.row_key is not None:
            row_index = event.cursor_row
            if 0 <= row_index < len(COMPONENTS):
                name, module, log_name = COMPONENTS[row_index]
                self.app.push_screen(LogViewerScreen(name, log_name))


class DataStatsWidget(Static):
    """Widget showing data statistics."""

    stats = reactive({})

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(id="stats-content")

    def watch_stats(self, stats: dict) -> None:
        self.update_display()

    def update_display(self) -> None:
        content = self.query_one("#stats-content", Static)
        stats = self.stats

        lines = []
        lines.append("[bold cyan]═══ Database Statistics ═══[/]\n")

        # Markets section
        lines.append("[bold white]Markets[/]")
        lines.append(f"  Active Markets:     [green]{stats.get('active_markets', 0):>10,}[/]")
        lines.append(f"  NegRisk Markets:    [yellow]{stats.get('negrisk_markets', 0):>10,}[/]")
        lines.append(f"  Total Conditions:   [cyan]{stats.get('total_conditions', 0):>10,}[/]")
        lines.append("")

        # Price data section
        lines.append("[bold white]Price Data (Last Hour)[/]")
        lines.append(f"  Price Records:      [green]{stats.get('prices_last_hour', 0):>10,}[/]")
        lines.append(f"  Conditions Covered: [cyan]{stats.get('conditions_covered', 0):>10,}[/]")
        coverage = (stats.get('conditions_covered', 0) / max(stats.get('total_conditions', 1), 1)) * 100
        coverage_style = "green" if coverage > 50 else "yellow" if coverage > 10 else "red"
        lines.append(f"  Coverage:           [{coverage_style}]{coverage:>9.1f}%[/]")
        lines.append("")

        # Orderbook section
        lines.append("[bold white]Orderbook Data (Last Hour)[/]")
        lines.append(f"  Snapshots:          [green]{stats.get('orderbooks_last_hour', 0):>10,}[/]")
        lines.append("")

        # Freshness section
        lines.append("[bold white]Data Freshness[/]")
        if stats.get('latest_price_time'):
            price_age = (datetime.now(timezone.utc) - stats['latest_price_time']).total_seconds()
            price_style = "green" if price_age < 10 else "yellow" if price_age < 60 else "red"
            lines.append(f"  Last Price:         [{price_style}]{int(price_age):>8}s ago[/]")
        else:
            lines.append(f"  Last Price:         [red]   No data[/]")

        if stats.get('latest_ob_time'):
            ob_age = (datetime.now(timezone.utc) - stats['latest_ob_time']).total_seconds()
            ob_style = "green" if ob_age < 30 else "yellow" if ob_age < 120 else "red"
            lines.append(f"  Last Orderbook:     [{ob_style}]{int(ob_age):>8}s ago[/]")
        else:
            lines.append(f"  Last Orderbook:     [red]   No data[/]")

        # Opportunities section
        lines.append("")
        lines.append("[bold white]Opportunities[/]")
        lines.append(f"  Total Detected:     [cyan]{stats.get('total_opportunities', 0):>10,}[/]")
        lines.append(f"  Today:              [green]{stats.get('opportunities_today', 0):>10,}[/]")
        lines.append(f"  Avg Profit/USD:     [yellow]${stats.get('avg_profit', 0):>8.4f}[/]")

        content.update("\n".join(lines))


class OpportunitiesWidget(Static):
    """Widget showing recent opportunities."""

    opportunities = reactive([])

    def compose(self) -> ComposeResult:
        yield DataTable(id="opp-table")

    def on_mount(self) -> None:
        table = self.query_one("#opp-table", DataTable)
        table.add_columns("Time", "Type", "Direction", "Profit", "Sum", "Market")
        table.cursor_type = "row"

    def watch_opportunities(self, opps: list) -> None:
        table = self.query_one("#opp-table", DataTable)
        table.clear()

        for opp in opps[:15]:  # Show more opportunities
            time_str = opp.get('detected_at', '').strftime("%H:%M:%S") if opp.get('detected_at') else "?"
            opp_type = (opp.get('opportunity_type', '') or '')[:10]
            direction = opp.get('direction', '?')
            direction_text = Text(direction, style="green" if direction == "LONG" else "red")
            profit = f"${float(opp.get('profit_per_dollar', 0)):.4f}"
            sum_price = f"${float(opp.get('sum_price', 0)):.4f}"
            market = (opp.get('question', '') or '')[:25]

            table.add_row(time_str, opp_type, direction_text, profit, sum_price, market)

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if event.row_key is not None:
            row_index = event.cursor_row
            if 0 <= row_index < len(self.opportunities):
                self.app.push_screen(OpportunityDetailScreen(self.opportunities[row_index]))


class PnLWidget(Static):
    """Widget showing P&L summary."""

    pnl = reactive({})

    def compose(self) -> ComposeResult:
        yield Static(id="pnl-content")

    def watch_pnl(self, pnl: dict) -> None:
        self.update_display()

    def update_display(self) -> None:
        content = self.query_one("#pnl-content", Static)
        pnl = self.pnl

        balance = float(pnl.get('balance', 10000))
        initial = float(pnl.get('initial_balance', 10000))
        realized = float(pnl.get('realized_pnl', 0))
        unrealized = float(pnl.get('unrealized_pnl', 0))
        total_pnl = realized + unrealized
        open_value = float(pnl.get('open_positions_value', 0))

        # Calculate return percentage
        return_pct = ((balance - initial) / initial) * 100 if initial > 0 else 0

        lines = []
        lines.append("[bold cyan]═══ Portfolio Summary ═══[/]\n")

        # Balance section
        lines.append("[bold white]Account[/]")
        lines.append(f"  Initial Balance:    [dim]${initial:>12,.2f}[/]")
        lines.append(f"  Current Balance:    [bold white]${balance:>12,.2f}[/]")
        lines.append(f"  Open Positions:     [cyan]${open_value:>12,.2f}[/]")
        lines.append("")

        # P&L section
        lines.append("[bold white]Performance[/]")
        realized_style = "green" if realized >= 0 else "red"
        unrealized_style = "green" if unrealized >= 0 else "red"
        total_style = "green" if total_pnl >= 0 else "red"
        return_style = "green" if return_pct >= 0 else "red"

        lines.append(f"  Realized P&L:       [{realized_style}]${realized:>+12,.2f}[/]")
        lines.append(f"  Unrealized P&L:     [{unrealized_style}]${unrealized:>+12,.2f}[/]")
        lines.append(f"  [bold]Total P&L:[/]         [bold {total_style}]${total_pnl:>+12,.2f}[/]")
        lines.append(f"  [bold]Return:[/]            [bold {return_style}]{return_pct:>+11.2f}%[/]")
        lines.append("")

        # Trades section
        lines.append("[bold white]Trading Activity[/]")
        lines.append(f"  Open Trades:        [yellow]{pnl.get('open_trades', 0):>12}[/]")
        lines.append(f"  Closed Trades:      [green]{pnl.get('closed_trades', 0):>12}[/]")
        total_trades = pnl.get('open_trades', 0) + pnl.get('closed_trades', 0)
        win_rate = pnl.get('win_rate', 0)
        lines.append(f"  Total Trades:       [cyan]{total_trades:>12}[/]")
        if total_trades > 0:
            lines.append(f"  Win Rate:           [{'green' if win_rate >= 50 else 'red'}]{win_rate:>11.1f}%[/]")

        # Snapshot info
        if pnl.get('last_snapshot'):
            snap_age = (datetime.now(timezone.utc) - pnl['last_snapshot']).total_seconds()
            lines.append("")
            lines.append(f"  [dim]Last snapshot: {int(snap_age)}s ago[/]")

        content.update("\n".join(lines))


class PolymarketDashboard(App):
    """Main dashboard application."""

    CSS = """
    Screen {
        background: $surface;
    }

    #main-container {
        layout: grid;
        grid-size: 2 2;
        grid-gutter: 1;
        padding: 1;
    }

    #status-panel {
        height: 100%;
        border: solid $primary;
    }

    #stats-panel {
        height: 100%;
        border: solid $success;
    }

    #opp-panel {
        height: 100%;
        border: solid $warning;
    }

    #pnl-panel {
        height: 100%;
        border: solid $accent;
    }

    #opp-detail-container {
        width: 80;
        height: auto;
        max-height: 90%;
        background: $surface;
        border: thick $primary;
        padding: 2;
    }

    #opp-detail-content {
        height: auto;
        margin-bottom: 1;
    }

    #close-btn {
        dock: bottom;
        width: 100%;
    }

    #log-container {
        width: 100;
        height: 90%;
        background: $surface;
        border: thick $primary;
        padding: 1;
    }

    #log-title {
        height: 3;
        text-align: center;
    }

    #log-content {
        height: 1fr;
        border: solid $secondary;
        margin-bottom: 1;
    }

    #log-buttons {
        height: 3;
        align: center middle;
    }

    #log-buttons Button {
        margin: 0 1;
    }

    DataTable {
        height: 100%;
    }

    .panel-title {
        text-align: center;
        text-style: bold;
        color: $text;
        padding: 1;
    }
    """

    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("r", "refresh", "Refresh"),
        Binding("1", "focus_status", "Status"),
        Binding("2", "focus_stats", "Stats"),
        Binding("3", "focus_opps", "Opportunities"),
        Binding("4", "focus_pnl", "P&L"),
    ]

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Container(id="main-container"):
            with Vertical(id="status-panel"):
                yield Label("[bold]System Status[/] [dim](Press Enter for logs)[/]", classes="panel-title")
                yield SystemStatusWidget()
            with Vertical(id="stats-panel"):
                yield Label("[bold]Data Statistics[/]", classes="panel-title")
                yield DataStatsWidget()
            with Vertical(id="opp-panel"):
                yield Label("[bold]Recent Opportunities[/] [dim](Press Enter for details)[/]", classes="panel-title")
                yield OpportunitiesWidget()
            with Vertical(id="pnl-panel"):
                yield Label("[bold]P&L Summary[/]", classes="panel-title")
                yield PnLWidget()
        yield Footer()

    def on_mount(self) -> None:
        self.refresh_data()
        self.set_interval(5, self.refresh_data)

    @work(exclusive=True)
    async def refresh_data(self) -> None:
        """Refresh all dashboard data."""
        try:
            # Get stats
            stats = await self.get_system_stats()
            stats_widget = self.query_one(DataStatsWidget)
            stats_widget.stats = stats

            # Get opportunities
            opps = await self.get_opportunities()
            opp_widget = self.query_one(OpportunitiesWidget)
            opp_widget.opportunities = opps

            # Get P&L
            pnl = await self.get_pnl_stats()
            pnl_widget = self.query_one(PnLWidget)
            pnl_widget.pnl = pnl

            # Refresh status
            status_widget = self.query_one(SystemStatusWidget)
            status_widget.refresh_status()

        except Exception as e:
            self.notify(f"Error refreshing data: {e}", severity="error")

    async def get_system_stats(self) -> dict:
        """Get system statistics from the database."""
        async with async_session_factory() as session:
            # Markets count
            markets_result = await session.execute(
                select(func.count()).select_from(Market).where(Market.is_active == True)
            )
            active_markets = markets_result.scalar() or 0

            # NegRisk markets
            negrisk_result = await session.execute(
                select(func.count()).select_from(Market).where(Market.is_neg_risk == True)
            )
            negrisk_markets = negrisk_result.scalar() or 0

            # Conditions count
            conditions_result = await session.execute(
                select(func.count()).select_from(Condition)
            )
            total_conditions = conditions_result.scalar() or 0

            # Prices in last hour
            prices_result = await session.execute(
                text("SELECT COUNT(*) FROM prices WHERE time > NOW() - INTERVAL '1 hour'")
            )
            prices_last_hour = prices_result.scalar() or 0

            # Latest price timestamp
            latest_price_result = await session.execute(
                text("SELECT MAX(time) FROM prices")
            )
            latest_price_time = latest_price_result.scalar()

            # Orderbooks in last hour
            orderbooks_result = await session.execute(
                text("SELECT COUNT(*) FROM orderbook_snapshots WHERE captured_at > NOW() - INTERVAL '1 hour'")
            )
            orderbooks_last_hour = orderbooks_result.scalar() or 0

            # Latest orderbook timestamp
            latest_ob_result = await session.execute(
                text("SELECT MAX(captured_at) FROM orderbook_snapshots")
            )
            latest_ob_time = latest_ob_result.scalar()

            # Conditions with prices
            conditions_with_prices = await session.execute(
                text("SELECT COUNT(DISTINCT condition_id) FROM prices WHERE time > NOW() - INTERVAL '1 hour'")
            )
            conditions_covered = conditions_with_prices.scalar() or 0

            # Opportunities stats
            total_opps = await session.execute(
                select(func.count()).select_from(Opportunity)
            )
            total_opportunities = total_opps.scalar() or 0

            opps_today = await session.execute(
                text("SELECT COUNT(*) FROM opportunities WHERE detected_at > CURRENT_DATE")
            )
            opportunities_today = opps_today.scalar() or 0

            avg_profit = await session.execute(
                text("SELECT AVG(profit_per_dollar) FROM opportunities")
            )
            avg_profit_val = avg_profit.scalar() or 0

            return {
                "active_markets": active_markets,
                "negrisk_markets": negrisk_markets,
                "total_conditions": total_conditions,
                "prices_last_hour": prices_last_hour,
                "latest_price_time": latest_price_time,
                "orderbooks_last_hour": orderbooks_last_hour,
                "latest_ob_time": latest_ob_time,
                "conditions_covered": conditions_covered,
                "total_opportunities": total_opportunities,
                "opportunities_today": opportunities_today,
                "avg_profit": float(avg_profit_val) if avg_profit_val else 0,
            }

    async def get_opportunities(self) -> list:
        """Get recent opportunities with market info."""
        async with async_session_factory() as session:
            result = await session.execute(
                text("""
                    SELECT o.*, m.question, m.polymarket_id
                    FROM opportunities o
                    LEFT JOIN markets m ON o.market_id = m.id
                    ORDER BY o.detected_at DESC
                    LIMIT 15
                """)
            )
            rows = result.fetchall()

            opportunities = []
            for row in rows:
                opp = {
                    'id': str(row.id) if hasattr(row, 'id') else None,
                    'detected_at': row.detected_at if hasattr(row, 'detected_at') else None,
                    'opportunity_type': row.opportunity_type if hasattr(row, 'opportunity_type') else None,
                    'condition_id': str(row.condition_id) if hasattr(row, 'condition_id') and row.condition_id else None,
                    'market_id': str(row.market_id) if hasattr(row, 'market_id') and row.market_id else None,
                    'sum_price': row.sum_price if hasattr(row, 'sum_price') else 0,
                    'profit_per_dollar': row.profit_per_dollar if hasattr(row, 'profit_per_dollar') else 0,
                    'direction': row.direction if hasattr(row, 'direction') else None,
                    'question': row.question if hasattr(row, 'question') else None,
                    'polymarket_id': row.polymarket_id if hasattr(row, 'polymarket_id') else None,
                    'conditions_involved': row.conditions_involved if hasattr(row, 'conditions_involved') else None,
                }
                opportunities.append(opp)

            return opportunities

    async def get_pnl_stats(self) -> dict:
        """Get P&L statistics."""
        async with async_session_factory() as session:
            # Latest balance snapshot
            balance_result = await session.execute(
                select(PaperBalance)
                .order_by(PaperBalance.time.desc())
                .limit(1)
            )
            latest_balance = balance_result.scalar_one_or_none()

            # Open trades count
            open_trades_result = await session.execute(
                select(func.count()).select_from(PaperTrade).where(PaperTrade.status == "open")
            )
            open_trades = open_trades_result.scalar() or 0

            # Closed trades count
            closed_trades_result = await session.execute(
                select(func.count()).select_from(PaperTrade).where(PaperTrade.status == "closed")
            )
            closed_trades = closed_trades_result.scalar() or 0

            # Win rate (trades with positive profit)
            winning_trades = await session.execute(
                text("SELECT COUNT(*) FROM paper_trades WHERE status = 'closed' AND actual_profit > 0")
            )
            wins = winning_trades.scalar() or 0
            win_rate = (wins / closed_trades * 100) if closed_trades > 0 else 0

            return {
                "initial_balance": Decimal("10000"),
                "balance": latest_balance.balance if latest_balance else Decimal("10000"),
                "realized_pnl": latest_balance.realized_pnl if latest_balance else Decimal("0"),
                "unrealized_pnl": latest_balance.unrealized_pnl if latest_balance else Decimal("0"),
                "open_positions_value": latest_balance.open_positions_value if latest_balance else Decimal("0"),
                "last_snapshot": latest_balance.time if latest_balance else None,
                "open_trades": open_trades,
                "closed_trades": closed_trades,
                "win_rate": win_rate,
            }

    def action_refresh(self) -> None:
        self.refresh_data()
        self.notify("Refreshing data...")

    def action_focus_status(self) -> None:
        self.query_one("#status-panel").focus()

    def action_focus_stats(self) -> None:
        self.query_one("#stats-panel").focus()

    def action_focus_opps(self) -> None:
        self.query_one("#opp-panel").focus()

    def action_focus_pnl(self) -> None:
        self.query_one("#pnl-panel").focus()


def main() -> None:
    app = PolymarketDashboard()
    app.run()


if __name__ == "__main__":
    main()
