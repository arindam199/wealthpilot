"""Independent fail-closed TradeGate: the sole authorized path to paper execution."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
import threading

from src.compliance.policy import AssetMetadata, ClientProfile
from src.compliance.validator import ComplianceDecision, ComplianceValidator
from src.execution.simulator import ExecutedTransaction, ExecutionSimulator, OrderManager
from src.market_data.processor import MarketSnapshot
from src.portfolio.allocation import PortfolioState
from src.portfolio.rebalancer import ProposedOrder


@dataclass(slots=True)
class TradeGateReport:
    decisions: list[ComplianceDecision] = field(default_factory=list)
    transactions: list[ExecutedTransaction] = field(default_factory=list)
    approved_count: int = 0
    rejected_count: int = 0


class TradeGate:
    """Serializes per-client order validation & execution with idempotency and locking."""

    def __init__(
        self,
        validator: ComplianceValidator,
        simulator: ExecutionSimulator,
        order_manager: OrderManager,
    ) -> None:
        self.validator = validator
        self._simulator = simulator
        self._order_manager = order_manager
        self._client_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)
        self._locks_guard = threading.Lock()
        self._tx_counter = 0

    def _lock_for(self, client_id: str) -> threading.Lock:
        with self._locks_guard:
            return self._client_locks[client_id]

    def submit_orders(
        self,
        *,
        client: ClientProfile | None,
        portfolio: PortfolioState,
        orders: list[ProposedOrder],
        snapshot: MarketSnapshot,
        assets: dict[str, AssetMetadata],
    ) -> TradeGateReport:
        report = TradeGateReport()
        client_lock = self._lock_for(portfolio.client_id)

        with client_lock:
            for order in orders:
                if not self._order_manager.try_claim(order.order_id):
                    decision = ComplianceDecision(
                        order_id=order.order_id,
                        client_id=order.client_id,
                        approved=False,
                        validation_result="REJECTED",
                        policy_version=client.ips.policy_version if client else "unavailable",
                        reason="DUPLICATE_ORDER_ID: Prevented duplicate order execution",
                        timestamp=snapshot.date,
                        evidence={"order_id": order.order_id},
                    )
                    report.decisions.append(decision)
                    report.rejected_count += 1
                    continue

                decision = self.validator.validate(
                    client=client,
                    portfolio=portfolio,
                    order=order,
                    snapshot=snapshot,
                    assets=assets,
                )
                report.decisions.append(decision)

                if not decision.approved:
                    report.rejected_count += 1
                    continue

                if not self._order_manager.mark_executed(order.order_id):
                    report.rejected_count += 1
                    continue

                market_price = snapshot.prices[order.asset_id]
                self._tx_counter += 1
                tx = self._simulator.execute_approved_order(
                    portfolio=portfolio,
                    order=order,
                    market_price=market_price,
                    asset=assets[order.asset_id],
                    compliance_decision_ts=decision.timestamp,
                    tx_seq=self._tx_counter,
                )
                report.transactions.append(tx)
                report.approved_count += 1

        return report
