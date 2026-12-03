"""Portfolio performance and risk attribution metrics (returns, Sharpe, drawdown, VaR)."""

from __future__ import annotations

import math
import numpy as np


def compute_performance_summary(
    equity_curve: list[float],
    *,
    risk_free_rate_ann: float = 0.06,
) -> dict[str, float]:
    """Compute return, annualized volatility, Sharpe ratio, max drawdown, and historical VaR 95%."""
    if len(equity_curve) < 2 or equity_curve[0] <= 0:
        return {
            "total_return_pct": 0.0,
            "cagr_pct": 0.0,
            "volatility_ann_pct": 0.0,
            "sharpe_ratio": 0.0,
            "max_drawdown_pct": 0.0,
            "var_95_daily_pct": 0.0,
        }

    arr = np.asarray(equity_curve, dtype=float)
    rets = np.diff(arr) / arr[:-1]
    total_ret = float((arr[-1] / arr[0]) - 1.0)
    years = max(1e-6, len(rets) / 252.0)
    cagr = float((arr[-1] / arr[0]) ** (1.0 / years) - 1.0)

    vol_ann = float(np.std(rets, ddof=1) * math.sqrt(252.0)) if len(rets) > 1 else 0.0
    mean_ann = float(np.mean(rets) * 252.0)
    sharpe = (mean_ann - risk_free_rate_ann) / vol_ann if vol_ann > 1e-8 else 0.0

    running_max = np.maximum.accumulate(arr)
    drawdowns = (running_max - arr) / np.where(running_max > 0, running_max, 1.0)
    max_dd = float(np.max(drawdowns))

    # 5th percentile loss expressed as positive fraction
    var_95 = max(0.0, float(-np.percentile(rets, 5.0)))

    return {
        "total_return_pct": round(total_ret * 100.0, 2),
        "cagr_pct": round(cagr * 100.0, 2),
        "volatility_ann_pct": round(vol_ann * 100.0, 2),
        "sharpe_ratio": round(sharpe, 3),
        "max_drawdown_pct": round(max_dd * 100.0, 2),
        "var_95_daily_pct": round(var_95 * 100.0, 3),
    }
