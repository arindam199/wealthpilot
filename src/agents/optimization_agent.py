"""Portfolio Optimization Agent: SciPy SLSQP constrained mean-variance optimization."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import numpy as np
from scipy.optimize import minimize

from src.agents.portfolio_agent import PortfolioMandate
from src.agents.research_agent import AssetResearch
from src.compliance.policy import BOND_LIKE_TYPES, EQUITY_LIKE_TYPES, AssetMetadata, ClientProfile
from src.market_data.processor import MarketSnapshot


@dataclass(slots=True, frozen=True)
class OptimizationResult:
    target_weights: dict[str, float]
    expected_return_ann: float
    expected_volatility_ann: float
    solver_used: str


class OptimizationAgent:
    """Solves max_w (mu^T w - lambda w^T Sigma w) under client IPS constraints."""

    def optimize(
        self,
        *,
        client: ClientProfile,
        mandate: PortfolioMandate,
        snapshot: MarketSnapshot,
        research: dict[str, AssetResearch],
        assets: dict[str, AssetMetadata],
    ) -> OptimizationResult:
        ips = client.ips
        asset_ids = sorted(assets.keys())
        n = len(asset_ids)

        mu = np.array([research[aid].expected_return for aid in asset_ids], dtype=float)
        cov = snapshot.cov_matrix_ann.reindex(index=asset_ids, columns=asset_ids).fillna(0.0).to_numpy(dtype=float)

        eligible = np.array(
            [
                research[aid].available
                and ips.is_asset_type_permitted(assets[aid].asset_type)
                and not ips.is_sector_restricted(assets[aid].sector)
                and not ips.is_asset_restricted(aid)
                for aid in asset_ids
            ],
            dtype=bool,
        )

        eq_idx = [i for i, aid in enumerate(asset_ids) if assets[aid].asset_type in EQUITY_LIKE_TYPES]
        bond_idx = [i for i, aid in enumerate(asset_ids) if assets[aid].asset_type in BOND_LIKE_TYPES]
        cash_idx = [i for i, aid in enumerate(asset_ids) if assets[aid].asset_type == "Cash"]

        sector_groups: dict[str, list[int]] = defaultdict(list)
        for i, aid in enumerate(asset_ids):
            if assets[aid].asset_type != "Cash":
                sector_groups[assets[aid].sector].append(i)

        # Build bounds with a 8% concentration headroom below hard cap so market drift
        # doesn't push holdings past IPS single-asset ceilings between rebalances.
        single_cap_target = ips.max_single_asset_weight * 0.92
        bounds: list[tuple[float, float]] = []
        for i, aid in enumerate(asset_ids):
            if not eligible[i]:
                bounds.append((0.0, 0.0))
            elif assets[aid].asset_type == "Cash":
                bounds.append((mandate.effective_min_cash_weight, 1.0))
            else:
                bounds.append((0.0, single_cap_target))

        # Construct guaranteed-feasible starting point x0
        x0 = self._feasible_baseline(
            asset_ids=asset_ids,
            eligible=eligible,
            bond_idx=bond_idx,
            cash_idx=cash_idx,
            assets=assets,
            ips_min_bond=ips.min_bond_weight,
            eff_min_cash=mandate.effective_min_cash_weight,
            max_single=ips.max_single_asset_weight,
            max_sector=ips.max_sector_weight,
        )

        # Tighten volatility, equity & sector caps slightly, and add 40 bps bond cushion
        vol_cap_sq = (ips.max_volatility * 0.92) ** 2
        eq_target_cap = mandate.effective_max_equity_weight * 0.95
        sector_target_cap = ips.max_sector_weight * 0.93
        bond_target_floor = min(1.0 - mandate.effective_min_cash_weight, ips.min_bond_weight + 0.004)
        lam = ips.risk_aversion_lambda * (1.8 if mandate.de_risk_active else 1.0)

        def objective(w: np.ndarray) -> float:
            return float(-(mu @ w) + lam * (w @ cov @ w))

        def objective_jac(w: np.ndarray) -> np.ndarray:
            return -mu + 2.0 * lam * (cov @ w)

        # Build exact analytical Jacobians for all linear constraints to eliminate SciPy finite differences
        eq_vec = np.zeros(n, dtype=float)
        eq_vec[eq_idx] = 1.0
        bond_vec = np.zeros(n, dtype=float)
        bond_vec[bond_idx] = 1.0
        cash_vec = np.zeros(n, dtype=float)
        cash_vec[cash_idx] = 1.0
        ones_vec = np.ones(n, dtype=float)

        ineq_rows: list[np.ndarray] = [-eq_vec, bond_vec, cash_vec]
        ineq_rhs: list[float] = [
            -eq_target_cap,
            bond_target_floor,
            mandate.effective_min_cash_weight,
        ]
        for s_idx in sector_groups.values():
            s_vec = np.zeros(n, dtype=float)
            s_vec[s_idx] = 1.0
            ineq_rows.append(-s_vec)
            ineq_rhs.append(-sector_target_cap)

        a_ineq = np.vstack(ineq_rows)
        b_ineq = np.array(ineq_rhs, dtype=float)

        constraints = [
            {"type": "eq", "fun": lambda w: float(ones_vec @ w - 1.0), "jac": lambda _w: ones_vec},
            {"type": "ineq", "fun": lambda w: a_ineq @ w - b_ineq, "jac": lambda _w: a_ineq},
            {
                "type": "ineq",
                "fun": lambda w: float(vol_cap_sq - (w @ cov @ w)),
                "jac": lambda w: -2.0 * (cov @ w),
            },
        ]

        res = minimize(
            objective,
            x0,
            method="SLSQP",
            jac=objective_jac,
            bounds=bounds,
            constraints=constraints,
            options={"maxiter": 75, "ftol": 1e-6},
        )

        w_opt = np.clip(res.x, 0.0, 1.0) if res.success else x0
        if not res.success or abs(float(np.sum(w_opt)) - 1.0) > 1e-3 or (w_opt @ cov @ w_opt) > (ips.max_volatility**2):
            w_opt = x0
            solver_used = "feasible_fallback"
        else:
            w_opt = w_opt / np.sum(w_opt)
            solver_used = "scipy_slsqp"

        # Prune non-bond dust weights < 0.005 into cash without shrinking bonds below floor
        cleaned = np.array(w_opt, dtype=float)
        for i in range(n):
            if i not in bond_idx and i not in cash_idx and cleaned[i] < 0.005:
                cleaned[i] = 0.0
        diff_sum = 1.0 - float(np.sum(cleaned))
        if cash_idx and diff_sum > 0.0:
            cleaned[cash_idx[0]] += diff_sum
        elif diff_sum < 0.0:
            # Trim excess from highest non-bond weights (or cash above min_cash) without touching bond floor
            rem_trim = -diff_sum
            for i in sorted(range(n), key=lambda k: cleaned[k], reverse=True):
                if i in bond_idx:
                    continue
                floor_i = mandate.effective_min_cash_weight if i in cash_idx else 0.0
                avail = max(0.0, cleaned[i] - floor_i)
                take = min(avail, rem_trim)
                cleaned[i] -= take
                rem_trim -= take
                if rem_trim <= 1e-9:
                    break
        total_w = float(np.sum(cleaned))
        if total_w > 0:
            cleaned = cleaned / total_w

        target_weights = {aid: round(float(cleaned[i]), 6) for i, aid in enumerate(asset_ids) if cleaned[i] > 1e-6}
        exp_r = float(mu @ cleaned)
        exp_v = float(np.sqrt(max(0.0, cleaned @ cov @ cleaned)))

        return OptimizationResult(
            target_weights=target_weights,
            expected_return_ann=round(exp_r, 5),
            expected_volatility_ann=round(exp_v, 5),
            solver_used=solver_used,
        )

    @staticmethod
    def _feasible_baseline(
        *,
        asset_ids: list[str],
        eligible: np.ndarray,
        bond_idx: list[int],
        cash_idx: list[int],
        assets: dict[str, AssetMetadata],
        ips_min_bond: float,
        eff_min_cash: float,
        max_single: float,
        max_sector: float,
    ) -> np.ndarray:
        """Deterministic IPS-feasible starting allocation placing minimum bonds & excess in cash."""
        n = len(asset_ids)
        w = np.zeros(n, dtype=float)
        sector_used: dict[str, float] = defaultdict(float)

        elig_bonds = [i for i in bond_idx if eligible[i]]
        rem_bond = ips_min_bond
        for i in elig_bonds:
            if rem_bond <= 1e-9:
                break
            sec = assets[asset_ids[i]].sector
            cap = min(max_single, max_sector - sector_used[sec], rem_bond)
            if cap > 0:
                w[i] = cap
                sector_used[sec] += cap
                rem_bond -= cap

        # Place remaining weight into eligible cash buffer
        rem_total = max(eff_min_cash, 1.0 - float(np.sum(w)))
        elig_cash = [i for i in cash_idx if eligible[i]]
        if elig_cash:
            w[elig_cash[0]] += rem_total
        elif np.sum(w) > 0:
            w /= np.sum(w)
        return w
