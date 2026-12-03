"""Multi-agent orchestrator with fail-closed error handling and structured execution logs."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from src.agents.optimization_agent import OptimizationAgent
from src.agents.portfolio_agent import PortfolioAgent
from src.agents.research_agent import AssetResearch, ResearchAgent
from src.agents.risk_agent import RiskAgent
from src.compliance.policy import AssetMetadata, ClientProfile
from src.compliance.trade_gate import TradeGate, TradeGateReport
from src.market_data.processor import MarketSnapshot
from src.portfolio.allocation import PortfolioState
from src.portfolio.rebalancer import ProposedOrder, build_rebalance_orders


@dataclass(slots=True, frozen=True)
class AgentStepLog:
    date: str
    client_id: str
    agent_name: str
    status: str  # "SUCCESS" | "FAILED"
    error_message: str
    decision: dict[str, Any]


@dataclass(slots=True)
class OrchestrationOutcome:
    client_id: str
    date: str
    target_weights: dict[str, float] = field(default_factory=dict)
    proposed_orders: list[ProposedOrder] = field(default_factory=list)
    gate_report: TradeGateReport = field(default_factory=TradeGateReport)
    agent_logs: list[AgentStepLog] = field(default_factory=list)
    failed: bool = False


class MultiAgentOrchestrator:
    """Coordinates Research, Portfolio, Optimization, and Risk agents -> TradeGate."""

    def __init__(self, trade_gate: TradeGate) -> None:
        self.research_agent = ResearchAgent()
        self.portfolio_agent = PortfolioAgent()
        self.optimization_agent = OptimizationAgent()
        self.risk_agent = RiskAgent()
        self.trade_gate = trade_gate

    def run_market_research(
        self,
        snapshot: MarketSnapshot,
        assets: dict[str, AssetMetadata],
    ) -> dict[str, AssetResearch]:
        return self.research_agent.analyze(snapshot, assets)

    def process_client(
        self,
        *,
        client: ClientProfile,
        portfolio: PortfolioState,
        snapshot: MarketSnapshot,
        research: dict[str, AssetResearch],
        assets: dict[str, AssetMetadata],
        is_rebalance_day: bool,
        force_optimize: bool = False,
    ) -> OrchestrationOutcome | None:
        outcome = OrchestrationOutcome(client_id=client.client_id, date=snapshot.date)

        # 1. Portfolio Management Agent
        try:
            mandate = self.portfolio_agent.assess(
                client=client,
                portfolio=portfolio,
                prices=snapshot.prices,
                assets=assets,
                is_rebalance_day=is_rebalance_day or force_optimize,
            )
            outcome.agent_logs.append(
                AgentStepLog(
                    date=snapshot.date,
                    client_id=client.client_id,
                    agent_name="PortfolioAgent",
                    status="SUCCESS",
                    error_message="",
                    decision={
                        "equity_w": mandate.equity_weight,
                        "bond_w": mandate.bond_weight,
                        "cash_w": mandate.cash_weight,
                        "drawdown": mandate.current_drawdown,
                        "de_risk_active": mandate.de_risk_active,
                        "needs_rebalance": mandate.needs_rebalance,
                        "reason": mandate.reason,
                    },
                )
            )
        except Exception as exc:
            outcome.failed = True
            outcome.agent_logs.append(
                AgentStepLog(
                    date=snapshot.date,
                    client_id=client.client_id,
                    agent_name="PortfolioAgent",
                    status="FAILED",
                    error_message=str(exc),
                    decision={},
                )
            )
            return outcome

        if not mandate.needs_rebalance and not force_optimize:
            return None

        # 2. Portfolio Optimization Agent
        try:
            opt = self.optimization_agent.optimize(
                client=client,
                mandate=mandate,
                snapshot=snapshot,
                research=research,
                assets=assets,
            )
            outcome.agent_logs.append(
                AgentStepLog(
                    date=snapshot.date,
                    client_id=client.client_id,
                    agent_name="OptimizationAgent",
                    status="SUCCESS",
                    error_message="",
                    decision={
                        "solver": opt.solver_used,
                        "exp_return_ann": opt.expected_return_ann,
                        "exp_vol_ann": opt.expected_volatility_ann,
                        "target_weights": opt.target_weights,
                    },
                )
            )
        except Exception as exc:
            outcome.failed = True
            outcome.agent_logs.append(
                AgentStepLog(
                    date=snapshot.date,
                    client_id=client.client_id,
                    agent_name="OptimizationAgent",
                    status="FAILED",
                    error_message=str(exc),
                    decision={},
                )
            )
            return outcome

        # 3. Risk Management Agent
        try:
            risk = self.risk_agent.evaluate(
                client=client,
                proposed_weights=opt.target_weights,
                current_drawdown=mandate.current_drawdown,
                snapshot=snapshot,
                assets=assets,
            )
            outcome.agent_logs.append(
                AgentStepLog(
                    date=snapshot.date,
                    client_id=client.client_id,
                    agent_name="RiskAgent",
                    status="SUCCESS" if risk.approved else "FAILED",
                    error_message="" if risk.approved else risk.reason,
                    decision={
                        "approved": risk.approved,
                        "reason": risk.reason,
                        "vol_ann": risk.projected_volatility_ann,
                        "var_95": risk.projected_var_95_daily,
                        "hhi": risk.hhi_concentration,
                        "max_non_cash_w": risk.max_non_cash_weight,
                        "max_sector_w": risk.max_sector_exposure,
                    },
                )
            )
        except Exception as exc:
            outcome.failed = True
            outcome.agent_logs.append(
                AgentStepLog(
                    date=snapshot.date,
                    client_id=client.client_id,
                    agent_name="RiskAgent",
                    status="FAILED",
                    error_message=str(exc),
                    decision={},
                )
            )
            return outcome

        if not risk.approved or not risk.adjusted_weights:
            outcome.failed = True
            return outcome

        outcome.target_weights = risk.adjusted_weights
        orders = build_rebalance_orders(
            client_id=client.client_id,
            date=snapshot.date,
            portfolio=portfolio,
            target_weights=risk.adjusted_weights,
            prices=snapshot.prices,
            assets=assets,
            proposed_by="AgentOrchestrator",
            rationale=mandate.reason,
        )
        outcome.proposed_orders = orders
        if not orders:
            return outcome

        # 4. Independent Fail-Closed Compliance Gate -> Paper Execution
        outcome.gate_report = self.trade_gate.submit_orders(
            client=client,
            portfolio=portfolio,
            orders=orders,
            snapshot=snapshot,
            assets=assets,
        )
        outcome.agent_logs.append(
            AgentStepLog(
                date=snapshot.date,
                client_id=client.client_id,
                agent_name="AgentOrchestrator",
                status="SUCCESS",
                error_message="",
                decision={
                    "orders_proposed": len(orders),
                    "orders_approved": outcome.gate_report.approved_count,
                    "orders_rejected": outcome.gate_report.rejected_count,
                },
            )
        )
        return outcome
