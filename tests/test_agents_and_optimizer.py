"""Tests for Research, Portfolio, Optimization, Risk agents, and Orchestrator fail-closed handling."""

import math
from src.agents.optimization_agent import OptimizationAgent
from src.agents.orchestrator import MultiAgentOrchestrator
from src.agents.portfolio_agent import PortfolioAgent
from src.agents.research_agent import ResearchAgent
from src.agents.risk_agent import RiskAgent
from src.compliance.policy import BOND_LIKE_TYPES, EQUITY_LIKE_TYPES
from src.compliance.trade_gate import TradeGate
from src.compliance.validator import ComplianceValidator
from src.execution.simulator import ExecutionSimulator, OrderManager
from src.market_data.loader import load_asset_metadata, load_clients, load_market_prices_df
from src.market_data.processor import MarketDataProcessor
from src.portfolio.allocation import PortfolioState


def test_all_50_clients_optimize_feasibly_and_differ_by_risk_profile() -> None:
    clients = load_clients("data/clients.csv")
    assets = load_asset_metadata("data/asset_metadata.csv")
    proc = MarketDataProcessor(load_market_prices_df("data/market_prices.csv"))
    snap = proc.get_snapshot(proc.dates[100])

    research = ResearchAgent().analyze(snap, assets)
    p_agent = PortfolioAgent()
    opt_agent = OptimizationAgent()
    risk_agent = RiskAgent()

    assert len(clients) >= 50
    eq_weights_by_profile: dict[str, list[float]] = {"Conservative": [], "Moderate": [], "Aggressive": []}

    for cid, client in clients.items():
        pf = PortfolioState(client_id=cid, cash=client.initial_capital, peak_value=client.initial_capital)
        mandate = p_agent.assess(client=client, portfolio=pf, prices=snap.prices, assets=assets, is_rebalance_day=True)
        opt = opt_agent.optimize(client=client, mandate=mandate, snapshot=snap, research=research, assets=assets)
        risk = risk_agent.evaluate(
            client=client,
            proposed_weights=opt.target_weights,
            current_drawdown=0.0,
            snapshot=snap,
            assets=assets,
        )
        assert risk.approved, f"{cid} rejected by risk agent: {risk.reason}"
        w = risk.adjusted_weights
        assert math.isclose(sum(w.values()), 1.0, abs_tol=1e-4)

        for aid, wt in w.items():
            assert wt >= 0.0
            meta = assets[aid]
            assert client.ips.is_asset_type_permitted(meta.asset_type)
            assert not client.ips.is_sector_restricted(meta.sector)
            assert not client.ips.is_asset_restricted(aid)
            if meta.asset_type != "Cash":
                assert wt <= client.ips.max_single_asset_weight + 1e-4

        eq_w = sum(wt for aid, wt in w.items() if assets[aid].asset_type in EQUITY_LIKE_TYPES)
        bond_w = sum(wt for aid, wt in w.items() if assets[aid].asset_type in BOND_LIKE_TYPES)
        assert eq_w <= client.ips.max_equity_weight + 1e-4
        assert bond_w >= client.ips.min_bond_weight - 1e-4
        eq_weights_by_profile[client.risk_profile].append(eq_w)

    # Aggressive portfolios should carry higher average equity than Conservative
    assert sum(eq_weights_by_profile["Aggressive"]) / len(eq_weights_by_profile["Aggressive"]) > (
        sum(eq_weights_by_profile["Conservative"]) / len(eq_weights_by_profile["Conservative"])
    )


def test_risk_agent_rejects_invalid_weights_and_orchestrator_blocks_failed_agent() -> None:
    clients = load_clients("data/clients.csv")
    assets = load_asset_metadata("data/asset_metadata.csv")
    proc = MarketDataProcessor(load_market_prices_df("data/market_prices.csv"))
    snap = proc.get_snapshot(proc.dates[60])

    # Invalid allocation sum != 1
    bad_risk = RiskAgent().evaluate(
        client=clients["C001"],
        proposed_weights={"GBOND_10Y": 0.4, "CASH_LIQUID": 0.2},
        current_drawdown=0.0,
        snapshot=snap,
        assets=assets,
    )
    assert not bad_risk.approved

    # Failing agent prevents order generation
    gate = TradeGate(ComplianceValidator(), ExecutionSimulator(), OrderManager())
    orch = MultiAgentOrchestrator(gate)

    def _boom(*_args, **_kwargs):
        raise RuntimeError("Simulated optimization solver crash")

    orch.optimization_agent.optimize = _boom  # type: ignore[method-assign]
    research = orch.run_market_research(snap, assets)
    pf = PortfolioState(client_id="C002", cash=clients["C002"].initial_capital, peak_value=clients["C002"].initial_capital)
    out = orch.process_client(
        client=clients["C002"],
        portfolio=pf,
        snapshot=snap,
        research=research,
        assets=assets,
        is_rebalance_day=True,
    )
    assert out is not None
    assert out.failed
    assert out.proposed_orders == []
    assert any(l.status == "FAILED" and l.agent_name == "OptimizationAgent" for l in out.agent_logs)
