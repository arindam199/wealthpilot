"""Idempotent order tracking and lock-guarded paper-trading execution simulator."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import threading

from src.compliance.policy import AssetMetadata
from src.portfolio.allocation import PortfolioState
from src.portfolio.rebalancer import ProposedOrder


@dataclass(slots=True, frozen=True)
class ExecutedTransaction:
    tx_id: str
    order_id: str
    client_id: str
    date: str
    asset_id: str
    side: str
    units: float
    market_price: float
    exec_price: float
    gross_notional: float
    tx_cost: float
    slippage_cost: float
    cash_after: float
    compliance_decision_ts: str
    timestamp: str


class OrderManager:
    """Tracks order states and prevents duplicate execution across retries or threads."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._seen_order_ids: set[str] = set()
        self._executed_order_ids: set[str] = set()

    def try_claim(self, order_id: str) -> bool:
        with self._lock:
            if order_id in self._seen_order_ids:
                return False
            self._seen_order_ids.add(order_id)
            return True

    def mark_executed(self, order_id: str) -> bool:
        with self._lock:
            if order_id in self._executed_order_ids:
                return False
            self._executed_order_ids.add(order_id)
            return True

    def reset(self) -> None:
        with self._lock:
            self._seen_order_ids.clear()
            self._executed_order_ids.clear()


class ExecutionSimulator:
    """Paper-trading simulator updating cash, holdings, slippage, and transaction costs."""

    def execute_approved_order(
        self,
        *,
        portfolio: PortfolioState,
        order: ProposedOrder,
        market_price: float,
        asset: AssetMetadata,
        compliance_decision_ts: str,
        tx_seq: int,
    ) -> ExecutedTransaction:
        if order.units <= 0.0 or market_price <= 0.0:
            raise ValueError("Invalid non-positive execution quantity or price")

        slip_frac = asset.slippage_bps / 10_000.0
        tx_frac = asset.tx_cost_bps / 10_000.0

        if order.side == "BUY":
            exec_price = market_price * (1.0 + slip_frac)
            gross = order.units * exec_price
            tx_cost = gross * tx_frac
            slip_cost = order.units * (exec_price - market_price)
            total_debit = gross + tx_cost
            if portfolio.cash + 1e-6 < total_debit:
                raise ValueError(f"Execution guard blocked negative cash: cash={portfolio.cash:.2f} < debit={total_debit:.2f}")
            portfolio.cash = max(0.0, portfolio.cash - total_debit)
            portfolio.holdings[order.asset_id] = portfolio.holdings.get(order.asset_id, 0.0) + order.units
        elif order.side == "SELL":
            owned = portfolio.holdings.get(order.asset_id, 0.0)
            if order.units > owned + 1e-8:
                raise ValueError(f"Execution guard blocked short sell: req={order.units} > owned={owned}")
            sell_units = min(order.units, owned)
            exec_price = market_price * (1.0 - slip_frac)
            gross = sell_units * exec_price
            tx_cost = gross * tx_frac
            slip_cost = sell_units * (market_price - exec_price)
            portfolio.cash += max(0.0, gross - tx_cost)
            rem = owned - sell_units
            if rem <= 1e-9:
                portfolio.holdings.pop(order.asset_id, None)
            else:
                portfolio.holdings[order.asset_id] = rem
        else:
            raise ValueError(f"Unsupported side '{order.side}'")

        portfolio.total_tx_costs += tx_cost
        portfolio.total_slippage_costs += slip_cost

        return ExecutedTransaction(
            tx_id=f"TX-{order.date.replace('-', '')}-{tx_seq:07d}",
            order_id=order.order_id,
            client_id=order.client_id,
            date=order.date,
            asset_id=order.asset_id,
            side=order.side,
            units=round(order.units, 6),
            market_price=round(market_price, 4),
            exec_price=round(exec_price, 4),
            gross_notional=round(gross, 2),
            tx_cost=round(tx_cost, 2),
            slippage_cost=round(slip_cost, 2),
            cash_after=round(portfolio.cash, 2),
            compliance_decision_ts=compliance_decision_ts,
            timestamp=datetime.now(timezone.utc).isoformat(),
        )
