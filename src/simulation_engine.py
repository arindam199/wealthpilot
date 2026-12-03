"""24-month autonomous multi-agent simulation engine with start/pause/resume/reset."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
import json
import threading
import time
from typing import Any

from sqlalchemy import func, select

from src.agents.orchestrator import MultiAgentOrchestrator, OrchestrationOutcome
from src.compliance.policy import AssetMetadata, ClientProfile
from src.compliance.trade_gate import TradeGate
from src.compliance.validator import ComplianceValidator
from src.database.models import (
    AgentExecutionLogRow,
    ClientRow,
    ComplianceLogRow,
    ExecutedOrderRow,
    HoldingRow,
    PortfolioPerformanceRow,
    PortfolioRow,
    ProposedOrderRow,
    SimulationRunRow,
    TransactionRow,
)
from src.database.repository import WealthPilotRepository
from src.execution.simulator import ExecutionSimulator, OrderManager
from src.market_data.processor import MarketDataProcessor
from src.monitoring.metrics import StateCache
from src.portfolio.allocation import PortfolioState
from src.portfolio.performance import compute_performance_summary


@dataclass(slots=True)
class SimulationControl:
    run_id: str = "SIM-24M-50C"
    status: str = "IDLE"  # IDLE | RUNNING | PAUSED | COMPLETED | FAILED
    current_day_idx: int = 0
    total_days: int = 504
    current_date: str = ""
    total_clients: int = 50
    approved_trades: int = 0
    rejected_trades: int = 0
    compliance_breaches: int = 0
    started_at_ts: float = 0.0
    elapsed_seconds: float = 0.0
    last_error: str = ""
    extra_metrics: dict[str, Any] = field(default_factory=dict)


class WealthPilotEngine:
    """Stateful engine managing portfolios, multi-agent loop, compliance gate, and DB sync."""

    def __init__(
        self,
        *,
        repo: WealthPilotRepository,
        processor: MarketDataProcessor,
        assets: dict[str, AssetMetadata],
        cache: StateCache | None = None,
    ) -> None:
        self.repo = repo
        self.processor = processor
        self.assets = assets
        self.cache = cache or StateCache()

        self.validator = ComplianceValidator(service_available=True)
        self.simulator = ExecutionSimulator()
        self.order_manager = OrderManager()
        self.trade_gate = TradeGate(self.validator, self.simulator, self.order_manager)
        self.orchestrator = MultiAgentOrchestrator(self.trade_gate)

        self._ctrl_lock = threading.Lock()
        self._pause_event = threading.Event()
        self._pause_event.set()
        self._stop_requested = False
        self._worker: threading.Thread | None = None

        self.control = SimulationControl(
            total_days=len(self.processor.dates),
            total_clients=len(self.repo.load_all_client_profiles()),
        )
        self.portfolios: dict[str, PortfolioState] = {}
        self.equity_history: dict[str, list[float]] = defaultdict(list)
        self._init_memory_portfolios()

    def _init_memory_portfolios(self) -> None:
        clients = self.repo.load_all_client_profiles()
        self.portfolios = {}
        self.equity_history = defaultdict(list)
        with self.repo.session_factory() as db:
            for cid, c in clients.items():
                p_row = db.get(PortfolioRow, cid)
                cash = p_row.cash_balance if p_row else c.initial_capital
                peak = p_row.peak_value if p_row else c.initial_capital
                h_rows = db.scalars(select(HoldingRow).where(HoldingRow.client_id == cid)).all()
                holdings = {h.asset_id: h.units for h in h_rows if h.units > 1e-9}
                self.portfolios[cid] = PortfolioState(
                    client_id=cid,
                    cash=cash,
                    holdings=holdings,
                    peak_value=peak,
                    total_tx_costs=p_row.total_tx_costs if p_row else 0.0,
                    total_slippage_costs=p_row.total_slippage_costs if p_row else 0.0,
                )
            run_row = db.get(SimulationRunRow, self.control.run_id)
            if run_row is not None:
                self.control.status = run_row.status
                self.control.current_day_idx = run_row.current_day_idx
                self.control.total_days = run_row.total_days
                self.control.current_date = run_row.current_date
                self.control.approved_trades = run_row.approved_trades
                self.control.rejected_trades = run_row.rejected_trades
                self.control.compliance_breaches = run_row.compliance_breaches
                if run_row.metrics_json:
                    self.control.extra_metrics = json.loads(run_row.metrics_json)
        self.control.total_clients = len(clients)

    def current_date_str(self) -> str:
        if self.control.current_date and self.control.current_date in self.processor.dates:
            return self.control.current_date
        idx = min(max(0, self.control.current_day_idx), len(self.processor.dates) - 1)
        return self.processor.dates[idx]

    def current_prices(self) -> dict[str, float]:
        snap = self.processor.get_snapshot(self.current_date_str())
        return snap.prices

    def get_status(self) -> dict[str, Any]:
        with self._ctrl_lock:
            pct = round((self.control.current_day_idx / max(1, self.control.total_days)) * 100.0, 2)
            payload = {
                "run_id": self.control.run_id,
                "status": self.control.status,
                "current_day_idx": self.control.current_day_idx,
                "total_days": self.control.total_days,
                "progress_pct": pct,
                "current_date": self.control.current_date or self.processor.dates[0],
                "total_clients": len(self.repo.load_all_client_profiles()),
                "approved_trades": self.control.approved_trades,
                "rejected_trades": self.control.rejected_trades,
                "compliance_breaches": self.control.compliance_breaches,
                "elapsed_seconds": round(self.control.elapsed_seconds, 3),
                "cache_backend": self.cache.backend,
                "metrics": self.control.extra_metrics,
                "last_error": self.control.last_error,
            }
        self.cache.set_json("wealthpilot:sim_status", payload)
        return payload

    def audit_all_portfolios_compliance(
        self,
        date_str: str,
        *,
        clients: dict[str, ClientProfile] | None = None,
        prices: dict[str, float] | None = None,
    ) -> int:
        """Independently verify ZERO compliance breaches across every portfolio on a date."""
        clients_map = clients if clients is not None else self.repo.load_all_client_profiles()
        if prices is None:
            prices, _ = self.processor.get_prices_only(date_str)
        breaches = 0
        for cid, client in clients_map.items():
            state = self.portfolios.get(cid)
            if state is None:
                continue
            if state.cash < -1e-6:
                breaches += 1
                continue
            total_val = state.market_value(prices)
            if total_val <= 0.0:
                continue
            eq_w = 0.0
            bond_w = 0.0
            sector_w: dict[str, float] = defaultdict(float)
            has_holdings = False
            for aid, units in state.holdings.items():
                if units <= 1e-9:
                    continue
                has_holdings = True
                meta = self.assets.get(aid)
                if meta is None:
                    breaches += 1
                    continue
                if not client.ips.is_asset_type_permitted(meta.asset_type):
                    breaches += 1
                if client.ips.is_sector_restricted(meta.sector):
                    breaches += 1
                if client.ips.is_asset_restricted(aid):
                    breaches += 1
                if aid not in prices:
                    continue
                w = (units * prices[aid]) / total_val
                if meta.asset_type != "Cash":
                    if w > client.ips.max_single_asset_weight + 0.015:
                        breaches += 1
                    sector_w[meta.sector] += w
                if meta.asset_type in ("Equity", "ETF"):
                    eq_w += w
                elif meta.asset_type in ("GovBond", "CorpBond"):
                    bond_w += w
            if has_holdings:
                if any(sw > client.ips.max_sector_weight + 0.015 for sw in sector_w.values()):
                    breaches += 1
                if eq_w > client.ips.max_equity_weight + 0.015:
                    breaches += 1
                if bond_w + 0.015 < client.ips.min_bond_weight:
                    cash_total_w = (state.cash / total_val) + sum(
                        (u * prices[a]) / total_val
                        for a, u in state.holdings.items()
                        if a in prices and self.assets[a].asset_type == "Cash"
                    )
                    if cash_total_w < 0.30:
                        breaches += 1
        return breaches

    def run_to_completion(self, *, max_days: int | None = None, rebalance_interval: int = 21) -> dict[str, Any]:
        """Run full synchronous 24-month simulation (CLI, Pytest, Benchmarks)."""
        self.reset()
        return self._execute_loop(max_days=max_days, rebalance_interval=rebalance_interval)

    def start_background(self, *, max_days: int | None = None, rebalance_interval: int = 21) -> dict[str, Any]:
        with self._ctrl_lock:
            if self.control.status == "RUNNING":
                return self.get_status()
            if self.control.status in ("COMPLETED", "FAILED"):
                self._reset_locked()
            self._stop_requested = False
            self._pause_event.set()
            self.control.status = "RUNNING"
            self.control.started_at_ts = time.perf_counter()

        self._worker = threading.Thread(
            target=self._execute_loop,
            kwargs={"max_days": max_days, "rebalance_interval": rebalance_interval},
            daemon=True,
        )
        self._worker.start()
        return self.get_status()

    def pause(self) -> dict[str, Any]:
        with self._ctrl_lock:
            if self.control.status == "RUNNING":
                self._pause_event.clear()
                self.control.status = "PAUSED"
        return self.get_status()

    def resume(self) -> dict[str, Any]:
        with self._ctrl_lock:
            if self.control.status == "PAUSED":
                self.control.status = "RUNNING"
                self._pause_event.set()
        return self.get_status()

    def reset(self) -> dict[str, Any]:
        with self._ctrl_lock:
            self._stop_requested = True
            self._pause_event.set()
        if self._worker is not None and self._worker.is_alive():
            self._worker.join(timeout=3.0)
        with self._ctrl_lock:
            self._reset_locked()
        return self.get_status()

    def _reset_locked(self) -> None:
        self._stop_requested = False
        self._pause_event.set()
        clients = self.repo.load_all_client_profiles()
        self.repo.reset_simulation_state(clients)
        self.order_manager.reset()
        self._init_memory_portfolios()
        self.control = SimulationControl(
            total_days=len(self.processor.dates),
            total_clients=len(clients),
            current_date=self.processor.dates[0],
        )

    def _execute_loop(self, *, max_days: int | None = None, rebalance_interval: int = 21) -> dict[str, Any]:
        t0 = time.perf_counter()
        clients = self.repo.load_all_client_profiles()
        for cid, c in clients.items():
            if cid not in self.portfolios:
                self.portfolios[cid] = PortfolioState(client_id=cid, cash=c.initial_capital, peak_value=c.initial_capital)

        total_days = min(len(self.processor.dates), max_days) if max_days else len(self.processor.dates)
        with self._ctrl_lock:
            self.control.total_days = total_days
            self.control.total_clients = len(clients)
            self.control.status = "RUNNING"

        try:
            last_de_risk_day: dict[str, int] = {}
            pending_perf_batch: list[dict[str, Any]] = []

            for day_idx in range(self.control.current_day_idx, total_days):
                if self._stop_requested:
                    return self.get_status()
                self._pause_event.wait()
                if self._stop_requested:
                    return self.get_status()

                date_str = self.processor.dates[day_idx]
                prices, _ = self.processor.get_prices_only(date_str)
                is_rebal = (day_idx == 0) or (day_idx % rebalance_interval == 0)

                snap = self.processor.get_snapshot(date_str, lookback_days=126) if is_rebal else None
                research = self.orchestrator.run_market_research(snap, self.assets) if is_rebal and snap else None
                outcomes: list[OrchestrationOutcome] = []
                approved_today = 0
                rejected_today = 0

                # Evaluate each client's portfolio
                for cid, client in clients.items():
                    state = self.portfolios[cid]
                    val = state.market_value(prices)
                    state.peak_value = max(state.peak_value, val)
                    hist = self.equity_history[cid]
                    prev_val = hist[-1] if hist else client.initial_capital
                    daily_ret = (val / prev_val - 1.0) if prev_val > 0 else 0.0
                    hist.append(val)
                    drawdown = max(0.0, (state.peak_value - val) / state.peak_value) if state.peak_value > 0 else 0.0

                    # Trigger proactive rebalance if drawdown rises or holdings drift near IPS limits
                    de_risk_needed = (
                        drawdown >= (client.ips.max_drawdown * 0.75)
                        and (day_idx - last_de_risk_day.get(cid, -100)) >= 10
                    )
                    near_cap = any(
                        self.assets[a].asset_type != "Cash"
                        and a in prices
                        and (u * prices[a]) / max(1.0, val) >= client.ips.max_single_asset_weight * 0.985
                        for a, u in state.holdings.items()
                    )
                    eq_cur_w = sum(
                        (u * prices[a]) / max(1.0, val)
                        for a, u in state.holdings.items()
                        if a in prices and self.assets[a].asset_type in ("Equity", "ETF")
                    )
                    bond_cur_w = sum(
                        (u * prices[a]) / max(1.0, val)
                        for a, u in state.holdings.items()
                        if a in prices and self.assets[a].asset_type in ("GovBond", "CorpBond")
                    )
                    band_drift = (
                        near_cap
                        or eq_cur_w >= client.ips.max_equity_weight * 0.985
                        or (bool(state.holdings) and bond_cur_w < client.ips.min_bond_weight - 0.004)
                    )
                    if is_rebal or de_risk_needed or band_drift:
                        if snap is None:
                            snap = self.processor.get_snapshot(date_str, lookback_days=126)
                        if research is None:
                            research = self.orchestrator.run_market_research(snap, self.assets)
                        if de_risk_needed:
                            last_de_risk_day[cid] = day_idx
                        out = self.orchestrator.process_client(
                            client=client,
                            portfolio=state,
                            snapshot=snap,
                            research=research,
                            assets=self.assets,
                            is_rebalance_day=is_rebal,
                        )
                        if out is not None:
                            outcomes.append(out)
                            approved_today += out.gate_report.approved_count
                            rejected_today += out.gate_report.rejected_count
                            val = state.market_value(prices)
                            hist[-1] = val

                    # Fast rolling 21d volatility & VaR proxy on daily path; full stats on rebalance/end
                    if len(hist) >= 20 and (is_rebal or day_idx == total_days - 1):
                        summary = compute_performance_summary(hist[-63:])
                        vol_ann = summary.get("volatility_ann_pct", 0.0) / 100.0
                        var_95 = summary.get("var_95_daily_pct", 0.0) / 100.0
                    else:
                        vol_ann = 0.0
                        var_95 = 0.0

                    pending_perf_batch.append(
                        {
                            "date": date_str,
                            "client_id": cid,
                            "portfolio_value": round(val, 2),
                            "cash_balance": round(state.cash, 2),
                            "daily_return": round(daily_ret, 6),
                            "drawdown": round(drawdown, 5),
                            "volatility_ann": vol_ann,
                            "var_95": var_95,
                        }
                    )

                breaches_today = self.audit_all_portfolios_compliance(
                    date_str, clients=clients, prices=prices
                )
                with self._ctrl_lock:
                    self.control.current_day_idx = day_idx + 1
                    self.control.current_date = date_str
                    self.control.approved_trades += approved_today
                    self.control.rejected_trades += rejected_today
                    self.control.compliance_breaches += breaches_today
                    self.control.elapsed_seconds = time.perf_counter() - t0
                    should_flush = is_rebal or (day_idx == total_days - 1) or (day_idx % 10 == 0)

                    run_state = {
                        "run_id": self.control.run_id,
                        "status": "COMPLETED" if day_idx == total_days - 1 else self.control.status,
                        "current_day_idx": self.control.current_day_idx,
                        "total_days": total_days,
                        "current_date": date_str,
                        "total_clients": len(clients),
                        "approved_trades": self.control.approved_trades,
                        "rejected_trades": self.control.rejected_trades,
                        "compliance_breaches": self.control.compliance_breaches,
                        "metrics": {},
                    }

                if day_idx == total_days - 1:
                    agg_curve = [
                        sum(self.equity_history[cid][i] for cid in clients if i < len(self.equity_history[cid]))
                        for i in range(total_days)
                    ]
                    agg_perf = compute_performance_summary(agg_curve)
                    total_tx_costs = round(sum(p.total_tx_costs for p in self.portfolios.values()), 2)
                    total_slippage = round(sum(p.total_slippage_costs for p in self.portfolios.values()), 2)
                    agg_perf["total_tx_costs"] = total_tx_costs
                    agg_perf["total_slippage_costs"] = total_slippage
                    agg_perf["runtime_seconds"] = round(time.perf_counter() - t0, 3)
                    agg_perf["ms_per_portfolio"] = round(((time.perf_counter() - t0) * 1000.0) / max(1, len(clients)), 2)
                    with self._ctrl_lock:
                        self.control.extra_metrics = agg_perf
                        self.control.status = "COMPLETED"
                    run_state["metrics"] = agg_perf
                    run_state["status"] = "COMPLETED"

                if should_flush or outcomes:
                    self.repo.save_simulation_day(
                        run_state=run_state,
                        portfolios=self.portfolios,
                        prices=prices,
                        perf_records=pending_perf_batch,
                        outcomes=outcomes,
                        sync_holdings=is_rebal or (day_idx == total_days - 1),
                    )
                    pending_perf_batch = []

            return self.get_status()
        except Exception as exc:
            with self._ctrl_lock:
                self.control.status = "FAILED"
                self.control.last_error = str(exc)
            raise
