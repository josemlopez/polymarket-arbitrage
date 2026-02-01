"""TUI Dashboard for Polymarket Arbitrage System."""

import asyncio
import subprocess
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from rich.console import Console
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from sqlalchemy import select, func, text

from src.db.models import Market, Condition, Price, OrderbookSnapshot, Opportunity, PaperTrade, PaperBalance
from src.db.session import async_session_factory


console = Console()


def check_process_running(name: str) -> bool:
    """Check if a Python process with the given module name is running."""
    try:
        result = subprocess.run(
            ["pgrep", "-f", f"python.*{name}"],
            capture_output=True,
            text=True,
        )
        return result.returncode == 0
    except Exception:
        return False


async def get_system_stats() -> dict:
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

        return {
            "active_markets": active_markets,
            "negrisk_markets": negrisk_markets,
            "total_conditions": total_conditions,
            "prices_last_hour": prices_last_hour,
            "latest_price_time": latest_price_time,
            "orderbooks_last_hour": orderbooks_last_hour,
            "latest_ob_time": latest_ob_time,
            "conditions_covered": conditions_covered,
        }


async def get_opportunities() -> list:
    """Get recent opportunities."""
    async with async_session_factory() as session:
        result = await session.execute(
            select(Opportunity)
            .order_by(Opportunity.detected_at.desc())
            .limit(5)
        )
        return list(result.scalars().all())


async def get_pnl_stats() -> dict:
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

        return {
            "balance": latest_balance.balance if latest_balance else Decimal("10000"),
            "realized_pnl": latest_balance.realized_pnl if latest_balance else Decimal("0"),
            "unrealized_pnl": latest_balance.unrealized_pnl if latest_balance else Decimal("0"),
            "open_positions_value": latest_balance.open_positions_value if latest_balance else Decimal("0"),
            "last_snapshot": latest_balance.time if latest_balance else None,
            "open_trades": open_trades,
            "closed_trades": closed_trades,
        }


def make_status_panel() -> Panel:
    """Create the system status panel."""
    table = Table(show_header=True, header_style="bold cyan", box=None)
    table.add_column("Component", style="white")
    table.add_column("Status", justify="center")
    table.add_column("Module")

    components = [
        ("Price Feed", "src.ingestion.price_feed"),
        ("Orderbook Sync", "src.ingestion.orderbook_sync"),
        ("Arbitrage Scanner", "src.arbitrage.scanner"),
        ("P&L Tracker", "src.paper_trading.pnl_tracker"),
    ]

    for name, module in components:
        is_running = check_process_running(module)
        status = Text("● RUNNING", style="bold green") if is_running else Text("○ STOPPED", style="bold red")
        table.add_row(name, status, module)

    return Panel(table, title="[bold white]System Status[/]", border_style="blue")


def make_data_panel(stats: dict) -> Panel:
    """Create the data statistics panel."""
    table = Table(show_header=False, box=None, padding=(0, 2))
    table.add_column("Metric", style="cyan")
    table.add_column("Value", justify="right", style="white")

    table.add_row("Active Markets", f"{stats['active_markets']:,}")
    table.add_row("NegRisk Markets", f"{stats['negrisk_markets']:,}")
    table.add_row("Total Conditions", f"{stats['total_conditions']:,}")
    table.add_row("", "")
    table.add_row("Prices (1h)", f"{stats['prices_last_hour']:,}")
    table.add_row("Conditions w/Prices", f"{stats['conditions_covered']:,}")
    table.add_row("Orderbooks (1h)", f"{stats['orderbooks_last_hour']:,}")
    table.add_row("", "")

    # Last updates
    if stats['latest_price_time']:
        price_age = (datetime.now(timezone.utc) - stats['latest_price_time']).total_seconds()
        price_style = "green" if price_age < 60 else "yellow" if price_age < 300 else "red"
        table.add_row("Last Price", Text(f"{int(price_age)}s ago", style=price_style))
    else:
        table.add_row("Last Price", Text("No data", style="red"))

    if stats['latest_ob_time']:
        ob_age = (datetime.now(timezone.utc) - stats['latest_ob_time']).total_seconds()
        ob_style = "green" if ob_age < 30 else "yellow" if ob_age < 120 else "red"
        table.add_row("Last Orderbook", Text(f"{int(ob_age)}s ago", style=ob_style))
    else:
        table.add_row("Last Orderbook", Text("No data", style="red"))

    return Panel(table, title="[bold white]Data Statistics[/]", border_style="green")


def make_opportunities_panel(opportunities: list) -> Panel:
    """Create the opportunities panel."""
    if not opportunities:
        content = Text("No opportunities detected yet", style="dim")
        return Panel(content, title="[bold white]Recent Opportunities[/]", border_style="yellow")

    table = Table(show_header=True, header_style="bold cyan", box=None)
    table.add_column("Time", style="dim")
    table.add_column("Type")
    table.add_column("Direction")
    table.add_column("Profit/USD", justify="right")

    for opp in opportunities:
        time_str = opp.detected_at.strftime("%H:%M:%S") if opp.detected_at else "?"
        opp_type = opp.opportunity_type[:12] if opp.opportunity_type else "?"
        direction = opp.direction or "?"
        direction_style = "green" if direction == "LONG" else "red"
        profit = f"${float(opp.profit_per_dollar or 0):.4f}"

        table.add_row(
            time_str,
            opp_type,
            Text(direction, style=direction_style),
            profit,
        )

    return Panel(table, title="[bold white]Recent Opportunities[/]", border_style="yellow")


def make_pnl_panel(pnl: dict) -> Panel:
    """Create the P&L summary panel."""
    table = Table(show_header=False, box=None, padding=(0, 2))
    table.add_column("Metric", style="cyan")
    table.add_column("Value", justify="right")

    balance = float(pnl['balance'] or 10000)
    realized = float(pnl['realized_pnl'] or 0)
    unrealized = float(pnl['unrealized_pnl'] or 0)
    total_pnl = realized + unrealized
    open_value = float(pnl['open_positions_value'] or 0)

    table.add_row("Balance", f"${balance:,.2f}")
    table.add_row("Open Positions", f"${open_value:,.2f}")
    table.add_row("", "")

    realized_style = "green" if realized >= 0 else "red"
    unrealized_style = "green" if unrealized >= 0 else "red"
    total_style = "green" if total_pnl >= 0 else "red"

    table.add_row("Realized P&L", Text(f"${realized:+,.2f}", style=realized_style))
    table.add_row("Unrealized P&L", Text(f"${unrealized:+,.2f}", style=unrealized_style))
    table.add_row("Total P&L", Text(f"${total_pnl:+,.2f}", style=f"bold {total_style}"))
    table.add_row("", "")
    table.add_row("Open Trades", str(pnl['open_trades']))
    table.add_row("Closed Trades", str(pnl['closed_trades']))

    if pnl['last_snapshot']:
        snap_age = (datetime.now(timezone.utc) - pnl['last_snapshot']).total_seconds()
        table.add_row("Last Snapshot", f"{int(snap_age)}s ago")

    return Panel(table, title="[bold white]P&L Summary[/]", border_style="magenta")


def make_layout() -> Layout:
    """Create the dashboard layout."""
    layout = Layout()
    layout.split_column(
        Layout(name="header", size=3),
        Layout(name="main"),
        Layout(name="footer", size=3),
    )
    layout["main"].split_row(
        Layout(name="left"),
        Layout(name="right"),
    )
    layout["left"].split_column(
        Layout(name="status"),
        Layout(name="data"),
    )
    layout["right"].split_column(
        Layout(name="opportunities"),
        Layout(name="pnl"),
    )
    return layout


async def update_dashboard(layout: Layout) -> None:
    """Update all dashboard panels."""
    # Header
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    layout["header"].update(
        Panel(
            Text("Polymarket Arbitrage System", style="bold white", justify="center"),
            border_style="blue",
        )
    )

    # Fetch data
    stats = await get_system_stats()
    opportunities = await get_opportunities()
    pnl = await get_pnl_stats()

    # Update panels
    layout["status"].update(make_status_panel())
    layout["data"].update(make_data_panel(stats))
    layout["opportunities"].update(make_opportunities_panel(opportunities))
    layout["pnl"].update(make_pnl_panel(pnl))

    # Footer
    layout["footer"].update(
        Panel(
            Text(f"Last update: {now} | Refresh: 5s | Press Ctrl+C to exit", style="dim", justify="center"),
            border_style="dim",
        )
    )


async def main() -> None:
    """Main entry point for the dashboard."""
    layout = make_layout()

    with Live(layout, console=console, refresh_per_second=1, screen=True) as live:
        while True:
            try:
                await update_dashboard(layout)
                await asyncio.sleep(5)
            except KeyboardInterrupt:
                break
            except Exception as e:
                console.print(f"[red]Error: {e}[/]")
                await asyncio.sleep(5)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        console.print("\n[yellow]Dashboard stopped.[/]")
