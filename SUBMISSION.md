**Submission Header:** Problem 5 – Autonomous Portfolio Management System (WealthPilot)
**Candidate Name:** Arindam Banerjee
**Institution & Roll Identifier:** VIT Vellore | 23BKT0034
**GitHub Repository Link:** https://github.com/arindam199/wealthpilot
**Target Commit Hash:** [Final Commit SHA on main — verify via `git rev-parse HEAD`]

## 1. Problem Definition
Managing 50 independent client portfolios over a 24-month horizon requires continuous market analytics, constrained optimization, risk monitoring, and deterministic policy enforcement so zero prohibited assets, limit breaches, or negative-cash executions occur—even when market regimes shift or autonomous agents propose conflicting trades.

## 2. Solution Approach with Use Case
**WealthPilot** separates advisory intelligence from trade execution through an unbypassable Compliance Gate:
1. **Market Processing:** Validates CSV prices, removes duplicates, guards missing values, and computes daily returns plus Ledoit-Wolf shrinkage covariance.
2. **Multi-Agent Decision Loop:** `ResearchAgent` estimates return/volatility/momentum; `PortfolioAgent` checks IPS drift and drawdown; `OptimizationAgent` solves constrained Mean-Variance Optimization; `RiskAgent` verifies volatility, VaR, drawdown, and concentration.
3. **Fail-Closed Execution:** All proposed orders enter `TradeGate` (serialized by per-client locks and idempotency keys), where `ComplianceValidator` simulates post-trade holdings before `ExecutionSimulator` applies fees/slippage and persists to SQLAlchemy.

**Key Trade-Off:** Purely deterministic symbolic math (`SciPy`, `scikit-learn`, `NumPy`) rather than LLM calls for allocations and compliance—eliminating hallucinated weights, API latency, and non-reproducibility while guaranteeing verifiable hard limits.

## 3. User Interface Design
Built an 8-page React + Vite + Tailwind CSS + Recharts console (`dashboard/`) served alongside FastAPI (`/`): Overview (AUM curve, risk-tier breakdown), Client Management (full CRUD modals), Portfolio Management (live MVO/rebalance triggers, target vs actual charts), Agent Monitoring, Risk Management, Trade Management (live manual compliance test form), Compliance Audit Ledger, and Simulation Controls (Start/Pause/Resume/Reset).

## 4. System Architecture & Technical Approach
- **Optimization Formulation:** `OptimizationAgent` maximizes $\mu^T w - \lambda w^T \Sigma w$ via `SciPy` SLSQP with exact analytical Jacobians for both objective and vectorized matrix constraints ($\sum w_i=1$, equity cap, bond floor, cash floor, sector caps, single-asset caps, and variance ceiling), using `LedoitWolf` covariance shrinkage (`scikit-learn`) and a deterministic feasible baseline fallback.
- **Database & Infra:** 13 normalized SQLAlchemy ORM tables (`clients`, `investment_policies`, `assets`, `market_prices`, `portfolios`, `holdings`, `proposed_orders`, `executed_orders`, `transactions`, `compliance_logs`, `agent_execution_logs`, `portfolio_performance`, `simulation_runs`) targeting PostgreSQL (`psycopg`) with SQLite WAL fallback and Redis-optional state caching.

## 5. Invariants, Concurrency & Edge Conditions
- **Enforced Invariants:** `compliance_breaches == 0`, $\sum w_i = 1$, `cash_balance >= 0`, zero restricted sectors/assets or unpermitted asset types, every `executed_order` linked to an `APPROVED` compliance log, and idempotent duplicate-order blocking.
- **Edge & Concurrency Guards:** Per-client `threading.Lock` serializes competing orders; missing prices or compliance outage fail closed (`QUARANTINED`); `Orchestrator` halts execution if any agent throws an error.

## 6. Empirical Benchmarks & Performance Metrics
**Environment:** Windows 11, Python 3.14.7, 12 logical CPUs, SQLite WAL (PostgreSQL-compatible ORM), pinned `requirements.txt`.
**50-Client × 504-Day (24-Month) Simulation (`python -m src.main simulate --days 504`):**
- **Execution & Costs:** `8,127` approved trades, `1,593` rejected orders, **`0` compliance breaches**, `₹10.06L` tx costs, `₹10.50L` slippage.
- **Aggregate Performance:** **`+2.71%`** total return (`1.35%` CAGR), `7.34%` annualized vol, `10.12%` max drawdown, `0.762%` daily VaR (95%), `-0.598` Sharpe (against 6% risk-free rate across defensive conservative mix).
- **Speed & Verification:** **`9.29s`** total runtime (**`185.76 ms/portfolio`**); 9/9 Pytest + Hypothesis property tests pass in **`14.76s`**.

## 7. Trade-Off Analysis & Scalability Limits
- **Trade-Offs:** Bulk daily DB persistence and SQLite WAL `synchronous=NORMAL` accelerate local/CI execution at minimal durability trade-off vs PostgreSQL `psycopg` synchronous commits in Docker Compose. Analytical SLSQP safety buffers (`92%` single-asset, `95%` equity) trade slight theoretical return for zero mid-month drift breaches.
- **10× Scale (500 Clients / Daily Rebalance):** Single-process Python optimization and SQLite write locking saturate at ~10× accounts. **Remediation:** Distribute client optimization tasks across Celery/Redis worker queues writing partitioned PostgreSQL tables via connection pooling (`PgBouncer`).

## 8. AI Assistance Audit Log (Mandatory)
- **Tools Utilized:** Antigravity AI assistant (Gemini) for full-stack scaffolding, optimization tuning, and test authoring.
- **Flawed AI Logic Diagnosed & Fixed:** Initial SLSQP optimization lacked analytical constraint Jacobians and placed `build_rebalance_orders` buys alphabetically (`EQ_*` before `GBOND_*`) without a fee buffer. Consequently, SciPy's finite-difference `approx_derivative` made 25 simulated days take `31.0s`, while equity slippage drained cash before final bond buys (`INSUFFICIENT_CASH`), dropping portfolios below `min_bond_weight`. Fixed via vectorized analytical Jacobians (100× faster solver), bond-first buy prioritization with a 25 bps fee cushion, and proactive drift-band triggers—cutting 504-day runtime to `9.29s` with `0` compliance breaches.
