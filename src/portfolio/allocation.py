"""Portfolio state, valuation, and weight calculation utilities."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class PortfolioState:
    client_id: str
    cash: float
    holdings: dict[str, float] = field(default_factory=dict)  # asset_id -> units
    peak_value: float = 0.0
    total_tx_costs: float = 0.0
    total_slippage_costs: float = 0.0

    def market_value(self, prices: dict[str, float]) -> float:
        holdings_val = sum(
            units * prices[aid]
            for aid, units in self.holdings.items()
            if units > 0.0 and aid in prices
        )
        return self.cash + holdings_val

    def asset_values(self, prices: dict[str, float]) -> dict[str, float]:
        vals = {
            aid: units * prices[aid]
            for aid, units in self.holdings.items()
            if units > 1e-12 and aid in prices
        }
        return vals

    def weights(self, prices: dict[str, float]) -> dict[str, float]:
        total = self.market_value(prices)
        if total <= 0.0:
            return {}
        w = {aid: val / total for aid, val in self.asset_values(prices).items()}
        # Combine explicit CASH_LIQUID asset if held plus liquid uninvested cash buffer
        w["__CASH__"] = self.cash / total
        return w
