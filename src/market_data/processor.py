"""Market data processor: validation, dedup, returns, volatility, Ledoit-Wolf shrinkage & correlations."""

from __future__ import annotations

from dataclasses import dataclass
import numpy as np
import pandas as pd
from sklearn.covariance import LedoitWolf


@dataclass(slots=True)
class MarketSnapshot:
    date: str
    prices: dict[str, float]
    missing_assets: frozenset[str]
    expected_returns_ann: dict[str, float]
    volatility_ann: dict[str, float]
    cov_matrix_ann: pd.DataFrame
    corr_matrix: pd.DataFrame
    historical_returns: pd.DataFrame
    cov_numpy: np.ndarray
    cov_index: dict[str, int]


class MarketDataProcessor:
    """Cleans historical market prices and serves leak-free point-in-time analytics."""

    def __init__(self, raw_df: pd.DataFrame) -> None:
        required_cols = {"date", "asset_id", "asset_type", "closing_price"}
        missing_cols = required_cols - set(raw_df.columns)
        if missing_cols:
            raise ValueError(f"Market data missing required columns: {sorted(missing_cols)}")

        df = raw_df.copy()
        df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
        self.duplicate_count = int(df.duplicated(subset=["date", "asset_id"]).sum())
        df = df.drop_duplicates(subset=["date", "asset_id"], keep="last")

        price_pivot = df.pivot(index="date", columns="asset_id", values="closing_price").sort_index()
        price_pivot = price_pivot.where(price_pivot > 0.0)

        self.raw_price_matrix = price_pivot
        self.dates: list[str] = list(price_pivot.index)
        self.asset_ids: list[str] = list(price_pivot.columns)
        self.missing_count = int(price_pivot.isna().sum().sum())
        self.returns_matrix = price_pivot.pct_change(fill_method=None)
        self._prices_by_date: dict[str, dict[str, float]] = {}
        self._missing_by_date: dict[str, frozenset[str]] = {}
        for d in self.dates:
            row = price_pivot.loc[d]
            self._missing_by_date[d] = frozenset(aid for aid, v in row.items() if pd.isna(v))
            self._prices_by_date[d] = {aid: float(v) for aid, v in row.items() if not pd.isna(v)}

    def get_prices_only(self, as_of_date: str) -> tuple[dict[str, float], frozenset[str]]:
        if as_of_date not in self._prices_by_date:
            raise KeyError(f"Date {as_of_date} not present in market data")
        return self._prices_by_date[as_of_date], self._missing_by_date[as_of_date]

    def get_snapshot(self, as_of_date: str, *, lookback_days: int = 63) -> MarketSnapshot:
        """Build point-in-time market statistics using data <= as_of_date only."""
        if as_of_date not in self._prices_by_date:
            raise KeyError(f"Date {as_of_date} not present in market data")

        clean_prices = self._prices_by_date[as_of_date]
        missing = self._missing_by_date[as_of_date]

        hist_ret = self.returns_matrix.loc[:as_of_date].iloc[1:]
        if len(hist_ret) > lookback_days:
            hist_ret = hist_ret.iloc[-lookback_days:]
        ret_clean = hist_ret.fillna(0.0)

        if len(ret_clean) < 10:
            exp_ret = {aid: 0.07 for aid in self.asset_ids}
            vols = {aid: 0.12 for aid in self.asset_ids}
            n = len(self.asset_ids)
            cov_df = pd.DataFrame(np.eye(n) * (0.12**2), index=self.asset_ids, columns=self.asset_ids)
            corr_df = pd.DataFrame(np.eye(n), index=self.asset_ids, columns=self.asset_ids)
        else:
            mean_daily = ret_clean.mean(axis=0)
            exp_ret = {aid: float(mean_daily[aid] * 252.0) for aid in self.asset_ids}
            std_daily = ret_clean.std(axis=0, ddof=1).clip(lower=1e-4)
            vols = {aid: float(std_daily[aid] * np.sqrt(252.0)) for aid in self.asset_ids}

            # Use Scikit-Learn Ledoit-Wolf shrinkage for well-conditioned annual covariance
            lw = LedoitWolf(assume_centered=False).fit(ret_clean.to_numpy(dtype=float))
            reg_cov = lw.covariance_ * 252.0 + np.eye(len(self.asset_ids)) * 1e-6
            cov_df = pd.DataFrame(reg_cov, index=self.asset_ids, columns=self.asset_ids)
            corr_df = ret_clean.corr().fillna(0.0)

        cov_index = {aid: idx for idx, aid in enumerate(self.asset_ids)}
        return MarketSnapshot(
            date=as_of_date,
            prices=clean_prices,
            missing_assets=missing,
            expected_returns_ann=exp_ret,
            volatility_ann=vols,
            cov_matrix_ann=cov_df,
            corr_matrix=corr_df,
            historical_returns=ret_clean,
            cov_numpy=cov_df.to_numpy(dtype=float),
            cov_index=cov_index,
        )
