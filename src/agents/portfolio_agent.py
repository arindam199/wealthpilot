"""Portfolio Management Agent: drift detection, drawdown defense, and mandate synthesis."""

from __future__ import annotations

from dataclasses import dataclass

from src.compliance.policy import (
    BOND_LIKE_TYPES,
    EQUITY_LIKE_TYPES,
    AssetMetadata,
    ClientProfile,
)
from src.portfolio.allocation import PortfolioState


@dataclass(slots=True, frozen=True)
class PortfolioMandate:
    client_id: str
    current_value: float
    current_drawdown: float
    equity_weight: float
    bond_weight: float
    cash_weight: float
    effective_max_equity_weight: float
    effective_min_cash_weight: float
    de_risk_active: bool
    needs_rebalance: bool
    reason: str


class PortfolioAgent:
    """Evaluates holdings drift and drawdown proximity against each client's IPS."""

    def assess(
        self,
        *,
        client: ClientProfile,
        portfolio: PortfolioState,
        prices: dict[str, float],
        assets: dict[str, AssetMetadata],
        is_rebalance_day: bool,
    ) -> PortfolioMandate:
        ips = client.ips
        total_val = portfolio.market_value(prices)
        if total_val <= 0.0:
            return PortfolioMandate(
                client_id=client.client_id,
                current_value=0.0,
                current_drawdown=0.0,
                equity_weight=0.0,
                bond_weight=0.0,
                cash_weight=1.0,
                effective_max_equity_weight=ips.max_equity_weight,
                effective_min_cash_weight=ips.min_cash_weight,
                de_risk_active=False,
                needs_rebalance=False,
                reason="Zero valuation",
            )

        peak = max(portfolio.peak_value, total_val)
        drawdown = max(0.0, (peak - total_val) / peak) if peak > 0 else 0.0

        eq_val = 0.0
        bond_val = 0.0
        cash_val = portfolio.cash
        single_drift = False
        for aid, units in portfolio.holdings.items():
            if units <= 0.0 or aid not in prices:
                continue
            val = units * prices[aid]
            w_aid = val / total_val
            atype = assets[aid].asset_type
            if atype != "Cash" and w_aid >= ips.max_single_asset_weight * 0.96:
                single_drift = True
            if atype in EQUITY_LIKE_TYPES:
                eq_val += val
            elif atype in BOND_LIKE_TYPES:
                bond_val += val
            elif atype == "Cash":
                cash_val += val

        eq_w = eq_val / total_val
        bond_w = bond_val / total_val
        cash_w = cash_val / total_val

        # Enter defensive de-risking when trailing drawdown reaches 65% of client's max threshold
        de_risk = drawdown >= (ips.max_drawdown * 0.65)
        if drawdown >= ips.max_drawdown * 0.85:
            eff_max_eq = max(0.0, ips.max_equity_weight * 0.35)
            eff_min_cash = max(ips.min_cash_weight, 0.20)
        elif de_risk:
            eff_max_eq = max(0.0, ips.max_equity_weight * 0.65)
            eff_min_cash = max(ips.min_cash_weight, 0.12)
        else:
            eff_max_eq = ips.max_equity_weight
            eff_min_cash = ips.min_cash_weight

        drift_trigger = (
            single_drift
            or eq_w >= eff_max_eq * 0.97
            or bond_w < ips.min_bond_weight - 0.005
            or cash_w < eff_min_cash - 0.005
            or len(portfolio.holdings) == 0
        )
        needs_rebal = is_rebalance_day or de_risk or drift_trigger

        reason = (
            "Drawdown defensive rebalance"
            if de_risk
            else ("Initial deployment / drift rebalance" if drift_trigger else "Scheduled monthly rebalance")
        )
        return PortfolioMandate(
            client_id=client.client_id,
            current_value=round(total_val, 2),
            current_drawdown=round(drawdown, 5),
            equity_weight=round(eq_w, 4),
            bond_weight=round(bond_w, 4),
            cash_weight=round(cash_w, 4),
            effective_max_equity_weight=round(eff_max_eq, 4),
            effective_min_cash_weight=round(eff_min_cash, 4),
            de_risk_active=de_risk,
            needs_rebalance=needs_rebal,
            reason=reason,
        )
