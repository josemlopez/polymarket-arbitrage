"""Interactive TUI Dashboard for Polymarket Arbitrage System."""

import asyncio
import subprocess
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from textual.app import App, ComposeResult
from textual.containers import Container, Horizontal, Vertical, VerticalScroll
from textual.widgets import Header, Footer, Static, DataTable, Label, Button, RichLog
from textual.binding import Binding
from textual.screen import ModalScreen
from textual import work
from rich.text import Text
from sqlalchemy import select, func, text

from src.db.models import Market, Condition, Opportunity, PaperTrade, PaperBalance
from src.db.session import async_session_factory


COMPONENTS = [
    ("Price Feed", "src.ingestion.price_feed", "price_feed"),
    ("Orderbook Sync", "src.ingestion.orderbook_sync", "orderbook_sync"),
    ("Arbitrage Scanner", "src.arbitrage.scanner", "scanner"),
    ("P&L Tracker", "src.paper_trading.pnl_tracker", "pnl_tracker"),
]

LOG_DIR = Path("logs")


def check_process_running(module: str) -> bool:
    try:
        result = subprocess.run(["pgrep", "-f", f"python.*{module}"], capture_output=True)
        return result.returncode == 0
    except Exception:
        return False


def get_log_tail(log_name: str, lines: int = 100) -> str:
    log_file = LOG_DIR / f"{log_name}.log"
    if not log_file.exists():
        return f"No log file found at {log_file}\n\nMake sure to run the system with:\n  ./scripts/run_all.sh"
    try:
        with open(log_file) as f:
            all_lines = f.readlines()
            return "".join(all_lines[-lines:])
    except Exception as e:
        return f"Error reading log: {e}"


class LogViewerScreen(ModalScreen):
    BINDINGS = [Binding("escape", "dismiss", "Close"), Binding("q", "dismiss", "Close"), Binding("r", "refresh_log", "Refresh")]

    def __init__(self, component_name: str, log_name: str):
        super().__init__()
        self.component_name = component_name
        self.log_name = log_name

    def compose(self) -> ComposeResult:
        with Container(id="log-container"):
            yield Label(f"[bold cyan]═══ Logs: {self.component_name} ═══[/]", id="log-title")
            yield RichLog(id="log-content", highlight=True, markup=True)
            with Horizontal(id="log-buttons"):
                yield Button("Refresh [R]", id="refresh-btn")
                yield Button("Close [ESC]", id="close-btn", variant="primary")

    def on_mount(self):
        self.refresh_log()

    def refresh_log(self):
        log_widget = self.query_one("#log-content", RichLog)
        log_widget.clear()
        for line in get_log_tail(self.log_name).split("\n"):
            if "ERROR" in line:
                log_widget.write(Text(line, style="red"))
            elif "WARNING" in line:
                log_widget.write(Text(line, style="yellow"))
            elif "INFO" in line:
                log_widget.write(Text(line, style="green"))
            else:
                log_widget.write(line)

    def action_refresh_log(self):
        self.refresh_log()

    def on_button_pressed(self, event: Button.Pressed):
        if event.button.id == "refresh-btn":
            self.refresh_log()
        else:
            self.dismiss()


class OpportunityDetailScreen(ModalScreen):
    BINDINGS = [Binding("escape", "dismiss", "Close"), Binding("q", "dismiss", "Close"), Binding("c", "copy_url", "Copy URL")]

    def __init__(self, opp: dict):
        super().__init__()
        self.opp = opp

    def compose(self) -> ComposeResult:
        with Container(id="opp-detail-container"):
            with VerticalScroll(id="opp-scroll"):
                yield Static(self._build_content(), id="opp-detail-content")
            with Horizontal(id="opp-buttons"):
                if self.opp.get('slug'):
                    yield Button("Copy URL [C]", id="copy-url-btn", variant="success")
                yield Button("Close [ESC]", id="close-btn", variant="primary")

    def _build_content(self) -> str:
        o = self.opp
        yes_p = float(o.get('yes_price') or 0)
        no_p = float(o.get('no_price') or 0)
        profit = float(o.get('profit_per_dollar') or 0)
        direction = o.get('direction', 'N/A')

        lines = [
            "[bold cyan]═══════════════════════════════════════════════════[/]",
            "[bold cyan]              ARBITRAGE OPPORTUNITY                [/]",
            "[bold cyan]═══════════════════════════════════════════════════[/]",
            "",
            f"[bold]Type:[/]        {o.get('opportunity_type', 'N/A')}",
            f"[bold]Direction:[/]   [bold {'green' if direction == 'LONG' else 'red'}]{direction}[/]",
            f"[bold]First Seen:[/]  {o.get('first_seen', 'N/A')}",
            f"[bold]Last Update:[/] {o.get('detected_at', 'N/A')}",
            f"[bold]Detections:[/]  {o.get('detection_count', 0)} times",
            "",
            "[bold yellow]════ MARKET ════[/]",
            f"[bold]Question:[/]",
            f"  [white]{(o.get('question') or 'N/A')}[/]",
            "",
            f"[bold]Betting on:[/]",
            f"  [cyan]{(o.get('outcome') or 'N/A')}[/]",
            "",
            "[bold yellow]════ PRICES ════[/]",
            f"  YES price:    [green]${yes_p:.4f}[/]",
            f"  NO price:     [red]${no_p:.4f}[/]",
            f"  Sum:          [{'red' if yes_p + no_p > 1 else 'green'}]${yes_p + no_p:.4f}[/]",
            "",
            "[bold yellow]════ PROFIT ════[/]",
            f"  Profit/USD:   [bold green]${profit:.4f}[/]  ({profit*100:.2f}%)",
            f"  On $100:      [bold green]${profit*100:.2f}[/]",
            f"  On $1000:     [bold green]${profit*1000:.2f}[/]",
        ]

        if o.get('slug'):
            lines.append("")
            lines.append("[bold yellow]════ LINK ════[/]")
            url = f"https://polymarket.com/event/{o.get('slug')}"
            lines.append(f"  [cyan]{url}[/]")
            lines.append("  [dim italic]Press C to copy[/]")

        if o.get('description'):
            lines.append("")
            lines.append("[bold yellow]════ DESCRIPTION ════[/]")
            desc = (o.get('description') or '')[:200]
            lines.append(f"  [dim]{desc}[/]")

        return "\n".join(lines)

    def _get_url(self) -> str:
        return f"https://polymarket.com/event/{self.opp.get('slug', '')}"

    def _copy_to_clipboard(self, text: str) -> bool:
        """Copy text to clipboard using available clipboard tool."""
        import os
        # Try multiple clipboard tools in order of preference
        clipboard_cmds = [
            ["wl-copy"],  # Wayland
            ["xclip", "-selection", "clipboard"],  # X11 xclip
            ["xsel", "--clipboard", "--input"],  # X11 xsel
        ]
        for cmd in clipboard_cmds:
            try:
                env = os.environ.copy()
                # Ensure DISPLAY is set for X11 tools
                if "DISPLAY" not in env:
                    env["DISPLAY"] = ":0"
                result = subprocess.run(cmd, input=text.encode(), env=env,
                                       capture_output=True, timeout=5)
                if result.returncode == 0:
                    return True
            except (subprocess.SubprocessError, FileNotFoundError, OSError):
                continue
        return False

    def action_copy_url(self):
        if self.opp.get('slug'):
            url = self._get_url()
            if self._copy_to_clipboard(url):
                self.notify("URL copied to clipboard!", severity="information")
            else:
                self.notify("Copy failed - select URL manually", severity="warning")

    def on_button_pressed(self, event: Button.Pressed):
        if event.button.id == "copy-url-btn":
            self.action_copy_url()
        else:
            self.dismiss()


class PolymarketDashboard(App):
    CSS = """
    Screen { background: $surface; }
    #main-container { layout: grid; grid-size: 2 2; grid-gutter: 1; padding: 1; }
    #status-panel { height: 100%; border: solid $primary; padding: 1; }
    #stats-panel { height: 100%; border: solid $success; padding: 1; }
    #opp-panel { height: 100%; border: solid $warning; padding: 1; }
    #pnl-panel { height: 100%; border: solid $accent; padding: 1; }
    .panel-title { text-align: center; text-style: bold; margin-bottom: 1; }
    DataTable { height: 1fr; }
    #log-container { width: 100; height: 90%; background: $surface; border: thick $primary; padding: 1; }
    #log-title { height: 3; text-align: center; }
    #log-content { height: 1fr; border: solid $secondary; margin-bottom: 1; }
    #log-buttons { height: 3; align: center middle; }
    #log-buttons Button { margin: 0 1; }
    #opp-detail-container { width: 80; height: 80%; background: $surface; border: thick $primary; padding: 2; }
    #opp-scroll { height: 1fr; margin-bottom: 1; }
    #opp-detail-content { height: auto; }
    #opp-buttons { height: 3; align: center middle; }
    #opp-buttons Button { margin: 0 1; }
    """

    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("r", "refresh", "Refresh"),
    ]

    def __init__(self):
        super().__init__()
        self._opportunities = []

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Container(id="main-container"):
            with Vertical(id="status-panel"):
                yield Label("[bold]System Status[/] [dim](Enter=logs)[/]", classes="panel-title")
                yield DataTable(id="status-table")
            with Vertical(id="stats-panel"):
                yield Label("[bold]Data Statistics[/]", classes="panel-title")
                yield Static(id="stats-content")
            with Vertical(id="opp-panel"):
                yield Label("[bold]Opportunities[/] [dim](Enter=details)[/]", classes="panel-title")
                yield DataTable(id="opp-table")
            with Vertical(id="pnl-panel"):
                yield Label("[bold]P&L Summary[/]", classes="panel-title")
                yield Static(id="pnl-content")
        yield Footer()

    def on_mount(self):
        # Setup status table
        status_table = self.query_one("#status-table", DataTable)
        status_table.add_columns("Component", "Status", "PID")
        status_table.cursor_type = "row"

        # Setup opportunities table
        opp_table = self.query_one("#opp-table", DataTable)
        opp_table.add_columns("Time", "Type", "Dir", "Profit", "Sum$", "Market")
        opp_table.cursor_type = "row"

        # Initial refresh
        self.refresh_all()
        self.set_interval(5, self.refresh_all)

    def on_data_table_row_selected(self, event: DataTable.RowSelected):
        table_id = event.data_table.id
        if table_id == "status-table" and event.cursor_row < len(COMPONENTS):
            name, module, log_name = COMPONENTS[event.cursor_row]
            self.push_screen(LogViewerScreen(name, log_name))
        elif table_id == "opp-table" and event.cursor_row < len(self._opportunities):
            self.push_screen(OpportunityDetailScreen(self._opportunities[event.cursor_row]))

    @work(exclusive=True)
    async def refresh_all(self):
        try:
            await self._refresh_status()
            await self._refresh_stats()
            await self._refresh_opportunities()
            await self._refresh_pnl()
        except Exception as e:
            self.notify(f"Error: {e}", severity="error")

    async def _refresh_status(self):
        table = self.query_one("#status-table", DataTable)
        table.clear()
        for name, module, log_name in COMPONENTS:
            is_running = check_process_running(module)
            status = Text("● RUNNING", style="bold green") if is_running else Text("○ STOPPED", style="bold red")
            pid_file = LOG_DIR / f"{log_name}.pid"
            pid = pid_file.read_text().strip() if pid_file.exists() else "-"
            table.add_row(name, status, pid)

    async def _refresh_stats(self):
        async with async_session_factory() as session:
            active_markets = (await session.execute(select(func.count()).select_from(Market).where(Market.is_active == True))).scalar() or 0
            negrisk = (await session.execute(select(func.count()).select_from(Market).where(Market.is_neg_risk == True))).scalar() or 0
            conditions = (await session.execute(select(func.count()).select_from(Condition))).scalar() or 0
            prices_1h = (await session.execute(text("SELECT COUNT(*) FROM prices WHERE time > NOW() - INTERVAL '1 hour'"))).scalar() or 0
            latest_price = (await session.execute(text("SELECT MAX(time) FROM prices"))).scalar()
            orderbooks_1h = (await session.execute(text("SELECT COUNT(*) FROM orderbook_snapshots WHERE captured_at > NOW() - INTERVAL '1 hour'"))).scalar() or 0
            latest_ob = (await session.execute(text("SELECT MAX(captured_at) FROM orderbook_snapshots"))).scalar()
            cond_covered = (await session.execute(text("SELECT COUNT(DISTINCT condition_id) FROM prices WHERE time > NOW() - INTERVAL '1 hour'"))).scalar() or 0
            total_opps = (await session.execute(select(func.count()).select_from(Opportunity))).scalar() or 0
            opps_today = (await session.execute(text("SELECT COUNT(*) FROM opportunities WHERE detected_at > CURRENT_DATE"))).scalar() or 0
            avg_profit = (await session.execute(text("SELECT AVG(profit_per_dollar) FROM opportunities"))).scalar() or 0

        coverage = (cond_covered / max(conditions, 1)) * 100
        price_age = int((datetime.now(timezone.utc) - latest_price).total_seconds()) if latest_price else -1
        ob_age = int((datetime.now(timezone.utc) - latest_ob).total_seconds()) if latest_ob else -1

        lines = [
            "[bold cyan]═══ Database ═══[/]",
            f"  Active Markets:     [green]{active_markets:>10,}[/]",
            f"  NegRisk Markets:    [yellow]{negrisk:>10,}[/]",
            f"  Total Conditions:   [cyan]{conditions:>10,}[/]",
            "",
            "[bold cyan]═══ Prices (1h) ═══[/]",
            f"  Records:            [green]{prices_1h:>10,}[/]",
            f"  Conditions:         [cyan]{cond_covered:>10,}[/]",
            f"  Coverage:           [{'green' if coverage > 30 else 'yellow' if coverage > 10 else 'red'}]{coverage:>9.1f}%[/]",
            f"  Last Update:        [{'green' if 0 <= price_age < 10 else 'yellow' if 0 <= price_age < 60 else 'red'}]{price_age if price_age >= 0 else 'N/A':>8}s[/]",
            "",
            "[bold cyan]═══ Orderbooks (1h) ═══[/]",
            f"  Snapshots:          [green]{orderbooks_1h:>10,}[/]",
            f"  Last Update:        [{'green' if 0 <= ob_age < 30 else 'yellow' if 0 <= ob_age < 120 else 'red'}]{ob_age if ob_age >= 0 else 'N/A':>8}s[/]",
            "",
            "[bold cyan]═══ Opportunities ═══[/]",
            f"  Total Detected:     [cyan]{total_opps:>10,}[/]",
            f"  Today:              [green]{opps_today:>10,}[/]",
            f"  Avg Profit/USD:     [yellow]${float(avg_profit):>8.4f}[/]",
        ]
        self.query_one("#stats-content", Static).update("\n".join(lines))

    async def _refresh_opportunities(self):
        async with async_session_factory() as session:
            # Join through conditions to get market info for single_condition opportunities
            # Deduplicate: only show latest opportunity per condition, with stats
            result = await session.execute(text("""
                WITH opp_stats AS (
                    SELECT condition_id,
                           COUNT(*) as detection_count,
                           MIN(detected_at) as first_seen,
                           MAX(detected_at) as last_seen
                    FROM opportunities
                    GROUP BY condition_id
                ),
                latest_opps AS (
                    SELECT DISTINCT ON (condition_id)
                           id, detected_at, opportunity_type, condition_id, market_id,
                           sum_price, profit_per_dollar, direction
                    FROM opportunities
                    ORDER BY condition_id, detected_at DESC
                )
                SELECT o.id, o.detected_at, o.opportunity_type, o.condition_id,
                       o.sum_price, o.profit_per_dollar, o.direction,
                       m.question,
                       COALESCE(m.raw_json->'events'->0->>'slug', m.raw_json->>'slug') as event_slug,
                       m.description,
                       c.outcome_description,
                       p.yes_price, p.no_price,
                       s.detection_count, s.first_seen
                FROM latest_opps o
                LEFT JOIN conditions c ON o.condition_id = c.id
                LEFT JOIN markets m ON COALESCE(o.market_id, c.market_id) = m.id
                LEFT JOIN opp_stats s ON o.condition_id = s.condition_id
                LEFT JOIN LATERAL (
                    SELECT yes_price, no_price FROM prices
                    WHERE condition_id = o.condition_id
                    ORDER BY time DESC LIMIT 1
                ) p ON true
                ORDER BY o.profit_per_dollar DESC NULLS LAST
                LIMIT 20
            """))
            rows = result.fetchall()

        self._opportunities = []
        table = self.query_one("#opp-table", DataTable)
        table.clear()

        for row in rows:
            opp = {
                'id': str(row[0]) if row[0] else None,
                'detected_at': row[1],
                'opportunity_type': row[2],
                'condition_id': str(row[3]) if row[3] else None,
                'sum_price': row[4],
                'profit_per_dollar': row[5],
                'direction': row[6],
                'question': row[7],
                'slug': row[8],  # Event slug from raw_json->events[0]->slug
                'description': row[9],
                'outcome': row[10],
                'yes_price': row[11],
                'no_price': row[12],
                'detection_count': row[13],
                'first_seen': row[14],
            }
            self._opportunities.append(opp)

            time_str = opp['detected_at'].strftime("%H:%M:%S") if opp['detected_at'] else "?"
            opp_type = (opp['opportunity_type'] or '')[:8]
            direction = opp['direction'] or '?'
            dir_text = Text(direction[:5], style="green" if direction == "LONG" else "red")
            profit = f"${float(opp['profit_per_dollar'] or 0):.3f}"
            sum_p = f"${float(opp['sum_price'] or 0):.2f}"
            market = (opp['question'] or '')[:20]
            table.add_row(time_str, opp_type, dir_text, profit, sum_p, market)

    async def _refresh_pnl(self):
        async with async_session_factory() as session:
            bal_result = await session.execute(select(PaperBalance).order_by(PaperBalance.time.desc()).limit(1))
            latest = bal_result.scalar_one_or_none()
            open_trades = (await session.execute(select(func.count()).select_from(PaperTrade).where(PaperTrade.status == "open"))).scalar() or 0
            closed_trades = (await session.execute(select(func.count()).select_from(PaperTrade).where(PaperTrade.status == "closed"))).scalar() or 0
            wins = (await session.execute(text("SELECT COUNT(*) FROM paper_trades WHERE status = 'closed' AND actual_profit > 0"))).scalar() or 0

        balance = float(latest.balance) if latest else 10000
        realized = float(latest.realized_pnl) if latest else 0
        unrealized = float(latest.unrealized_pnl) if latest else 0
        total_pnl = realized + unrealized
        return_pct = ((balance - 10000) / 10000) * 100
        win_rate = (wins / closed_trades * 100) if closed_trades > 0 else 0
        snap_age = int((datetime.now(timezone.utc) - latest.time).total_seconds()) if latest else -1

        lines = [
            "[bold cyan]═══ Account ═══[/]",
            f"  Initial:            [dim]${10000:>12,.2f}[/]",
            f"  Balance:            [bold]${balance:>12,.2f}[/]",
            "",
            "[bold cyan]═══ Performance ═══[/]",
            f"  Realized P&L:       [{'green' if realized >= 0 else 'red'}]${realized:>+12,.2f}[/]",
            f"  Unrealized P&L:     [{'green' if unrealized >= 0 else 'red'}]${unrealized:>+12,.2f}[/]",
            f"  [bold]Total P&L:[/]         [bold {'green' if total_pnl >= 0 else 'red'}]${total_pnl:>+12,.2f}[/]",
            f"  [bold]Return:[/]            [bold {'green' if return_pct >= 0 else 'red'}]{return_pct:>+11.2f}%[/]",
            "",
            "[bold cyan]═══ Trading ═══[/]",
            f"  Open Trades:        [yellow]{open_trades:>12}[/]",
            f"  Closed Trades:      [green]{closed_trades:>12}[/]",
            f"  Win Rate:           [{'green' if win_rate >= 50 else 'red'}]{win_rate:>11.1f}%[/]",
            "",
            f"  [dim]Snapshot: {snap_age}s ago[/]" if snap_age >= 0 else "",
        ]
        self.query_one("#pnl-content", Static).update("\n".join(lines))

    def action_refresh(self):
        self.refresh_all()
        self.notify("Refreshing...")


if __name__ == "__main__":
    PolymarketDashboard().run()
