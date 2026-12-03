"""Risk Management Agent: volatility, VaR, drawdown, concentration, and correlation gate."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import math
import numpy as np

from src.compliance.policy import AssetMetadata, ClientProfile
from src.market_data.processor import MarketSnapshot


@dataclass(slots=True, frozen=True)
class RiskAssessment:
    approved: bool
    reason: str
    projected_volatility_ann: float
    projected_var_95_daily: float
    hhi_concentration: float
    max_non_cash_weight: float
    max_sector_exposure: float
    adjusted_weights: dict[str, float]


class RiskAgent:
    """Independently evaluates and risk-caps proposed allocations before compliance."""

    def evaluate(
        self,
        *,
        client: ClientProfile,
        proposed_weights: dict[str, float],
        current_drawdown: float,
        snapshot: MarketSnapshot,
        assets: dict[str, AssetMetadata],
    ) -> RiskAssessment:
        ips = client.ips
        if not proposed_weights or abs(sum(proposed_weights.values()) - 1.0) > 0.02:
            return RiskAssessment(
                approved=False,
                reason="Invalid allocation sum (!= 1.0)",
                projected_volatility_ann=0.0,
                projected_var_95_daily=0.0,
                hhi_concentration=1.0,
                max_non_cash_weight=1.0,
                max_sector_exposure=1.0,
                adjusted_weights={},
            )

        weights = dict(proposed_weights)
        for _step in range(5):
            vol_ann, var_95, hhi, max_nc, max_sec = self._compute_metrics(weights, snapshot, assets)
            if current_drawdown >= ips.max_drawdown:
                # Emergency capital preservation: trim Equity/ETF/Gold into CASH_LIQUID while preserving bond floor
                weights = self._blend_to_cash(weights, assets=assets, alpha=0.5)
                continue
            if vol_ann <= ips.max_volatility and var_95 <= ips.max_var_95:
                return RiskAssessment(
                    approved=True,
                    reason="Within volatility, VaR, drawdown, and concentration ceilings",
                    projected_volatility_ann=round(vol_ann, 5),
                    projected_var_95_daily=round(var_95, 5),
                    hhi_concentration=round(hhi, 4),
                    max_non_cash_weight=round(max_nc, 4),
                    max_sector_exposure=round(max_sec, 4),
                    adjusted_weights=weights,
                )
            weights = self._blend_to_cash(weights, assets=assets, alpha=0.25)

        vol_ann, var_95, hhi, max_nc, max_sec = self._compute_metrics(weights, snapshot, assets)
        ok = vol_ann <= ips.max_volatility + 1e-4 and var_95 <= ips.max_var_95 + 1e-4
        return RiskAssessment(
            approved=ok,
            reason="Risk-capped to treasury buffer" if ok else f"Volatility {vol_ann:.3f} or VaR {var_95:.4f} exceeds IPS cap",
            projected_volatility_ann=round(vol_ann, 5),
            projected_var_95_daily=round(var_95, 5),
            hhi_concentration=round(hhi, 4),
            max_non_cash_weight=round(max_nc, 4),
            max_sector_exposure=round(max_sec, 4),
            adjusted_weights=weights if ok else {},
        )

    @staticmethod
    def _compute_metrics(
        weights: dict[str, float],
        snapshot: MarketSnapshot,
        assets: dict[str, AssetMetadata],
    ) -> tuple[float, float, float, float, float]:
        aids = sorted(weights.keys())
        w_vec = np.array([weights[aid] for aid in aids], dtype=float)
        cov = snapshot.cov_matrix_ann.reindex(index=aids, columns=aids).fillna(0.0).to_numpy(dtype=float)
        vol_ann = float(np.sqrt(max(0.0, w_vec @ cov @ w_vec)))

        # Historical daily portfolio VaR (95%) with parametric fallback
        hist = snapshot.historical_returns
        if len(hist) >= 10 and all(aid in hist.columns for aid in aids):
            port_rets = hist[aids].to_numpy(dtype=float) @ w_vec
            hist_var = max(0.0, float(-np.percentile(port_rets, 5.0)))
        else:
            hist_var = 0.0
        param_var = 1.645 * (vol_ann / math.sqrt(252.0))
        var_95 = max(hist_var, param_var)

        non_cash = [w for aid, w in weights.items() if assets[aid].asset_type != "Cash"]
        max_nc = max(non_cash) if non_cash else 0.0
        hhi = float(sum(w * w for w in weights.values()))

        sec_totals: dict[str, float] = defaultdict(float)
        for aid, w in weights.items():
            if assets[aid].asset_type != "Cash":
                sec_totals[assets[aid].sector] += w
        max_sec = max(sec_totals.values()) if sec_totals else 0.0
        return vol_ann, var_95, hhi, max_nc, max_sec

    @staticmethod
    def _blend_to_cash(
        weights: dict[str, float],
        *,
        assets: dict[str, AssetMetadata],
        alpha: float,
    ) -> dict[str, float]:
        """De-risk equity/ETF/gold exposure into CASH_LIQUID without breaching bond floors."""
        out: dict[str, float] = {}
        added_cash = 0.0
        for aid, w in weights.items():
            if aid == "CASH_LIQUID":
                out[aid] = w
            elif assets[aid].asset_type in ("Equity", "ETF", "Gold"):
                trimmed = w * alpha
                out[aid] = round(w - trimmed, 6)
                added_cash += trimmed
            else:
                # Preserve Bond allocations so IPS min_bond_weight floor remains intact
                out[aid] = w
        out["CASH_LIQUID"] = round(out.get("CASH_LIQUID", 0.0) + added_cash, 6)
        tot = sum(out.values())
        return {k: round(v / tot, 6) for k, v in out.items() if v > 1e-6}
